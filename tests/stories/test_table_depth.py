"""Depth for the OpenYAM's own fisheye wrist camera from the table it looks at (table_depth.py), offline: the picture
undistorted with DimOS's rectifier, the depth of the table plane under each pixel, and DimOS's scene registration and
pick skills fed with them once the camera is calibrated. Tags on the table, with their size given, set the table's
height through DimOS's MarkerDetectionStreamModule."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import types

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-table-depth-"))

cv2 = pytest.importorskip("cv2")
from scipy.spatial.transform import Rotation  # noqa: E402

from tulipulation import generator, table_depth  # noqa: E402

FISH = {"width": 1280, "height": 720, "fx": 404.3, "fy": 403.8, "cx": 645.9, "cy": 379.6, "distortion": [-0.0429, 0.0106, -0.0058, -0.0026], "model": "equidistant", "rms_px": 0.17}
WRIST = {"type": "uvc", "mount": {"parent": "gripper", "fwd": -7, "left": 0, "up": 7.0, "tilt": 15, "pan": 0, "roll": 0}}
ROUGH = {"ok": True, "pass": False, "rough": True, "parent": "tcp", "translation_xyz": [0.0705, -0.0194, -0.0663], "rotation_xyzw": [0, 0, 0.7071068, 0.7071068], "lens": FISH}


def camera_pose(height=0.45, look_down_deg=55.0):
    """world <- camera optical: the camera above the table, looking forward and down."""
    pose = np.eye(4)
    pose[:3, :3] = Rotation.from_euler("x", -(90.0 + look_down_deg), degrees=True).as_matrix() @ Rotation.from_euler("z", 0.0, degrees=True).as_matrix()
    pose[:3, 3] = [0.15, 0.0, height]
    return pose


def test_each_pixel_s_depth_puts_it_on_the_plane():
    w, h, fx, cx, cy = 320, 180, 160.0, 160.0, 90.0
    u, v = np.meshgrid(np.arange(w, dtype=float), np.arange(h, dtype=float))
    rays_x, rays_y = (u - cx) / fx, (v - cy) / fx
    pose = camera_pose()
    depth = table_depth.plane_depth(rays_x, rays_y, pose, 0.02, 2.0)
    valid = depth > 0
    assert valid.mean() > 0.5, "most of a downward view meets the table"
    points = np.stack([rays_x * depth, rays_y * depth, depth, np.ones_like(depth)], axis=-1)[valid]
    world = points @ pose.T
    assert np.allclose(world[:, 2], 0.02, atol=1e-9)
    assert (depth[0] == 0).any() or depth[0].max() > depth[-1].max(), "the top of the picture is farther, or above the horizon"
    assert depth.max() <= 2.0


def test_the_arm_s_own_base_has_no_depth_so_it_is_never_a_thing_to_pick():
    """On the real OpenYAM the detector named the base's connector "charger": table points near the base get no depth."""
    w, h, fx, cx, cy = 320, 180, 160.0, 160.0, 90.0
    u, v = np.meshgrid(np.arange(w, dtype=float), np.arange(h, dtype=float))
    rays_x, rays_y = (u - cx) / fx, (v - cy) / fx
    pose = camera_pose(height=0.30, look_down_deg=80.0)   # above x 0.15, looking almost straight down: the base in view
    depth = table_depth.plane_depth(rays_x, rays_y, pose, 0.02, 2.0)
    cleared = table_depth.clear_base(depth.copy(), rays_x, rays_y, pose, (0.0, 0.0), 0.16)
    world = np.stack([rays_x * depth, rays_y * depth, depth, np.ones_like(depth)], axis=-1) @ pose.T
    near = np.hypot(world[..., 0], world[..., 1]) < 0.16
    assert (depth > 0).all() and near.any() and (~near).any(), "the view has both the base's surroundings and the table beyond"
    assert (cleared[near] == 0).all() and np.array_equal(cleared[~near], depth[~near])
    assert np.array_equal(table_depth.clear_base(depth.copy(), rays_x, rays_y, pose, (0.0, 0.0), 0.0), depth)


def test_the_table_height_comes_from_the_tags_seen_lately_else_the_default():
    assert table_depth.table_height([], 100.0, 5.0, 0.0) == 0.0
    assert table_depth.table_height([(97.0, 0.004), (99.0, 0.006)], 100.0, 5.0, 0.0) == pytest.approx(0.005)
    assert table_depth.table_height([(90.0, 0.03)], 100.0, 5.0, 0.0) == 0.0


