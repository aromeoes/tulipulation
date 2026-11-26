"""The lens step of a USB camera's calibration, offline: the arm still, the chessboard moved by hand under the camera.
Each look finds the whole board or not; a board held still in a new spot of the picture is kept as a shot; from
about 15 shots the lens is measured, and from then on every look of the run uses it. Then the round of the arm is
planned in two stages: a few small moves give a first place of the camera on the hand.

The pictures are drawn: a 10 x 7 squares board warped into a 1280 x 720 picture through a known lens."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import threading
import types

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-lens-step-"))

cv2 = pytest.importorskip("cv2")
from scipy.spatial.transform import Rotation  # noqa: E402

from tulipulation import hand_eye  # noqa: E402
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat  # noqa: E402

SIZE = (1280, 720)
K = np.array([[600.0, 0.0, 642.0], [0.0, 598.0, 358.0], [0.0, 0.0, 1.0]])
DIST = np.array([-0.18, 0.05, 0.0, 0.0, 0.0])
INNER, SQUARE = (9, 6), 0.024
TARGET = {"type": "chessboard", "inner": list(INNER), "square_m": SQUARE}


def picture(rvec, tvec) -> np.ndarray:
    """The board (10 x 7 squares with a white margin) seen through K and DIST from (rvec, tvec): its inner corners
    are where `board_points` says, so a found board's corners can be checked against the projection."""
    cell = 40
    cols, rows = INNER[0] + 1, INNER[1] + 1
    margin = cell
    board = np.full((rows * cell + 2 * margin, cols * cell + 2 * margin), 255, np.uint8)
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                board[margin + r * cell: margin + (r + 1) * cell, margin + c * cell: margin + (c + 1) * cell] = 0
    # board pixels -> board metres (origin at the first inner corner, as board_points), then project with distortion
    h, w = board.shape
    ys, xs = np.mgrid[0:h, 0:w]
    metres = np.stack([(xs - margin - cell) / cell * SQUARE, (ys - margin - cell) / cell * SQUARE, np.zeros_like(xs, dtype=float)], axis=-1).reshape(-1, 3)
    projected, _ = cv2.projectPoints(metres.astype(np.float64), rvec, tvec, K, DIST)
    projected = projected.reshape(h, w, 2).astype(np.float32)
    out = np.full((SIZE[1], SIZE[0]), 200, np.uint8)
    # splat by inverse map: for every picture pixel, the nearest board pixel (good enough for a sharp board)
    grid_x = np.full((SIZE[1], SIZE[0]), -1, np.float32)
    grid_y = np.full((SIZE[1], SIZE[0]), -1, np.float32)
    px = np.clip(np.round(projected[..., 0]).astype(int), 0, SIZE[0] - 1)
    py = np.clip(np.round(projected[..., 1]).astype(int), 0, SIZE[1] - 1)
    inside = (projected[..., 0] >= 0) & (projected[..., 0] < SIZE[0]) & (projected[..., 1] >= 0) & (projected[..., 1] < SIZE[1])
    grid_x[py[inside], px[inside]] = xs[inside]
    grid_y[py[inside], px[inside]] = ys[inside]
    filled = cv2.remap(board, grid_x, grid_y, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=200)
    mask = grid_x >= 0
    mask = cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    filled = cv2.inpaint(filled, (~(grid_x >= 0) & mask).astype(np.uint8), 2, cv2.INPAINT_TELEA)
    out[mask] = filled[mask]
    return cv2.GaussianBlur(out, (3, 3), 0.6)


def pose(x, y, z, tilt_x=0.0, tilt_y=0.0, spin=0.0):
    rotation = Rotation.from_euler("xyz", [180.0 + tilt_x, tilt_y, spin], degrees=True)
    rvec = rotation.as_rotvec()
    centre = np.array([4 * SQUARE, 2.5 * SQUARE, 0.0])
    tvec = np.array([x, y, z]) - rotation.apply(centre)
    return rvec, tvec


def as_image(gray: np.ndarray) -> Image:
    return Image.from_numpy(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), format=ImageFormat.BGR, frame_id="wrist/camera_optical")


def module():
    """The calibration module's state without a run (the lens step's methods use only these)."""
    config = types.SimpleNamespace(**{**hand_eye.HandEyeCalibrationConfig().model_dump(), "estimate_lens": True})
    fake = types.SimpleNamespace(config=config, _lock=threading.Lock(), _images={}, _infos={}, _lens_shots={}, _lens_prev={}, _lens_last_shot={},
                                 _lens_size={}, _lens={}, _last_size=(0, 0), _samples={}, _views={})
    return fake


def look(fake, gray):
    fake._images[0] = as_image(gray)
    return hand_eye.HandEyeCalibration.lens_view(fake, 0, TARGET)


