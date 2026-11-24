"""The whole calibration flow on the real B601, as the owner authorised it (2026-11-24, via the coordinator).

phase launch: open Real Demo in Real hardware from the page (the page's hold confirmation, with the token), check
               the run; then plan and execute to the recorded pose where the board is seen.
phase calib:   the page's calibration step: First look, Next view for every view, Solve, Use if it passes. A watchdog
               reads the joints every 0.2 s and presses E-STOP if the arm leaves the views' envelope.
phase home:    plan and execute to the rest pose (all zeros).
Writes OUT_DIR/out.json (default tests/out/real-calibration) and screenshots there. Needs TULIP_CHECKS_TOKEN set to the token the run was launched with.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, "/home/tule/dimos/dim-playground/tulipulation-app/tests/stories")
from browser import Browser  # noqa: E402

DESK = "http://127.0.0.1:5575"
APP = f"{DESK}/apps/tulipulation/"
TOKEN = os.environ["TULIP_CHECKS_TOKEN"]
OUT_DIR = Path(os.environ.get("OUT_DIR") or "tests/out/real-calibration")
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT: dict = json.loads((OUT_DIR / "out.json").read_text()) if (OUT_DIR / "out.json").exists() else {}
RECORDED = [float(v) for v in os.environ.get("RECORDED", "0.1814,-0.0463,-0.0509,0.057,0.094,-0.1207").split(",")]   # where the board was seen on 2026-11-24
REST = [0.0] * 6


def save() -> None:
    (OUT_DIR / "out.json").write_text(json.dumps(OUT, indent=1, default=str))


def say(*what) -> None:
    print(time.strftime("%H:%M:%S"), *what, flush=True)


def http(method: str, path: str, body=None, timeout: float = 30):
    request = urllib.request.Request(f"{DESK}/{path}", method=method, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        text = response.read()
    return json.loads(text) if text else None


def rpc(module: str, name: str, *args, timeout: float = 30):
    answer = http("POST", f"gateways/dimos/active/modules/{module}/rpcs/{name}", {"args": list(args), "kwargs": {}}, timeout)
    if answer.get("ok") is False:
        raise RuntimeError(f"{module}.{name}: {answer.get('error')}")
    return answer.get("result")


def joints() -> list[float]:
    return rpc("manipulationmodule", "door_status")["joints"]["position"]


def ours() -> bool:
    said = http("GET", "apps/tulipulation/api/run")
    return bool(said.get("running")) and said.get("launched_by") == TOKEN


def move(target: list[float], what: str) -> dict:
    plan = rpc("manipulationmodule", "door_plan_joints", target)
    if not plan.get("ok"):
        raise RuntimeError(f"no plan to {what}: {plan.get('message')}")
    path = plan["path"]
    biggest = max(abs(b - a) for p, q in zip(path, path[1:]) for a, b in zip(p, q)) if len(path) > 1 else 0.0
    say(f"plan to {what}: {plan['duration']:.1f} s, {len(path)} points, largest step {biggest:.3f} rad")
    if biggest > 0.5 and len(path) > 2:   # a two-point path is one straight joint-space move the controller interpolates
        raise RuntimeError(f"the plan to {what} has a step of {biggest:.2f} rad: not executed")
    began = time.time()
    rpc("manipulationmodule", "door_execute")
    while True:
        status = rpc("manipulationmodule", "door_status")
        if status["state"] != "EXECUTING":
            break
        if time.time() - began > 60:
            rpc("manipulationmodule", "door_cancel")
            raise RuntimeError(f"the move to {what} did not end in 60 s: cancelled")
        time.sleep(0.2)
    off = max(abs(a - b) for a, b in zip(status["joints"]["position"], target))
    say(f"at {what} after {time.time() - began:.1f} s, {status['state']}, furthest joint {off:.3f} rad off")
    return {"seconds": round(time.time() - began, 2), "off_rad": round(off, 4), "state": status["state"], "plan_s": plan["duration"], "largest_step": round(biggest, 3)}


def estop(why: str) -> None:
    say("E-STOP:", why)
    OUT.setdefault("estop", []).append({"at": time.time(), "why": why})
    save()
    try:
        rpc("controlcoordinator", "set_estop", True)
    except Exception as error:
        say("E-STOP call failed:", error)


def open_page(browser):
    page, _ = browser.new_tab("about:blank", 1500, 950)
    page.call("Page.addScriptToEvaluateOnNewDocument", {"source": f"window.__tulipChecks = {json.dumps(TOKEN)}"})
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted", 60, "the page")
    return page


def phase_launch(browser) -> None:
    assert not http("GET", "gateways/dimos/active").get("running"), "a run is up"
    page = open_page(browser)
    page.wait_js("!document.getElementById('setup').hidden && !tulip.launching", 60, "the home")
    page.wait_js("!!document.querySelector('[data-project=\"real-demo\"]')", 20, "Real Demo in the list")
    page.click('[data-project="real-demo"]')
    page.wait_js("!document.getElementById('modeask').hidden && !document.getElementById('mode-real').hidden", 10, "the choice of mode with Real hardware")
    page.click("#mode-real")
    page.wait_js("!document.getElementById('sheet').hidden", 5, "the confirmation")
    page.shot(OUT_DIR / "0-confirm.png")
    page.js("document.getElementById('hold').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
    page.pump(2.0)
    began = time.time()
    page.wait_js("tulip.ready && tulip.real === 'real'", 300, "the real run")
    OUT["launch_s"] = round(time.time() - began, 1)
    classes = {m["id"]: m["class"] for m in http("GET", "gateways/dimos/active/modules")["modules"]}
    OUT["modules"] = {"B601DMConnection": "B601DMConnection" in classes.values(), "HandEyeCalibration": "HandEyeCalibration" in classes.values()}
    OUT["ours"] = ours()
    say("launched", OUT["launch_s"], "s", OUT["modules"], "ours", OUT["ours"])
    save()
    assert all(OUT["modules"].values()) and OUT["ours"], OUT
    page.pump(3.0)
    OUT["start_joints"] = joints()
    OUT["to_recorded"] = move(RECORDED, "the recorded pose")
    look = rpc("handeyecalibration", "calibration_look", 0, {"type": "chessboard", "inner": [9, 6], "square_m": 0.024})
    OUT["look_at_recorded"] = {k: look.get(k) for k in ("ok", "message", "distance_m")}
    say("look from the recorded pose", OUT["look_at_recorded"])
    save()


class Watchdog(threading.Thread):
    """E-STOP when a joint leaves the views' envelope (each joint between the views' extremes, 0.25 rad of slack)."""

    def __init__(self, low, high):
        super().__init__(daemon=True)
        self.low, self.high, self.stop = low, high, threading.Event()
        self.tripped = None

    def run(self):
        while not self.stop.is_set():
            try:
                q = joints()
                for j, (v, a, b) in enumerate(zip(q, self.low, self.high)):
                    if v < a - 0.25 or v > b + 0.25:
                        self.tripped = f"joint {j + 1} at {v:.3f} rad, outside {a:.3f} to {b:.3f} with 0.25 slack"
                        estop(self.tripped)
                        return
            except Exception:
                pass
            time.sleep(0.2)


def grab(page, n: int) -> None:
    """The picture the page shows now and the hand's pose, for an offline look at the solve (the arm stands still)."""
    import base64

    page.pump(0.6)
    data = page.js("document.getElementById('camcv0').toDataURL('image/png')")
    (OUT_DIR / f"view{n:02d}.png").write_bytes(base64.b64decode(data.split(",", 1)[1]))
    status = rpc("manipulationmodule", "door_status")
    OUT.setdefault("grabs", []).append({"view": n, "tip": status["tip"], "joints": status["joints"]["position"]})


