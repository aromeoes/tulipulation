"""A round thing standing on the table gets its own shape from its outline (standing_shape.py), offline.

On the real OpenYAM (2026-12-17) a mate cup 9.9 cm tall, 7.5 cm across, 45.2 cm from the base came out of a scan at
48.7 cm and 16.5 x 10 cm (the table depth casts every outline onto one plane 2 cm up): too wide for the gripper at
every angle but straight down, and out of reach straight down. Here a cup is drawn through a camera placed as the
wrist camera is at the folded rest, its mask cast as the table depth casts it, and the shape fitted back."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-standing-"))

cv2 = pytest.importorskip("cv2")

from tulipulation import arms, standing_shape  # noqa: E402

W, H = 1280, 720
K = [520.0, 0.0, 640.0, 0.0, 520.0, 360.0, 0.0, 0.0, 1.0]
PLANE_Z = 0.02   # the table depth's plane: the table (0) and a typical object's mid-height


def camera(x=0.178, height=0.252, look_down_deg=54.0):
    """world <- camera optical (x right, y down, z forward): above the table, looking along +x and down."""
    a = np.radians(look_down_deg)
    forward = np.array([np.cos(a), 0.0, -np.sin(a)])
    right = np.array([0.0, -1.0, 0.0])
    pose = np.eye(4)
    pose[:3, :3] = np.column_stack([right, np.cross(forward, right), forward])
    pose[:3, 3] = [x, 0.0, height]
    return pose


def plane_depth(pose):
    """The table depth's picture: each pixel's distance (along the optical axis) to the plane PLANE_Z."""
    v, u = np.mgrid[0:H, 0:W]
    rays = np.stack([(u - K[2]) / K[0], (v - K[5]) / K[4], np.ones_like(u, dtype=float)], axis=-1) @ pose[:3, :3].T
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (PLANE_Z - pose[2, 3]) / rays[..., 2]
    t[~np.isfinite(t) | (t <= 0)] = 0.0
    return t.astype(np.float32)


def mask_of(points, pose):
    """The detector's mask of a solid with these surface points: its silhouette in the picture."""
    inv = np.linalg.inv(pose)
    p = (inv[:3, :3] @ points.T).T + inv[:3, 3]
    uv = np.column_stack([K[0] * p[:, 0] / p[:, 2] + K[2], K[4] * p[:, 1] / p[:, 2] + K[5]])
    mask = np.zeros((H, W), np.uint8)
    cv2.fillPoly(mask, [np.round(cv2.convexHull(uv.astype(np.float32))).astype(np.int32)], 1)
    return mask


CUP = {"foot_xy": [0.45, 0.045], "foot_r": 0.036, "rim_r": 0.0395, "height": 0.099}


def test_a_cup_is_fitted_back_from_its_outline_where_the_flat_points_put_it_too_far_and_too_wide():
    pose = camera()
    flat = standing_shape.outline_points(mask_of(standing_shape.points(CUP, 0.0), pose), plane_depth(pose), K, pose)
    assert flat is not None and np.allclose(flat[:, 2], PLANE_Z, atol=1e-3)
    # what the scan gave before: its middle far behind the foot, and wider than the 10 cm opening
    assert np.hypot(*flat[:, :2].mean(axis=0)) - np.hypot(*CUP["foot_xy"]) > 0.04 and np.ptp(flat[:, 1]) > 0.10
    shape = standing_shape.standing(flat, pose[:3, 3], 0.0)
    assert standing_shape.usable(shape), shape["overlap"]
    assert np.hypot(*(np.array(shape["foot_xy"]) - CUP["foot_xy"])) < 0.005
    assert shape["height"] == pytest.approx(CUP["height"], abs=0.005)
    assert 2 * shape["rim_r"] == pytest.approx(2 * CUP["rim_r"], abs=0.005) and 2 * shape["foot_r"] == pytest.approx(2 * CUP["foot_r"], abs=0.006)


def test_the_scanned_points_find_their_shape_even_with_their_far_part_dropped():
    # DimOS's localize keeps the cast's near part only (its statistical filter): the scan's points still match
    pose = camera()
    flat = standing_shape.outline_points(mask_of(standing_shape.points(CUP, 0.0), pose), plane_depth(pose), K, pose)
    shape = standing_shape.standing(flat, pose[:3, 3], 0.0)
    near = flat[flat[:, 0] < np.quantile(flat[:, 0], 0.6)]
    elsewhere = near + np.array([0.0, 0.25, 0.0])
    assert standing_shape.match(near, [shape]) is shape and standing_shape.match(elsewhere, [shape]) is None


