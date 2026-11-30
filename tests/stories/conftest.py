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
import browser as _browser  # noqa: E402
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


# ───────── whose run it is ─────────
# The app is used by people on this machine while checks exist. A check (or a tool built on these helpers) never
# starts, stops, switches or records on a run it did not launch itself: every launch it makes carries TOKEN, the
# app's server ties the token to the run that starts (server/owner.py) and says whose the running run is
# (`GET api/run`). A run without this token is a person's, whatever its kind: simulated, camera only, mock or
# real. Then nothing is touched and the whole session ends at once.
#
# The token is new for every test session and every tool run. A shell that runs tools and checks one after the
# other on purpose (a measurement, then a check on the same run) exports TULIP_CHECKS_TOKEN to both.
TOKEN = os.environ.get("TULIP_CHECKS_TOKEN") or f"checks-{os.getpid()}-{os.urandom(6).hex()}"
UNDER_PYTEST = False
_whose_cache: tuple[float, dict] | None = None


def pytest_configure(config) -> None:
    global UNDER_PYTEST
    UNDER_PYTEST = True


class InUse(SystemExit):
    """Outside pytest: the tool ends, with the reason."""


def in_use(why: str) -> None:
    """End everything now: someone else is using the app."""
    message = f"The app is in use by someone else: {why}. Nothing was started, stopped or changed. Run the checks when no project is running, or when the running one was launched by them."
    if UNDER_PYTEST:
        pytest.exit(message, returncode=3)
    raise InUse(message)


def whose(fresh: bool = False) -> dict:
    """The run that is up, as the app's server says it: {running, starting, run_id, launched_by}.

    When the server cannot say (an older server, or it is down) a run that exists counts as not ours."""
    global _whose_cache
    if not fresh and _whose_cache is not None and time.time() - _whose_cache[0] < 1.0:
        return _whose_cache[1]
    try:
        # The server answers one request at a time: while it cuts or reads a large episode it can be slow to say.
        # It is asked three times before the answer counts as unknown (the full run of 2026-11-20 stopped itself
        # at E6 on one slow answer about its own run). Unknown still means "not ours".
        for attempt in range(3):
            try:
                said = _send("GET", "apps/tulipulation/api/run", None, 20)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2.0)
        if not isinstance(said, dict) or "running" not in said:
            raise RuntimeError("no answer")
    except Exception as error:
        try:
            active = _send("GET", "gateways/dimos/active", None, 15)
        except Exception:
            active = {"running": True}   # nothing answers: assume the worst
        up = bool(active.get("running")) or (active.get("launch") or {}).get("phase") == "starting"
        said = {"running": up, "starting": False, "run_id": active.get("runId"), "launched_by": None, "unknown": str(error)[:120]}
    _whose_cache = (time.time(), said)
    return said


def someone_elses(said: dict | None = None) -> str | None:
    """Why the run that is up is not this session's, or None (nothing runs, or it is ours)."""
    said = whose() if said is None else said
    # a person took over a run of this session (they pressed Take over, opened another project over it, or stopped
    # it): the session ends, also when nothing runs at this moment, and starts nothing under them
    taken = said.get("taken_from") == TOKEN and 0 <= time.time() - float(said.get("taken_at") or 0.0) < 600.0
    if taken:
        return f"a person took over this session's run {time.time() - float(said['taken_at']):.0f} s ago: the bench is theirs"
    if not (said.get("running") or said.get("starting")):
        return None
    if said.get("launched_by") == TOKEN:
        return None
    what = f"run {said.get('run_id') or '(starting)'}"
    if said.get("unknown"):
        return f"{what} is up and the app's server does not say whose it is ({said['unknown']})"
    return f"{what} was not launched by these checks" + (" (it has another session's token)" if said.get("launched_by") else " (it has no token: a person's)")


def refuse_if_not_ours(fresh: bool = False) -> None:
    found = someone_elses(whose(fresh=fresh))
    if found:
        in_use(found)


#: Requests that start, stop, command or change something. They are refused while a run is up that is not ours.
def _acts(method: str, path: str) -> bool:
    path = path.lstrip("/")
    if method == "GET":
        return False
    return path.startswith(("apps/@launcher/", "gateways/dimos/", "gateways/desktop/management/", "apps/tulipulation/api/"))


