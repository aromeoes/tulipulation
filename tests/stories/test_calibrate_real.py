"""Calibrating the wrist camera on the real arm, on a stand-in (no DimOS, no arm, no camera): the page's own code,
with the running modules' answers put into the stand-in server. What it checks is the real-mode step:

- the dialog sits at the side and leaves the page in view; it has its own E-STOP; the target is the printed
  chessboard (9 x 6 inner corners, 24 mm squares by default) with a line on how to measure it, and a measurement
  typed there is kept with the project;
- First look moves nothing: until the whole board is seen it says what to do, and asks nothing of the planner;
- once seen, the views are chosen around the board's measured place (each with the whole board in the picture),
  and each press of Next view is one planner move (plan, then execute), never more;
- Stop cancels the move at once and Next view goes on from there;
- the result says pass or fail with its reason; Use is offered on a pass only; using it stores the calibration
  with the project as the real one and says to put the arm at rest, close and open the project: nothing relaunches.
"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from test_home import SHOTS as HOME_SHOTS, arrive, chrome, stand, stand_api  # noqa: F401  (fixtures)

SHOTS = HOME_SHOTS.parent / "calibration-real"
NAMES = [f"arm/joint{k}" for k in range(1, 7)]
HERE = [0.0, -0.62, -1.20, 1.33, 0.0, 0.0]       # the B601 at its Home pose, where the person put it for the first look
REAL_MODULES = [
    {"id": "controlcoordinator", "class": "DamiaoTwistCoordinator", "rpcs": [{"name": "set_estop"}, {"name": "task_invoke"}]},
    {"id": "b601dmconnection", "class": "B601DMConnection", "rpcs": [{"name": "motor_temperatures"}]},
    {"id": "manipulationmodule", "class": "PlannerDoor", "rpcs": [{"name": n} for n in ("plan_to_joints", "door_status", "door_plan_joints", "door_execute", "door_cancel", "door_gripper_cap")]},
    {"id": "handeyecalibration", "class": "HandEyeCalibration", "rpcs": [{"name": n} for n in ("calibration_capture", "calibration_look", "calibration_reset", "calibration_solve")]},
    {"id": "oakcamera", "class": "OakCamera", "rpcs": [{"name": "oak_status"}]},
    {"id": "taughtgrasps", "class": "TaughtGrasps", "rpcs": [{"name": "teach_now"}]},
    {"id": "cameraposes", "class": "CameraPoses", "rpcs": [{"name": "camera_poses"}]},
]
INTRINSICS = {"fx": 1030.0, "fy": 1030.0, "cx": 641.0, "cy": 362.0, "width": 1280, "height": 720}


def status(q, state="IDLE") -> dict:
    return {"state": state, "error": None, "has_plan": False, "speed": 1.0, "groups": ["arm"], "joints": {"name": NAMES, "position": list(q)},
            "presets": {"home": {"name": NAMES, "position": HERE}}, "tip": None}


def matrix(rotation, translation) -> np.ndarray:
    out = np.eye(4)
    out[:3, :3] = rotation.as_matrix()
    out[:3, 3] = translation
    return out


def the_look(hand_T_camera: np.ndarray) -> dict:
    """What the module answers when the board lies on the table in front of the arm (its frame's z into the table)."""
    from tulipulation import hand_eye

    world_T_board = matrix(Rotation.from_euler("x", 180, degrees=True), [0.20, 0.10, 0.0])
    world_T_hand = np.eye(4)   # only the board's place in the world matters for the views: world <- hand <- camera <- board
    camera_T_board = np.linalg.inv(hand_T_camera) @ np.linalg.inv(world_T_hand) @ world_T_board
    return {"ok": True, "target": {"type": "chessboard", "inner": [9, 6], "square_m": 0.024}, "seen": "9 x 6", "distance_m": 0.36,
            "camera_T_target": camera_T_board.tolist(), "world_T_hand": world_T_hand.tolist(),
            "outline": hand_eye.board_outline((9, 6), 0.024).tolist(), "intrinsics": INTRINSICS}


@pytest.fixture(scope="module")
def calib_page(chrome, stand):
    from tulipulation import mounts

    made = stand.projects(1)        # a B601 with the OAK on its gripper
    stand.modules(REAL_MODULES)
    translation, rotation = mounts.optical_in_hand("b601", mounts.default_mount("b601", 0))
    stand.rpc("cameraposes", "camera_poses", [{"frame": "wrist_camera_color_optical_frame", "parent": "tcp", "translation_xyz": translation, "rotation_xyzw": rotation}])
    stand.rpc("manipulationmodule", "door_status", status(HERE))
    stand.rpc("manipulationmodule", "door_gripper_cap", 0.93)
    stand.rpc("oakcamera", "oak_status", {"device": "OAK-D-S2", "usb": "HIGH", "colour": 100, "depth": 30, "error": None})
    stand.rpc("handeyecalibration", "calibration_reset", {"ok": True, "samples": 0})
    stand.says(running=made[0]["id"], mode="real", since_s=60)
    page = arrive(chrome, stand)
    page.click("#hrun-open")
    page.wait_js("tulip.ready && tulip.real === 'real' && !!tulip.mods().calibration && !!tulip.planner && !!tulip.planner.ghost()", 40, "the real project with its calibration module")
    page.project = made[0]
    page.hand_T_camera = matrix(Rotation.from_quat(rotation), translation)
    yield page


def log(page) -> list[str]:
    return page.js("[...document.querySelectorAll('#calib-log div')].map(d => d.textContent)")


def moves(stand) -> list[str]:
    return [c["name"] for c in stand.calls() if c["module"] == "manipulationmodule" and c["name"] in ("door_plan_joints", "door_execute", "door_cancel")]


def test_the_real_calibration_step_from_first_look_to_use(calib_page, stand):
    page = calib_page
    # the camera's badge can be pressed on the real arm, and opens the step at the side; the top bar's E-STOP stays
    # in reach (the step has none of its own since 2026-11-26)
    badge = page.js("(() => { const b = document.getElementById('calb0'); return {text: b.textContent, disabled: b.disabled, hidden: b.hidden} })()")
    assert badge == {"text": "Not calibrated", "disabled": False, "hidden": False}, badge
    page.click("#calb0")
    page.wait_js("!document.getElementById('calib').hidden", 5, "the calibration step")
    seen = page.js("""(() => { const $ = id => document.getElementById(id); return {side: $('calib').classList.contains('side'), estop: !$('stop').hidden && !$('calib-estop'),
        target: $('calib-t-type').value, a: $('calib-t-a').value, b: $('calib-t-b').value, sq: $('calib-t-sq').value, how: $('calib-t-board').textContent,
        go: $('calib-go').textContent, say: $('calib-say').textContent} })()""")
    assert seen["side"] and seen["estop"] and seen["target"] == "chessboard" and (seen["a"], seen["b"], seen["sq"]) == ("9", "6", "24.0"), seen
    assert "divide by their count" in seen["how"] and seen["go"] == "First look" and "nothing moves until the board is found" in seen["say"], seen
    page.shot(SHOTS / "open.png")

    # one view per press (the step's "One by one"): what this check follows press by press. The default since
    # 2026-11-27 is "Automatic" (the views visited by themselves), which this check does not cover.
    page.js("(() => { const v = document.getElementById('calib-t-steps'); v.value = 'manual'; v.dispatchEvent(new Event('change')); })()")

    # a measurement typed in is the project's from now on
    page.js("(() => { const i = document.getElementById('calib-t-sq'); i.value = '24.5'; i.dispatchEvent(new Event('input')) })()")

    # First look with the board not wholly in view: it says so and asks nothing of the planner
    stand.calls()
    stand.rpc("handeyecalibration", "calibration_look", {"ok": False, "message": "The whole chessboard is not in view: not all of its 9 x 6 inner corners were found"})
    before = len(moves(stand))
    page.click("#calib-go")
    page.wait_js("[...document.querySelectorAll('#calib-log div')].some(d => /Move the arm/.test(d.textContent))", 10, "the first look's answer")
    assert len(moves(stand)) == before, "the first look moved the arm"
    assert page.js("document.getElementById('calib-go').textContent") == "First look"
    stored = stand_api(stand, "GET", f"projects/{page.project['id']}")
    assert stored.get("calibration_target") == {"type": "chessboard", "inner": [9, 6], "square_m": 0.0245}, stored.get("calibration_target")
    page.shot(SHOTS / "not-in-view.png")

    # the board in view: the views are chosen around it, each with the whole board in the picture
    page.js("(() => { const i = document.getElementById('calib-t-sq'); i.value = '24'; })()")
    stand.rpc("handeyecalibration", "calibration_look", the_look(page.hand_T_camera))
    stand.rpc("handeyecalibration", "calibration_capture", results=[{"ok": True, "samples": n, "needed": max(0, 6 - n), "tag": "9 x 6", "distance_m": 0.36} for n in range(1, 12)])
    page.click("#calib-go")
    page.wait_js("/^Next view \\(1 of \\d+\\)$/.test(document.getElementById('calib-go').textContent)", 20, "the views around the board")
    chosen = page.js("tulip.calibrate.state.views.map(v => v.q)")
    assert 4 <= len(chosen) <= 12, f"{len(chosen)} views"
    assert len(moves(stand)) == before, "choosing the views moved the arm"
    captured = [c for c in stand.calls() if c["name"] == "calibration_capture"]
    assert captured and captured[-1]["args"][1] == {"type": "chessboard", "inner": [9, 6], "square_m": 0.024}, captured[-1:]
    # every chosen view keeps the whole board inside the picture, as the page's own model of the arm puts the camera
    inside = page.js("""(() => { const C = tulip.calibrate, s = C.state, G = tulip.planner.ghost(), W = tulip.world(), T = tulip.ctx.T;
        const test = C.boardTest(s.look, s.board), hc = new T.Matrix4().compose(new T.Vector3(...%s), new T.Quaternion(...%s), new T.Vector3(1, 1, 1));
        return s.views.map(v => { v.q.forEach((x, j) => G.ghost.setQ(G.ghost.joints['arm/joint' + (j + 1)] ? 'arm/joint' + (j + 1) : 'joint' + (j + 1), x)); G.ghost.root.updateMatrixWorld(true);
          const m = new T.Matrix4().copy(W.world.matrixWorld).invert().multiply(G.gtcp.matrixWorld).multiply(hc); const height = new T.Vector3().setFromMatrixPosition(m).z;
          return {inside: test.inside(m.clone().invert()), height: height, down: -m.elements[10]}; }); })()""" % (json.dumps(list(page.hand_T_camera[:3, 3])), json.dumps(list(Rotation.from_matrix(page.hand_T_camera[:3, :3]).as_quat()))))
    assert all(v["inside"] and v["height"] >= 0.18 and v["down"] >= 0.45 for v in inside), inside
    page.shot(SHOTS / "first-look.png")

    # one press, one planner move: plan, execute; then the capture
    for k in range(2):
        stand.rpc("manipulationmodule", "door_plan_joints", {"ok": True})
        stand.rpc("manipulationmodule", "door_execute", {"ok": True})
        stand.rpc("manipulationmodule", "door_status", results=[status(HERE, "EXECUTING"), status(chosen[k])])
        n = len(moves(stand))
        page.click("#calib-go")
        page.wait_js(f"/^Next view \\({k + 2} of /.test(document.getElementById('calib-go').textContent) && !document.getElementById('calib-go').disabled", 20, f"view {k + 1}")
        assert moves(stand)[n:] == ["door_plan_joints", "door_execute"], moves(stand)[n:]
    assert log(page)[-1].startswith("View 2: board seen"), log(page)
    page.shot(SHOTS / "next-view.png")

    # Stop during a move: the planner is told at once, and Next view goes on from the next one
    stand.rpc("manipulationmodule", "door_status", status(HERE, "EXECUTING"))
    stand.rpc("manipulationmodule", "door_cancel", {"ok": True})
    page.click("#calib-go")
    page.wait_js("!document.getElementById('calib-stop').hidden", 5, "Stop during the move")
    page.shot(SHOTS / "moving.png")
    page.click("#calib-stop")
    page.wait_js("document.getElementById('calib-stop').hidden && /^Next view \\(4 of /.test(document.getElementById('calib-go').textContent)", 5, "the step after Stop")
    assert moves(stand)[-1] == "door_cancel" and "Stopped" in log(page)[-1], (moves(stand)[-3:], log(page)[-2:])

    # three views more: six in all with the first look; then Solve with them
    for k in (3, 4, 5):
        stand.rpc("manipulationmodule", "door_status", results=[status(HERE, "EXECUTING"), status(chosen[k])])
        page.click("#calib-go")
        page.wait_js(f"/^Next view \\({k + 2} of /.test(document.getElementById('calib-go').textContent) && !document.getElementById('calib-go').disabled", 20, f"view {k + 1}")
    assert page.js("!document.getElementById('calib-solve').hidden && document.getElementById('calib-solve').textContent") == "Solve with 6 views"

    # a fail says why and offers no Use
    stand.rpc("handeyecalibration", "calibration_solve", {"ok": True, "pass": False, "why": "The views disagree on where the target is by 8.2 mm (more than 5): check the measured square size, that the board lies flat and did not move.",
                                                          "mount": None, "parent": "tcp", "samples": 6, "dropped": 0, "reprojection_px": 1.1, "error_mm": 8.2, "translation_xyz": [0.03, -0.06, 0.02], "rotation_xyzw": [0, 0, 0, 1], "tag_world": [0.2, 0.1, 0.0]})
    page.click("#calib-solve")
    page.wait_js("!document.getElementById('calib-verdict').hidden", 10, "the verdict")
    verdict = page.js("({text: document.getElementById('calib-verdict').textContent, cls: document.getElementById('calib-verdict').className, use: document.getElementById('calib-use').hidden})")
    assert verdict["text"].startswith("Fails: The views disagree") and "fail" in verdict["cls"] and verdict["use"], verdict
    page.shot(SHOTS / "fails.png")
    # a fail can be used knowingly: "Use anyway" beside the verdict (not the default button), stored marked rough
    rough = page.js("({btn: !document.getElementById('calib-rough').hidden, cls: document.getElementById('calib-rough').className, say: document.getElementById('calib-rough-say').textContent})")
    assert rough["btn"] and "pri" not in rough["cls"] and rough["say"] == "Rough: the views disagree by 8 mm; picks may miss by about that much.", rough
    page.click("#calib-rough")
    page.wait_js("!document.getElementById('calib-saved').hidden", 10, "the rough calibration saved")
    stored = stand_api(stand, "GET", f"projects/{page.project['id']}")["cameras"][0].get("calibration_real") or {}
    assert stored.get("rough") and stored.get("pass") is False and stored.get("error_mm") == 8.2 and stored.get("samples") == 6, stored
    page.pump(0.6)
    badge = page.js("({text: document.getElementById('calb0').textContent, title: document.getElementById('calb0').title})")
    assert badge["text"] == "Roughly calibrated" and "disagreed by 8.2 mm" in badge["title"], badge
    page.shot(SHOTS / "rough.png")

    # again from the first look, to a pass: Use stores it as the real calibration and says what to do; nothing relaunches
    page.click("#calib-no")
    page.click("#calb0")
    stand.rpc("handeyecalibration", "calibration_capture", results=[{"ok": True, "samples": n, "needed": max(0, 6 - n), "tag": "9 x 6", "distance_m": 0.36} for n in range(1, 12)])
    page.click("#calib-go")
    page.wait_js("/^Next view \\(1 of /.test(document.getElementById('calib-go').textContent)", 20, "the views again")
    chosen = page.js("tulip.calibrate.state.views.map(v => v.q)")
    for k in range(5):
        stand.rpc("manipulationmodule", "door_status", results=[status(HERE, "EXECUTING"), status(chosen[k])])
        page.click("#calib-go")
        page.wait_js(f"/^Next view \\({k + 2} of /.test(document.getElementById('calib-go').textContent) && !document.getElementById('calib-go').disabled", 20, f"view {k + 1} again")
    stand.rpc("handeyecalibration", "calibration_solve", {"ok": True, "pass": True, "why": "The views agree within 1.4 mm and the corners land within 0.6 px.",
                                                          "mount": {"fwd": -3.1, "left": 6.0, "up": 2.2, "tilt": 14.0, "pan": 8.0, "roll": 2.0}, "parent": "tcp", "samples": 6, "dropped": 0, "reprojection_px": 0.6, "error_mm": 1.4,
                                                          "translation_xyz": [0.032, -0.061, 0.018], "rotation_xyzw": [0.05, -0.1, 0.7, 0.7], "tag_world": [0.2, 0.1, 0.0]})
    stand.acts(clear=True)
    page.click("#calib-solve")
    page.wait_js("!document.getElementById('calib-use').hidden", 10, "Use on a pass")
    assert page.js("document.getElementById('calib-verdict').textContent").startswith("Passes: The views agree within 1.4 mm")
    page.shot(SHOTS / "passes.png")
    page.click("#calib-use")
    page.wait_js("!document.getElementById('calib-saved').hidden", 10, "the saved note")
    saved = page.js("document.getElementById('calib-saved').textContent")
    assert "put the arm at rest, Close project and open it again" in saved, saved
    stored = stand_api(stand, "GET", f"projects/{page.project['id']}")["cameras"][0]
    real = stored.get("calibration_real") or {}
    assert real.get("ok") and real.get("pass") and real.get("parent") == "tcp" and real.get("error_mm") == 1.4 and real.get("target", {}).get("type") == "chessboard", stored
    assert not stored.get("calibration"), "the real calibration was stored as the simulated one"
    assert not [a for a in stand.acts() if "launcher" in a["path"] or a["path"].endswith("/stop")], stand.acts()
    page.pump(0.6)
    assert page.js("document.getElementById('calb0').textContent") == "Calibrated"
    page.shot(SHOTS / "saved.png")


def temps(hottest: int) -> dict:
    motors = [{"motor": f"joint{k}", "joint": f"joint{k}", "mos_c": 35 + k, "rotor_c": 33 + k} for k in range(1, 7)]
    motors.append({"motor": "gripper_motor", "joint": "gripper", "mos_c": hottest, "rotor_c": hottest - 4, "position_rad": 6.1, "velocity_rad_s": 0.0, "torque_nm": 0.45 if hottest > 60 else 0.02})
    return {"ok": True, "motors": motors}


@pytest.mark.parametrize("hottest, colour", [(48, ""), (66, "warm"), (79, "hot")])
def test_the_teleop_panel_shows_the_hottest_motor(calib_page, stand, hottest, colour):
    """The real arm's motor temperatures (b601_connection.py), read every 2 s: the hottest motor in a line of the
    Teleop panel, every motor in its tooltip, amber above 60 and red above 75 degrees C (our thresholds)."""
    page = calib_page
    stand.rpc("b601dmconnection", "motor_temperatures", temps(hottest))
    page.wait_js(f"document.getElementById('motor-temps').textContent === 'Hottest motor: gripper {hottest} °C'", 8, "the temperature line")
    line = page.js("({cls: document.getElementById('motor-temps').className, title: document.getElementById('motor-temps').title, hidden: document.getElementById('motor-temps').hidden})")
    assert not line["hidden"] and line["cls"] == ("mtemp " + colour).strip(), line
    assert "joint4: MOSFET 39 °C, rotor 37 °C" in line["title"] and "thresholds chosen by Tulipulation" in line["title"], line
    stalled = "Gripper torque 0.45 N·m while still: pressing on something (or against a stop)"
    assert (stalled in line["title"]) == (hottest > 60), line["title"]
    if colour == "hot":
        page.shot(SHOTS / "motor-temps-hot.png")


def test_the_perception_row_teaches_a_grasp_and_shows_it(calib_page, stand):
    """The Perception panel's row: Teach (from the arm's pose, taught_grasp.TaughtGrasps.teach_now) and, once there is
    one, "taught grasp: 70°, from the arm" under the thing's name; a refusal says why."""
    page = calib_page
    page.js("(() => { const p = tulip.ctx.proj; p.perception = Object.assign({}, p.perception, {look_for: {real: ['cup', 'red box']}}); p.taught_grasps = {}; tulip.perception.render(); })()")
    page.wait_js("document.querySelectorAll('#perc-list .prw [data-act=teach]').length === 2", 5, "a Teach button on each row")
    stand.rpc("taughtgrasps", "teach_now", {"ok": False, "why": "The gripper's tip is 14 cm from the cup's centre (at most 6 cm): put the fingers around it first."})
    stand.calls()
    assert page.js("(() => { const b = document.querySelector('#perc-list .prw[data-word=\\'cup\\'] [data-act=teach]'); b.click(); return b.textContent })()") == "Teaching…"
    page.pump(0.8)
    asked = [c for c in stand.calls() if c["name"] == "teach_now"]
    assert asked and asked[-1]["args"] == ["cup"], asked
    assert page.js("!document.querySelector('#perc-list .prw[data-word=\\'cup\\'] .ptaught')"), "a refused teach showed a taught grasp"
    taught = {"tilt_deg": 69.8, "heading_deg": -0.43, "roll_deg": 0.4, "offset_m": [0.004, -0.003, -0.002], "from": "arm", "taught_at": 1795540000}
    stand.rpc("taughtgrasps", "teach_now", {"ok": True, "thing": "cup", "taught": taught, "says": "taught grasp: 70 degrees, from the arm"})
    page.js("(() => { document.querySelector('#perc-list .prw[data-word=\\'cup\\'] [data-act=teach]').click(); return 1 })()")   # the panel may be closed in this layout
    page.wait_js("!!document.querySelector('#perc-list .prw[data-word=\\'cup\\'] .ptaught')", 5, "the taught line")
    line = page.js("({text: document.querySelector('#perc-list .prw[data-word=\\'cup\\'] .ptaught').textContent, title: document.querySelector('#perc-list .prw[data-word=\\'cup\\'] .ptaught').title})")
    assert line["text"] == "taught grasp: 70°, from the arm" and "70° from vertical" in line["title"] and "tries it first" in line["title"], line


def test_on_the_real_arm_open_means_the_planner_s_cap(calib_page, stand):
    """The gripper keys open to the planner's cap (door_gripper_cap), with the reason in the [ key's tooltip."""
    page = calib_page
    page.wait_js("tulip.gripCap() === 0.93", 10, "the cap read from the planner")
    title = page.js("document.querySelector('.k[data-k=\\'[\\']').title")
    assert title == "Opens to 93 %: fully open would press against the stop and heat the motor", title


# last: it leaves the page in E-STOP, where nothing can be taught or moved.
# The step has no E-STOP of its own (the owner's call, 2026-11-26): on the real arm it opens at the side and lets the
# page through, so the top bar's E-STOP is pressed with the step open.
def test_the_page_s_e_stop_is_in_reach_with_the_step_open(calib_page, stand):
    page = calib_page
    page.click("#calib-no") if page.js("!document.getElementById('calib').hidden") else None
    page.click("#calb0")
    assert page.js("!document.getElementById('calib').hidden && !document.getElementById('calib-estop')")
    stand.rpc("controlcoordinator", "set_estop", {"ok": True})
    stand.calls()
    page.click("#stop")
    page.pump(0.5)
    asked = [c for c in stand.calls() if c["module"] == "controlcoordinator" and c["name"] == "set_estop"]
    assert asked and asked[-1]["args"] == [True], asked
