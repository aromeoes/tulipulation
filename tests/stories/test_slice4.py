"""Slice 4 stories: P1, P2, P3, P5, H1 to H4, H6, H7, V1 (three cameras), S5 (the same bench with three arms)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import time

import pytest

from conftest import in_simulation, APP, OUT, SCREENS, api, call, cut_wait, open_project, point, rotation_between, scene_rect, story, unpoint, wait_until, top_menu


def leave_to_setup(page, dimos):
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && (tulip.ready || (!document.getElementById('setup').hidden && !tulip.launching))", 300)
    if page.js("!!tulip.state().project"):
        top_menu(page, "setup-btn")
        page.click("#leave-yes")
    page.wait_js("!document.getElementById('setup').hidden", 20)


def project_named(name: str) -> dict | None:
    return next((p for p in api("GET", "projects")["projects"] if p["name"] == name), None)


def ensure(page, dimos, name: str, arm: str, cameras: list[dict]) -> dict:
    project = project_named(name) or api("POST", "projects", {"name": name, "arm": arm, "cameras": cameras})
    open_project(page, dimos, project)
    hold = dimos.hold()
    if hold.get("estopped") or hold.get("on"):
        dimos.clear_estop()
    return project


def test_H1_H3_H4_new_project_form_shows_hardware_and_models(page, dimos):
    leave_to_setup(page, dimos)
    story("H1")
    page.click("#tab-new")
    page.wait_js("document.querySelectorAll('#arms .arm').length >= 3", 20)
    page.pump(2.0)
    # H1: what is plugged in, read from sysfs here and by the app's server (nothing is opened)
    usb = {f"{(d / 'idVendor').read_text().strip()}:{(d / 'idProduct').read_text().strip()}" for d in Path("/sys/bus/usb/devices").glob("*") if (d / "idVendor").exists()}
    state = api("GET", "state")
    arms = {a["id"]: a for a in state["arms"]}
    cameras = {c["id"]: c for c in state["cameras"]}
    assert arms["b601"]["found"] == ("2e88:4603" in usb) and cameras["oak"]["found"] == bool({"03e7:2485", "03e7:f63b"} & usb)
    tags = page.js("Object.fromEntries([...document.querySelectorAll('#arms .arm')].map(a => [a.dataset.arm, [...a.querySelectorAll('.tagm')].map(t => t.textContent)]))")
    for ident, arm in arms.items():
        assert tags[ident] == (["SIM", "REAL"] if arm["found"] else ["SIM"]), f"{ident}: tags {tags[ident]}, detected {arm['found']} ({arm['found_how']})"
    if "2e88:4603" in usb:
        assert tags["b601"] == ["SIM", "REAL"] and not arms["xarm7"]["found"]
    # a new project starts with what is plugged in: the arm found and the cameras found, nothing else; with nothing
    # plugged in, the simulated default (the B601 with its OAK)
    found_arm = next((a["id"] for a in state["arms"] if a["found"] and a.get("real")), None)
    found_cams = [c["id"] for c in state["cameras"] if c["found"]][:4]
    expected = {"arm": found_arm or "b601", "cams": found_cams if (found_arm or found_cams) else ["oak"]}
    chosen = page.js("({arm: (document.querySelector('#arms .arm[aria-checked=true]') || {dataset: {}}).dataset.arm, cams: [...document.querySelectorAll('#cams .camc')].map(c => c.dataset.cam)})")
    assert chosen == expected, f"the form starts with {chosen}, detected {expected}"
    cam_tags = page.js("[...document.querySelectorAll('#cams .camc')].map(a => [a.dataset.cam, [...a.querySelectorAll('.tagm')].map(t => t.textContent)])")
    for ident, shown in cam_tags:
        assert shown == (["SIM", "REAL"] if cameras[ident]["found"] else ["SIM"]), f"{ident}: tags {shown}"
    (OUT / "H1_hardware.json").write_text(json.dumps(api("GET", "hardware"), indent=1))
    point(page, '#arms .arm[data-arm="b601"] .tags', 3.0, "plugged in: REAL")
    point(page, '#arms .arm[data-arm="xarm7"] .tags', 2.5, "not plugged in: simulation only")
    point(page, "#cams .camc .tags", 3.0, "the OAK-D S2 is plugged in too")
    page.mouse("mouseMoved", 5, 5)
    story("H4")
    page.pump(1.0)
    # H4: cameras are added one by one; one with a model draws it, one without is text only (from one camera: the
    # first one the form started with, or the OAK)
    page.js("[...document.querySelectorAll('#cams .camc .rm')].slice(1).reverse().forEach(b => b.click())")
    if page.js("document.querySelectorAll('#cams .camc').length") == 0:
        page.click("#cam-add")
        page.pump(0.6)
        page.js("[...document.querySelectorAll('.menu button')].find(b => b.firstChild.textContent === 'OAK-D S2').click()")
        page.pump(0.6)
    first = page.js("document.querySelector('#cams .camc').dataset.cam")
    assert page.js("document.querySelectorAll('#cams .camc').length") == 1
    point(page, "#cam-add", 2.2, "add cameras one by one")
    for name in ("RealSense D435i", "Other camera"):
        page.click("#cam-add")
        page.pump(1.0)
        page.js(f"[...document.querySelectorAll('.menu button')].find(b => b.firstChild.textContent === {json.dumps(name)}).click()")
        page.pump(1.2)
    cards = page.js("[...document.querySelectorAll('#cams .camc')].map(c => ({cam: c.dataset.cam, canvas: !!c.querySelector('canvas'), name: c.querySelector('.n').textContent, mount: c.querySelector('.d').textContent}))")
    assert [c["cam"] for c in cards] == [first, "d435i", "other"] and [c["mount"] for c in cards] == ["wrist camera", "front camera", "side camera"]
    assert cards[1]["canvas"] and not cards[2]["canvas"], "a camera without a model must show as text only"
    page.wait_js("(() => { const c = document.querySelectorAll('#cams .camc canvas')[1]; const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n > 500 })()", 20, "the camera model to be drawn")
    page.shot(SCREENS / "new-project-cameras.png")
    point(page, "#cams .camc:nth-child(2)", 2.8, "its real model")
    point(page, "#cams .camc:nth-child(3)", 2.8, "no model: text only")
    page.js("[...document.querySelectorAll('#cams .camc .rm')].slice(1).reverse().forEach(b => b.click())")


def test_P1_P3_P2_P5_create_leave_reopen(page, dimos):
    leave_to_setup(page, dimos)
    name = f"Sorting {int(time.time()) % 100000}"
    story("P1", "P5")
    page.click("#tab-new")
    page.pump(1.0)
    page.type("#pname", name)
    page.type("#goal", "Sort the blocks")
    # P5: the key field is optional and is skipped here
    assert page.js("document.querySelector('label[for=pkey] span').textContent") == "optional" and page.js("document.getElementById('pkey').value") == ""
    point(page, "#pkey", 2.8, "optional: skipped here")
    page.click('#arms .arm[data-arm="b601"]')
    # the form starts with what is plugged in: this project's cameras are said outright
    page.js("[...document.querySelectorAll('#cams .camc .rm')].reverse().forEach(b => b.click())")
    for camera in ("OAK-D S2", "RealSense D435i"):
        page.click("#cam-add")
        page.pump(0.6)
        page.js(f"[...document.querySelectorAll('.menu button')].find(b => b.firstChild.textContent === {json.dumps(camera)}).click()")
    page.pump(1.5)
    page.click("#launch")
    in_simulation(page)
    cut_wait(page, "tulip.ready", 400, "the new project to start", lead=3.0)
    page.pump(2.5)
    # P1: it opens under that name, with its task, arm and cameras, and DimOS runs its blueprint
    assert page.js("document.getElementById('setup-name').textContent") == name and page.js("tulip.state().task") == "Sort the blocks"
    project = project_named(name)
    assert project and project["arm"] == "b601" and [c["type"] for c in project["cameras"]] == ["oak", "d435i"]
    active = api("GET", "active")
    assert active["id"] == project["id"] and dimos.active()["running"]
    assert page.js("document.querySelectorAll('#dock .panel[data-id^=cam]').length") == 2
    story("P5")
    # P5: skipped key -> the Agent panel says a key is missing and lets me add one
    assert not project["has_key"]
    assert page.js("!document.getElementById('keyask').hidden && document.getElementById('chat').hidden")
    assert "no API key" in page.js("document.getElementById('key-why').textContent") and page.js("!!document.getElementById('key-in')")
    page.click("#keyask button[type=submit]")
    assert page.js("!document.getElementById('key-err').hidden"), "an empty key must be refused"
    point(page, "#keyask", 3.0, "no key: paste one here")
    page.shot(SCREENS / "agent-no-key.png")
    story()
    # something to restore: a second task and a saved pose
    page.click("#ptask-btn")
    page.type(".menu form input", "Stack them")
    page.js("document.querySelector('.menu form').requestSubmit()")
    page.type("#pose-name", "Parked")
    page.js("document.getElementById('pose-form').requestSubmit()")
    wait_until(lambda: len(api("GET", f"projects/{project['id']}")["poses"]) == 1, 5, "the pose to be stored")
    # P3: leaving asks first; Stay keeps everything running
    run_id = dimos.active()["runId"]
    story("P3")
    page.pump(1.0)
    top_menu(page, "setup-btn")
    page.pump(1.5)
    assert page.js("!document.getElementById('leave').hidden") and name in page.js("document.getElementById('leave-h').textContent")
    page.shot(SCREENS / "leave.png")
    point(page, "#leave .modal", 3.0, "it asks first")
    page.click("#leave-no")
    page.pump(2.5)
    assert page.js("document.getElementById('leave').hidden && document.getElementById('setup').hidden && tulip.ready")
    assert dimos.active()["running"] and dimos.active()["runId"] == run_id
    # ... and Leave stops the blueprint and shows the projects
    top_menu(page, "setup-btn")
    page.pump(1.0)
    page.click("#leave-yes")
    page.wait_js("!document.getElementById('setup').hidden", 10)
    page.pump(2.0)
    story("P2")
    wait_until(lambda: not dimos.active().get("running"), 60, "the blueprint to stop")
    # P2: Open project lists it with its arm, cameras, tasks and episode count
    page.wait_js(f"!!document.querySelector('[data-project=\"{project['id']}\"]')", 20)
    row = page.js(f"document.querySelector('[data-project=\"{project['id']}\"]').textContent")
    more = page.js(f"document.querySelector('[data-project=\"{project['id']}\"]').title")
    page.shot(SCREENS / "open-project.png")
    point(page, f'[data-project="{project["id"]}"]', 3.0, "arm, cameras, last used, last run")
    # the row: its name, arm, cameras, when it was last used and how it last ran; its tasks and episodes in its tooltip
    for part in (name, "Seeed B601-DM", "OAK-D S2, RealSense D435i", "simulation"):
        assert part in row, f"{part!r} missing from the project row: {row}"
    for part in ("2 tasks", "0 episodes"):
        assert part in more, f"{part!r} missing from the project row's tooltip: {more}"
    # opening it restores them
    page.pump(2.0)
    page.click(f'[data-project="{project["id"]}"]')
    in_simulation(page)
    cut_wait(page, "tulip.ready", 400, "the project to reopen", lead=3.0)
    page.pump(3.0)
    page.click("#ptask-btn")
    page.pump(1.5)
    page.click("#ptask-btn")
    assert page.js("document.getElementById('setup-name').textContent") == name
    assert page.js("tulip.state().task") == "Stack them"
    point(page, "#ptask-btn", 2.5, "back as it was")
    point(page, "#pose-list", 2.2, "its saved pose too")
    assert page.js("[...document.querySelectorAll('#pose-list .prow2')].map(r => r.dataset.pose)") == ["Home", "Parked"]
    assert page.js("document.querySelectorAll('#dock .panel[data-id^=cam]').length") == 2


def camera_in_world(dimos, frame):
    position, quat = dimos.camera_pose(frame)
    return position, quat


def test_V1_H6_H7_three_cameras_and_mounts(page, dimos):
    story("V1")
    project = ensure(page, dimos, "Three cameras", "b601", [{"type": "oak"}, {"type": "d435i"}, {"type": "uvc"}])
    page.wait_js("tulip.live.images[0] > 3 && tulip.live.images[1] > 3 && tulip.live.images[2] > 3", 90, "three live pictures")
    # V1: three panels with live, different pictures
    assert page.js("document.querySelectorAll('#dock .panel[data-id^=cam]').length") == 3
    counts = page.js("tulip.live.images.slice()")
    page.pump(3)
    after = page.js("tulip.live.images.slice()")
    (OUT / "V1_three_camera_rates.json").write_text(json.dumps({"frames_in_3s": [after[i] - counts[i] for i in range(3)]}))
    assert all(after[i] - counts[i] >= 3 for i in range(3)), f"pictures are not live: {counts} -> {after}"
    hashes = page.js("[0, 1, 2].map(i => { const c = document.getElementById('camcv' + i); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let s = 0, s2 = 0, n = 0, h = 0; for (let k = 0; k < d.length; k += 64) { s += d[k]; s2 += d[k] * d[k]; n++; h = (h * 31 + d[k]) >>> 0 } return [Math.sqrt(s2 / n - (s / n) ** 2), h] })")
    assert all(h[0] > 8 for h in hashes) and len({h[1] for h in hashes}) == 3, f"blank or identical pictures: {hashes}"
    page.shot(SCREENS / "three-cameras.png")
    for index in range(3):
        point(page, f'#dock .panel[data-id="cam{index}"]', 2.2, "one panel per camera" if index == 0 else None)
    stored = api("GET", f"projects/{project['id']}")["cameras"]
    story("H7")
    # H7: fixed cameras sit where their mount says, relative to the arm's base (centimetres -> world metres)
    for index in (1, 2):
        mount = stored[index]["mount"]
        position, _ = camera_in_world(dimos, f"cam{index}_color_optical_frame")
        expected = [mount["fwd"] / 100, mount["left"] / 100, mount["up"] / 100]
        assert mount["parent"] == "table" and math.dist(position, expected) < 0.005, f"camera {index} is at {position}, its mount says {expected}"
        drawn = page.js(f"tulip.world().views[{index}].rig.position.toArray()")
        assert page.js(f"tulip.world().views[{index}].rig.visible") and math.dist(drawn, expected) < 0.01
    # set a fixed camera's six values through the Mount popup: it moves there after the restart
    page.click('#dock .panel[data-id="cam2"] .mnt')
    assert page.js("document.querySelector('.menu.pop [data-field=parent]').value") == "table"
    new = {"fwd": 40, "left": -65, "up": 55, "tilt": 35, "pan": 90, "roll": 0}
    for field, value in new.items():
        page.type(f'.menu.pop [data-field="{field}"]', str(value))
    page.shot(SCREENS / "mount.png")
    point(page, ".menu.pop", 3.0, "attached to the table: six values")
    page.click('.menu.pop [data-act="apply"]')
    page.wait_js("!tulip.ready", 20)
    cut_wait(page, "tulip.ready && tulip.live.images[2] > 3", 400, "the restart after the mount change")
    page.pump(3.0)
    position, quat = camera_in_world(dimos, "cam2_color_optical_frame")
    assert math.dist(position, [0.40, -0.65, 0.55]) < 0.005, position
    point(page, scene_rect(page, "camera2") or "#mainbox", 3.0, "the camera moved there")
    point(page, '#dock .panel[data-id="cam2"]', 2.5, "and its picture changed")
    # it looks toward +y (pan 90 = to the left) and 35 degrees down: its optical z axis in the world
    x, y, z, w = quat
    look = [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)]
    assert abs(look[0]) < 0.02 and abs(look[1] - math.cos(math.radians(35))) < 0.02 and abs(look[2] + math.sin(math.radians(35))) < 0.02, look
    assert len({h[1] for h in hashes} | {page.js("(() => { const c = document.getElementById('camcv2'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let h = 0; for (let k = 0; k < d.length; k += 64) h = (h * 31 + d[k]) >>> 0; return h })()")}) == 4, "the picture did not change"
    story("H6")
    page.pump(1.5)
    # H6: the wrist camera: offsets and tilt relative to the gripper. Tilt it 15 degrees further down
    hand0 = dimos.rpc("manipulationmodule", "door_status")["tip"]
    p0, q0 = camera_in_world(dimos, "wrist_camera_color_optical_frame")
    page.click('#dock .panel[data-id="cam0"] .mnt')
    assert page.js("document.querySelector('.menu.pop [data-field=parent]').value") == "gripper"
    before = {f: float(page.js(f"document.querySelector('.menu.pop [data-field={f}]').value")) for f in ("fwd", "left", "up", "tilt", "pan", "roll")}
    page.type('.menu.pop [data-field="tilt"]', str(before["tilt"] + 15))
    page.type('.menu.pop [data-field="up"]', str(before["up"] + 3))
    point(page, ".menu.pop", 3.0, "on the gripper: 3 cm higher, 15 degrees more tilt")
    page.click('.menu.pop [data-act="apply"]')
    page.wait_js("!tulip.ready", 20)
    cut_wait(page, "tulip.ready && tulip.live.images[0] > 3", 400, "the restart after the wrist mount change")
    page.pump(3.0)
    hand1 = dimos.rpc("manipulationmodule", "door_status")["tip"]
    assert math.dist(hand0["position"], hand1["position"]) < 0.005, "the arm did not start at the same pose"
    p1, q1 = camera_in_world(dimos, "wrist_camera_color_optical_frame")
    _, turned = rotation_between(q0, q1)
    assert abs(turned - 15) < 1.0, f"the wrist camera turned {turned:.1f} degrees, asked 15"
    assert abs(math.dist(p0, p1) - 0.03) < 0.004, f"the wrist camera moved {math.dist(p0, p1) * 100:.1f} cm, asked 3"
    point(page, scene_rect(page, "camera0") or "#mainbox", 3.0, "the wrist camera moved")
    point(page, '#dock .panel[data-id="cam0"]', 2.5, "its picture changed")
    drawn = page.js("(() => { const w = tulip.world(); return w.world.worldToLocal(w.views[0].rig.getWorldPosition(new THREE.Vector3())).toArray() })()")
    assert math.dist(drawn, p1) < 0.02, "the 3D view does not show the camera at its new place"
    stored = api("GET", f"projects/{project['id']}")["cameras"]
    assert stored[0]["mount"]["tilt"] == before["tilt"] + 15 and stored[2]["mount"]["fwd"] == 40
    story()
    # put the mounts back
    stored[0]["mount"].update(tilt=before["tilt"], up=before["up"])
    api("PUT", f"projects/{project['id']}", {"cameras": stored})


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_S5_same_bench_other_arm(page, dimos, arm):
    """The bench with another arm (none of them plugged in: H2), and a pass over the other stories."""
    name = {"b601": "Bench B601", "xarm7": "Bench xArm7", "openyam": "Bench OpenYAM"}[arm]
    story("S5")
    project = ensure(page, dimos, name, arm, [{"type": "oak"}])
    point(page, "#band-hw", 3.0, {"b601": "Seeed B601-DM", "xarm7": "UFACTORY xArm7", "openyam": "OpenYAM"}[arm])
    point(page, scene_rect(page, "arm") or "#mainbox", 2.5, "same bench, another arm")
    info = next(a for a in api("GET", "state")["arms"] if a["id"] == arm)
    results = {"arm": arm, "detected": info["found"]}
    # S1 / S2: simulation, the same table and objects
    assert page.js("document.getElementById('band-what').textContent") == "SIMULATION"
    assert "--simulation=mujoco" in dimos.active()["launch"]["output"].split("\n")[0]
    bodies = dimos.bodies()
    scene = api("GET", "scene")
    assert set(bodies) == {*scene["objects"], "bin"}, bodies.keys()
    assert math.dist(bodies["bin"][:2], scene["bin_centre"]) < 0.005
    for name_ in scene["objects"]:
        assert abs(bodies[name_][2]) < 0.02, f"{name_} is not on the table"
    # V1 / V2: live picture; the drawn arm is the joint state
    page.wait_js("tulip.live.images[0] > 5", 60)
    truth = dimos.joints()
    drawn = page.js("(() => { const w = tulip.world(), o = {}; for (const k in tulip.live.joints) { const a = w.arm, info = tulip.ctx.armOf(tulip.ctx.proj.arm); const n = k === info.gripper_joint && info.gripper_asset ? info.gripper_asset : a.joints[k] ? k : k.split('/').pop(); o[k] = a.joints[n] ? a.joints[n].q : null } return o })()")
    assert all(drawn[k] is not None and abs(drawn[k] - v) < 0.03 for k, v in truth.items()), f"drawn {drawn} vs joints {truth}"
    tip_door = dimos.rpc("manipulationmodule", "door_status")["tip"]["position"]
    tip_page = page.js("[tulip.live.tcp.x, tulip.live.tcp.y, tulip.live.tcp.z]")
    assert math.dist(tip_door, tip_page) < 0.01, f"the page's tip {tip_page} is not the planner's {tip_door}"
    page.shot(SCREENS / f"bench-{arm}.png")
    story("S5")
    # T1: keyboard jog, two axes and a rotation
    moves = {}
    for key, axis, sign in (("a", 1, 1), ("d", 1, -1), ("e", 2, -1), ("q", 2, 1)):
        t0 = page.js("tulip.live.tcp")
        page.key_hold(key, 2.2)     # the simulated B601 picks up speed slowly (0.2 rad/s joints): long enough for a centimetre from any pose
        page.pump(0.6)
        t1 = page.js("tulip.live.tcp")
        delta = [t1[k] - t0[k] for k in "xyz"]
        moves[key] = [round(v * 100, 2) for v in delta]
        assert delta[axis] * sign > 0.01 and abs(delta[axis]) > 1.2 * max(abs(v) for i, v in enumerate(delta) if i != axis), f"{arm} {key}: moved {moves[key]} cm"
    _, q0 = dimos.camera_pose()
    page.key_hold("a", 1.2, shift=True)
    page.pump(0.6)
    _, q1 = dimos.camera_pose()
    direction, angle = rotation_between(q0, q1)
    assert angle > 8 and direction[2] > 0.8, f"{arm} shift+a turned {angle:.1f} deg about {direction}"
    page.key_hold("d", 1.2, shift=True)
    results["jog_cm"] = moves
    # T2: the gripper closes and opens
    grip = info["gripper_joint"]
    opened = dimos.joints()[grip]
    page.key_hold("]", 0.1)
    page.pump(2.0)
    closed = dimos.joints()[grip]
    page.key_hold("[", 0.1)
    page.pump(2.0)
    assert abs(closed - opened) > 0.005 and abs(dimos.joints()[grip] - opened) < abs(closed - opened) * 0.3, f"{arm} gripper: open {opened}, closed {closed}, reopened {dimos.joints()[grip]}"
    # S4: E-STOP holds, Clear releases
    page.click("#stop")
    wait_until(lambda: dimos.hold()["estopped"], 5, "the e-stop")
    before = dimos.joints()
    page.key_hold("a", 1.0)
    assert max(abs(dimos.joints()[k] - before[k]) for k in before) < 0.01
    page.click("#stop")
    wait_until(lambda: not dimos.hold()["estopped"] and not dimos.hold()["on"], 6, "the e-stop to clear")
    # T3 / T5: the stock planner plans and executes for this arm (Go to Home through the Poses panel)
    home = dimos.rpc("manipulationmodule", "door_status")["presets"]["home"]["position"]
    page.key_hold("a", 1.5)
    page.pump(1.0)   # the jog task lets go of the arm 0.3 s after the last key
    page.click('#pose-list .prow2[data-pose="Home"] .btn')
    page.wait_js("tulip.poseGo && tulip.poseGo.name === 'Home' && !/planning|executing/.test(tulip.poseGo.state)", 40)
    results["planner"] = page.js("tulip.poseGo.state")
    assert results["planner"] == "sent", f"{arm}: the planner said {results['planner']}"
    def off_home():
        now = dimos.rpc("manipulationmodule", "door_status")["joints"]["position"]
        return max(abs(a - b) for a, b in zip(now, home))

    try:
        wait_until(lambda: off_home() < 0.03, 90, "the arm to reach home")
    except TimeoutError:
        raise AssertionError(f"{arm} did not reach home: {off_home():.3f} rad off, planner state {dimos.rpc('manipulationmodule', 'door_status')['state']}") from None
    # E1 / E2 / E7: an episode records and saves with every stream
    page.click("#rec")
    wait_until(lambda: dimos.rpc("episodes", "get_status")["state"] == "recording", 6, "recording")
    page.key_hold("a", 1.2)
    page.key_hold("]", 0.1)
    page.key_hold("d", 1.2)
    page.click("#rec-finish")
    page.wait_js("!document.getElementById('save').hidden && !document.getElementById('save-yes').disabled", 20)
    page.click("#save-yes")
    page.wait_js("document.getElementById('save').hidden", 60)
    saved = wait_until(lambda: api("GET", f"projects/{project['id']}/episodes")["episodes"], 10, "the episode")[-1]
    counts = {s["name"]: s["count"] for s in saved["streams"]}
    for stream in ("color_image", "depth_image", "coordinator_joint_state", "coordinator_joint_command", "ee_twist_command", "gripper_command", "tf"):
        assert counts.get(stream, 0) > 0, f"{arm}: no {stream} in the episode: {counts}"
    results["episode"] = {"duration": saved["duration"], "streams": len(saved["streams"]), "warnings": saved["warnings"]}
    (OUT / f"S5_{arm}.json").write_text(json.dumps(results, indent=1))


def canvas_hash(page, arm):
    return page.js(f"(() => {{ const c = document.querySelector('#arms .arm[data-arm={arm}] canvas'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let h = 0, n = 0; for (let i = 0; i < d.length; i += 4) {{ h = (h * 31 + d[i] + d[i + 1] * 3 + d[i + 3]) >>> 0; if (d[i + 3] > 0) n++ }} return [h, n] }})()")


def canvas_pixels(page, arm):
    return page.js(f"(() => {{ const c = document.querySelector('#arms .arm[data-arm={arm}] canvas'); return Array.from(c.getContext('2d').getImageData(0, 0, c.width, c.height).data.filter((v, i) => i % 4 === 3)) }})()")


def previews(page) -> dict:
    """The arm cards' models as drawn, by arm id."""
    return {key.split(":", 1)[1]: value for key, value in page.js("tulip.previews()").items() if key.startswith("arm:")}


