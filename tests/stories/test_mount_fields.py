"""The camera mount editor has six number fields and no handle to drag. Each field does what its label says:
checked on the camera MuJoCo ends up with, for a gripper mount on each arm and for a table mount. No project runs.

Also: the default wrist mount of every arm puts the camera above the gripper with its picture upright (the gripper
at the bottom of the picture, the lens row across the hand), as the real cameras are mounted.
"""

from __future__ import annotations

import math
import os
import tempfile

import numpy as np
import pytest

os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-mount-check-"))   # generated files go here, not beside a running project's


def camera_in_parent(arm: str, mount: dict):
    """(position, right, up, view direction) of the wrist camera in its parent body, from the MJCF the app writes."""
    import mujoco

    from tulipulation import bench

    spec = mujoco.MjSpec.from_file(str(bench.write_arm(arm, [{"type": "oak", "mount": mount}])))
    spec.meshdir = str(bench.arm_meshdir(arm))
    model = spec.compile()
    cam = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, "wrist_camera")
    rotation = np.zeros(9)
    mujoco.mju_quat2Mat(rotation, model.cam_quat[cam])
    rotation = rotation.reshape(3, 3)
    return np.array(model.cam_pos[cam]), rotation[:, 0], rotation[:, 1], -rotation[:, 2]


def angle(a, b) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(a, b) / np.linalg.norm(a) / np.linalg.norm(b))))))


def turn(before, after) -> tuple[np.ndarray, float]:
    """The rotation taking the camera's axes `before` to `after` (each: right, up, view): axis and angle in degrees."""
    from scipy.spatial.transform import Rotation

    a = np.column_stack(before)
    b = np.column_stack(after)
    vector = Rotation.from_matrix(b @ a.T).as_rotvec()
    size = float(np.linalg.norm(vector))
    return (vector / size if size > 1e-9 else vector), math.degrees(size)


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_gripper_mount_fields_do_what_their_labels_say(arm):
    from tulipulation import mounts

    frame = mounts.gripper_frame(arm)
    down, left, approach = frame.rotation[:, 0], frame.rotation[:, 1], frame.rotation[:, 2]
    base = {"parent": "gripper", "fwd": -8.0, "left": 1.0, "up": 6.0, "tilt": 10.0, "pan": 0.0, "roll": 0.0}
    p0, *axes0 = camera_in_parent(arm, base)
    # the three distances: along the approach, to the left, above the gripper, by the centimetres entered
    for field, direction in (("fwd", approach), ("left", left), ("up", -down)):
        p1, *_ = camera_in_parent(arm, {**base, field: base[field] + 3.0})
        moved = p1 - p0
        assert abs(np.linalg.norm(moved) - 0.03) < 2e-4 and angle(moved, direction) < 0.5, (arm, field, moved)
    # the three angles: 15 degrees more turns the camera 15 degrees about the axis the label names, the way it says
    right0, up0, view0 = axes0
    for field, about, says in (("tilt", -right0, "tilt down: about the picture's right, the view goes down"),
                               ("pan", -down, "pan left: about the gripper's up, the view goes left"),
                               ("roll", -view0, "roll: about the view direction")):
        _, *axes1 = camera_in_parent(arm, {**base, field: base[field] + 15.0})
        axis, size = turn(axes0, axes1)
        assert abs(size - 15.0) < 0.05, (arm, field, size)
        assert angle(axis, about) < 0.5, f"{arm}: {field} +15 turned the camera about {np.round(axis, 3)}, not {np.round(about, 3)} ({says})"
    # and in words: tilt takes the view towards the gripper's down side, pan towards its left
    _, _, _, tilted = camera_in_parent(arm, {**base, "tilt": 25.0})
    _, _, _, panned = camera_in_parent(arm, {**base, "pan": 15.0})
    assert np.dot(tilted - view0, down) > 0.2 and np.dot(panned - view0, left) > 0.2


def test_table_mount_fields_do_what_their_labels_say():
    from tulipulation import mounts

    base = {"parent": "table", "fwd": 60.0, "left": 10.0, "up": 40.0, "tilt": 20.0, "pan": 30.0, "roll": 0.0}

    def camera(mount):
        from scipy.spatial.transform import Rotation

        position, wxyz = mounts.table_pose(mount)
        rotation = Rotation.from_quat(np.roll(wxyz, -1)).as_matrix()
        return np.array(position), rotation[:, 0], rotation[:, 1], -rotation[:, 2]

    p0, right0, up0, view0 = camera(base)
    for field, direction in (("fwd", [1, 0, 0]), ("left", [0, 1, 0]), ("up", [0, 0, 1])):
        p1, *_ = camera({**base, field: base[field] + 5.0})
        assert abs(np.linalg.norm(p1 - p0) - 0.05) < 1e-6 and angle(p1 - p0, direction) < 0.01, field
    # pan 0 looks the way the arm faces (+x), level; tilt is downward; pan is to the left (about the vertical)
    _, right, up, view = camera({**base, "tilt": 0.0, "pan": 0.0})
    assert angle(view, [1, 0, 0]) < 0.01 and angle(up, [0, 0, 1]) < 0.01 and angle(right, [0, -1, 0]) < 0.01
    for field, about in (("tilt", -right0), ("pan", np.array([0.0, 0.0, 1.0])), ("roll", -view0)):
        _, *axes1 = camera({**base, field: base[field] + 15.0})
        axis, size = turn((right0, up0, view0), axes1)
        assert abs(size - 15.0) < 0.05 and angle(axis, about) < 0.5, (field, axis, size)


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_default_wrist_mount_is_above_the_gripper_and_upright(arm):
    """As the real cameras sit (Seeed bench: seeed-arm-web/config/hand_eye.json, the gripper at the bottom of the
    real picture): on the gripper's "up" side, the lens row across the hand, looking along the approach and a
    little down towards the fingers."""
    import json
    from pathlib import Path

    from tulipulation import mounts

    frame = mounts.gripper_frame(arm)
    stock = frame.stock
    assert stock["up"] >= 4.0 and abs(stock["left"]) < 1.0, stock           # above the gripper, on its centre line
    assert abs(stock["pan"]) < 1.0 and abs(stock["roll"]) < 1.0 and -1.0 <= stock["tilt"] <= 40.0, stock
    position, right, up, view = camera_in_parent(arm, stock)
    down, left, approach = frame.rotation[:, 0], frame.rotation[:, 1], frame.rotation[:, 2]
    assert angle(right, -left) < 1.0, "the lens row is not across the hand"
    # the fingertips are below the middle of the picture
    to_tip = frame.origin - position
    assert np.dot(to_tip, up) < 0 and abs(np.dot(to_tip, right)) < 0.01
    # the page's default for a new project is this mount
    server = (Path(__file__).resolve().parents[2] / "server" / "api.py").read_text()
    namespace: dict = {}
    exec(server[server.index("WRIST_MOUNT = {") : server.index("TABLE_MOUNTS = [")], namespace)
    assert {k: float(v) for k, v in namespace["WRIST_MOUNT"][arm].items() if k != "parent"} == pytest.approx({k: float(v) for k, v in stock.items() if k != "parent"}, abs=0.06), json.dumps(stock)
