"""Slice 3 stories: T3 (planner), T5 (poses), A2 to A5 (the agent). The agent checks use the
OpenAI key from the GNOME keyring (read into this process only, sent to the app's server once)."""

from __future__ import annotations

import json
import math
import subprocess
import time

import pytest

from conftest import APP, OUT, SCREENS, api, call, cut_wait, pause, resume, ensure_calibrated, open_project, point, rescan_skills, rotation_between, scene_rect, story_project, wait_until


def door(dimos, name, *args):
    return dimos.rpc("manipulationmodule", name, *args)


def tip(dimos) -> list[float]:
    return door(dimos, "door_status")["tip"]["position"]


def arm_joints(dimos) -> list[float]:
    return door(dimos, "door_status")["joints"]["position"]


def reachable(dimos, start, orientation, offsets, seed=None):
    """The first of these offsets from `start` that DimOS's own evaluation calls feasible."""
    for offset in offsets:
        position = [start[i] + offset[i] for i in range(3)]
        if door(dimos, "door_evaluate_pose", {"position": position, "orientation": orientation}, seed)["feasible"]:
            return position
    raise AssertionError(f"none of {offsets} is reachable from {start}")


def every_direction(dimos, start, orientation, seed, step: float = 0.03) -> None:
    """A small move of the target in each of the six directions is feasible (the old helper above only looked for one
    reachable offset among a few that went down and sideways: it could not see a direction without any answer)."""
    failed = {}
    for name, offset in {"forward": (step, 0, 0), "back": (-step, 0, 0), "left": (0, step, 0), "right": (0, -step, 0), "up": (0, 0, step), "down": (0, 0, -step)}.items():
        answer = door(dimos, "door_evaluate_pose", {"position": [start[i] + offset[i] for i in range(3)], "orientation": orientation}, seed)
        if not answer["feasible"]:
            failed[name] = answer.get("why") or answer.get("message")
    assert not failed, f"no answer for a {step * 100:.0f} cm move of the target: {failed}"


def wait_idle(dimos, seconds=40):
    wait_until(lambda: door(dimos, "door_status")["state"] not in ("EXECUTING", "PLANNING"), seconds, "the planner to finish")
    time.sleep(0.8)


@pytest.fixture()
def planner(bench, dimos):
    page = bench
    if page.js("tulip.state().replay"):
        page.click("#rp-exit")
    wait_idle(dimos)
    dimos.rpc("manipulationskills", "go_init")
    wait_idle(dimos)
    page.click('[data-tab="gz"]')
    page.wait_js("tulip.planner.ghost() && tulip.planner.state.door && tulip.planner.state.feasible !== null", 20, "the planner tab")
    yield page
    page.click('[data-tab="kb"]')