def test_H3_arm_cards_show_the_model_and_sway_on_hover(page, dimos):
    """Each arm card draws the arm's own model with joints and reach; hovering one makes that model sway gently."""
    leave_to_setup(page, dimos)
    page.click("#tab-new")
    page.wait_js("[...document.querySelectorAll('#arms .arm .d')].every(d => /DOF/.test(d.textContent))", 30, "the arm models")
    arms = ("b601", "xarm7", "openyam")
    facts = page.js("Object.fromEntries([...document.querySelectorAll('#arms .arm')].map(a => [a.dataset.arm, a.querySelector('.d').textContent]))")
    assert facts["b601"].startswith("6 DOF") and facts["xarm7"].startswith("7 DOF") and facts["openyam"].startswith("6 DOF") and all("mm" in f for f in facts.values())
    for arm in arms:
        page.wait_js(f"(() => {{ const c = document.querySelector('#arms .arm[data-arm={arm}] canvas'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n > 2000 }})()", 20, f"the {arm} model to be drawn")
    page.mouse("mouseMoved", 5, 5)
    page.pump(1.0)
    point(page, "#arms", 2.5, "each arm's own model, joints and reach")
    # read from the models themselves (joint values and redraws), not from pixels: a GPU does not render two
    # identical frames to identical pixels
    rest = previews(page)
    assert all(len(rest[arm]["q"]) >= 6 for arm in arms), rest
    results = {}
    for arm in arms:
        still = canvas_pixels(page, arm)
        r = page.rect(f'#arms .arm[data-arm="{arm}"]')
        page.mouse("mouseMoved", r["x"] + r["w"] / 2, r["y"] + r["h"] / 3)
        poses, changed, swing = [], 0.0, 0.0
        for _ in range(6):
            page.pump(0.4)
            now = previews(page)
            poses.append(tuple(round(v, 4) for v in now[arm]["q"]))
            swing = max(swing, max(abs(a - b) for a, b in zip(now[arm]["q"], rest[arm]["q"])))
            pixels = canvas_pixels(page, arm)
            changed = max(changed, sum(1 for a, b in zip(still, pixels) if (a > 0) != (b > 0)) / max(1, sum(1 for a in still if a > 0)))
            # the other cards stay still: same joints, not drawn again
            for other in arms:
                if other != arm:
                    assert now[other]["q"] == rest[other]["q"] and now[other]["draws"] == rest[other]["draws"], f"{other} moved while {arm} was hovered"
        results[arm] = {"different_poses": len(set(poses)), "largest_joint_swing_rad": round(swing, 3), "silhouette_changed": round(changed, 3)}
        assert len(set(poses)) >= 4, f"{arm}: the model does not move while hovered"
        # a gentle sway: no joint goes further than a few degrees from rest
        assert 0.02 < swing <= 0.18, f"{arm}: joints swing {swing:.3f} rad from rest"
        assert changed > 0.001, f"{arm}: the picture on the card did not change"
        point(page, f'#arms .arm[data-arm="{arm}"]', 2.8, "hovered: this model sways", side="above")
        # and it goes back to rest when the pointer leaves
        page.mouse("mouseMoved", 5, 5)
        page.pump(0.8)
        after = previews(page)
        assert max(abs(a - b) for a, b in zip(after[arm]["q"], rest[arm]["q"])) < 1e-6, f"{arm} did not return to rest"
        rest = after
    (OUT / "H3_hover.json").write_text(json.dumps(results, indent=1))
    page.shot(SCREENS / "new-project.png")


