"""Slice 1 stories: P4, S1, S2, S4, V1, V2, V3, T1, T2 (one simulated project: B601 + wrist camera)."""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import in_simulation, unpoint, APP, OUT, SCREENS, api, open_project, point, rotation_between, scene_rect, story_project, wait_until, show_projects

CAMERA = "wrist_camera_truth_optical_frame"


def tcp(page) -> dict:
    return page.js("tulip.live.tcp")


def test_P4_starting_a_project_shows_progress(page, dimos):
    """A moving progress element and the current step are visible until it is ready."""
    project = story_project()
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 40, "the blueprint to stop")
    page.goto(APP)
    page.wait_js("!!window.tulip && !document.getElementById('setup').hidden", 30)
    show_projects(page)
    page.wait_js(f"!!document.querySelector('[data-project=\"{project['id']}\"]')", 20)
    page.click(f'[data-project="{project["id"]}"]')
    in_simulation(page)
    samples = []
    end = time.time() + 300
    while time.time() < end:
        s = page.js("({shown: !document.getElementById('prog').hidden, step: document.getElementById('prog-st').textContent, bar: parseFloat(document.getElementById('prog-bar').style.width) || 0, t: document.getElementById('prog-t').textContent, spin: !!document.querySelector('#prog-st .spin'), log: document.getElementById('logt').children.length, ready: !!tulip.ready})")
        samples.append(s)
        if len(samples) == 12:
            page.shot(SCREENS / "starting.png")
            point(page, "#prog", 2.5, "progress and current step")
        if len(samples) == 60:
            point(page, "#logt", 2.0, "launch log")
        if s["ready"]:
            break
        time.sleep(0.3)
    assert samples[-1]["ready"], "the project never became ready"
    during = [s for s in samples if s["shown"]]
    assert len(during) > 5, "the progress element was not shown while starting"
    steps = [s["step"] for s in during]
    assert len(set(steps)) >= 3, f"the current step did not change: {set(steps)}"
    bars = [s["bar"] for s in during]
    assert bars == sorted(bars) and bars[-1] > bars[0], f"the bar did not advance: {bars}"
    assert len({s["t"] for s in during}) > 3 and all(s["spin"] for s in during[:-1]), "nothing was moving"
    assert during[-1]["log"] >= 5, "no launch log lines were shown"
    # the steps are the launch's own: DimOS says the same blueprint runs
    active = dimos.active()
    assert active["running"] and active["blueprint"] == "tulipulation.project"
    (OUT / "P4_steps.json").write_text(json.dumps({"steps": list(dict.fromkeys(steps)), "bars": bars}, indent=1))


def test_P4_a_failure_says_what_failed(page, dimos):
    """A project whose blueprint cannot start shows the reason instead of spinning forever."""
    broken = None
    for project in api("GET", "projects")["projects"]:
        if project["name"] == "Broken arm":
            broken = project
    if broken is None:
        broken = api("POST", "projects", {"name": "Broken arm", "arm": "b601", "cameras": []})
    # the blueprint generator refuses an arm it has no bench for: written straight into the stored project
    data_dir = dimos_data_dir()
    path = data_dir / "projects" / broken["id"] / "project.json"
    stored = json.loads(path.read_text())
    stored["arm"] = "no-such-arm"
    path.write_text(json.dumps(stored))
    try:
        if dimos.active().get("running"):
            dimos.stop()
        page.goto(APP)
        page.wait_js("!!window.tulip && !document.getElementById('setup').hidden", 30)
        show_projects(page)
        page.wait_js(f"!!document.querySelector('[data-project=\"{broken['id']}\"]')", 20)
        page.click(f'[data-project="{broken["id"]}"]')
        in_simulation(page)
        said = page.wait_js("document.getElementById('prog').dataset.failed && document.getElementById('prog-st').textContent", 120, "a failure message")
        point(page, "#prog-st", 3.0, "what failed")
        page.shot(SCREENS / "start-failed.png")
        assert "Could not start" in said and "no-such-arm" in said, said
        assert not page.js("tulip.ready")
        assert not dimos.active().get("running")
    finally:
        stored["arm"] = "b601"
        path.write_text(json.dumps(stored))