def logs(page) -> list[str]:
    return page.js("[...document.querySelectorAll('#calib-log div')].map(d => d.textContent)")


def phase_calib(browser) -> None:
    assert ours(), "the run is not this shell's"
    page = open_page(browser)
    page.wait_js("tulip.ready && tulip.real === 'real' && !!tulip.mods().calibration", 120, "the real project in the page")
    page.pump(2.0)
    page.click("#calb0")
    page.wait_js("!document.getElementById('calib').hidden", 5, "the step")
    OUT["target_shown"] = page.js("[document.getElementById('calib-t-type').value, document.getElementById('calib-t-a').value, document.getElementById('calib-t-b').value, document.getElementById('calib-t-sq').value]")
    if os.environ.get("SQUARE_MM"):
        page.js(f"document.getElementById('calib-t-sq').value = {json.dumps(os.environ['SQUARE_MM'])}")
        OUT["square_typed"] = os.environ["SQUARE_MM"]
    began = time.time()
    page.click("#calib-go")
    page.wait_js("/^Next view/.test(document.getElementById('calib-go').textContent) || [...document.querySelectorAll('#calib-log div')].some(d => /Move the arm|failed|No view/.test(d.textContent))", 60, "the first look")
    OUT["first_look"] = {"seconds": round(time.time() - began, 2), "log": logs(page)}
    if os.environ.get("GRAB"):
        grab(page, 0)
    say("first look", OUT["first_look"])
    page.shot(OUT_DIR / "1-first-look.png")
    save()
    if not page.js("/^Next view/.test(document.getElementById('calib-go').textContent)"):
        return
    views = page.js("tulip.calibrate.state.views.map(v => v.q)")
    OUT["views"] = views
    here = joints()
    low = [min([q[j] for q in views] + [here[j]]) for j in range(6)]
    high = [max([q[j] for q in views] + [here[j]]) for j in range(6)]
    dog = Watchdog(low, high)
    dog.start()
    OUT["per_view"] = []
    try:
        for k in range(len(views)):
            page.wait_js("!document.getElementById('calib-go').disabled && /^Next view/.test(document.getElementById('calib-go').textContent)", 120, f"the press for view {k + 1}")
            if dog.tripped:
                break
            began = time.time()
            page.click("#calib-go")
            page.wait_js(f"[...document.querySelectorAll('#calib-log div')].some(d => d.textContent.startsWith('View {k + 1}:') && !/moving/.test(d.textContent))", 120, f"view {k + 1}")
            row = next(r for r in logs(page) if r.startswith(f"View {k + 1}:"))
            if os.environ.get("GRAB") and "board seen" in row:
                grab(page, k + 1)
            at = joints()
            OUT["per_view"].append({"view": k + 1, "seconds": round(time.time() - began, 2), "says": row, "off_rad": round(max(abs(a - b) for a, b in zip(at, views[k])), 4)})
            say(OUT["per_view"][-1])
            save()
            if k == 0:
                page.shot(OUT_DIR / "2-view1.png")
        page.wait_js("!document.getElementById('calib-result').hidden || [...document.querySelectorAll('#calib-log div')].some(d => /failed|Not good enough/.test(d.textContent))", 120, "the solve")
        page.pump(1.0)
    finally:
        dog.stop.set()
    OUT["result"] = page.js("""(() => { const $ = id => document.getElementById(id); const s = tulip.calibrate.state;
        return {verdict: $('calib-verdict').hidden ? null : $('calib-verdict').textContent, pose: $('calib-pose').textContent, err: $('calib-err').textContent,
                use: !$('calib-use').hidden, solved: s && s.result, log_end: [...document.querySelectorAll('#calib-log div')].slice(-3).map(d => d.textContent)} })()""")
    say("result", json.dumps(OUT["result"])[:900])
    page.shot(OUT_DIR / "3-result.png")
    save()
    if OUT["result"]["use"] and not os.environ.get("NO_USE"):
        page.click("#calib-use")
        page.wait_js("!document.getElementById('calib-saved').hidden", 15, "the saved note")
        OUT["used"] = True
        page.pump(1.0)
        page.shot(OUT_DIR / "4-saved.png")
        save()


def phase_home(browser) -> None:
    assert ours(), "the run is not this shell's"
    OUT["to_rest"] = move(REST, "the rest pose")
    save()


if __name__ == "__main__":
    with Browser.launch(port=9467) as browser:
        for phase in sys.argv[1:]:
            say("phase", phase)
            {"launch": phase_launch, "calib": phase_calib, "home": phase_home}[phase](browser)
    say("done")