SPOTS = [pose(0.0, 0.0, 0.40), pose(-0.12, -0.06, 0.42, 15, 0), pose(0.12, -0.06, 0.42, 0, 15), pose(-0.12, 0.07, 0.40, -15, 0), pose(0.12, 0.07, 0.40, 0, -15),
         pose(0.0, -0.08, 0.36, 20, 10), pose(0.0, 0.08, 0.36, -20, -10), pose(-0.16, 0.0, 0.45, 10, 20), pose(0.16, 0.0, 0.45, -10, -20), pose(0.0, 0.0, 0.30, 25, 0, 30),
         pose(-0.08, 0.04, 0.33, 0, 25, -20), pose(0.08, -0.04, 0.33, 0, -25, 20), pose(0.05, 0.09, 0.38, 18, 18), pose(-0.05, -0.09, 0.38, -18, -18), pose(0.0, 0.0, 0.50, 0, 0, 45)]


def test_a_still_board_in_a_new_spot_is_a_shot_and_the_same_spot_is_not_taken_twice():
    fake = module()
    first = picture(*SPOTS[0])
    a = look(fake, first)
    assert a["ok"] and a["found"] and a["state"] == "moving" and a["shots"] == 0, {k: v for k, v in a.items() if k != "picture"}
    b = look(fake, first)   # held still: a shot
    assert b["took"] and b["state"] == "shot" and b["shots"] == 1 and b["picture"].startswith("data:image/jpeg;base64,")
    fake._lens_last_shot[0] = 0.0
    c = look(fake, first)   # still, but the same spot: not again
    assert not c["took"] and c["state"] == "seen before" and c["shots"] == 1
    moved = picture(*SPOTS[1])
    d = look(fake, moved)   # moved: not still
    assert d["found"] and d["state"] == "moving" and not d["took"]
    fake._lens_last_shot[0] = 0.0
    e = look(fake, moved)
    assert e["took"] and e["shots"] == 2 and e["coverage"] > c["coverage"]
    blank = np.full((SIZE[1], SIZE[0]), 200, np.uint8)
    f = look(fake, blank)
    assert f["ok"] and not f["found"] and f["state"] == "none" and f["shots"] == 2


def test_the_lens_is_measured_from_the_shots_and_then_used_for_every_look():
    fake = module()
    for spot in SPOTS:
        gray = picture(*spot)
        look(fake, gray)
        fake._lens_last_shot[0] = 0.0
        look(fake, gray)
    status = hand_eye.HandEyeCalibration.lens_status(fake, 0)
    assert status["needed"] and status["shots"] >= hand_eye.LENS_MIN_SAMPLES and status["measured"] is None, status
    solved = hand_eye.HandEyeCalibration.lens_solve(fake, 0)
    assert solved["ok"] and solved["pass"], solved
    assert solved["lens"]["fx"] == pytest.approx(600.0, rel=0.03) and solved["lens"]["cx"] == pytest.approx(642.0, abs=15), solved["lens"]
    assert 0 in fake._lens and hand_eye.HandEyeCalibration.lens_status(fake, 0)["measured"]["fx"] == solved["lens"]["fx"]
    # starting over drops the shots and the measured lens
    hand_eye.HandEyeCalibration.lens_reset(fake, 0)
    assert 0 not in fake._lens and hand_eye.HandEyeCalibration.lens_status(fake, 0)["shots"] == 0


def test_too_few_shots_say_how_many_are_needed():
    fake = module()
    gray = picture(*SPOTS[0])
    look(fake, gray)
    look(fake, gray)
    solved = hand_eye.HandEyeCalibration.lens_solve(fake, 0)
    assert solved["ok"] is False and str(hand_eye.LENS_MIN_SAMPLES) in solved["why"]


def test_with_the_lens_measured_the_round_s_solve_keeps_it_and_needs_six_views():
    from test_usb_camera_calibration import HAND_T_CAMERA, TRUE_DIST, TRUE_K, made_up_views

    samples, views = made_up_views(8, noise_px=0.1)
    # the views as the module keeps them once the lens is measured: board poses solved with the right lens
    again = [(hand, hand_eye.board_pose(np.asarray(v[0]), np.asarray(v[3]), TRUE_K, TRUE_DIST)[0]) for (hand, _), v in zip(samples, views)]
    fake = module()
    fake._samples[0] = again
    fake._views[0] = [(v[0], TRUE_K, TRUE_DIST, v[3]) for v in views]
    fake._lens[0] = {"public": {"fx": 930.0, "fy": 928.0, "cx": 652.0, "cy": 351.0, "distortion": list(TRUE_DIST), "width": 1280, "height": 720, "rms_px": 0.3, "model": "plumb_bob"}, "matrix": TRUE_K, "dist": TRUE_DIST}
    result = hand_eye.HandEyeCalibration.calibration_solve(fake, 0)
    assert result["ok"] and result["pass"] and result["lens"]["fx"] == 930.0, result
    assert np.linalg.norm(np.array(result["translation_xyz"]) - HAND_T_CAMERA[:3, 3]) < 0.003