def test_T3_plan_with_a_handle_on_the_gripper(planner, dimos):
    page = planner
    # the handle starts on the gripper, the ghost on the arm
    start = tip(dimos)
    handle = page.js("tulip.planner.handlePose().position")
    assert math.dist(handle, start) < 0.01, f"the handle is at {handle}, the tip at {start}"
    assert page.js("tulip.planner.apart() < 0.005 && !tulip.planner.ghost().ghost.root.visible"), "on opening, the ghost is not the arm's own pose or is drawn over it"
    # drag the handle's arrow with the mouse: the target moves and the ghost arm follows it
    points = page.js("""(() => { const w = tulip.world(), g = tulip.planner.ghost(), T = THREE; const rect = w.main.domElement.getBoundingClientRect();
        const to = (v) => { const p = v.clone().project(w.cam); return [rect.left + (p.x + 1) / 2 * rect.width, rect.top + (1 - p.y) / 2 * rect.height] };
        // the arrow's length on screen follows the camera distance (TransformControls: factor * size / 7)
        const size = g.handle.position.distanceTo(w.cam.position) * Math.min(1.9 * Math.tan(Math.PI * w.cam.fov / 360) / w.cam.zoom, 7) * 0.8 / 7;
        const o = g.handle.position.clone(); const up = o.clone().add(new T.Vector3(0, 0.7 * size, 0)); const far = o.clone().add(new T.Vector3(0, 0.7 * size + 0.08, 0));
        return [to(up), to(far)] })()""")
    ghost_before = page.js("tulip.planner.ghost().q.slice()")
    page.drag(points[0][0], points[0][1], points[1][0], points[1][1], steps=16)
    page.wait_js("!tulip.planner.state.evalBusy && tulip.planner.state.feasible !== null", 10)
    dragged = page.js("tulip.planner.handlePose().position")
    assert math.dist(dragged, handle) > 0.01, f"dragging the handle moved the target from {handle} to {dragged}"
    # the dragged target (8 cm up from the start pose) has an answer: not only a verdict, the verdict "feasible"
    assert page.js("tulip.planner.state.feasible") is True and page.js("document.getElementById('pl-feas').textContent") == "feasible", \
        f"the target dragged up is {page.js('document.getElementById(\"pl-feas\").textContent')}: {page.js('document.getElementById(\"pl-why\").textContent')}"
    point(page, "#pl-feas", 2.5, "feasible")
    # and so has a small move in every direction from the arm's own pose (DimOS's own evaluation, as the page asks it)
    every_direction(dimos, start, door(dimos, "door_status")["tip"]["orientation"], arm_joints(dimos))
    # a reachable target (a little lower and to the left): the ghost arm takes DimOS's joint solution for it, in blue
    upright = door(dimos, "door_status")["tip"]["orientation"]
    seed = arm_joints(dimos)
    near = reachable(dimos, start, upright, [(0.03, 0.05, 0.0), (0.0, 0.05, 0.0), (0.03, 0.0, 0.0), (0.0, 0.04, -0.02)], seed)
    page.js(f"tulip.planner.setHandle({{position: {json.dumps(near)}, orientation: {json.dumps(upright)}}})")
    page.wait_js("!tulip.planner.state.evalBusy && document.getElementById('pl-feas').textContent === 'feasible'", 15)
    ghost_after = page.js("tulip.planner.ghost().q.slice()")
    assert max(abs(a - b) for a, b in zip(ghost_before, ghost_after)) > 0.02, "the ghost arm did not follow the target"
    solved = door(dimos, "door_evaluate_pose", {"position": near, "orientation": upright}, ghost_after)
    assert solved["feasible"] and max(abs(a - b) for a, b in zip(solved["joints"]["position"], ghost_after)) < 0.05
    assert page.js("tulip.planner.ghost().mat.color.getHex()") == 0x7E9AFF
    page.shot(SCREENS / "planner-target.png")
    # a target out of reach is shown as infeasible (red ghost), and Plan is off
    page.js("tulip.planner.setHandle({position: [1.4, 0.0, 0.3], orientation: tulip.planner.handlePose().orientation})")
    page.wait_js("document.getElementById('pl-feas').textContent === 'infeasible'", 15)
    assert page.js("tulip.planner.ghost().mat.color.getHex()") == 0xF52C54 and page.js("document.getElementById('pl-plan').disabled")
    page.shot(SCREENS / "planner-infeasible.png")
    point(page, "#pl-feas", 2.5, "out of reach: the ghost turns red")
    # a reachable target: Plan asks the stock planner, the plan is DimOS's
    target = reachable(dimos, start, upright, [(0.03, 0.09, 0.0), (0.02, 0.08, -0.02), (0.0, 0.07, 0.0), (0.04, 0.05, 0.0)], seed)
    page.js(f"tulip.planner.setHandle({{position: {json.dumps(target)}, orientation: {json.dumps(upright)}}})")
    page.wait_js("document.getElementById('pl-feas').textContent === 'feasible'", 15)
    joints_before = arm_joints(dimos)
    page.click("#pl-plan")
    page.wait_js("tulip.planner.state.status !== 'Planning'", 30)
    assert page.js("tulip.planner.state.status") == "Planned", page.js("tulip.planner.state.status")
    status = door(dimos, "door_status")
    assert status["has_plan"], "DimOS's planner holds no plan"
    assert page.js("tulip.planner.state.plan.path.length") >= 2 and page.js("!!tulip.planner.ghost().line")
    page.shot(SCREENS / "planner-planned.png")
    point(page, "#pl-state", 2.5, "DimOS's planner made the plan")
    point(page, "#pl-preview", 2.0, "Preview")
    # Preview: the ghost runs along the plan, the arm does not move
    page.click("#pl-preview")
    page.wait_js("tulip.planner.state.anim === 'preview' && tulip.planner.state.previewed > 0.2", 5)
    page.wait_js("tulip.planner.state.anim === null", 8)
    assert max(abs(a - b) for a, b in zip(joints_before, arm_joints(dimos))) < 0.005, "the preview moved the arm"
    # Execute: DimOS moves the arm to the target
    point(page, "#pl-exec", 2.0, "Execute")
    page.click("#pl-exec")
    wait_until(lambda: door(dimos, "door_status")["state"] == "EXECUTING" or math.dist(tip(dimos), target) < 0.01, 10, "the execution to start")
    wait_idle(dimos, 60)
    reached = tip(dimos)
    assert math.dist(reached, target) < 0.012, f"the arm ended at {reached}, target {target}"
    page.wait_js("tulip.planner.state.status === 'Ready' && !tulip.planner.state.plan", 10)
    # turn the target with a ring of the handle, with the mouse: the target is evaluated, planned and executed turned
    from test_scene_quiet import GEOMETRY, press_drag, unit

    before_turn = page.js("tulip.planner.handlePose()")
    turned = None
    tried = []
    # each ring in turn, taken where it is furthest from every other handle on screen, turned one way and the other
    for axis, sign in (("Y", 1), ("Y", -1), ("X", 1), ("Z", 1), ("X", -1), ("Z", -1)):   # Y is the ring about the vertical axis
        page.js(f"tulip.planner.setHandle({json.dumps(before_turn)})")
        page.wait_js("!tulip.planner.state.evalBusy", 10)
        page.pump(0.3)
        geometry = page.js(GEOMETRY)
        points = geometry["rings"].get(axis)
        if not points:
            continue
        others = [p for name, pts in geometry["rings"].items() if name != axis for p in pts] + [p for pts in geometry["shafts"].values() for p in pts] + [geometry["centre"]]
        rect = geometry["rect"]
        inside = [k for k in range(len(points)) if rect[0] + 20 < points[k][0] < rect[0] + rect[2] - 20 and rect[1] + 20 < points[k][1] < rect[1] + rect[3] - 20]
        best = max(inside, key=lambda k: min(math.dist(points[k], p) for p in others))
        tangent = unit(points[best - 1], points[(best + 1) % len(points)])
        if not tried:
            point(page, {"x": points[best][0] - 16, "y": points[best][1] - 16, "w": 32, "h": 32}, 2.5, "turn the target with a ring")
        press_drag(page, points[best], [points[best][0] + sign * tangent[0] * 45, points[best][1] + sign * tangent[1] * 45])
        page.wait_js("!tulip.planner.state.evalBusy && tulip.planner.state.feasible !== null", 10)
        now = page.js("tulip.planner.handlePose()")
        axis_of, turned_by = rotation_between(before_turn["orientation"], now["orientation"])
        moved = math.dist(now["position"], before_turn["position"])
        feasible = page.js("document.getElementById('pl-feas').textContent") == "feasible"
        tried.append({"ring": axis, "way": sign, "turned_deg": round(turned_by, 1), "about": [round(v, 2) for v in axis_of], "moved_m": round(moved, 4), "feasible": feasible})
        # a turn about one of the world's axes, and no move
        assert turned_by > 8 and max(abs(v) for v in axis_of) > 0.95, f"dragging the {axis} ring turned the target by {turned_by:.1f} degrees about {axis_of}"
        assert moved < 0.003, f"turning the target with the {axis} ring also moved it"
        if feasible:
            turned = now
            break
    (OUT / "T3_turn_tries.json").write_text(json.dumps(tried, indent=1))
    assert turned is not None, f"no turned target was reachable: {tried}"
    evaluated = door(dimos, "door_evaluate_pose", turned, page.js("tulip.planner.ghost().q.slice()"))
    assert evaluated["feasible"]
    point(page, "#pl-feas", 2.0, "the turned target is evaluated")
    page.click("#pl-plan")
    page.wait_js("tulip.planner.state.status !== 'Planning'", 30)
    assert page.js("tulip.planner.state.status") == "Planned", page.js("tulip.planner.state.status")
    page.click("#pl-exec")
    wait_until(lambda: door(dimos, "door_status")["state"] == "EXECUTING" or rotation_between(door(dimos, "door_status")["tip"]["orientation"], turned["orientation"])[1] < 2, 10, "the turn to start")
    wait_idle(dimos, 60)
    ended = door(dimos, "door_status")["tip"]
    assert rotation_between(ended["orientation"], turned["orientation"])[1] < 3, f"the hand did not end at the turned target: {ended['orientation']} vs {turned['orientation']}"
    assert rotation_between(ended["orientation"], upright)[1] > 8 and math.dist(ended["position"], target) < 0.012
    (OUT / "T3_turn.json").write_text(json.dumps({"turned_by_deg": round(turned_by, 1), "about": axis_of, "hand_orientation": ended["orientation"]}, indent=1))
    point(page, scene_rect(page, "arm") or "#mainbox", 2.5, f"the hand ends turned {turned_by:.0f} degrees")
    page.wait_js("tulip.planner.state.status === 'Ready' && !tulip.planner.state.plan", 10)
    # Cartesian mode also plans (the tip goes straight)
    page.js("(() => { const s = document.getElementById('pl-mode'); s.value = 'cart'; s.dispatchEvent(new Event('change')) })()")
    # a straight move of the tip with the hand kept as it is turned now (a straight line that also has to turn the
    # hand back is often refused by DimOS's Cartesian planner); the first of these targets it plans
    held = door(dimos, "door_status")["tip"]["orientation"]
    straight = []
    for offset in ((0.0, -0.06, 0.0), (0.0, -0.05, 0.0), (-0.02, -0.04, 0.0), (0.0, 0.04, 0.0), (0.03, 0.0, 0.0), (0.0, 0.0, 0.03), (0.0, 0.0, -0.03)):
        back = [ended["position"][i] + offset[i] for i in range(3)]
        if not door(dimos, "door_evaluate_pose", {"position": back, "orientation": held})["feasible"]:
            continue
        page.js(f"tulip.planner.setHandle({{position: {json.dumps(back)}, orientation: {json.dumps(held)}}})")
        page.wait_js("!tulip.planner.state.evalBusy && document.getElementById('pl-feas').textContent === 'feasible'", 15)
        page.click("#pl-plan")
        page.wait_js("tulip.planner.state.status !== 'Planning'", 30)
        straight.append({"offset": offset, "status": page.js("tulip.planner.state.status")})
        if straight[-1]["status"] == "Planned":
            break
    assert straight and straight[-1]["status"] == "Planned", f"DimOS's Cartesian planner planned none of the straight moves: {straight}"
    # Clear plan drops it in DimOS too
    page.click("#pl-clear")
    wait_until(lambda: not door(dimos, "door_status")["has_plan"], 5, "the plan to be cleared")
    assert page.js("!tulip.planner.ghost().line && tulip.planner.state.status === 'Ready'")
    # Cancel stops an execution on the way
    page.js("(() => { const s = document.getElementById('pl-mode'); s.value = 'joint'; s.dispatchEvent(new Event('change')) })()")
    page.js("document.getElementById('pl-speed').value = 0.3; document.getElementById('pl-speed').dispatchEvent(new Event('input'))")
    # a target far enough away to be cancelled on the way: the first of these that DimOS's planner plans
    far_tries = []
    for offset in ((0.02, -0.12, 0.0), (0.0, -0.10, 0.0), (0.03, -0.09, 0.0), (0.0, 0.10, 0.0), (0.02, 0.12, 0.0), (0.05, 0.0, 0.05)):
        far = [start[i] + offset[i] for i in range(3)]
        if not door(dimos, "door_evaluate_pose", {"position": far, "orientation": upright})["feasible"]:
            continue
        page.js(f"tulip.planner.setHandle({{position: {json.dumps(far)}, orientation: {json.dumps(upright)}}})")
        page.wait_js("!tulip.planner.state.evalBusy && document.getElementById('pl-feas').textContent === 'feasible'", 15)
        page.click("#pl-plan")
        page.wait_js("tulip.planner.state.status !== 'Planning'", 40)
        far_tries.append({"offset": offset, "status": page.js("tulip.planner.state.status"), "message": page.js("tulip.planner.state.message || ''")})
        if far_tries[-1]["status"] == "Planned" and math.dist(tip(dimos), far) > 0.06:
            break
    assert far_tries and far_tries[-1]["status"] == "Planned", f"DimOS's planner planned none of the far targets: {far_tries}"
    before = tip(dimos)
    page.click("#pl-exec")
    try:
        wait_until(lambda: math.dist(tip(dimos), before) > 0.02, 30, "the arm to start moving")
    except TimeoutError as error:
        raise TimeoutError(f"{error}; planner {door(dimos, 'door_status')['state']} {door(dimos, 'door_status')['error']!r}, page status {page.js('tulip.planner.state.status')!r} message {page.js('tulip.planner.state.message')!r}, tries {far_tries}, moved {math.dist(tip(dimos), before):.3f} m, speed {page.js('document.getElementById(\'pl-speed\').value')}") from error
    page.click("#pl-cancel")
    time.sleep(1.5)
    stopped = tip(dimos)
    time.sleep(1.0)
    assert math.dist(tip(dimos), stopped) < 0.003, "the arm kept moving after Cancel"
    assert math.dist(stopped, far) > 0.03, "Cancel came too late to tell"
    page.js("document.getElementById('pl-speed').value = 1; document.getElementById('pl-speed').dispatchEvent(new Event('input'))")