def dimos_data_dir():
    from pathlib import Path

    info = __import__("conftest").call("GET", "gateways/desktop/info/apps")
    assert any(a["name"] == "tulipulation" for a in info["apps"])
    # The Desktop home is where its DimOS runs are kept (<home>/state/dimos/runs), not where its DimOS checkout is:
    # two homes may run one checkout, and the checkout may sit in another home (2026-12-10: this looked under the
    # checkout's parent and rewrote the project of another Desktop).
    home = Path(__import__("conftest").call("GET", "gateways/dimos/info")["paths"]["runsDir"]).parents[2]
    data = home / "data" / "apps" / "tulipulation"
    assert (data / "projects").is_dir(), f"not the app's data: {data}"
    return data


def test_S1_band_says_simulation(bench, dimos):
    page = bench
    assert page.js("document.getElementById('band-what').textContent") == "SIMULATION"
    assert page.js("getComputedStyle(document.getElementById('band')).display") != "none"
    page.shot(SCREENS / "workbench.png")
    point(page, "#band-what", 3.0, "always says where it runs")
    # it is true: the run's only hardware is the simulator's adapter, and DimOS runs with simulation on
    command = dimos.active()["launch"]["output"].split("\n")[0]
    assert "--simulation=mujoco" in command
    # in another state (E-STOP) the band still names the mode
    page.click("#stop")
    wait_until(lambda: dimos.hold().get("estopped"), 5, "the e-stop latch")
    assert page.js("document.getElementById('band-what').textContent") == "E-STOP"
    assert page.js("!document.getElementById('band-mode').hidden && document.getElementById('band-mode').textContent") == "SIMULATION"
    point(page, "#band-mode", 3.0, "still says SIMULATION")
    page.click("#stop")
    wait_until(lambda: not dimos.hold().get("estopped") and not dimos.hold().get("on"), 5, "the e-stop to clear")


def test_S2_new_project_starts_on_the_bench(bench, dimos):
    """Arm on a table with a duck, a block, a bottle and a bin (the simulator's own state)."""
    page = bench
    bodies = dimos.bodies()
    # the bench's objects: a block, a box and a can (the set DimOS's stock pick skill takes; the duck and the bottle
    # of the first design were dropped, see docs/stories-status.md), and the bin
    assert set(bodies) == {"block35", "box_tall", "can_small", "bin"}, bodies.keys()
    for name in ("block35", "box_tall", "can_small"):
        x, y, z = bodies[name][:3]
        assert -0.15 < x < 0.75 and abs(y) < 0.4 and abs(z) < 0.02, f"{name} is not standing on the table: {bodies[name][:3]}"
    point(page, [r for r in (scene_rect(page, name) for name in ("block35", "box_tall", "can_small")) if r], 3.0, "block, box, can")
    point(page, scene_rect(page, "bin") or "#mainbox", 2.5, "the bin")
    point(page, scene_rect(page, "arm") or "#mainbox", 2.5, "the arm on the table")
    joints = dimos.joints()
    assert len([j for j in joints if "joint" in j]) == 6 and "arm/finger_left" in joints
    assert "MujocoSimModule" in page.js("JSON.stringify(tulip.mods())") or page.js("tulip.mods().sim") == "mujocosimmodule"
    # the page draws the same things where the simulator has them
    drawn = page.js("(() => { const w = tulip.world(); const out = {}; for (const k in w.objs) out[k] = [w.objs[k].visible, w.objs[k].position.x, w.objs[k].position.y, w.objs[k].position.z]; return out })()")
    for name, pose in bodies.items():
        assert drawn[name][0], f"{name} is not drawn"
        assert math.dist(drawn[name][1:], pose[:3]) < 0.01, f"{name} drawn at {drawn[name][1:]}, simulator has {pose[:3]}"


