"""Live, on each arm: from the start pose and from Home, the planner's target can be dragged a little in each of
the six directions with the mouse and turned about each axis, and every such target is feasible. A target with no
answer says why in words.

The moves are real mouse drags on the handle's arrows in the 3D view; the turns go through the same function the
rings end in (`setHandle`). test_planner_reach.py asks the stock planner the same offline; this one is the page, the
door and the running planner together. It exists because T3 only tried targets below and beside the hand and
accepted any verdict, while from the old B601 start pose no target above the hand had a solution.
"""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import OUT, SCREENS, open_project, story, story_project, wait_until
from test_planner_reach import TURN, TURNS, turned
from test_slice3 import arm_joints, door, wait_idle
from test_slice4 import ensure

from tulipulation import arms

NAMES = {"xarm7": "Bench xArm7", "openyam": "Bench OpenYAM"}
#: The arrows of the handle in the 3D view's axes, each dragged both ways by this much (m).
DRAG = 0.04
ARROWS = [(axis, sign) for axis in range(3) for sign in (1, -1)]


def to_the_arm(page) -> None:
    """The target back on the gripper, by the tab's own preset."""
    page.js("(() => { const s = document.getElementById('pl-preset'); s.focus(); s.value = 'Current'; s.dispatchEvent(new Event('change')) })()")
    page.wait_js("!tulip.planner.state.evalBusy && tulip.planner.apart() < 0.005 && tulip.planner.state.feasible !== null", 15, "the target back on the gripper")


def arrow_points(page, axis: int, sign: int, along: float = 0.7) -> list[list[float]]:
    """Screen points for a drag of one arrow: from a point on the arrow (`along` its length) to DRAG metres along its axis."""
    return page.js("""((axis, sign, far, along) => { const w = tulip.world(), g = tulip.planner.ghost(), T = THREE; const rect = w.main.domElement.getBoundingClientRect();
        const to = (v) => { const p = v.clone().project(w.cam); return [rect.left + (p.x + 1) / 2 * rect.width, rect.top + (1 - p.y) / 2 * rect.height] };
        const size = g.handle.position.distanceTo(w.cam.position) * Math.min(1.9 * Math.tan(Math.PI * w.cam.fov / 360) / w.cam.zoom, 7) * 0.8 / 7;
        const dir = new T.Vector3(axis === 0 ? 1 : 0, axis === 1 ? 1 : 0, axis === 2 ? -1 : 0);   // the green arrow points along DimOS's +y, which is the view's -z
        const on = g.handle.position.clone().add(dir.clone().multiplyScalar(along * size)); const end = on.clone().add(dir.clone().multiplyScalar(sign * far));
        return [to(on), to(end)] })(%d, %d, %f, %f)""" % (axis, sign, DRAG, along))