def test_T5_save_a_pose_and_go_back(planner, dimos):
    page = planner
    page.click('[data-tab="kb"]')
    page.js("document.activeElement && document.activeElement.blur()")
    project = page.js("tulip.state().project")
    names = page.js("[...document.querySelectorAll('#pose-list .prow2')].map(r => r.dataset.pose)")
    assert names[0] == "Home", names
    page.key_hold("a", 2.0)
    page.pump(0.8)
    saved_joints = arm_joints(dimos)
    name = f"Left {int(time.time()) % 10000}"
    page.type("#pose-name", name)
    page.js("document.getElementById('pose-form').requestSubmit()")
    page.wait_js(f"!!document.querySelector('#pose-list .prow2[data-pose=\"{name}\"]')", 5)
    point(page, f'#pose-list .prow2[data-pose="{name}"]', 2.5, "the saved pose")
    # the page saves the project a moment after it shows the pose
    stored = wait_until(lambda: next((p for p in api("GET", f"projects/{project}")["poses"] if p["name"] == name), None), 10, "the pose in the project file")
    assert max(abs(a - b) for a, b in zip(stored["joints"], saved_joints)) < 0.02
    # move away, then Go
    page.key_hold("d", 3.0)
    page.key_hold("w", 1.5)
    page.pump(0.8)
    assert max(abs(a - b) for a, b in zip(arm_joints(dimos), saved_joints)) > 0.05
    point(page, f'#pose-list .prow2[data-pose="{name}"] .btn', 2.2, "Go")
    page.click(f'#pose-list .prow2[data-pose="{name}"] .btn')
    page.wait_js("tulip.poseGo && tulip.poseGo.state !== 'planning' && tulip.poseGo.state !== 'executing'", 30)
    assert page.js("tulip.poseGo.state") == "sent", page.js("tulip.poseGo.state")
    wait_idle(dimos, 60)
    assert max(abs(a - b) for a, b in zip(arm_joints(dimos), saved_joints)) < 0.02, "Go did not bring the arm back to the saved pose"
    page.shot(SCREENS / "poses.png")
    point(page, '#pose-list .prow2[data-pose="Home"]', 2.5, "Home is always there")
    # Home is always there and goes to the planner's home pose
    home = door(dimos, "door_status")["presets"]["home"]["position"]
    page.click('#pose-list .prow2[data-pose="Home"] .btn')
    page.wait_js("tulip.poseGo && tulip.poseGo.name === 'Home' && !/planning|executing/.test(tulip.poseGo.state)", 30)
    wait_idle(dimos, 90)
    assert max(abs(a - b) for a, b in zip(arm_joints(dimos), home)) < 0.02
    # the saved pose survives a reload (it is in the project), and can be deleted
    page.goto(APP)
    page.wait_js("window.tulip && tulip.ready", 120)
    page.wait_js(f"!!document.querySelector('#pose-list .prow2[data-pose=\"{name}\"]')", 10)
    page.js(f"document.querySelector('#pose-list .prow2[data-pose=\"{name}\"] .ib').click()")
    wait_until(lambda: all(p["name"] != name for p in api("GET", f"projects/{project}")["poses"]), 5, "the pose to be deleted")
    dimos.rpc("manipulationskills", "go_init")
    wait_idle(dimos, 90)


