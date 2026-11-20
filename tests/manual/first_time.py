"""A first-time user's pass on each arm, through the page only: make a project in the New project form, wait for
it, touch every panel and control, reload in the middle of things, leave and reopen. Collects script errors, error
lines the page shows and screenshots; a person reads tests/out/first_time_<arm>.json.

    <venv python> tests/manual/first_time.py [b601 xarm7 openyam]
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "stories"))

from browser import Browser  # noqa: E402
from conftest import in_simulation, APP, OUT, SCREENS, Dimos, api, wait_until, show_projects  # noqa: E402

SHOTS = SCREENS / "qa"


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    dimos = Dimos()
    with Browser.launch() as browser:
        page = browser.open(APP, 1440, 900)
        page.wait_js("!!window.tulip && tulip.booted", 60)
        made: list[str] = []
        for arm in sys.argv[1:] or ["b601", "xarm7", "openyam"]:
            log: dict = {"arm": arm, "steps": [], "problems": []}

            def step(name: str, fn):
                t0 = time.time()
                try:
                    value = fn()
                    log["steps"].append({"step": name, "ok": True, "seconds": round(time.time() - t0, 1), "value": value if isinstance(value, (str, int, float, bool, list, dict, type(None))) else str(value)})
                    return value
                except Exception as error:
                    log["steps"].append({"step": name, "ok": False, "seconds": round(time.time() - t0, 1), "error": str(error)[:400]})
                    log["problems"].append(f"{name}: {str(error)[:300]}")
                    try:
                        page.shot(SHOTS / f"{arm}-problem-{len(log['problems'])}.png")
                    except Exception:
                        pass
                    return None

            def errors():
                found = [c[:300] for c in page.console if "EXCEPTION" in c or ("log error" in c and "favicon" not in c)]
                page.console.clear()
                return found

            if dimos.active().get("running"):
                dimos.stop()
                wait_until(lambda: not dimos.active().get("running"), 60, "stop")
            page.goto(APP)
            page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden", 60)
            name = f"First {arm} {int(time.time()) % 100000}"

            def make():
                page.click("#tab-new")
                page.wait_js("document.querySelectorAll('#arms .arm').length >= 3", 20)
                page.type("#pname", name)
                page.type("#goal", "Put the block in the bin")
                page.click(f'#arms .arm[data-arm="{arm}"]')
                page.shot(SHOTS / f"{arm}-01-form.png")
                page.click("#launch")
                in_simulation(page)
                page.pump(3.0)
                page.shot(SHOTS / f"{arm}-02-starting.png")
                page.wait_js("tulip.ready && tulip.live.images[0] > 3 && Object.keys(tulip.live.joints).length > 0", 400, "the new project")
                page.pump(2.0)
                page.shot(SHOTS / f"{arm}-03-bench.png")
                return page.js("({project: tulip.state().project, framed: tulip.world().framed().inside, band: document.getElementById('band-what').textContent, hw: document.getElementById('band-hw-txt').textContent, notice: document.getElementById('calib-need').hidden ? null : document.getElementById('calib-need-txt').textContent, agent: document.getElementById('keyask').hidden ? 'on' : document.getElementById('key-why').textContent})")
            made_now = step("make the project in the form", make)
            log["script_errors_after_start"] = errors()
            if not made_now:
                (OUT / f"first_time_{arm}.json").write_text(json.dumps(log, indent=1))
                continue
            project = made_now["project"]
            made.append(project)

            def jog():
                before = page.js("tulip.world().tcpPose()")
                for key in ("a", "d", "w", "s", "q", "e"):
                    page.key_hold(key, 0.5)
                page.key_hold("a", 0.8)
                after = page.js("tulip.world().tcpPose()")
                page.key_hold("]", 0.1); page.pump(1.5)
                closed = page.js("document.getElementById('pose').textContent")
                page.key_hold("[", 0.1); page.pump(1.0)
                return {"moved_cm": round(100 * ((after["x"] - before["x"]) ** 2 + (after["y"] - before["y"]) ** 2 + (after["z"] - before["z"]) ** 2) ** 0.5, 1), "pose_line": closed}
            step("jog with the keys, close and open the gripper", jog)
            step("Home button", lambda: (page.click("#home"), page.pump(4.0), page.js("document.getElementById('pose').textContent"))[-1])

            def panels():
                out = {}
                for ident in page.js("[...document.querySelectorAll('#dock .panel')].map(p => p.dataset.id)"):
                    page.click(f'#dock .panel[data-id="{ident}"] [data-act="max"]')
                    page.pump(0.8)
                    out[ident] = page.js("(() => { const r = document.querySelector(%s).getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)] })()" % json.dumps(f'#dock .panel[data-id="{ident}"]'))
                    page.shot(SHOTS / f"{arm}-panel-{ident}.png")
                    page.click(f'.panel[data-id="{ident}"] [data-act="max"]')
                    page.pump(0.4)
                return out
            step("maximise every panel and back", panels)

            def record():
                page.click("#rec"); page.pump(1.0)
                page.key_hold("a", 0.8); page.key_hold("d", 0.8)
                page.goto(APP)   # reload in the middle of an episode
                page.wait_js("!!window.tulip && tulip.ready", 120, "the page after a reload while recording")
                page.pump(2.0)
                state = page.js("({band: document.getElementById('band-what').textContent, recording: !!tulip.state().recording})")
                if state["recording"]:
                    page.click("#rec-finish")
                else:
                    page.click("#rec"); page.pump(1.0); page.key_hold("a", 0.8); page.key_hold("d", 0.8); page.click("#rec-finish")
                page.wait_js("!document.getElementById('save').hidden && !document.getElementById('save-yes').disabled", 30, "the save dialog")
                page.shot(SHOTS / f"{arm}-04-save.png")
                page.click("#save-yes")
                page.wait_js("document.getElementById('save').hidden", 60)
                page.pump(1.5)
                return {"after_reload": state, "episodes": len(api("GET", f"projects/{project}/episodes")["episodes"])}
            step("record an episode, reload in the middle, finish and save", record)

            def replay():
                page.click("#rlist .rrow [data-act=replay]")
                page.wait_js("tulip.state().replay", 30, "replay")
                page.pump(3.0)
                page.shot(SHOTS / f"{arm}-05-replay.png")
                band = page.js("document.getElementById('band-what').textContent")
                page.click("#rp-exit"); page.pump(1.5)
                return {"band": band, "back_live": not page.js("tulip.state().replay")}
            step("replay it and go back to live", replay)

            def export():
                page.click("#lr-btn") if page.js("!!document.getElementById('lr-btn')") else page.js("[...document.querySelectorAll('button')].find(b => /Export to LeRobot/.test(b.textContent)).click()")
                page.wait_js("!document.getElementById('lrx').hidden", 10)
                page.shot(SHOTS / f"{arm}-06-export.png")
                page.js("[...document.querySelectorAll('#lrx button')].find(b => /^Export/.test(b.textContent.trim())).click()")
                page.wait_js("/Exported|failed|could not|error/i.test(document.getElementById('lr-st').textContent)", 300, "the export to end")
                text = page.js("document.getElementById('lr-st').textContent")
                page.js("[...document.querySelectorAll('#lrx button')].find(b => /Close|Done|Cancel/.test(b.textContent)).click()")
                return text
            step("export the task to LeRobot", export)

            def pose():
                page.type("#pose-name", "Over the bench") if page.js("!!document.getElementById('pose-name')") else page.type('.panel[data-id="poses"] input', "Over the bench")
                page.js("[...document.querySelectorAll('.panel[data-id=poses] button')].find(b => /Save pose/.test(b.textContent)).click()")
                page.pump(1.5)
                page.js("document.activeElement && document.activeElement.blur()")
                page.key_hold("a", 0.8)
                page.js("[...document.querySelectorAll('#pose-list .prow2')].find(r => /Over the bench/.test(r.textContent)).querySelector('.btn').click()")
                page.pump(6.0)
                return page.js("[...document.querySelectorAll('#pose-list .prow2')].map(r => r.textContent.trim().slice(0, 40))")
            step("save a pose and go to it", pose)

            def planner():
                page.click('[data-tab="gz"]')
                page.wait_js("tulip.planner.ghost() && tulip.planner.state.feasible !== null", 30, "the planner tab")
                page.pump(1.0)
                page.shot(SHOTS / f"{arm}-07-planner.png")
                state = page.js("({feasible: tulip.planner.state.feasible, status: tulip.planner.state.status, rings: tulip.planner.ghost().gizmos.length})")
                page.click('[data-tab="kb"]')
                return state
            step("planner tab", planner)

            def layers():
                page.click("#obs-toggle"); page.pump(1.5)
                text = page.js("document.getElementById('view-sub').textContent")
                page.click("#grasp-btn"); page.pump(1.2)
                menu = page.js("[...document.querySelectorAll('.menu > *')].map(b => b.textContent.slice(0, 80))")
                page.shot(SHOTS / f"{arm}-08-layers.png")
                page.click("#grasp-btn"); page.click("#obs-toggle")
                return {"sub": text, "grasps_menu": menu}
            step("obstacles switch and grasps menu (uncalibrated project)", layers)

            def view():
                box = page.rect("#mainbox")
                page.drag(box["x"] + 40, box["y"] + 50, box["x"] + 200, box["y"] + 90); page.pump(0.5)
                page.mouse("mouseWheel", box["x"] + 200, box["y"] + 200, deltaX=0, deltaY=-360); page.pump(0.8)
                page.shot(SHOTS / f"{arm}-09-view-moved.png")
                page.click("#view-reset"); page.pump(0.8)
                return page.js("tulip.world().framed().inside")
            step("turn and zoom the view, reset it", view)

            def two_pages():
                other, tab = browser.new_tab(APP)
                try:
                    other.wait_js("!!window.tulip && tulip.ready", 120, "the second page")
                    other.pump(2.0)
                    same = other.js("tulip.state().project") == project
                    page.key_hold("d", 0.8)
                    moved = other.js("tulip.live.jointsAt > 0 && tulip.smooth.history() > 3")
                    errs = [c[:200] for c in other.console if "EXCEPTION" in c]
                    return {"same_project": same, "streams": moved, "errors": errs}
                finally:
                    browser.close_tab(tab)
            step("a second page on the same project", two_pages)

            def leave_reopen():
                page.click("#setup-btn"); page.pump(0.5)
                page.shot(SHOTS / f"{arm}-10-leave.png")
                page.click("#leave-yes")
                page.wait_js("!document.getElementById('setup').hidden", 20)
                page.pump(2.0)
                show_projects(page)
                page.wait_js("!!document.querySelector(%s)" % json.dumps(f'[data-project="{project}"]'), 20)
                page.shot(SHOTS / f"{arm}-11-projects.png")
                page.click(f'[data-project="{project}"]')
                in_simulation(page)
                page.wait_js("tulip.ready && tulip.live.images[0] > 3", 400, "the project to reopen")
                page.pump(2.0)
                return page.js("({episodes: document.querySelectorAll('#rlist .rrow').length, poses: document.querySelectorAll('#pose-list .prow2').length, task: tulip.state().task})")
            step("leave the project and reopen it", leave_reopen)
            log["script_errors"] = errors()
            (OUT / f"first_time_{arm}.json").write_text(json.dumps(log, indent=1))
            print(arm, "problems:", log["problems"], "| script errors:", log["script_errors"][:3], flush=True)
        dimos.stop()
        import cleanup
        wait_until(lambda: not dimos.active().get("running"), 60, "the last project to stop")
        for project_id in made:
            cleanup.remove_project(project_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
