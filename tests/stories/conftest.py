"""Shared fixtures of the story checks.

The checks drive the real app in a headless Chromium (served by Tulipulation's own Desktop on
port 5575) against the simulated bench, and read results back from DimOS through the dimos
gateway (module RPCs and stream peeks), not from the page.

Run: desktop/run.sh start, then
  <dimos venv>/bin/python -m pytest tests/stories -x -q
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser import Browser, Page  # noqa: E402

# Recording (tests/record/run.py sets TULIP_RECORD to a folder): the checks tell the screencast which story is on screen.
RECORDER = None


def story(*ids: str) -> None:
    """Say which story (or stories) the page is showing from now on."""
    if RECORDER is not None:
        RECORDER.story(*ids)


def pause() -> None:
    if RECORDER is not None:
        RECORDER.pause()


def resume() -> None:
    if RECORDER is not None:
        RECORDER.resume()


DESKTOP = os.environ.get("TULIP_DESKTOP", "http://127.0.0.1:5575")
APP = f"{DESKTOP}/apps/tulipulation/"
REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "tests" / "out"
SCREENS = REPO / "docs" / "screens"
PROJECT_NAME = "Story bench"


def call(method: str, path: str, body=None, timeout: float = 180):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"{DESKTOP}/{path.lstrip('/')}", data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"{method} {path}: {error.code} {error.read().decode()[:400]}") from None
    try:
        return json.loads(text)
    except ValueError:
        return text


class Dimos:
    """What DimOS itself says, through the dimos gateway."""

    def active(self) -> dict:
        return call("GET", "gateways/dimos/active")

    def rpc(self, module: str, name: str, *args, **kwargs):
        reply = call("POST", f"gateways/dimos/active/modules/{module}/rpcs/{name}", {"args": list(args), "kwargs": kwargs})
        if not reply.get("ok", True):
            raise RuntimeError(f"{module}.{name}: {reply.get('error')}")
        return reply.get("result")

    def peek(self, stream: str, timeout: float = 5):
        return call("GET", f"gateways/dimos/active/streams/{stream}/peek?timeout={timeout}")["value"]

    def joints(self) -> dict[str, float]:
        return self.rpc("controlcoordinator", "get_joint_positions")

    def hold(self) -> dict:
        return self.rpc("controlcoordinator", "task_invoke", "operator_hold", "get_status")

    def bodies(self) -> dict[str, list[float]]:
        """The simulator's true object poses: name -> [x, y, z, qx, qy, qz, qw]."""
        out = {}
        for t in self.peek("body_poses")["transforms"]:
            tr, ro = t["translation"], t["rotation"]
            out[t["child_frame_id"]] = [tr["x"], tr["y"], tr["z"], ro["x"], ro["y"], ro["z"], ro["w"]]
        return out

    def camera_pose(self, frame: str = "wrist_camera_truth_optical_frame") -> tuple[list[float], list[float]]:
        """A camera where the simulator has it (its truth frame), from tf: ([x, y, z], [qx, qy, qz, qw]).

        The wrist camera rides on the hand. Frames named *_color_optical_frame are where the project believes the
        camera is (its mount or calibration) and may hang on the hand; the truth frames are always in the world."""
        frame = frame.replace("_color_optical_frame", "_truth_optical_frame")
        end = time.time() + 8
        while time.time() < end:
            for t in self.peek("tf")["transforms"]:
                if t["child_frame_id"] == frame:
                    tr, ro = t["translation"], t["rotation"]
                    return [tr["x"], tr["y"], tr["z"]], [ro["x"], ro["y"], ro["z"], ro["w"]]
        raise RuntimeError(f"no tf for {frame}")

    def stop(self) -> None:
        call("POST", "gateways/dimos/active/stop", {})

    def clear_estop(self) -> None:
        self.rpc("controlcoordinator", "set_estop", False)
        self.rpc("controlcoordinator", "task_invoke", "operator_hold", "acknowledge")


def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz]


def rotation_between(q0, q1) -> tuple[list[float], float]:
    """The world-frame rotation taking q0 to q1: (unit axis, angle in degrees)."""
    inv = [-q0[0], -q0[1], -q0[2], q0[3]]
    d = quat_mul(q1, inv)
    if d[3] < 0:
        d = [-v for v in d]
    s = math.sqrt(max(0.0, 1 - d[3] * d[3]))
    angle = 2 * math.degrees(math.acos(min(1.0, d[3])))
    return ([d[0] / s, d[1] / s, d[2] / s] if s > 1e-9 else [0.0, 0.0, 0.0]), angle


def api(method: str, path: str, body=None):
    return call(method, f"apps/tulipulation/api/{path}", body)


def story_project() -> dict:
    for project in api("GET", "projects")["projects"]:
        if project["name"] == PROJECT_NAME:
            return project
    return api("POST", "projects", {"name": PROJECT_NAME, "task": "Put the block in the bin", "arm": "b601", "cameras": [{"type": "oak"}]})