# ───────── the agent ─────────
def keyring_key() -> str:
    done = subprocess.run(["secret-tool", "lookup", "service", "openai", "key", "OPENAI_API_KEY"], capture_output=True, text=True, timeout=20)
    return done.stdout.strip()


@pytest.fixture(scope="module")
def agent_project(page, dimos):
    """The story project running with the agent (its key comes from the keyring, through the app's own key form route)."""
    project = story_project()
    open_project(page, dimos, project)
    ensure_calibrated(page, dimos, project)   # the pick skills exist only with a calibrated camera
    if not page.js("tulip.mods().agent"):
        key = keyring_key()
        if not key:
            pytest.skip("no OpenAI key in the keyring (it may be locked)")
        api("POST", f"projects/{project['id']}/key", {"api_key": key})
        page.js("tulip.relaunch()")
        cut_wait(page, "tulip.ready && tulip.mods().agent", 400, "the project to restart with the agent")
    page.wait_js("tulip.live.images[0] > 3", 60)
    return page


def chat(page, dimos, text: str, seconds: float = 240) -> dict:
    """Type a message into the chat and wait for the agent to finish; returns what happened since."""
    before = dimos.rpc("agentchat", "chat_since", 0)["count"]
    page.type("#say-in", text)
    page.js("document.getElementById('say').requestSubmit()")
    wait_until(lambda: dimos.rpc("agentchat", "chat_since", before)["count"] > before, 30, "the agent to hear the message")
    time.sleep(1.0)
    wait_until(lambda: dimos.rpc("agentchat", "tulip_agent_status")["idle"], seconds, "the agent to finish")
    time.sleep(1.5)
    entries = dimos.rpc("agentchat", "chat_since", before)["entries"]
    return {"entries": entries, "calls": [e["tool"] for e in entries if e["kind"] == "call"], "answer": " ".join(e["text"] for e in entries if e["kind"] == "ai")}


