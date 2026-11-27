"""Calibrating a USB wrist camera (the OpenYAM's own), offline: its lens is not known (DimOS's webcam driver guesses
a 60 degree field of view), so the calibration measures the lens from the chessboard views first and then the camera's
place on the hand, in one round. The views are visited by themselves by default (Automatic), or one per press.

The solve is checked on a made-up camera: a known lens and a known place on the hand, the board's corners projected
through them from arm poses around the board, then solved from DimOS's 60 degree guess.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "server"))
os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-usb-calibration-"))

cv2 = pytest.importorskip("cv2")
from scipy.spatial.transform import Rotation  # noqa: E402

from tulipulation import hand_eye  # noqa: E402

SIZE = (1280, 720)
TRUE_K = np.array([[930.0, 0.0, 652.0], [0.0, 928.0, 351.0], [0.0, 0.0, 1.0]])
TRUE_DIST = np.array([-0.21, 0.08, 0.0012, -0.0009, 0.0])
HAND_T_CAMERA = np.eye(4)
HAND_T_CAMERA[:3, :3] = Rotation.from_euler("xyz", [8.0, -5.0, 90.0], degrees=True).as_matrix()
HAND_T_CAMERA[:3, 3] = [0.031, -0.012, -0.055]
WORLD_T_BOARD = np.eye(4)
WORLD_T_BOARD[:3, 3] = [0.35, 0.05, 0.0]


def guess_matrix() -> np.ndarray:
    """DimOS's webcam driver's guess for a camera with no lens configured: 60 degrees across, centred."""
    fx = (SIZE[0] / 2) / np.tan(np.radians(30.0))
    return np.array([[fx, 0.0, SIZE[0] / 2], [0.0, fx, SIZE[1] / 2], [0.0, 0.0, 1.0]])


def look_at(eye: np.ndarray, target: np.ndarray, roll_deg: float) -> np.ndarray:
    """world <- camera optical (z forward, x right, y down) looking from `eye` at `target`, turned `roll_deg` about z."""
    z = target - eye
    z /= np.linalg.norm(z)
    x = np.cross([0.0, 0.0, -1.0], z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    pose = np.eye(4)
    pose[:3, :3] = np.column_stack([x, y, z]) @ Rotation.from_euler("z", roll_deg, degrees=True).as_matrix()
    pose[:3, 3] = eye
    return pose


def made_up_views(count: int, inner=(9, 6), square=0.024, noise_px=0.15, seed=3, true_k=None):
    """(samples, views) as HandEyeCalibration keeps them, from a camera with TRUE_K/TRUE_DIST, the board's pose in each
    view solved with the guessed lens (what the module does before the lens is known)."""
    true_k = TRUE_K if true_k is None else true_k
    rng = np.random.default_rng(seed)
    points = hand_eye.board_points(inner, square)
    centre = (WORLD_T_BOARD @ np.append(points.mean(axis=0), 1.0))[:3]
    samples, views, tries = [], [], 0
    while len(samples) < count and tries < 5000:
        tries += 1
        eye = centre + np.array([rng.uniform(-0.15, 0.15), rng.uniform(-0.15, 0.15), rng.uniform(0.28, 0.45)])
        aim = centre + np.array([rng.uniform(-0.06, 0.06), rng.uniform(-0.04, 0.04), 0.0])
        world_T_camera = look_at(eye, aim, rng.uniform(-40.0, 40.0))
        camera_T_board = np.linalg.inv(world_T_camera) @ WORLD_T_BOARD
        rvec, _ = cv2.Rodrigues(camera_T_board[:3, :3])
        seen, _ = cv2.projectPoints(points, rvec, camera_T_board[:3, 3], true_k, TRUE_DIST)
        seen = seen.reshape(-1, 2)
        if (seen < 20).any() or (seen[:, 0] > SIZE[0] - 20).any() or (seen[:, 1] > SIZE[1] - 20).any():
            continue
        seen = seen + rng.normal(0.0, noise_px, seen.shape)
        world_T_hand = world_T_camera @ np.linalg.inv(HAND_T_CAMERA)
        pose, _ = hand_eye.board_pose(seen, points, guess_matrix(), None)
        samples.append((world_T_hand, pose))
        views.append((seen, guess_matrix(), None, points))
    assert len(samples) == count, f"only {len(samples)} views fit the picture"
    return samples, views


def test_the_lens_and_the_place_on_the_hand_come_out_of_one_round_of_views():
    samples, views = made_up_views(15)
    result = hand_eye.solve_with_lens(samples, views, SIZE, "openyam", "tcp")
    lens = result["lens"]
    assert result["ok"] and result["pass"], result
    assert lens["fx"] == pytest.approx(TRUE_K[0, 0], rel=0.02) and lens["fy"] == pytest.approx(TRUE_K[1, 1], rel=0.02), lens
    assert lens["cx"] == pytest.approx(TRUE_K[0, 2], abs=12) and lens["cy"] == pytest.approx(TRUE_K[1, 2], abs=12), lens
    assert lens["distortion"][0] == pytest.approx(TRUE_DIST[0], abs=0.04) and lens["rms_px"] < hand_eye.PASS_LENS_PX, lens
    assert (lens["width"], lens["height"]) == SIZE and lens["model"] == "plumb_bob"
    found = np.array(result["translation_xyz"])
    assert np.linalg.norm(found - HAND_T_CAMERA[:3, 3]) < 0.003, (found, HAND_T_CAMERA[:3, 3])
    turn = Rotation.from_quat(result["rotation_xyzw"]) * Rotation.from_matrix(HAND_T_CAMERA[:3, :3]).inv()
    assert np.degrees(turn.magnitude()) < 0.5
    # the same views solved as if the guessed lens were right: the hand-eye solve alone cannot fix a wrong lens
    plain = hand_eye.solve(samples, views, "openyam", "tcp")
    assert np.linalg.norm(np.array(plain["translation_xyz"]) - HAND_T_CAMERA[:3, 3]) > 3 * np.linalg.norm(found - HAND_T_CAMERA[:3, 3])


def test_a_lens_twice_as_wide_as_the_guess_is_measured_too():
    """The owner's camera on 2026-11-26: the guessed lens put the board at 85 cm for about 45, so its focal length is
    about half the guess. The lens solve starts from OpenCV's own estimate, not from the guess."""
    wide = np.array([[560.0, 0.0, 641.0], [0.0, 559.0, 362.0], [0.0, 0.0, 1.0]])
    samples, views = made_up_views(15, true_k=wide, seed=5)
    result = hand_eye.solve_with_lens(samples, views, SIZE, "openyam", "tcp")
    assert result["ok"] and result["pass"], result
    assert result["lens"]["fx"] == pytest.approx(560.0, rel=0.03), result["lens"]
    assert np.linalg.norm(np.array(result["translation_xyz"]) - HAND_T_CAMERA[:3, 3]) < 0.004