def call(method: str, path: str, body=None, timeout: float = 180):
    global _whose_cache
    if _acts(method, path):
        refuse_if_not_ours(fresh=True)
        _whose_cache = None   # what follows may change what is running
        if path.lstrip("/").startswith("apps/@launcher/launch"):
            # a launch that does not go through the app's activate: say whose the next run is
            _send("POST", "apps/tulipulation/api/run", {"launched_by": TOKEN}, 30)
        if path.rstrip("/").endswith("/activate") and method == "POST":
            body = {**(body or {}), "launched_by": TOKEN}
    return _send(method, path, body, timeout)


def _guard_page(page: Page) -> None:
    """Every page the checks open: its launches carry the token, and nothing is done on it on a run that is not ours."""
    page.call("Page.addScriptToEvaluateOnNewDocument", {"source": f"window.__tulipChecks = {json.dumps(TOKEN)}"})
    page.guard = refuse_if_not_ours


_browser.ON_PAGE.append(_guard_page)


def _send(method: str, path: str, body=None, timeout: float = 180):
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

    def active_modules(self) -> list[dict]:
        return call("GET", "gateways/dimos/active/modules").get("modules", [])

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

    def camera_pose(self, frame: str = "wrist_camera_truth_optical_frame", settle: bool = True) -> tuple[list[float], list[float]]:
        """A camera where the simulator has it (its truth frame), from tf: ([x, y, z], [qx, qy, qz, qw]).

        The wrist camera rides on the hand. Frames named *_color_optical_frame are where the project believes the
        camera is (its mount or calibration) and may hang on the hand; the truth frames are always in the world.
        The simulator sends this frame with each camera picture, which without a GPU is 2 to 5 times a second: with
        `settle` (the default) the pose is read until two readings in a row agree, so that it is the pose after a
        movement and not the last picture taken during it. Read with settle=False while something moves."""
        frame = frame.replace("_color_optical_frame", "_truth_optical_frame")

        def read() -> tuple[list[float], list[float]]:
            # the stream also carries the app's own camera frames 30 times a second: at 5 pictures a second the
            # simulator's frame is one message in seven, so this looks for a good while
            end = time.time() + 25
            while time.time() < end:
                for t in self.peek("tf")["transforms"]:
                    if t["child_frame_id"] == frame:
                        tr, ro = t["translation"], t["rotation"]
                        return [tr["x"], tr["y"], tr["z"]], [ro["x"], ro["y"], ro["z"], ro["w"]]
            raise RuntimeError(f"no tf for {frame}")

        pose = read()
        end = time.time() + 3.0
        while settle and time.time() < end:
            time.sleep(0.55)
            again = read()
            if math.dist(pose[0], again[0]) < 2e-5 and max(abs(a - b) for a, b in zip(pose[1], again[1])) < 2e-5:
                return again
            pose = again
        return pose

    def stop(self) -> None:
        refuse_if_real()
        refuse_if_not_ours(fresh=True)
        call("POST", "gateways/dimos/active/stop", {})

    def clear_estop(self) -> None:
        self.rpc("controlcoordinator", "set_estop", False)
        self.rpc("controlcoordinator", "task_invoke", "operator_hold", "acknowledge")


def rescan_skills(expect: str | None = None, seconds: float = 30) -> list[dict]:
    """The running blueprint's skills as the gateway lists them. Its skill flags come from its last scan of the
    blueprint, and this app's blueprint changes with the project: ask for a scan first."""
    call("POST", "gateways/dimos/catalog/scan/blueprints/tulipulation.project", {})
    end = time.time() + seconds
    skills: list[dict] = []
    while time.time() < end:
        skills = call("GET", "gateways/dimos/active/skills").get("skills", [])
        if expect is None or any(s["name"] == expect for s in skills):
            if expect is not None or time.time() > end - seconds + 5:
                break
        time.sleep(1.0)
    return skills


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


#: DimOS's connection modules that drive real hardware. A run with one of them is a person's, at the arm.
REAL_CONNECTIONS = {"B601DMConnection", "OpenYamConnection"}


def real_run() -> str | None:
    """The class of a real-hardware connection in the running project, if there is one."""
    try:
        modules = call("GET", "gateways/dimos/active/modules").get("modules", [])
    except Exception:
        return None
    return next((m["class"] for m in modules if m.get("class") in REAL_CONNECTIONS), None)