def test_V1_camera_panel_shows_live_picture(bench, dimos):
    page = bench
    assert page.js("document.querySelectorAll('#dock .panel[data-id^=cam]').length") == 1
    point(page, '#dock .panel[data-id="cam0"]', 3.0, "the camera's own panel")
    first = page.js("tulip.live.images[0]")
    page.wait_js(f"tulip.live.images[0] - {first} >= 10", 8, "ten new camera pictures")
    stats = page.js("(() => { const c = document.getElementById('camcv0'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let s = 0, s2 = 0, n = 0; for (let i = 0; i < d.length; i += 40) { s += d[i]; s2 += d[i] * d[i]; n++ } return {w: c.width, h: c.height, mean: s / n, sd: Math.sqrt(s2 / n - (s / n) ** 2)} })()")
    assert stats["w"] == 640 and stats["h"] == 480 and stats["sd"] > 10, f"the picture is blank: {stats}"
    # it is the simulated camera's stream: DimOS publishes the same size on color_image
    info = dimos.peek("camera_info")
    assert (info["width"], info["height"]) == (640, 480)


def test_V2_3d_view_follows_the_arm(bench, dimos):
    page = bench
    box = page.rect("#mainbox")
    cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
    before = page.js("tulip.world().cam.position.toArray()")
    page.drag(cx, cy, cx + 160, cy + 40)
    page.pump(0.6)
    orbited = page.js("tulip.world().cam.position.toArray()")
    assert math.dist(before, orbited) > 0.2, "dragging did not orbit the view"
    d0 = page.js("tulip.world().cam.position.distanceTo(tulip.world().orbit.target)")
    page.wheel(cx, cy, -400)
    page.pump(0.6)
    d1 = page.js("tulip.world().cam.position.distanceTo(tulip.world().orbit.target)")
    assert abs(d1 - d0) > 0.05, "the wheel did not zoom"

    def compare():
        truth = dimos.joints()
        drawn = page.js("(() => { const a = tulip.world().arm; const o = {}; for (const k in a.joints) o[k] = a.joints[k].q; return o })()")
        return max(abs(drawn[name.split("/")[-1]] - value) for name, value in truth.items()), truth

    error, start = compare()
    assert error < 0.02, f"the drawn arm is {error} rad off the joint state"
    page.key_hold("a", 1.5)
    page.pump(1.0)
    error, moved = compare()
    assert max(abs(moved[k] - start[k]) for k in start) > 0.03, "the arm did not move"
    assert error < 0.02, f"after moving, the drawn arm is {error} rad off the joint state"
    # the frustum sits where DimOS says the camera is
    position, _ = dimos.camera_pose()
    frustum = page.js("(() => { const w = tulip.world(), v = w.views[0]; const p = w.world.worldToLocal(v.rig.getWorldPosition(new THREE.Vector3())); return [v.rig.visible, p.x, p.y, p.z] })()")
    assert frustum[0] and math.dist(frustum[1:], position) < 0.02
    point(page, scene_rect(page, "camera0") or "#mainbox", 3.0, "the camera's frustum")
    page.key_hold("d", 1.5)
    point(page, scene_rect(page, "arm") or "#mainbox", 2.5, "the arm follows the joint state")
    page.shot(SCREENS / "view-3d.png")