def test_the_first_look_takes_the_board_s_distance_from_the_table():
    """With a guessed lens one picture cannot tell a near board through a wide lens from a far one through a narrow
    lens: the board lying on the table (world z 0) can. A guess twice the true focal length puts the board twice as
    far; the table brings it back."""
    points = hand_eye.board_points((9, 6), 0.024)
    world_T_board = np.eye(4)
    world_T_board[:3, 3] = [0.40, 0.02, 0.0]
    centre = points.mean(axis=0)
    eye = (world_T_board @ np.append(centre, 1.0))[:3] + np.array([-0.18, 0.05, 0.38])
    world_T_camera = look_at(eye, (world_T_board @ np.append(centre, 1.0))[:3], 10.0)
    camera_T_board = np.linalg.inv(world_T_camera) @ world_T_board
    wide = np.array([[560.0, 0.0, 640.0], [0.0, 560.0, 360.0], [0.0, 0.0, 1.0]])
    rvec, _ = cv2.Rodrigues(camera_T_board[:3, :3])
    seen, _ = cv2.projectPoints(points, rvec, camera_T_board[:3, 3], wide, None)
    guessed, _ = hand_eye.board_pose(seen.reshape(-1, 2), points, guess_matrix(), None)
    true_distance = float(np.linalg.norm(camera_T_board[:3, 3]))
    assert np.linalg.norm(guessed[:3, 3]) > 1.7 * true_distance   # the guess puts it far away
    scale = hand_eye.on_the_table(world_T_camera, guessed, centre, 0.0)
    corrected = guessed[:3, 3] * scale
    assert np.linalg.norm(corrected) == pytest.approx(true_distance, rel=0.06), (np.linalg.norm(corrected), true_distance)
    # a line of sight that never comes down to the table gives no correction
    up = look_at(np.array([0.0, 0.0, 0.3]), np.array([0.5, 0.0, 0.6]), 0.0)
    assert hand_eye.on_the_table(up, np.eye(4) @ np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0.5], [0, 0, 0, 1.0]]), np.zeros(3), 0.0) is None


