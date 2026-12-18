"""A first-time user's walk through a new project, on each arm, as one flow with real input: make the project from
the form, see the camera and the 3D view, jog, drag the planner's target up from the start pose and plan and
execute, press Home, drag the target sideways from there and plan and execute, record an episode and replay it,
try the list on the camera's picture, close the project. Throughout, the page throws no error.

The stories check each of these on its own, mostly on the B601 and from the state their own setup leaves. This walk
exists because two things passed every such check and failed for a person on 2026-11-20 (a planner target above the
hand from the pose a project starts in; a project opened right after another was stopped): it uses a new project,
the pose it starts in, and the order a person would go in.
"""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import APP, OUT, api, in_simulation, story, wait_until, top_menu
from test_planner_drags import arrow_points, to_the_arm, verdict
from test_slice2 import record
from test_slice3 import arm_joints, door, tip, wait_idle

from tulipulation import arms

SCENE = "objectsceneregistrationmodule"


def drag_plan_execute(page, dimos, axis: int, sign: int, what: str) -> dict:
    """Drag one arrow of the target with the mouse, Plan, Execute: the arm ends where the target was put."""
    to_the_arm(page)
    before = tip(dimos)
    for along in (0.7, 0.92, 0.5):
        a, b = arrow_points(page, axis, sign, along)
        page.drag(a[0], a[1], b[0], b[1], steps=14)
        page.wait_js("!tulip.planner.state.evalBusy && tulip.planner.state.feasible !== null", 15, "the verdict")
        if math.dist(page.js("tulip.planner.handlePose().position"), before) > 0.005:
            break
    target = page.js("tulip.planner.handlePose().position")
    said = verdict(page)
    assert math.dist(target, before) > 0.015, f"{what}: the drag did not move the target"
    assert said["text"] == "feasible" and said["plan"], f"{what}: the target {[round(v, 3) for v in target]} is {said['text']}: {said['why'] or said['said']}"
    page.click("#pl-plan")
    page.wait_js("tulip.planner.state.status === 'Planned' || /fail|error|no plan/i.test(tulip.planner.state.status)", 30, "the plan")
    assert page.js("!!tulip.planner.state.plan && tulip.planner.state.plan.path.length >= 2"), f"{what}: no plan: {page.js('tulip.planner.state.status')} {page.js('tulip.planner.state.message')}"
    page.click("#pl-exec")
    wait_until(lambda: door(dimos, "door_status")["state"] == "EXECUTING" or math.dist(tip(dimos), target) < 0.01, 10, "the execution to start")
    wait_idle(dimos, 60)
    reached = tip(dimos)
    assert math.dist(reached, target) < 0.015, f"{what}: the arm ended at {reached}, the target was {target}"
    return {"from": [round(v, 3) for v in before], "to": [round(v, 3) for v in reached]}


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_a_first_time_user_walks_through_a_new_project(page, dimos, arm):
    story()
    spec = arms._BUILDERS[arm]()
    out: dict = {"arm": arm}
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden && !tulip.launching", 120, "the home")
    heard = len(page.console)
    # the form: a name, the arm's card, the camera it offers, Create
    name = f"First {arm} {int(time.time()) % 100000}"
    page.click("#tab-new")
    page.wait_js("document.querySelectorAll('#arms .arm:not(.skel)').length >= 3", 20, "the arms")
    page.type("#pname", name)
    page.click(f'#arms .arm[data-arm="{arm}"]')
    # the form starts with the cameras plugged in; with an arm and no camera plugged in it has none: add the OAK
    if page.js("document.querySelectorAll('#cams .camc').length") == 0:
        page.click("#cam-add")
        page.js("[...document.querySelectorAll('.menu button')].find(b => b.firstChild.textContent === 'OAK-D S2').click()")
    began = time.time()
    page.click("#launch")
    in_simulation(page)
    page.wait_js("tulip.ready", 400, "the new project")
    page.wait_js("tulip.live.images[0] > 3 && Object.keys(tulip.live.joints).length > 0 && tulip.world() && tulip.world().shown()", 90, "the camera, the joints and the 3D view")
    out["ready_after_s"] = round(time.time() - began, 1)
    project = next(p for p in api("GET", "projects")["projects"] if p["name"] == name)
    assert page.js("tulip.state().project") == project["id"] and page.js("document.getElementById('band-what').textContent") == "SIMULATION"
    # it starts in the arm's start pose
    start = list(spec.ready_joints)
    assert max(abs(a - b) for a, b in zip(arm_joints(dimos), start)) < 0.03, f"the {arm} starts at {arm_joints(dimos)}, not at its start pose"
    # the keys move the arm
    page.click('[data-tab="kb"]')
    page.click("#mainbox")
    before = tip(dimos)
    page.key_hold("w", 1.6)
    page.pump(0.6)
    assert math.dist(tip(dimos), before) > 0.01, f"W held for 1.6 s moved the arm by {math.dist(tip(dimos), before) * 1000:.0f} mm"
    # the planner, from where the project starts: the target dragged up, planned, executed
    page.click('[data-tab="gz"]')
    page.wait_js("tulip.planner.ghost() && tulip.planner.state.door && tulip.planner.state.feasible !== null", 20, "the planner tab")
    out["up_from_start"] = drag_plan_execute(page, dimos, 1, 1, "up from the start pose")
    # Home, then the target dragged sideways from there
    page.click('[data-tab="kb"]')
    page.click("#home")
    wait_until(lambda: max(abs(a - b) for a, b in zip(arm_joints(dimos), list(spec.view_joints))) < 0.03, 90, "the arm at home")
    wait_idle(dimos)
    page.click('[data-tab="gz"]')
    page.wait_js("tulip.planner.ghost() && tulip.planner.state.feasible !== null", 20, "the planner tab")
    out["sideways_from_home"] = drag_plan_execute(page, dimos, 2, 1, "sideways from the home pose")
    page.click('[data-tab="kb"]')
    # an episode, recorded and replayed
    page.click("#mainbox")
    episode = record(page, dimos, name="First episode", seconds=2.0)
    page.click(f'.rrow[data-episode="{episode["id"]}"] [data-act="replay"]')
    page.wait_js("tulip.replayState && tulip.replayState.frames > 2", 40, "the replay to play")
    page.click("#rp-exit")
    page.wait_js("!tulip.state().replay", 10)
    out["episode"] = {k: episode.get(k) for k in ("name", "seconds", "mode")}
    # the list, tried on the camera's picture from the home pose
    page.click("#home")
    wait_until(lambda: max(abs(a - b) for a, b in zip(arm_joints(dimos), list(spec.view_joints))) < 0.03, 90, "the arm at home")
    page.pump(2.0)
    words = page.js("tulip.lookFor()")
    assert words and words == dimos.rpc("mujocosimmodule", "scene_things")["words"], words
    page.wait_js("!!tulip.mods().tester && !document.getElementById('perc-all').disabled", 60, "the Perception panel")
    page.click("#perc-all")
    page.wait_js("!tulip.perception.busy() && !!tulip.perception.shown()", 240, "the tries")
    rows = page.js("Object.fromEntries([...document.querySelectorAll('#perc-list .prw')].map(r => [r.dataset.word, r.dataset.state]))")
    out["rows"] = rows
    found = [w for w, state in rows.items() if state == "found"]
    assert len(found) >= len(words) - 1, f"from the {arm}'s home pose the detector found only {found} of {words}"
    # Close project
    top_menu(page, "setup-btn")
    page.wait_js("!document.getElementById('leave').hidden", 5, "the question")
    page.click("#leave-yes")
    page.wait_js("!document.getElementById('setup').hidden", 30, "the home")
    wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    # nothing went wrong in the page on the way
    errors = [line for line in page.console[heard:] if line.startswith("EXCEPTION") or line.startswith("error:") or line.startswith("log error")]
    errors = [e for e in errors if "favicon" not in e and "net::ERR_ABORTED" not in e]
    out["page_errors"] = errors
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"first_use_{arm}.json").write_text(json.dumps(out, indent=1))
    assert not errors, f"the page reported errors during the walk: {errors[:5]}"