def serial_ports_held() -> list[tuple[int, str]]:
    """Serial device nodes the running project's processes have open (read from /proc: nothing is opened)."""
    import subprocess

    try:
        root = call("GET", "gateways/dimos/active").get("pid")
    except Exception:
        return []
    if not root:
        return []
    listing = subprocess.run(["ps", "-eo", "pid,ppid"], capture_output=True, text=True).stdout.split("\n")[1:]
    parents = {int(a): int(b) for a, b in (line.split() for line in listing if line.strip())}

    def under(pid: int) -> bool:
        seen = set()
        while pid in parents and pid not in seen:
            if pid == root:
                return True
            seen.add(pid)
            pid = parents[pid]
        return pid == root

    held = []
    for pid in [p for p in parents if under(p)]:
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                try:
                    target = os.readlink(f"/proc/{pid}/fd/{fd}")
                except OSError:
                    continue
                if "/ttyACM" in target or "/ttyUSB" in target or "/dev/serial" in target:
                    held.append((pid, target))
        except OSError:
            continue
    return held


def refuse_if_real() -> None:
    """The checks never stop, restart or command a run that has a real arm: stopping it switches the motors off
    and the arm drops. They end at once instead."""
    found = real_run()
    if found:
        pytest.exit(f"The running project is connected to a real arm ({found}). The checks do not touch it: nothing was stopped or started.", returncode=3)


@pytest.fixture(scope="session")
def dimos() -> Dimos:
    try:
        call("GET", "healthz", timeout=5)
    except Exception as error:  # pragma: no cover
        pytest.exit(f"Tulipulation's Desktop is not running on {DESKTOP} (desktop/run.sh start): {error}")
    refuse_if_real()
    refuse_if_not_ours(fresh=True)
    return Dimos()


@pytest.fixture(autouse=True)
def _simulated_runs_only(request):
    """Before a check: no real arm in the run (else the whole session ends without touching it). After a check:
    whatever it launched is simulated: no real connection module, and no process of the run has a serial port open."""
    if "dimos" not in request.fixturenames and "page" not in request.fixturenames:
        yield
        return
    # a run that these checks did not launch is a person's: the whole session ends here, before anything is touched
    refuse_if_not_ours(fresh=True)
    refuse_if_real()
    yield
    if someone_elses(whose(fresh=True)):
        return   # someone took the app during the check: nothing more is looked at or tidied
    found = real_run()
    assert found is None, f"a check left a run with a real-hardware connection ({found})"
    held = serial_ports_held()
    assert not held, f"the simulated run has a serial port open: {held}"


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
    # the account's address is not to be in any video or screenshot
    instance.call("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__tulipMaskEmail = true"})
    instance.goto(APP)
    instance.wait_js("!!window.tulip && window.__tulipMaskEmail === true", 30, "the app page")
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


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call":
        item.passed_call = report.passed


@pytest.fixture(autouse=True)
def _tidy_projects(request):
    """A check that makes itself a project (named with a number from the clock) takes it away again when it has
    passed; after a failure the project stays, to be looked at."""
    import cleanup

    if "dimos" not in request.fixturenames and "page" not in request.fixturenames:
        yield   # a check that does not use the app made no project in it
        return
    try:
        before = {p["id"] for p in api("GET", "projects")["projects"]}
    except Exception:
        before = None
    yield
    if before is None or not getattr(request.node, "passed_call", False):
        return
    try:
        if someone_elses(whose(fresh=True)):
            return   # the app is someone else's now: nothing is stopped or removed
        made = [p for p in api("GET", "projects")["projects"] if p["id"] not in before and cleanup.DISPOSABLE.match(p["name"])]
        if not made:
            return
        active = call("GET", "gateways/dimos/active")
        running = api("GET", "active").get("id") if active.get("running") or (active.get("launch") or {}).get("phase") == "starting" else None
        if running in {p["id"] for p in made}:
            refuse_if_real()
            call("POST", "gateways/dimos/active/stop", {})
            wait_until(lambda: not call("GET", "gateways/dimos/active").get("running"), 60, "the check's own project to stop")
        for project in made:
            cleanup.remove_project(project["id"])
    except Exception as error:   # tidying must never fail a check
        print(f"could not tidy the check's projects: {error}")


@pytest.fixture(autouse=True)
def _story_of_the_check(request):
    """A check named test_<ID>_... records under that story id unless it says otherwise itself."""
    import re

    found = re.match(r"test_([A-Z]\d)_(?![A-Z]\d_)", request.node.name)
    if found:
        story(found.group(1))
    yield
    story()