@pytest.fixture(scope="session")
def dimos() -> Dimos:
    try:
        call("GET", "healthz", timeout=5)
    except Exception as error:  # pragma: no cover
        pytest.exit(f"Tulipulation's Desktop is not running on {DESKTOP} (desktop/run.sh start): {error}")
    return Dimos()


@pytest.fixture(scope="session")
def browser():
    with Browser.launch() as instance:
        yield instance


@pytest.fixture(scope="session")
def page(browser) -> Page:
    OUT.mkdir(parents=True, exist_ok=True)
    SCREENS.mkdir(parents=True, exist_ok=True)
    width, height = (1440, 900) if os.environ.get("TULIP_RECORD") else (1500, 950)
    instance = browser.open(APP, width, height)
    instance.wait_js("!!window.tulip", 30, "the app page")
    if os.environ.get("TULIP_RECORD"):
        global RECORDER
        sys.path.insert(0, str(REPO / "tests" / "record"))
        from screencast import Screencast

        RECORDER = Screencast(browser.port, Path(os.environ["TULIP_RECORD"]))
        RECORDER.start()
        yield instance
        RECORDER.stop()
        return
    yield instance


@pytest.fixture(autouse=True)
def _story_of_the_check(request):
    """A check named test_<ID>_... records under that story id unless it says otherwise itself."""
    import re

    found = re.match(r"test_([A-Z]\d)_(?![A-Z]\d_)", request.node.name)
    if found:
        story(found.group(1))
    yield
    story()


def open_project(page: Page, dimos: Dimos, project: dict, timeout: float = 300) -> None:
    """Open a project through the page (Open project -> its row) unless it is the one running."""
    page.wait_js("!!window.tulip", 30)
    if page.js("tulip.ready && tulip.state().project") == project["id"] and dimos.active().get("running"):
        return
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && (tulip.ready || (!document.getElementById('setup').hidden && !tulip.launching))", 300)
    if page.js("tulip.ready && tulip.state().project") != project["id"]:
        if page.js("!!tulip.state().project"):
            page.click("#setup-btn")
            page.click("#leave-yes")
        page.wait_js("!document.getElementById('setup').hidden", 20)
        page.click("#tab-open")
        page.wait_js(f"!!document.querySelector('[data-project=\"{project['id']}\"]')", 20)
        page.click(f'[data-project="{project["id"]}"]')
    waiting = not page.js("!!tulip.ready")
    if waiting:
        page.pump(2.0)   # the progress is seen starting...
        pause()          # ...the wait itself is cut...
    page.wait_js("tulip.ready", timeout, "the project to be ready")
    page.wait_js("tulip.live.images[0] > 3 && Object.keys(tulip.live.joints).length > 0", 60, "live streams")
    if waiting:
        resume()         # ...and the project is seen ready


@pytest.fixture()
def bench(page, dimos) -> Page:
    """The story project open in simulation, e-stop clear, nothing held."""
    open_project(page, dimos, story_project())
    hold = dimos.hold()
    if hold.get("estopped") or hold.get("on"):
        dimos.clear_estop()
        page.wait_js("!tulip.state().estop", 10)
    # nothing left open by an earlier check: dialogs, menus, a replay
    page.js("(() => { for (const id of ['lr-no', 'leave-no', 'stay']) { const b = document.getElementById(id); if (b && b.offsetParent) b.click() } if (tulip.state().replay) document.getElementById('rp-exit').click(); if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur(); document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})) })()")
    return page


def cut_wait(page, expression: str, seconds: float, what: str = "", lead: float = 2.0):
    """wait_js for something slow (a restart, a download): in a recording, only its first moments are kept."""
    page.pump(lead)
    pause()
    try:
        return page.wait_js(expression, seconds, what)
    finally:
        resume()


def wait_until(predicate, seconds: float, what: str, interval: float = 0.25):
    end = time.time() + seconds
    last = None
    while time.time() < end:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise TimeoutError(f"timed out after {seconds} s waiting for {what} (last: {last!r})")


def calibrate_through_page(page: Page, camera: int = 0, seconds: float = 400) -> dict:
    """Run the app's guided calibration for a camera and accept it; the project restarts with the calibrated pose."""
    page.click(f"#calb{camera}")
    page.wait_js("!document.getElementById('calib').hidden", 10)
    page.pump(1.5)
    page.click("#calib-go")
    page.wait_js("tulip.calibration && !tulip.calibration.running && tulip.calibration.result", seconds, "the calibration to end")
    result = page.js("tulip.calibration.result")
    if not result.get("ok"):
        raise AssertionError(f"calibration failed: {result.get('message')}")
    page.pump(3.0)
    page.click("#calib-use")
    page.wait_js("!tulip.ready", 20)
    cut_wait(page, "tulip.ready && tulip.live.images[0] > 3", 400, "the restart with the calibrated camera")
    return result


def ensure_calibrated(page: Page, dimos: Dimos, project: dict) -> None:
    """The project's first camera calibrated (through the page) if it is not yet."""
    stored = api("GET", f"projects/{project['id']}")
    if all((camera.get("calibration") or {}).get("ok") for camera in stored["cameras"]):
        return
    open_project(page, dimos, project)
    calibrate_through_page(page, 0)