def test_the_module_undistorts_with_dimos_rectifier_and_sends_rgbd():
    """One picture through the module, with a real fisheye lens: an undistorted picture, its pinhole camera info and a
    DEPTH16 depth image in the same frame and at the same time, whose points lie on the plane."""
    from dimos.msgs.sensor_msgs.Image import Image, ImageFormat

    info = generator.lens_info(FISH, "wrist/camera_optical")
    picture = Image.from_numpy(np.full((720, 1280, 3), 128, np.uint8), format=ImageFormat.BGR, frame_id="wrist/camera_optical", ts=1000.0)
    sent = {}
    pose = camera_pose()
    fake = types.SimpleNamespace(
        config=table_depth.TableDepthConfig(), _last=0.0, _info=info, _rays=None, _markers=[], _sent=0, _why="", _lock=__import__("threading").Lock(),
        tfbuffer=types.SimpleNamespace(get=lambda *a, **k: types.SimpleNamespace(to_matrix=lambda: pose)),
        table_color_image=types.SimpleNamespace(publish=lambda m: sent.__setitem__("color", m)),
        table_camera_info=types.SimpleNamespace(publish=lambda m: sent.__setitem__("info", m)),
        table_depth_image=types.SimpleNamespace(publish=lambda m: sent.__setitem__("depth", m)),
    )
    from dimos.evals.vqa.pointcloud_frame import _ImageRectifier

    fake._rectifier = _ImageRectifier()
    table_depth.TableDepth._on_image(fake, picture)
    assert set(sent) == {"color", "info", "depth"} and fake._why == "", fake._why
    pinhole, depth = sent["info"], sent["depth"]
    assert pinhole.distortion_model in ("", "plumb_bob") and pinhole.frame_id == "wrist/camera_optical"
    assert depth.format == ImageFormat.DEPTH16 and depth.ts == picture.ts and depth.frame_id == pinhole.frame_id
    metres = depth.to_opencv().astype(np.float64) / 1000.0
    fx, fy, cx, cy = pinhole.K[0], pinhole.K[4], pinhole.K[2], pinhole.K[5]
    vv, uu = np.nonzero(metres > 0)
    pick = slice(None, None, 97)
    z = metres[vv[pick], uu[pick]]
    points = np.stack([(uu[pick] - cx) / fx * z, (vv[pick] - cy) / fy * z, z, np.ones_like(z)], axis=-1) @ pose.T
    assert np.allclose(points[:, 2], 0.02, atol=0.002), "back on the plane, within the millimetre rounding"


def _entries(project, asked):
    built = generator.build_real(project, asked)
    # the real run's pick is DimOS's PickAndPlaceModule held to the arm's measured reach (reach_limit.LimitedPick)
    return {"PickAndPlaceModule" if e.module.__name__ == "LimitedPick" else e.module.__name__: e for e in built.blueprints}, built


def test_a_calibrated_usb_camera_gets_depth_from_the_table_and_dimos_pick_skills(monkeypatch):
    from tulipulation import prompts

    monkeypatch.setenv("OPENAI_API_KEY", "not-used-offline")
    asked = {"connection": "openyam", "can_port": "can0", "camera": "uvc", "camera_device": "/dev/v4l/by-id/cam-video-index0"}
    project = {"arm": "openyam", "cameras": [{**WRIST, "calibration_real": ROUGH}], "features": {"agent": True, "recorder": False, "perception": True}}
    entries, built = _entries(project, asked)
    assert {"TableDepth", "PickAndPlaceModule", "ObjectSceneRegistrationModule", "HeuristicGraspModule"} & set(entries) >= {"TableDepth", "PickAndPlaceModule", "ObjectSceneRegistrationModule"}, sorted(entries)
    registration = entries["ObjectSceneRegistrationModule"].kwargs
    assert registration["knows_pose"] is True and registration.get("color_only", False) is False and registration["target_frame"] == "world"
    # its depth is one plane under every pixel: localize's surface-patch test would take every thing for the table
    from tulipulation import seeing

    assert registration["params"].surface_patch_max_rise_m == seeing.NO_SURFACE_TEST
    remapped = {port: topic for (_, port), topic in built.remapping_map.items()}
    assert remapped.get("depth_image") == "table_depth_image" and remapped.get("color_image") == "table_color_image" and remapped.get("camera_info") == "table_camera_info"
    assert "MarkerDetectionStreamModule" not in entries, "no tags without their size"
    said = entries["Agent"].kwargs["system_prompt"]
    assert prompts.TABLE_ONLY_NOTE.strip()[:40] in said and prompts.DEPTHLESS_ANSWER not in said
    # tags on the table, with their size: DimOS's marker detection, its tags into the table depth
    tagged = {**project, "perception": {"table_tags": {"size_m": 0.05}}}
    entries, built = _entries(tagged, asked)
    assert entries["MarkerDetectionStreamModule"].kwargs["marker_length_m"] == 0.05
    assert {port: topic for (_, port), topic in built.remapping_map.items()}.get("detections") == "table_markers"
    # not calibrated, or Camera only: no table depth, the picture is described as before
    for proj, how in (({**project, "cameras": [WRIST]}, asked), (project, {**asked, "connection": "mock", "camera_only": True})):
        entries, _ = _entries(proj, how)
        assert "TableDepth" not in entries and "PickAndPlaceModule" not in entries
        assert prompts.DEPTHLESS_ANSWER in entries["Agent"].kwargs["system_prompt"]