def test_V3_panels_move_resize_minimise_maximise_close(bench):
    page = bench

    def layout():
        return page.js("JSON.stringify(tulip.state().layout.map(c => c.items.map(i => i.id + (i.min ? ':min' : ''))))")

    def height(panel):
        return page.rect(f'#dock .panel[data-id="{panel}"]')["h"]

    start = layout()
    point(page, '.panel[data-id="recs"] [data-act="min"]', 2.2, "minimise")
    # minimise and back
    page.click('.panel[data-id="recs"] [data-act="min"]')
    assert height("recs") <= 31 and ":min" in layout()
    page.click('.panel[data-id="recs"] [data-act="min"]')
    assert height("recs") > 60
    # maximise and back
    point(page, '.panel[data-id="view"] [data-act="max"]', 2.2, "maximise")
    page.click('.panel[data-id="view"] [data-act="max"]')
    assert page.js("document.querySelectorAll('#dock .panel').length") == 1 and page.js("tulip.state().max") == "view"
    page.click('.panel[data-id="view"] [data-act="max"]')
    assert page.js("document.querySelectorAll('#dock .panel').length") >= 5
    # close, then bring back from the Panels menu
    point(page, '.panel[data-id="poses"] [data-act="close"]', 2.2, "close")
    page.click('.panel[data-id="poses"] [data-act="close"]')
    assert page.js("!document.querySelector('#dock .panel[data-id=poses]')")
    point(page, "#panels-btn", 2.2, "bring it back")
    page.click("#panels-btn")
    page.click('.menu [data-panel="poses"]')
    assert page.js("!!document.querySelector('#dock .panel[data-id=poses]')")
    # drag a splitter: the 3D view gets shorter, recordings taller
    h0 = height("view")
    splitter = page.js("(() => { const p = document.querySelector('#dock .panel[data-id=view]'); const s = p.nextElementSibling; const r = s.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2, s.className] })()")
    assert "hs" in splitter[2]
    point(page, {"x": splitter[0] - 60, "y": splitter[1] - 6, "w": 120, "h": 12}, 2.2, "drag the splitter")
    page.drag(splitter[0], splitter[1], splitter[0], splitter[1] - 120)
    assert h0 - height("view") > 80, "the splitter did not resize the panels"
    # drag a header onto another panel: the camera goes under the agent
    point(page, '#dock .panel[data-id="cam0"] .ph', 2.2, "drag a header onto another panel")
    head = page.rect('#dock .panel[data-id="cam0"] .ph .t')
    target = page.rect('#dock .panel[data-id="agent"]')
    page.drag(head["x"] + 5, head["y"] + 8, target["x"] + target["w"] / 2, target["y"] + target["h"] * 0.8, steps=20)
    moved = json.loads(layout())
    column = next(c for c in moved if "agent" in c)
    assert "cam0" in column and column.index("cam0") == column.index("agent") + 1, f"the panel did not move: {moved} (was {start})"
    page.shot(SCREENS / "panels-moved.png")
    # and back to the left column, above teleop
    head = page.rect('#dock .panel[data-id="cam0"] .ph .t')
    target = page.rect('#dock .panel[data-id="teleop"]')
    page.drag(head["x"] + 5, head["y"] + 8, target["x"] + target["w"] / 2, target["y"] + target["h"] * 0.2, steps=20)
    column = next(c for c in json.loads(layout()) if "teleop" in c)
    assert column.index("cam0") == column.index("teleop") - 1


TRANSLATE = {"w": (0, 1), "s": (0, -1), "a": (1, 1), "d": (1, -1), "q": (2, 1), "e": (2, -1)}
#: with Shift: W S pitch (about world y), A D yaw (about z), Q E roll (about x)
ROTATE = {"w": (1, 1), "s": (1, -1), "a": (2, 1), "d": (2, -1), "q": (0, 1), "e": (0, -1)}