#: how long a key is held for a few centimetres or about 15 degrees, per arm (the arms jog at different speeds)
H2_HOLD = {"b601": (2.2, 1.0), "xarm7": (0.9, 0.6), "openyam": (1.0, 0.6)}


def test_H2_every_arm_is_teleoperated_in_simulation(page, dimos):
    """Each arm the app offers, in its own project with a camera that is not plugged in, is teleoperated in
    simulation: left, right, up, down, then pitch, yaw and roll with Shift, with every camera live meanwhile."""
    state = api("GET", "state")
    found_cameras = {c["id"]: c["found"] for c in state["cameras"]}
    assert not found_cameras["d435i"], "the RealSense D435i is plugged in: pick another camera that is not"
    results = {}
    for arm in ("b601", "xarm7", "openyam"):
        story("H2")
        label = {"b601": "Seeed B601-DM", "xarm7": "UFACTORY xArm7", "openyam": "OpenYAM"}[arm]
        project = ensure(page, dimos, f"Teleop {label}", arm, [{"type": "oak"}, {"type": "d435i"}])
        page.wait_js("tulip.live.images[0] > 3 && tulip.live.images[1] > 3", 90, "both cameras live")
        assert "--simulation=mujoco" in dimos.active()["launch"]["output"].split("\n")[0]
        dimos.rpc("manipulationskills", "go_init")
        page.pump(1.5)
        point(page, "#band-hw", 3.0, label + (" (plugged in, here simulated)" if next(a for a in state["arms"] if a["id"] == arm)["found"] else " (not plugged in)"))
        point(page, '#dock .panel[data-id="cam1"]', 2.5, "a camera that is not plugged in")
        linear, angular = H2_HOLD[arm]
        out = {"moves_cm": {}, "turns_deg": {}}
        frames0 = page.js("tulip.live.images.slice(0, 2)")
        ts0 = [call("GET", f"gateways/dimos/active/streams/{name}/peek?timeout=5")["ts"] for name in ("color_image", "cam1_color_image")]
        wrist0 = page.js("(() => { const c = document.getElementById('camcv0'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let h = 0; for (let k = 0; k < d.length; k += 64) h = (h * 31 + d[k]) >>> 0; return h })()")
        wrist_changed = False
        for name, key, axis, sign in (("left", "a", 1, 1), ("right", "d", 1, -1), ("up", "q", 2, 1), ("down", "e", 2, -1)):
            before = dimos.rpc("manipulationmodule", "door_status")["tip"]["position"]
            point(page, f'#kpad .k[data-k="{key}"]', 0.8, name, side="right", keep=True)
            page.key_hold(key, linear)
            page.pump(0.7)
            unpoint(page)
            after = dimos.rpc("manipulationmodule", "door_status")["tip"]["position"]
            out["moves_cm"][name] = [round((after[i] - before[i]) * 100, 2) for i in range(3)]
            wrist_changed = wrist_changed or page.js("(() => { const c = document.getElementById('camcv0'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let h = 0; for (let k = 0; k < d.length; k += 64) h = (h * 31 + d[k]) >>> 0; return h })()") != wrist0
        point(page, '.k[data-k="shift"]', 2.0, "with Shift: rotate")
        for name, key, axis in (("pitch", "w", 1), ("yaw", "a", 2), ("roll", "q", 0)):
            _, q0 = dimos.camera_pose()
            point(page, f'#kpad .k[data-k="{key}"]', 0.8, "Shift + " + key.upper() + ": " + name, side="right", keep=True)
            page.key_hold(key, angular, shift=True)
            page.pump(0.6)
            unpoint(page)
            _, q1 = dimos.camera_pose()
            direction, angle = rotation_between(q0, q1)
            out["turns_deg"][name] = {"deg": round(angle, 1), "about": [round(v, 2) for v in direction]}
            back = {"w": "s", "a": "d", "q": "e"}[key]
            page.key_hold(back, angular, shift=True)   # and back
            page.pump(0.5)
        point(page, scene_rect(page, "arm") or "#mainbox", 2.2, "it moved and turned")
        frames1 = page.js("tulip.live.images.slice(0, 2)")
        ts1 = [call("GET", f"gateways/dimos/active/streams/{name}/peek?timeout=5")["ts"] for name in ("color_image", "cam1_color_image")]
        out["new_pictures_in_page"] = [frames1[i] - frames0[i] for i in range(2)]
        out["camera_streams_advanced_s"] = [round(ts1[i] - ts0[i], 1) for i in range(2)]
        out["wrist_picture_changed"] = wrist_changed
        results[arm] = out
        (OUT / "H2_teleop.json").write_text(json.dumps(results, indent=1))
        problems = []
        for name, axis, sign in (("left", 1, 1), ("right", 1, -1), ("up", 2, 1), ("down", 2, -1)):
            if out["moves_cm"][name][axis] * sign < 0.5:
                problems.append(f"{name}: moved {out['moves_cm'][name]} cm")
        for name, axis in (("pitch", 1), ("yaw", 2), ("roll", 0)):
            turn = out["turns_deg"][name]
            if turn["deg"] < 4 or abs(turn["about"][axis]) < 0.7:
                problems.append(f"{name}: turned {turn['deg']} degrees about {turn['about']}")
        if min(out["camera_streams_advanced_s"]) <= 1 or min(out["new_pictures_in_page"]) < 3 or not wrist_changed:
            problems.append(f"cameras not live: {out['camera_streams_advanced_s']} s, {out['new_pictures_in_page']} pictures, wrist changed {wrist_changed}")
        assert not problems, f"{label}: " + "; ".join(problems)
    story()