def verdict(page) -> dict:
    return page.js("({feasible: tulip.planner.state.feasible, text: document.getElementById('pl-feas').textContent, why: document.getElementById('pl-why').hidden ? '' : document.getElementById('pl-why').textContent, said: tulip.planner.state.message, plan: !document.getElementById('pl-plan').disabled})")


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_T3_every_small_drag_of_the_target_is_feasible_from_start_and_home(page, dimos, arm):
    story()   # shown inside T3's video by the B601's own check; this one is the table for all three arms
    spec = arms._BUILDERS[arm]()
    if arm == "b601":
        project = story_project()
        open_project(page, dimos, project)
    else:
        project = ensure(page, dimos, NAMES[arm], arm, [{"type": "oak"}])
    hold = dimos.hold()
    if hold.get("estopped") or hold.get("on"):
        dimos.clear_estop()
    out: dict = {"arm": arm}
    failures: list[str] = []
    for pose in ("start", "home"):
        if pose == "start":
            want = list(spec.ready_joints)
            if max(abs(a - b) for a, b in zip(arm_joints(dimos), want)) > 0.02:     # not a fresh launch: back to where a launch starts
                planned = door(dimos, "door_plan_joints", want)
                assert planned["ok"], f"no plan back to the start pose: {planned}"
                door(dimos, "door_execute")
        else:
            dimos.rpc("manipulationskills", "go_home")
            want = list(spec.view_joints)
        wait_until(lambda: max(abs(a - b) for a, b in zip(arm_joints(dimos), want)) < 0.03, 90, f"the {arm} at its {pose} pose")
        wait_idle(dimos)
        page.click('[data-tab="gz"]')
        page.wait_js("tulip.planner.ghost() && tulip.planner.state.door && tulip.planner.state.feasible !== null", 20, "the planner tab")
        moved: dict[str, dict] = {}
        for axis, sign in ARROWS:
            to_the_arm(page)
            before = page.js("tulip.planner.handlePose().position")
            for along in (0.7, 0.92, 0.5, 1.0):     # where on the arrow the mouse takes it: another part of the handle may lie over one spot
                a, b = arrow_points(page, axis, sign, along)
                page.drag(a[0], a[1], b[0], b[1], steps=14)
                page.wait_js("!tulip.planner.state.evalBusy && tulip.planner.state.feasible !== null", 15, "the verdict")
                after = page.js("tulip.planner.handlePose().position")
                if math.dist(before, after) > 0.005:
                    break
            delta = [after[k] - before[k] for k in range(3)]
            main = max(range(3), key=lambda k: abs(delta[k]))
            name = "xyz"[main] + ("+" if delta[main] > 0 else "-")
            said = verdict(page)
            moved[name] = {"moved_m": round(math.dist(before, after), 3), **said}
            if not 0.015 < math.dist(before, after) < 0.10 or abs(delta[main]) < 0.8 * math.dist(before, after):
                failures.append(f"{arm} {pose}: the drag of arrow {axis} by {sign * DRAG:+} m moved the target by {[round(v, 3) for v in delta]}")
            elif said["text"] != "feasible" or not said["plan"]:
                failures.append(f"{arm} {pose}: target {name} by {moved[name]['moved_m']} m is {said['text']}: {said['why'] or said['said']}")
        if len(moved) != 6:
            failures.append(f"{arm} {pose}: the six drags covered only {sorted(moved)}")
        # the turns, through the function the rings end in
        to_the_arm(page)
        held = page.js("tulip.planner.handlePose()")
        turns: dict[str, dict] = {}
        for name, (axis, angle) in TURNS.items():
            pose_now = {"position": held["position"], "orientation": turned(axis, angle, held["orientation"])}
            page.js(f"tulip.planner.setHandle({json.dumps(pose_now)})")
            page.wait_js("!tulip.planner.state.evalBusy && tulip.planner.state.feasible !== null", 15, "the verdict")
            time.sleep(0.2)
            turns[name] = verdict(page)
            if turns[name]["text"] != "feasible":
                failures.append(f"{arm} {pose}: target turned {angle:+} rad {name} is {turns[name]['text']}: {turns[name]['why'] or turns[name]['said']}")
            to_the_arm(page)
        out[pose] = {"joints": [round(v, 3) for v in arm_joints(dimos)], "moves": moved, "turns": turns}
        if pose == "start" and arm == "b601":
            page.shot(SCREENS / "planner-start-feasible.png")
    # a target with no answer says why: straight up in small steps until the arm cannot follow
    to_the_arm(page)
    held = page.js("tulip.planner.handlePose()")
    why = None
    for step in range(1, 40):
        up = {"position": [held["position"][0], held["position"][1], held["position"][2] + 0.02 * step], "orientation": held["orientation"]}
        page.js(f"tulip.planner.setHandle({json.dumps(up)})")
        page.wait_js("!tulip.planner.state.evalBusy && tulip.planner.state.feasible !== null", 15, "the verdict")
        time.sleep(0.15)
        said = verdict(page)
        if said["text"] == "infeasible":
            why = {"after_m": round(0.02 * step, 2), **said}
            break
    out["no_answer"] = why
    if why is None:
        failures.append(f"{arm}: the target went 0.8 m up and stayed feasible")
    elif not why["why"].startswith("No joint solution") or why["plan"]:
        failures.append(f"{arm}: an infeasible target does not say why in words, or Plan stayed on: {why}")
    page.shot(SCREENS / f"planner-why-{arm}.png")
    to_the_arm(page)
    page.click('[data-tab="kb"]')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"T3_drags_{arm}.json").write_text(json.dumps(out, indent=1))
    assert not failures, "\n".join(failures)