def test_a_few_small_moves_give_a_first_place_on_the_hand_good_enough_to_plan_with():
    """Stage one of the round: the start view and four small wrist moves (about 15 degrees), solved in closed form."""
    from test_usb_camera_calibration import HAND_T_CAMERA, WORLD_T_BOARD, look_at

    points = hand_eye.board_points(INNER, SQUARE)
    centre = (WORLD_T_BOARD @ np.append(points.mean(axis=0), 1.0))[:3]
    start = look_at(centre + np.array([-0.05, 0.0, 0.38]), centre, 0.0)
    samples = []
    for turn in ([0, 0, 0], [12, 0, 0], [-12, 0, 0], [0, 12, 25], [0, -12, -25]):
        world_T_camera = start.copy()
        world_T_camera[:3, :3] = start[:3, :3] @ Rotation.from_euler("xyz", turn, degrees=True).as_matrix()
        world_T_hand = world_T_camera @ np.linalg.inv(HAND_T_CAMERA)
        samples.append((world_T_hand, np.linalg.inv(world_T_camera) @ WORLD_T_BOARD))
    fake = module()
    fake._samples[0] = samples
    first = hand_eye.HandEyeCalibration.calibration_estimate(fake, 0)
    assert first["ok"] and first["samples"] == 5, first
    assert np.linalg.norm(np.array(first["translation_xyz"]) - HAND_T_CAMERA[:3, 3]) < 0.01
    turn = Rotation.from_quat(first["rotation_xyzw"]) * Rotation.from_matrix(HAND_T_CAMERA[:3, :3]).inv()
    assert np.degrees(turn.magnitude()) < 2.0
    fake._samples[0] = samples[:2]
    assert hand_eye.HandEyeCalibration.calibration_estimate(fake, 0)["ok"] is False


def test_the_page_has_the_lens_step_first_and_the_two_stage_round_after_it():
    page = (REPO / "frontend" / "calibrate.js").read_text()
    html = (REPO / "frontend" / "index.html").read_text()
    for ident in ("calib-lens", "calib-lens-pic", "calib-lens-count", "calib-lens-cover", "calib-lens-state", "calib-lens-go", "calib-lens-over", "calib-lens-saved"):
        assert f'id="{ident}"' in html, ident
    assert html.index('id="calib-lens"') < html.index('id="calib-demo"')
    # opening asks the module; a lens to measure comes first, the demo after it
    assert "rpc('calibration', 'lens_status', [i])" in page and "if (st && st.needed && !st.measured) { lensStart(i, st); return; }" in page
    assert "rpc('calibration', 'lens_view', [lens.camera, t])" in page and "if (v.shots >= lens.wanted && !lens.solving) { lensSolve(); return; }" in page
    assert "rpc('calibration', 'lens_solve', [lens.camera])" in page and "rpc('calibration', 'lens_reset', [lens.camera])" in page and "rpc('calibration', 'lens_use_reported', [lens.camera])" in page
    done = page[page.index("function lensDone(r) {"): page.index("$('calib-lens-go').addEventListener")]
    assert "lensStop();" in done and "tulip.calibDemo.show(i)" in done
    # closing stops the live looks
    assert "$('calib').hidden = true; lensStop();" in page
    # the arm can take the lens shots itself (the default), turning the camera around the board on the table: only the
    # wrist and the base move, each move through the planner, back to where it started, then measured, then step 2
    assert '<option value="arm">The arm moves the camera (board on the table)</option>' in html and html.index('value="arm"') < html.index('value="hand"')
    assert 'id="calib-lens-arm"' in html and 'id="calib-lens-stop"' in html
    moves = page[page.index("var LENS_ARM_MOVES = ["): page.index("];", page.index("var LENS_ARM_MOVES = ["))]
    rows = [r for r in moves.split("[")[2:]]
    assert len(rows) == 24 and all(r.split(",")[1].strip() == "0" and r.split(",")[2].strip() == "0" for r in rows), "the shoulder and elbow stay"
    arm = page[page.index("function lensArm() {"): page.index("$('calib-lens-arm').addEventListener")]
    assert "moveTo(q)" in arm and "moveTo(start)" in arm and "C.blocked()" in arm and "lens.thenRound = automatic(); lensSolve();" in arm
    assert "if (lens.thenRound && automatic())" in page and "lens.armRun++" in page[page.index("function lensStop() {"):]
    # the round in two stages once the lens is measured
    assert "var twoStage = !!look.lens_measured;" in page and "twoStage ? smallMoves(here)" in page
    assert "if (s.stage === 1) stageTwo(i, mine); else solveReal(i);" in page and "rpc('calibration', 'calibration_estimate', [i])" in page