def test_the_shape_s_points_give_the_grasp_its_true_top_and_foot():
    points = standing_shape.points(CUP, 0.0)
    low, high = np.quantile(points[:, 2], [0.05, 0.95])
    assert low == pytest.approx(0.0, abs=1e-6) and high == pytest.approx(CUP["height"], abs=1e-6)
    # DimOS's top-down grasp keeps the palm 5 mm above the 95 % height: above the real rim, not 5 % under it
    aim = arms.OPENYAM_AIM
    tip = max((low + high) / 2 - aim["pad_behind_tcp"], low + 0.005 + aim["fingertip_reach"], high + 0.005 - aim["palm_behind_tcp"])
    assert tip + aim["palm_behind_tcp"] >= CUP["height"] + 0.004
    across = np.ptp(points[:, 1])
    assert across == pytest.approx(2 * CUP["rim_r"], abs=0.002) and across < 0.10 - 0.01, "it fits between the open fingers"


def test_the_fingers_close_on_the_cup_s_axis_with_the_palm_clear_of_it():
    # the first pick of the cup on the real arm: pads 1.5 cm short of its axis (to keep the palm off its near side),
    # and closing, the fingers pushed the cup away (2026-12-17). Now the pads are at its axis and the palm over it.
    from scipy.spatial.transform import Rotation

    from tulipulation import standing_grasp as sg

    cup = {"foot_xy": [0.4514, 0.0458], "foot_r": 0.0366, "rim_r": 0.0396, "height": 0.0985}   # as the real scan fitted it
    points = standing_shape.points(cup, 0.0).astype(float)
    low, high = (float(v) for v in np.quantile(points[:, 2], [0.02, 0.98]))
    aim = arms.OPENYAM_AIM
    offered = dict(sg.around(points, low, high, aim, 0.10))
    axis = np.array(cup["foot_xy"])
    for kind in ("angled +0", "angled +25", "angled -25"):
        pose = offered[kind]
        m = Rotation.from_quat([pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w]).as_matrix()
        approach, closing = m[:, 2], m[:, 1]
        tip = np.array([pose.position.x, pose.position.y, pose.position.z])
        pad = tip - approach * aim["pad_behind_tcp"]
        palm = tip - approach * aim["palm_behind_tcp"]
        # the pads' middle on the line through the axis along the closing: nothing of the cup in front of them
        off_axis = (pad[:2] - axis) - closing[:2] * float((pad[:2] - axis) @ closing[:2])
        assert np.linalg.norm(off_axis) < 0.002, (kind, off_axis)
        assert palm[2] >= cup["height"] + 0.009, (kind, palm[2])
        assert pad[2] <= cup["height"] - 0.015 and tip[2] + approach[2] * aim["fingertip_reach"] > 0.03, (kind, pad[2])
    assert offered["angled +0"].position.z == pytest.approx(0.073, abs=0.003)


@pytest.mark.parametrize("name,size,place", [
    ("a pen lying down", (0.012, 0.15, 0.012), (0.40, 0.0)),
    ("a flat charger", (0.06, 0.06, 0.012), (0.40, 0.05)),
])
def test_a_thing_that_is_not_round_and_tall_keeps_its_flat_points(name, size, place):
    pose = camera()
    dx, dy, dz = size
    corners = np.array([[place[0] + sx * dx / 2, place[1] + sy * dy / 2, z] for sx in (-1, 1) for sy in (-1, 1) for z in (0.0, dz)])
    flat = standing_shape.outline_points(mask_of(corners, pose), plane_depth(pose), K, pose)
    shape = standing_shape.standing(flat, pose[:3, 3], 0.0)
    assert not standing_shape.usable(shape), (name, shape and {k: shape[k] for k in ("height", "overlap")})


def test_the_launch_turns_it_on_where_the_depth_is_the_table_s(monkeypatch):
    from tulipulation import generator

    monkeypatch.setenv("OPENAI_API_KEY", "not-used-offline")
    fish = {"width": 1280, "height": 720, "fx": 404.3, "fy": 403.8, "cx": 645.9, "cy": 379.6, "distortion": [-0.0429, 0.0106, -0.0058, -0.0026], "model": "equidistant", "rms_px": 0.17}
    wrist = {"type": "uvc", "mount": {"parent": "gripper", "fwd": -7, "left": 0, "up": 7.0, "tilt": 15, "pan": 0, "roll": 0}}
    rough = {"ok": True, "pass": False, "rough": True, "parent": "tcp", "translation_xyz": [0.0705, -0.0194, -0.0663], "rotation_xyzw": [0, 0, 0.7071068, 0.7071068], "lens": fish, "table_z": 0.025}
    asked = {"connection": "openyam", "can_port": "can0", "camera": "uvc", "camera_device": "/dev/v4l/by-id/cam-video-index0"}

    def registration(perception):
        project = {"arm": "openyam", "cameras": [{**wrist, "calibration_real": rough}], "features": {"agent": True, "recorder": False, "perception": True}, "perception": perception}
        built = generator.build_real(project, asked)
        return next(e for e in built.blueprints if e.module.__name__ == "ObjectSceneRegistrationModule").kwargs

    assert registration({})["standing_table_z"] == 0.025
    assert "standing_table_z" not in registration({"standing_shapes": False})