def reset_bench(page, dimos):
    dimos.rpc("mujocosimmodule", "reset")
    time.sleep(2.0)
    hold = dimos.hold()
    if hold.get("estopped") or hold.get("on"):
        dimos.clear_estop()


def in_bin(position) -> bool:
    scene = api("GET", "scene")
    (x0, x1), (y0, y1) = scene["bin_inner"]
    return x0 < position[0] < x1 and y0 < position[1] < y1 and position[2] < 0.06


def test_A2_what_do_you_see_comes_from_the_camera(agent_project, dimos):
    page = agent_project
    reset_bench(page, dimos)
    assert page.js("!document.getElementById('chat').hidden && document.getElementById('keyask').hidden")
    from conftest import MOVING_TOOLS, Stillness

    still = Stillness(dimos)
    first = chat(page, dimos, "What do you see?")
    (OUT / "A2_first.json").write_text(json.dumps(first, indent=1))
    # the question moved nothing: it is answered from where the camera is (it used to send the arm home first)
    assert not [tool for tool in first["calls"] if tool in MOVING_TOOLS], f"a question about what the camera sees called {first['calls']}"
    assert still.moved() is None, f"{still.moved()} during \"What do you see?\""
    page.shot(SCREENS / "agent-sees.png")
    point(page, "#chat .call:not(.res)", 2.5, "DimOS's scan of the camera picture")
    point(page, "#chat .msg.ai >>last", 3.0, "what it saw")
    assert "scan_objects" in first["calls"], f"the agent did not scan: {first['calls']}"
    answer = first["answer"].lower()
    assert "box" in answer and "can" in answer and ("cube" in answer or "block" in answer), answer
    # only things on the table: the scan also returns the arm's own gripper, the tag and the table as a whole, and
    # the agent leaves those out (object_positions sets them apart)
    assert "object_positions" in first["calls"], first["calls"]
    import re

    assert not re.search(r"\b(2|two|3|three|4|four|5|five)\b[^.\n]{0,14}\b(blue cubes?|cubes|black box(es)?)", answer), f"things counted that are not on the table: {first['answer']}"
    # what it said is what the scene registration detected in the camera picture
    detected = dimos.rpc("objectsceneregistrationmodule", "get_detected_objects")
    assert "red can" in json.dumps(detected).lower()
    # the page shows the same conversation, with the tool call
    shown = page.js("[...document.querySelectorAll('#chat .call')].map(e => e.textContent)")
    assert any(text.startswith("scan_objects(") for text in shown)
    # move the can out of view (off the table, through the simulator): the answer changes, because the picture changed
    truth = dimos.bodies()["can_small"]
    dimos.rpc("mujocosimmodule", "move_body", "can_small", [0.9, 0.9, 0.0])
    time.sleep(1.5)
    assert math.dist(dimos.bodies()["can_small"][:2], truth[:2]) > 0.5
    point(page, '#dock .panel[data-id="cam0"]', 2.5, "the can is gone from the bench")
    second = chat(page, dimos, "Look again. What do you see now?")
    (OUT / "A2_second.json").write_text(json.dumps(second, indent=1))
    point(page, "#chat .msg.ai >>last", 3.5, "the answer changed")
    assert "scan_objects" in second["calls"]
    lowered = second["answer"].lower().replace("\u2019", "'")
    assert "can" not in lowered.replace("cannot", "").replace("can't", "").replace("scan", "") or any(p in lowered for p in ("no red can", "no can", "not see", "don't see", "do not see", "no longer", "isn't", "is not", "gone", "missing", "not detected", "was not", "wasn't", "not found", "not visible", "no red")), f"the can is gone but the agent still reports it: {second['answer']}"
    (OUT / "A2_detections.json").write_text(json.dumps({"before": detected, "after": dimos.rpc("objectsceneregistrationmodule", "get_detected_objects")}, indent=1))