def test_T1_keyboard_moves_all_six_axes(bench, dimos):
    page = bench
    legend = page.js("JSON.stringify([...document.querySelectorAll('#kpad .k')].map(k => k.textContent.trim().replace(/\\s+/g, ' ')))")
    for key, words in {"W": ("forward", "pitch"), "S": ("back", "pitch"), "A": ("left", "yaw"), "D": ("right", "yaw"), "Q": ("up", "roll"), "E": ("down", "roll")}.items():
        entry = next(text for text in json.loads(legend) if text.startswith(key))
        assert all(word in entry for word in words), f"key {key} does not say what it does: {entry}"
    dimos.rpc("manipulationskills", "go_init")
    page.pump(1.0)
    results = {}
    point(page, "#kpad", 2.5, "each key says what it does")
    for key in ("q", "e", "w", "s", "a", "d"):
        axis, sign = TRANSLATE[key]
        point(page, f'#kpad .k[data-k="{key}"]', 0.6, side="right", keep=True)
        # the planning tip: forward kinematics of the joint state DimOS reports (test_V2 checks the drawn arm is that state)
        _, q0 = dimos.camera_pose(CAMERA)
        t0 = tcp(page)
        page.key_hold(key, 2.5)
        unpoint(page)
        page.pump(0.6)
        _, q1 = dimos.camera_pose(CAMERA)
        t1 = tcp(page)
        delta = [t1[k] - t0[k] for k in "xyz"]
        results[key] = [round(v * 100, 2) for v in delta]
        assert delta[axis] * sign > 0.008, f"{key}: the hand moved {results[key]} cm, expected {'+' if sign > 0 else '-'}{'xyz'[axis]}"
        assert abs(delta[axis]) > 1.2 * max(abs(v) for i, v in enumerate(delta) if i != axis), f"{key}: not along {'xyz'[axis]}: {results[key]} cm"
        _, turned = rotation_between(q0, q1)
        assert turned < 8, f"{key}: the hand turned {turned:.1f} deg while translating"
    point(page, '.k[data-k="shift"]', 2.5, "with Shift the keys rotate")
    point(page, "#pose", 2.5, "the hand's pose")
    for key in ("w", "s", "a", "d", "q", "e"):
        axis, sign = ROTATE[key]
        _, q0 = dimos.camera_pose(CAMERA)
        point(page, f'#kpad .k[data-k="{key}"]', 0.6, side="right", keep=True)
        page.key_hold(key, 1.6, shift=True)
        unpoint(page)
        page.pump(0.6)
        _, q1 = dimos.camera_pose(CAMERA)
        direction, angle = rotation_between(q0, q1)
        results["shift+" + key] = [round(v, 2) for v in direction] + [round(angle, 1)]
        assert angle > 8, f"shift+{key}: the hand turned only {angle:.1f} deg"
        assert direction[axis] * sign > 0.8, f"shift+{key}: turned about {direction}, expected {'+' if sign > 0 else '-'}{'xyz'[axis]}"
    assert page.js("tulip.jogs") > 100
    (OUT / "T1_moves.json").write_text(json.dumps(results, indent=1))
    # nothing is sent once the keys are up
    sent = page.js("tulip.jogs")
    page.pump(1.0)
    assert page.js("tulip.jogs") == sent


def steer(page, dimos, target, tolerance=0.006, rounds=40):
    """Drive the hand to target [x, y, z] with the keyboard only, looking at where it is."""
    keys = [("w", "s"), ("a", "d"), ("q", "e")]
    for _ in range(rounds):
        now = tcp(page)
        error = [target[0] - now["x"], target[1] - now["y"], target[2] - now["z"]]
        axis = max(range(3), key=lambda i: abs(error[i]))
        if abs(error[axis]) < tolerance:
            return now
        page.key_hold(keys[axis][0 if error[axis] > 0 else 1], min(1.5, max(0.12, abs(error[axis]) / 0.05)))
        page.pump(0.35)
    raise AssertionError(f"could not steer to {target}: at {tcp(page)}")


def test_T2_gripper_keys_and_holding(bench, dimos):
    page = bench
    point(page, '.k[data-k="]"]', 2.2, "] closes")
    page.key_hold("]", 0.1)
    wait_until(lambda: dimos.joints()["arm/finger_left"] < 0.003, 6, "the gripper to close")
    point(page, "#pose", 2.2, "gripper closed")
    point(page, '.k[data-k="["]', 2.2, "[ opens")
    page.key_hold("[", 0.1)
    wait_until(lambda: dimos.joints()["arm/finger_left"] > 0.025, 6, "the gripper to open")
    # a closed gripper holds an object: keyboard only, to the block, close, lift
    block = dimos.bodies()["block35"]
    steer(page, dimos, [block[0], block[1], 0.12])
    steer(page, dimos, [block[0], block[1], 0.02], tolerance=0.005)
    page.key_hold("]", 0.1)
    page.pump(1.5)
    assert dimos.joints()["arm/finger_left"] > 0.009, "the fingers closed on nothing"
    steer(page, dimos, [block[0], block[1], 0.13], tolerance=0.01)
    lifted = dimos.bodies()["block35"]
    page.shot(SCREENS / "holding-block.png")
    point(page, scene_rect(page, "block35") or "#mainbox", 3.0, "the closed gripper holds the block")
    assert lifted[2] > 0.06, f"the block was not lifted: z {lifted[2]:.3f}"
    page.pump(1.5)
    assert dimos.bodies()["block35"][2] > 0.06, "the block slipped out"
    # put it back down and let go
    steer(page, dimos, [block[0], block[1], 0.03], tolerance=0.006)
    page.key_hold("[", 0.1)
    page.pump(1.2)
    steer(page, dimos, [block[0], block[1], 0.15], tolerance=0.015)
    assert dimos.bodies()["block35"][2] < 0.02