#: The agent's tools that move the arm or the gripper (the same list the chat's status line and the prompt use).
MOVING_TOOLS = ("go_home", "go_init", "move_to_joints", "move_to_pose", "go_to_saved_pose", "pick_object", "place_at", "open_gripper", "close_gripper", "set_gripper")


def commanded(dimos: Dimos, timeout: float = 1.5) -> dict[str, float]:
    """What the coordinator is commanding the joints to right now: the newest message of its joint command stream.
    Empty when the stream is silent (the coordinator commands nothing until something has been commanded once: so it
    is in Camera only, where nothing primes it)."""
    try:
        value = dimos.peek("coordinator_joint_command", timeout) or {}
    except RuntimeError as error:
        if "sent nothing" in str(error):
            return {}
        raise
    names, positions = value.get("name") or value.get("names") or [], value.get("position") or value.get("positions") or []
    return {str(n): float(p) for n, p in zip(names, positions)}


class Stillness:
    """Proof that a stretch of a check moved nothing: the joint COMMAND stream is read before, during and after
    (a command is what would move the arm; the joint states alone could miss a move that was commanded and
    undone), and the joint states before and after. A stream that was silent must stay silent, or command the
    joints to where they are."""

    def __init__(self, dimos: Dimos) -> None:
        self.dimos = dimos
        self.command0, self.joints0 = commanded(dimos), dimos.joints()
        self.worst, self.appeared = 0.0, False

    def look(self) -> None:
        now = commanded(self.dimos, 0.6 if not self.command0 else 1.5)
        before = self.command0 or self.joints0      # a stream that was silent: compare with where the joints were
        if now and not self.command0:
            self.appeared = True
        self.worst = max([self.worst, *[abs(now[n] - v) for n, v in before.items() if n in now]])

    def moved(self) -> str | None:
        """Why this was not still, or None."""
        self.look()
        if self.worst > 0.002:
            return f"a joint was commanded {self.worst:.4f} rad away from where it was held"
        after = self.dimos.joints()
        drift = max(abs(after[n] - v) for n, v in self.joints0.items() if n in after)
        return f"a joint moved {drift:.4f} rad" if drift > 0.004 else None


def in_simulation(page: Page) -> bool:
    """After a project was clicked or created: where its arm is plugged in the app asks "Simulation" or "Real
    hardware". The checks always answer Simulation (they never connect to an arm). True if it asked."""
    page.pump(0.5)
    if page.js("!document.getElementById('modeask').hidden"):
        page.click("#mode-sim")
        return True
    return False


def show_projects(page: Page) -> None:
    """The home's list of projects. It is what the home shows by itself; from the New project form it is one press back."""
    if page.js("document.getElementById('setup').dataset.view === 'new'"):
        show_projects(page)
    page.wait_js("!document.getElementById('pane-open').hidden", 10, "the list of projects")


def top_menu(page: Page, item: str) -> None:
    """An item of the menu the project pill opens (the project and its task are one element since 2026-11-30):
    "pset-btn" (Project settings), "setup-btn" (Close project), or a task's name."""
    if not page.js(f"!!document.getElementById({item!r})"):
        page.click("#ptask-btn")
        page.wait_js(f"!!document.getElementById({item!r})", 5, "the project menu")
    page.click(f"#{item}")


def open_project(page: Page, dimos: Dimos, project: dict, timeout: float = 300) -> None:
    """Open a project through the page (Open project -> its row) unless it is the one running."""
    page.wait_js("!!window.tulip", 30)
    if page.js("tulip.ready && tulip.state().project") == project["id"] and dimos.active().get("running"):
        return
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && (tulip.ready || (!document.getElementById('setup').hidden && !tulip.launching))", 300)
    if page.js("tulip.ready && tulip.state().project") != project["id"]:
        if page.js("!!tulip.state().project"):
            top_menu(page, "setup-btn")
            page.click("#leave-yes")
        page.wait_js("!document.getElementById('setup').hidden", 20)
        show_projects(page)
        page.wait_js(f"!!document.querySelector('[data-project=\"{project['id']}\"]')", 20)
        page.click(f'[data-project="{project["id"]}"]')
        page.pump(0.4)
        # another project runs (the home announces it and does not join it by itself): opening this one says that it
        # stops the other, and the check agrees
        if page.js("!document.getElementById('leave').hidden && document.getElementById('leave').dataset.then === 'open-other'"):
            page.click("#leave-yes")
        in_simulation(page)
    waiting = not page.js("!!tulip.ready")
    if waiting:
        page.pump(2.0)   # the progress is seen starting...
        pause()          # ...the wait itself is cut...
    try:
        page.wait_js("tulip.ready", timeout, "the project to be ready")
    except TimeoutError as error:   # say what the page was showing
        state = page.js("({launching: tulip.launching, project: tulip.state().project, setup: !document.getElementById('setup').hidden, progress: document.getElementById('prog-st').textContent, failed: document.getElementById('prog').dataset.failed || null, log: [...document.querySelectorAll('#logt div')].slice(-4).map(d => d.textContent.slice(0, 160)), view: tulip.viewWaiting, followed: tulip.followed || null})")
        raise TimeoutError(f"{error}; the page shows {state}; DimOS says {dimos.active().get('running')}, launch {(dimos.active().get('launch') or {}).get('phase')}") from error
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