def test_the_step_has_no_e_stop_of_its_own():
    """The owner's call (2026-11-26): the step opens at the side on the real arm, and the top bar's E-STOP is in reach."""
    html = (REPO / "frontend" / "index.html").read_text()
    page = (REPO / "frontend" / "calibrate.js").read_text()
    assert "calib-estop" not in html and "calib-estop" not in page
    assert ".scrim.side{background:transparent;backdrop-filter:none;pointer-events:none" in html
    assert "the E-STOP in the top bar stays in reach" in page


def test_measuring_the_lens_needs_ten_views():
    samples, views = made_up_views(8)
    result = hand_eye.solve_with_lens(samples, views, SIZE, "openyam", "tcp")
    assert result["ok"] is False and str(hand_eye.LENS_MIN_SAMPLES) in result["why"], result


def test_the_usb_camera_run_has_the_calibration_and_uses_a_measured_lens():
    from tulipulation import generator

    wrist = {"type": "uvc", "mount": {"parent": "gripper", "fwd": -7, "left": 0, "up": 7.0, "tilt": 15, "pan": 0, "roll": 0}}
    project = {"arm": "openyam", "cameras": [wrist], "features": {"agent": False, "recorder": False, "perception": False}}
    asked = {"connection": "openyam", "can_port": "can0", "camera": "uvc", "camera_device": "/dev/v4l/by-id/cam-video-index0"}
    entries = {e.module.__name__: e for e in generator.build_real(project, asked).blueprints}
    assert entries["HandEyeCalibration"].kwargs["estimate_lens"] is True
    assert entries["WebcamModule"].kwargs["hardware"].camera_info.width == 0, "no lens measured yet: DimOS's guess"
    # a calibration made on this arm with a measured lens: the camera reports that lens from then on
    lens = {"width": 1280, "height": 720, "fx": 931.2, "fy": 929.8, "cx": 650.1, "cy": 352.4, "distortion": [-0.2, 0.07, 0.001, -0.001, 0.0], "rms_px": 0.3, "model": "plumb_bob"}
    calibrated = {**wrist, "calibration_real": {"ok": True, "pass": True, "parent": "tcp", "translation_xyz": [0.03, -0.01, -0.05], "rotation_xyzw": [0, 0, 0.7071068, 0.7071068], "lens": lens}}
    entries = {e.module.__name__: e for e in generator.build_real({**project, "cameras": [calibrated]}, asked).blueprints}
    info = entries["WebcamModule"].kwargs["hardware"].camera_info
    assert (info.width, info.height) == (1280, 720) and list(info.K)[:3] == [931.2, 0.0, 650.1] and list(info.D)[0] == -0.2
    assert info.frame_id == f"{generator.WEBCAM_FRAME_PREFIX}/camera_optical"
    # an OAK keeps its factory lens: no measuring
    oak = {e.module.__name__: e for e in generator.build_real({**project, "cameras": [{**wrist, "type": "oak"}]}, {**asked, "camera": "oak"}).blueprints}
    assert oak["HandEyeCalibration"].kwargs.get("estimate_lens", False) is False


def test_the_views_go_by_themselves_unless_one_by_one_is_chosen():
    page = (REPO / "frontend" / "calibrate.js").read_text()
    html = (REPO / "frontend" / "index.html").read_text()
    assert '<select id="calib-t-steps"' in html and html.index('<option value="auto">Automatic</option>') < html.index('<option value="manual">One by one</option>')
    assert "function automatic() { return $('calib-t-steps').value !== 'manual'; }" in page
    assert "afterView(i, mine);" in page and "if (automatic() && mine === run) afterView(i, mine);" in page
    # more views, spread over the picture, when the lens is measured; the lens is kept with the saved calibration
    assert "(lens ? 15 : 12)" in page and "!!look.measures_lens" in page and page.count("lens: r.lens || null") == 2