def test_S4_estop_halts_and_latches(bench, dimos):
    """Press E-STOP during a move: the arm holds, teleop and the planner do nothing until Clear E-STOP."""
    page = bench
    p_start, _ = dimos.camera_pose(CAMERA)
    page.key("keyDown", "a")
    page.pump(1.6)
    p_moving, _ = dimos.camera_pose(CAMERA, settle=False)
    assert math.dist(p_start, p_moving) > 0.008, f"the arm was not moving before the e-stop: {math.dist(p_start, p_moving) * 1000:.1f} mm in 1.6 s"
    page.click("#stop")
    point(page, "#stop", 2.0, "E-STOP pressed")
    page.pump(0.6)
    p_stopped, _ = dimos.camera_pose(CAMERA)
    page.pump(1.0)   # the key is still held
    p_later, _ = dimos.camera_pose(CAMERA)
    page.key("keyUp", "a")
    assert math.dist(p_stopped, p_later) < 0.002, f"the arm kept moving after E-STOP: {math.dist(p_stopped, p_later) * 100:.2f} cm"
    hold = dimos.hold()
    assert hold["estopped"] and hold["on"] and hold["reason"] == "e-stop", hold   # the coordinator's own latch
    assert page.js("document.getElementById('app').dataset.estop") == "1"
    assert page.js("document.getElementById('band-what').textContent") == "E-STOP"
    assert page.js("document.getElementById('stop').textContent") == "CLEAR E-STOP"
    page.shot(SCREENS / "estop.png")
    point(page, "#band", 3.0, "everything is stopped")
    point(page, scene_rect(page, "arm") or "#mainbox", 2.5, "the arm holds, keys do nothing")
    # teleop does nothing
    sent = page.js("tulip.jogs")
    page.key_hold("w", 1.0)
    assert page.js("tulip.jogs") == sent, "the page still sent jog commands"
    # even a command that does reach the coordinator moves nothing (twists published by someone else)
    joints_before = dimos.joints()
    # the planner does nothing: a planned move is refused or aborted, the joints stay
    try:
        result = dimos.rpc("manipulationskills", "go_home")
    except RuntimeError as error:
        result = str(error)
    page.pump(1.5)
    joints_after = dimos.joints()
    assert max(abs(joints_after[k] - joints_before[k]) for k in joints_before) < 0.01, f"the planner moved the arm during E-STOP ({result})"
    # it stays on until cleared
    page.pump(1.5)
    assert dimos.hold()["estopped"]
    point(page, "#stop", 2.5, "Clear E-STOP")
    page.click("#stop")
    wait_until(lambda: not dimos.hold()["estopped"] and not dimos.hold()["on"], 6, "the e-stop to clear")
    assert page.js("document.getElementById('band-what').textContent") == "SIMULATION"
    # nothing resumes by itself, and teleop works again
    p0, _ = dimos.camera_pose(CAMERA)
    page.pump(1.0)
    p1, _ = dimos.camera_pose(CAMERA)
    assert math.dist(p0, p1) < 0.003, "something resumed after clearing"
    page.key_hold("d", 2.0)
    page.pump(0.5)
    p2, _ = dimos.camera_pose(CAMERA)
    assert math.dist(p1, p2) > 0.008, f"teleop does not work after Clear E-STOP: {math.dist(p1, p2) * 1000:.1f} mm in 2 s"