def test_A3_pick_and_place(agent_project, dimos):
    page = agent_project
    reset_bench(page, dimos)
    target = api("GET", "scene")["pick_target"]
    start = dimos.bodies()[target["body"]]
    picked = chat(page, dimos, f"Pick up the {target['say']}.", seconds=300)
    (OUT / "A3_pick.json").write_text(json.dumps(picked, indent=1))
    assert "pick_object" in picked["calls"], picked["calls"]
    held = dimos.bodies()[target["body"]]
    page.shot(SCREENS / "agent-picked.png")
    point(page, scene_rect(page, "block35") or "#mainbox", 3.0, "the block is in the gripper")
    assert held[2] > start[2] + 0.03, f"the {target['say']} was not lifted: z {held[2]:.3f} (said: {picked['answer']})"
    placed = chat(page, dimos, "Put it in the bin.", seconds=300)
    (OUT / "A3_place.json").write_text(json.dumps(placed, indent=1))
    assert "place_at" in placed["calls"], placed["calls"]
    time.sleep(2.0)
    final = dimos.bodies()[target["body"]]
    page.shot(SCREENS / "agent-placed.png")
    point(page, scene_rect(page, "bin") or "#mainbox", 3.5, "the block is in the bin")
    assert in_bin(final), f"the {target['say']} ended at {final[:3]}, not in the bin (said: {placed['answer']})"