# The real table's height (2026-11-27): the fingertips met the table 2.2 cm lower than the model said, and the board on
# the table measured 2.5 to 3 cm up in the arm's coordinates. The calibration measures it from its board views, the
# launch uses it for the table depth, the grasp's support and the agent's place height.

def test_the_calibration_measures_the_table_s_height_from_the_board_on_it():
    from tulipulation.hand_eye import board_points, target_height

    rng = np.random.default_rng(3)
    points = board_points((9, 6), 0.024)
    world_T_board = np.eye(4)
    world_T_board[:3, 3] = [0.30, -0.06, 0.027]   # flat on a table 2.7 cm above the model's
    hand_T_camera = np.eye(4)
    hand_T_camera[:3, :3] = Rotation.from_euler("z", 90, degrees=True).as_matrix()
    hand_T_camera[:3, 3] = [0.07, -0.02, -0.066]
    samples, views = [], []
    for _ in range(8):
        world_T_hand = np.eye(4)
        world_T_hand[:3, :3] = Rotation.from_euler("xyz", [180 + rng.uniform(-20, 20), rng.uniform(-20, 20), rng.uniform(-40, 40)], degrees=True).as_matrix()
        world_T_hand[:3, 3] = [0.30 + rng.uniform(-0.05, 0.05), rng.uniform(-0.05, 0.05), 0.35 + rng.uniform(-0.05, 0.05)]
        camera_T_board = np.linalg.inv(world_T_hand @ hand_T_camera) @ world_T_board
        samples.append((world_T_hand, camera_T_board))
        views.append((None, None, None, points))
    assert target_height(samples, views, hand_T_camera) == pytest.approx(0.027, abs=1e-9)
    assert target_height(samples, [], hand_T_camera) == pytest.approx(0.027, abs=1e-9), "the board's origin without its points"


def test_the_grasp_keeps_the_fingertips_clear_of_the_table_not_of_the_plane_things_lie_on():
    import open3d as o3d

    from dimos.msgs.sensor_msgs.PointCloud2 import PointCloud2
    from tulipulation import arms
    from tulipulation.standing_grasp import StandingGrasp, StandingGraspConfig

    flat = np.c_[np.random.default_rng(1).uniform(0.30, 0.33, (200, 2)), np.full(200, 0.045)]   # table 0.025 + 2 cm
    cloud = o3d.geometry.PointCloud()
    cloud.points = o3d.utility.Vector3dVector(flat)
    told = types.SimpleNamespace(config=StandingGraspConfig(support_z=0.025, fingertip_reach=0.021, pad_behind_tcp=0.005), _standing={}, _scene=None)
    both = StandingGrasp._standing_on(told, PointCloud2(cloud, frame_id="world", ts=1.0)).points_f32()
    assert told._standing["used"] and told._standing["told"] and np.isclose(both[:, 2].min(), 0.025)
    low, high = np.quantile(both[:, 2], [0.05, 0.95])
    tip = StandingGrasp._tip_height(told, float(low), float(high))
    assert tip - 0.021 == pytest.approx(0.025 + 0.005, abs=1e-6), "DimOS's 5 mm above the table, not above the plane"
    assert generator.place_height(0.025, arms.OPENYAM_AIM) == pytest.approx(tip + 0.005, abs=1e-3)


def test_the_launch_uses_the_calibrated_table_and_the_page_keeps_it(monkeypatch):
    from tulipulation import arms

    monkeypatch.setenv("OPENAI_API_KEY", "not-used-offline")
    asked = {"connection": "openyam", "can_port": "can0", "camera": "uvc", "camera_device": "/dev/v4l/by-id/cam-video-index0"}
    project = {"arm": "openyam", "cameras": [{**WRIST, "calibration_real": {**ROUGH, "table_z": 0.025}}], "features": {"agent": True, "recorder": False, "perception": True}}
    entries, _ = _entries(project, asked)
    assert entries["TableDepth"].kwargs["table_z"] == 0.025 and entries["StandingGrasp"].kwargs["support_z"] == 0.025
    said = entries["Agent"].kwargs["system_prompt"]
    assert generator.place_height(0.025, arms.OPENYAM_AIM) == 0.056 and "z = 0.056" in said
    for z, used in ((None, 0.0), (0.2, 0.0), (-0.01, -0.01)):   # none, not believable, a lower table
        assert generator.calibrated_table({"table_z": z}) == used
    page = (REPO / "frontend" / "calibrate.js").read_text()
    assert page.count("table_z: r.table_z == null ? null : r.table_z") == 2, "both ways of keeping a calibration keep the table"
    # a saved fisheye lens is looked through as a fisheye (before, as an ordinary lens: a wrong board pose)
    look = (REPO / "src" / "tulipulation" / "hand_eye.py").read_text()
    assert 'model = "equidistant" if (info.distortion_model or "").lower() in ("equidistant", "fisheye", "kannala_brandt") else "plumb_bob"' in look