# ───────── a fisheye lens: the OpenYAM's own wrist camera (barrel-shaped picture, black corners, 2026-11-26) ─────────
FISH_K = np.array([[340.0, 0.0, 641.0], [0.0, 339.0, 362.0], [0.0, 0.0, 1.0]])
FISH_D = np.array([0.06, -0.015, 0.004, -0.001])
FISH_SPOTS = [pose(x, y, z, tx, ty, sp) for x, y, z, tx, ty, sp in [
    (0.0, 0.0, 0.25, 0, 0, 0), (-0.20, -0.10, 0.22, 20, 0, 0), (0.20, -0.10, 0.22, 0, 20, 0), (-0.22, 0.10, 0.25, -20, 0, 10), (0.22, 0.10, 0.25, 0, -20, -10),
    (0.0, -0.15, 0.20, 25, 10, 0), (0.0, 0.15, 0.20, -25, -10, 0), (-0.30, 0.0, 0.25, 10, 25, 20), (0.30, 0.0, 0.25, -10, -25, -20), (0.0, 0.0, 0.18, 30, 0, 30),
    (-0.12, 0.06, 0.20, 0, 30, -20), (0.12, -0.06, 0.20, 0, -30, 20), (0.08, 0.14, 0.24, 18, 18, 0), (-0.08, -0.14, 0.24, -18, -18, 0), (0.0, 0.0, 0.32, 0, 0, 45)]]


def fisheye_corners(rvec, tvec):
    points = hand_eye.board_points(INNER, SQUARE).reshape(-1, 1, 3).astype(np.float64)
    seen, _ = cv2.fisheye.projectPoints(points, np.asarray(rvec, dtype=np.float64).reshape(1, 1, 3), np.asarray(tvec, dtype=np.float64).reshape(1, 1, 3), FISH_K, FISH_D)
    return seen.reshape(-1, 2)


def plain_shots():
    points = hand_eye.board_points(INNER, SQUARE)
    shots = []
    for rvec, tvec in SPOTS:
        seen, _ = cv2.projectPoints(points, np.asarray(rvec, dtype=np.float64), np.asarray(tvec, dtype=np.float64), K, DIST)
        shots.append((seen.reshape(-1, 2), None, None, points))
    return shots


def test_a_fisheye_lens_is_measured_with_the_fisheye_model_and_the_board_measured_through_it():
    rng = np.random.default_rng(7)
    points = hand_eye.board_points(INNER, SQUARE)
    shots = [(fisheye_corners(*spot) + rng.normal(0.0, 0.15, (INNER[0] * INNER[1], 2)), None, None, points) for spot in FISH_SPOTS]
    lens = hand_eye.measure_lens(shots, SIZE)
    assert lens["model"] == "equidistant" and lens["rms_px"] < 0.5, {k: v for k, v in lens.items() if k not in ("matrix", "dist")}
    assert lens["fx"] == pytest.approx(340.0, rel=0.03) and lens["other_model"]["model"] == "plumb_bob"
    assert lens["other_model"]["rms_px"] * hand_eye.FISHEYE_BETTER >= lens["rms_px"]
    # the board's pose through the measured fisheye: within a few millimetres of where it is
    rvec, tvec = FISH_SPOTS[3]
    ideal = hand_eye.ideal_corners(fisheye_corners(rvec, tvec), lens["matrix"], lens["dist"], lens["model"])
    found, error = hand_eye.board_pose(ideal, points, lens["matrix"], None)
    assert np.linalg.norm(found[:3, 3] - np.asarray(tvec)) < 0.004 and error < 1.0, (found[:3, 3], tvec, error)
    # an ordinary lens keeps the ordinary model
    plain = hand_eye.measure_lens(plain_shots(), SIZE)
    assert plain["model"] == "plumb_bob", plain["other_model"]


def test_a_saved_fisheye_lens_is_reported_as_one():
    from tulipulation import generator

    lens = {"width": 1280, "height": 720, "fx": 340.0, "fy": 339.0, "cx": 641.0, "cy": 362.0, "distortion": list(FISH_D), "model": "equidistant", "rms_px": 0.3}
    info = generator.lens_info(lens, "wrist/camera_optical")
    assert info.distortion_model == "equidistant" and list(info.D) == list(FISH_D) and generator.lens_usable({"lens": lens})