def test_A4_stock_skills_only(agent_project, dimos):
    """The calls shown are DimOS's own skills, served by its MCP server from its own modules."""
    page = agent_project
    skills = rescan_skills("object_positions")
    by_name = {s["name"]: s for s in skills}
    page.js("document.getElementById('chat').scrollTop = 0")
    for index in range(min(4, page.js("document.querySelectorAll('#chat .call:not(.res)').length"))):
        point(page, f"#chat .call:not(.res) >>{index}", 2.0, "a stock DimOS skill" if index == 0 else None)
    (OUT / "A4_skills.json").write_text(json.dumps(sorted(by_name), indent=1))
    for name in ("scan_objects", "pick_object", "place_at", "move_to_pose", "go_home", "open_gripper"):
        assert name in by_name, f"{name} is not a skill of the running blueprint"
    modules = {m["id"]: m["class"] for m in call("GET", "gateways/dimos/active/modules")["modules"]}
    # every call the agent made in this session is one of DimOS's skills
    used = [e["tool"] for e in dimos.rpc("agentchat", "chat_since", 0)["entries"] if e["kind"] == "call"]
    assert used, "the agent has not called anything yet"
    assert set(used) <= set(by_name), f"calls that are not blueprint skills: {set(used) - set(by_name)}"
    shown = page.js("[...document.querySelectorAll('#chat .call:not(.res)')].map(e => e.dataset.tool)")
    assert set(shown) <= set(by_name)
    assert not [s for s in skills if modules.get(s.get("module")) in ("AgentChat", "BenchSim", "Primer", "BenchRecorder", "PlannerDoor", "GraspPreview", "PicturePreview")], "the app's own modules expose skills to the agent"
    # the one skill that is the app's own: read-only, it reports what DimOS's scan found with positions (scene_facts.py)
    ours = sorted(s["name"] for s in skills if modules.get(s.get("module")) == "SceneFacts")
    assert ours == ["object_positions"], ours
    owners = {s["name"]: modules.get(s.get("module")) for s in skills}
    (OUT / "A4_skill_owners.json").write_text(json.dumps(owners, indent=1))


#: The stock skills of the blueprint (A5 lists 17; query, look_out_for and stop_looking_out are not in it).
A5_SKILLS = ["get_robot_state", "close_gripper", "open_gripper", "set_gripper", "move_to_joints", "move_to_pose", "go_home", "scan_objects", "detect", "select", "pick_object", "place_at", "go_init", "cancel"]