def calibrate_through_page(page: Page, camera: int = 0, seconds: float = 400, opener: str | None = None) -> dict:
    """Run the app's guided calibration for a camera and accept it; the project restarts with the calibrated pose."""
    page.click(opener or f"#calb{camera}")
    page.wait_js("!document.getElementById('calib').hidden", 10)
    page.pump(1.5)
    page.click("#calib-go")
    page.pump(4.0)
    point(page, '#dock .panel[data-id="cam0"]', 2.5, "the tag on the bench")
    page.wait_js("tulip.calibration && !tulip.calibration.running && tulip.calibration.result", seconds, "the calibration to end")
    result = page.js("tulip.calibration.result")
    if not result.get("ok"):
        raise AssertionError(f"calibration failed: {result.get('message')}")
    point(page, "#calib-log", 2.5, "the views of the tag")
    point(page, "#calib-result", 3.5, "camera pose and its error")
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


# ───────── callouts: in recordings only ─────────
_CALLOUT_JS = """
(function (rects, label, side) {
  document.querySelectorAll('.tulip-callout').forEach(function (e) { e.remove(); });
  if (!document.getElementById('tulip-callout-style')) {
    var st = document.createElement('style'); st.id = 'tulip-callout-style';
    st.textContent = '@keyframes tulipCall{0%{transform:scale(1.5);opacity:0}100%{transform:scale(1);opacity:1}}.tulip-callout{position:fixed;z-index:99999;pointer-events:none;animation:tulipCall .35s ease-out both}';
    document.head.appendChild(st);
  }
  var W = innerWidth, H = innerHeight;
  rects.forEach(function (r, n) {
    var pad = 7, x = Math.max(4, r.x - pad), y = Math.max(4, r.y - pad), w = Math.min(W - x - 4, r.w + 2 * pad), h = Math.min(H - y - 4, r.h + 2 * pad);
    var ring = document.createElement('div'); ring.className = 'tulip-callout';
    ring.style.cssText += 'left:' + x + 'px;top:' + y + 'px;width:' + w + 'px;height:' + h + 'px;border:5px solid #F52C54;border-radius:10px;box-shadow:0 0 0 2px #fff, inset 0 0 0 2px #fff;box-sizing:border-box';
    document.body.appendChild(ring);
    // the arrow comes from where there is most room, and stops short of the ring
    var cx = x + w / 2, cy = y + h / 2, L = 120, sides = {below: [H - (y + h), 0, 1], above: [y, 0, -1], right: [W - (x + w), 1, 0], left: [x, -1, 0]}, room = sides[side] || Object.keys(sides).map(function (k) { return sides[k]; }).sort(function (a, b) { return b[0] - a[0]; })[0];
    var dx = room[1], dy = room[2], tipx = cx + dx * (w / 2 + 10), tipy = cy + dy * (h / 2 + 10), tailx = tipx + dx * L, taily = tipy + dy * L;
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.setAttribute('class', 'tulip-callout');
    svg.style.cssText += 'left:0;top:0;width:' + W + 'px;height:' + H + 'px';
    var ang = Math.atan2(tipy - taily, tipx - tailx), a1 = ang + 2.6, a2 = ang - 2.6, hd = 34;
    var d = 'M' + tailx + ' ' + taily + ' L' + tipx + ' ' + tipy + ' M' + (tipx + hd * Math.cos(a1)) + ' ' + (tipy + hd * Math.sin(a1)) + ' L' + tipx + ' ' + tipy + ' L' + (tipx + hd * Math.cos(a2)) + ' ' + (tipy + hd * Math.sin(a2));
    [['#fff', 13], ['#F52C54', 8]].forEach(function (c) { var pth = document.createElementNS('http://www.w3.org/2000/svg', 'path'); pth.setAttribute('d', d); pth.setAttribute('fill', 'none'); pth.setAttribute('stroke', c[0]); pth.setAttribute('stroke-width', c[1]); pth.setAttribute('stroke-linecap', 'round'); pth.setAttribute('stroke-linejoin', 'round'); svg.appendChild(pth); });
    document.body.appendChild(svg);
    if (label && n === 0) {
      var t = document.createElement('div'); t.className = 'tulip-callout'; t.textContent = label;
      t.style.cssText += 'font:700 19px Inter,Arial,sans-serif;color:#fff;background:#F52C54;padding:5px 11px;border-radius:6px;box-shadow:0 0 0 2px #fff;white-space:nowrap';
      document.body.appendChild(t);
      var tw = t.offsetWidth, th = t.offsetHeight; t.style.left = Math.max(6, Math.min(W - tw - 6, tailx + dx * (tw / 2 + 8) - tw / 2)) + 'px'; t.style.top = Math.max(6, Math.min(H - th - 6, taily + dy * (th / 2 + 8) - th / 2)) + 'px';
    }
  });
})
"""