def test_A5_every_skill_once(agent_project, dimos):
    """Each skill the blueprint has is run once by the agent, with its result shown in the chat."""
    page = agent_project
    reset_bench(page, dimos)
    available = {s["name"] for s in call("GET", "gateways/dimos/active/skills")["skills"]}
    wanted = [name for name in A5_SKILLS if name in available]
    used: dict[str, str] = {}
    steps = [
        "Call get_robot_state and tell me the gripper state. Then call close_gripper, then open_gripper, then set_gripper to half open (0.5), then open_gripper again.",
        "Call get_robot_state, then call move_to_joints with exactly the current joint values but the first joint 0.2 radians larger. Then call move_to_pose to move the end effector 3 cm lower than it is now (same x, y and orientation).",
        "Call go_home, then scan_objects for the bench's things, then call the tool named detect with the prompt list ['cube'], then call the tool named select with track_id 0 (do call select once, whatever it answers: it is one of the tools this check must see run). Tell me what each returned.",
        "Pick up the cube with pick_object and put it in the bin with place_at. Then call go_init, and finally call cancel once (nothing is running: just report what it answers).",
    ]
    for text in steps:
        reply = chat(page, dimos, text, seconds=400)
        for entry in reply["entries"]:
            if entry["kind"] == "call":
                used.setdefault(entry["tool"], "")
            if entry["kind"] == "result" and entry.get("tool") in used and not used[entry["tool"]]:
                used[entry["tool"]] = entry["text"][:200]
        point(page, "#chat .call:not(.res) >>last", 2.0, "skills run one after another")
    # query, look_out_for and stop_looking_out come with the "watch" feature: DimOS's TemporalMemory (it asks OpenAI
    # about the picture while it runs) and PerceiveLoopSkill (a moondream model on this machine, about 4.5 GB of GPU
    # memory). On this 8 GB GPU that model does not fit beside the pick skills' detector, so this part runs the
    # project with the watching skills and without the pick skills; the page follows that run by itself.
    project = story_project()
    launch = api("POST", f"projects/{project['id']}/activate", {"features": {"watch": True, "perception": False}})
    watch: dict = {}
    try:
        pause()
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
        call("POST", "apps/@launcher/launch", {"blueprint": launch["blueprint"], "config": launch["config"]})
        wait_until(lambda: dimos.active().get("running") and (dimos.active().get("launch") or {}).get("phase") in (None, "running"), 300, "the run with the watching skills")
        page.wait_js("tulip.ready && tulip.mods().agent && tulip.followed", 300, "the page to follow the new run")
        resume()
        wait_until(lambda: set(A5_WATCH) <= {s["name"] for s in call("GET", "gateways/dimos/active/skills")["skills"]}, 120, "the watching skills")
        available |= {s["name"] for s in call("GET", "gateways/dimos/active/skills")["skills"]}
        page.wait_js("tulip.live.images[0] > 3", 60)
        time.sleep(8)   # a few pictures for the memory
        for text in (
            "Call the tool named query with the question 'What objects are on the table in front of the robot arm?' and tell me its answer.",
            "Call look_out_for with the list ['a purple elephant'] (there is none), then call stop_looking_out, and tell me what each answered.",
            "Call look_out_for with the list ['red can'] and just tell me what it answered. Do not call anything else.",
        ):
            reply = chat(page, dimos, text, seconds=400)
            for entry in reply["entries"]:
                if entry["kind"] == "call":
                    used.setdefault(entry["tool"], "")
                if entry["kind"] == "result" and entry.get("tool") in used and not used[entry["tool"]]:
                    used[entry["tool"]] = entry["text"][:300]
            point(page, "#chat .call:not(.res) >>last", 2.5, "watching the camera")
        # the lookout reports back by itself when the camera shows a red can (it can be within the same turn)
        def reported():
            entries = dimos.rpc("agentchat", "chat_since", 0)["entries"]
            last = max(i for i, e in enumerate(entries) if e["kind"] == "human" and "['red can']" in e["text"])
            return [e["text"][:300] for e in entries[last + 1:] if e["kind"] in ("ai", "human") and "red can" in e["text"].lower() and any(w in e["text"].lower() for w in ("match", "found", "spotted", "detected", "see"))]

        try:
            watch["reported"] = wait_until(reported, 90, "the lookout to report the red can")
        except TimeoutError as error:
            watch["reported"] = None
            watch["error"] = str(error)
        page.pump(2.0)
        point(page, "#chat .msg.ai >>last", 3.0, "the lookout reports the red can")
    finally:
        resume()
        dimos.stop()   # the next check starts the project the usual way, with the pick skills
        wait_until(lambda: not dimos.active().get("running"), 60, "the watching run to stop")
    wanted = [name for name in A5_ALL if name in available]
    missing = [name for name in wanted if name not in used]
    absent = sorted(set(A5_ALL) - available)
    watch["query_answer"] = used.get("query")
    (OUT / "A5_skills_run.json").write_text(json.dumps({"run": used, "not_run": missing, "not_in_blueprint": absent, "watch": watch}, indent=1))
    page.shot(SCREENS / "agent-skills.png")
    assert not missing, f"skills the agent did not run: {missing}"
    assert not absent, f"skills of the story that the blueprint does not have: {absent}"
    assert watch.get("reported"), f"look_out_for started but never reported the red can: {watch.get('error')}"


A5_WATCH = ["query", "look_out_for", "stop_looking_out"]
A5_ALL = [*A5_SKILLS, *A5_WATCH]