def unpoint(page: Page) -> None:
    if RECORDER is not None:
        page.js("document.querySelectorAll('.tulip-callout').forEach(e => e.remove())")


def point(page: Page, target, seconds: float = 2.6, label: str | None = None, side: str | None = None, keep: bool = False) -> None:
    """In a recording: a ring and a large arrow on what the story is about, for a few seconds. Nothing otherwise.

    `target` is a CSS selector, a list of selectors, or rectangles {"x", "y", "w", "h"} in page pixels. The overlay
    is put into the page only while a recording runs and is taken out again; the checks never read it.
    `side` is where the arrow comes from (below, above, left, right; by default where there is most room);
    with `keep` it stays until unpoint(), to show it during the action it is about.
    """
    if RECORDER is None:
        return
    items = target if isinstance(target, list) else [target]
    rects = []
    for item in items:
        if isinstance(item, dict):
            rects.append(item)
            continue
        selector, _, which = item.partition(" >>")   # "X >>last" or "X >>2": one of several matches
        pick = "all[all.length - 1]" if which == "last" else f"all[{int(which)}]" if which else "all[0]"
        found = page.js(f"(() => {{ const all = document.querySelectorAll({json.dumps(selector)}); const e = {pick}; if (!e) return null; e.scrollIntoView({{block: 'nearest', inline: 'nearest'}}); const r = e.getBoundingClientRect(); return r.width ? {{x: r.left, y: r.top, w: r.width, h: r.height}} : null }})()")
        if found:
            rects.append(found)
    if not rects:
        return
    page.js(f"{_CALLOUT_JS}({json.dumps(rects)}, {json.dumps(label)}, {json.dumps(side)})")
    page.pump(seconds)
    if not keep:
        unpoint(page)


def scene_rect(page: Page, what: str) -> dict | None:
    """The on-screen rectangle of something in the 3D view: 'camera0' (a frustum), 'arm', or an object's name."""
    return page.js("""((what) => { const w = tulip.world(); if (!w) return null; let o = null;
      if (/^camera/.test(what)) o = w.views[+what.slice(6)].rig; else if (what === 'arm') o = w.arm.root; else o = w.objs[what];
      if (!o) return null; o.updateMatrixWorld(true); const box = new THREE.Box3().setFromObject(o); if (box.isEmpty()) return null;
      const c = w.main.domElement.getBoundingClientRect(); let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) { const p = new THREE.Vector3(x, y, z).project(w.cam); const sx = c.left + (p.x + 1) / 2 * c.width, sy = c.top + (1 - p.y) / 2 * c.height; x0 = Math.min(x0, sx); y0 = Math.min(y0, sy); x1 = Math.max(x1, sx); y1 = Math.max(y1, sy) }
      x0 = Math.max(c.left, x0); y0 = Math.max(c.top, y0); x1 = Math.min(c.right, x1); y1 = Math.min(c.bottom, y1);
      return x1 > x0 && y1 > y0 ? {x: x0, y: y0, w: x1 - x0, h: y1 - y0} : null })(%s)""" % json.dumps(what))
