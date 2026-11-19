"""Where a camera sits: the six numbers of a mount, to and from a pose.

A mount is {"parent": "gripper" | "table", "fwd", "left", "up" (centimetres), "tilt", "pan",
"roll" (degrees)}.

- table: centimetres from the arm's base on the table top; pan 0 looks the way the arm faces
  (+x), tilt is downward, pan is to the left.
- gripper: centimetres from the fingertips (the planning tip) in the gripper frame G: z along
  the approach, "up" and "left" across it. Tilt 0 looks along the approach.

G is defined per arm from the arm's stock wrist camera (the pose the spike proved): "up" is
that camera's picture-up direction, so the stock camera is a mount with pan 0 and roll 0.
Poses returned are MuJoCo camera poses (the camera looks along its -z, y is up in the
picture): position and quaternion (w, x, y, z) in the parent body's frame.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from scipy.spatial.transform import Rotation

FOVY = 60

#: Per arm: the body the wrist camera hangs on in the arm's MJCF, where the planning tip is in
#: that body's frame, the approach axis there, and the stock camera's pose (scene/arms/*.xml).
_ARMS = {
    "b601": {"tip": (0.0, 0.0, 0.15539), "approach": (0.0, 0.0, 1.0)},
    # the planner's link_tcp (xArm Gripper, 17.2 cm from the flange) in the body the camera hangs on; the MJCF's own
    # link_tcp body is not that frame (measured: hand <- camera of the stock camera is (0.05, 0, -0.172), a quarter turn)
    "xarm7": {"tip": (0.0, 0.0, 0.172), "approach": (0.0, 0.0, 1.0)},
    "openyam": {"tip": None, "approach": None},
}


@dataclass
class GripperFrame:
    """G in the camera's parent body: origin (the tip) and rotation (columns: x = down, y = left, z = approach)."""

    origin: np.ndarray
    rotation: np.ndarray
    stock: dict
    #: the planner's tip frame (the tf frame the hand is published as) in the camera's parent body
    tip_rotation: np.ndarray = None  # type: ignore[assignment]


def _camera_rotation(tilt: float, pan: float, roll: float) -> Rotation:
    return Rotation.from_euler("y", pan, degrees=True) * Rotation.from_euler("x", -tilt, degrees=True) * Rotation.from_euler("z", roll, degrees=True)


#: On the gripper, looking along the approach: camera x = -y_G (right), camera y = -x_G (up), camera z = -z_G.
_BASE_G = Rotation.from_matrix(np.array([[0.0, -1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, -1.0]]).T)
#: Fixed, looking the way the arm faces, level: camera x = -y (right), camera y = +z (up), camera z = -x.
_BASE_T = Rotation.from_matrix(np.array([[0.0, -1.0, 0.0], [0.0, 0.0, 1.0], [-1.0, 0.0, 0.0]]).T)


def _wxyz(rotation: Rotation) -> list[float]:
    x, y, z, w = rotation.as_quat()
    return [float(w), float(x), float(y), float(z)]


def table_pose(mount: dict) -> tuple[list[float], list[float]]:
    rotation = Rotation.from_euler("z", mount.get("pan", 0.0), degrees=True) * _BASE_T * Rotation.from_euler("x", -mount.get("tilt", 0.0), degrees=True) * Rotation.from_euler("z", mount.get("roll", 0.0), degrees=True)
    return [mount.get("fwd", 0.0) / 100, mount.get("left", 0.0) / 100, mount.get("up", 0.0) / 100], _wxyz(rotation)


def gripper_pose(frame: GripperFrame, mount: dict) -> tuple[list[float], list[float]]:
    local = np.array([-mount.get("up", 0.0), mount.get("left", 0.0), mount.get("fwd", 0.0)]) / 100
    in_g = _BASE_G * _camera_rotation(mount.get("tilt", 0.0), mount.get("pan", 0.0), mount.get("roll", 0.0))
    position = frame.origin + frame.rotation @ local
    rotation = Rotation.from_matrix(frame.rotation) * in_g
    return [float(v) for v in position], _wxyz(rotation)


def gripper_frame(arm: str) -> GripperFrame:
    """G for an arm, from its MJCF: the tip, the approach axis and the stock wrist camera."""
    import mujoco

    from tulipulation import bench

    spec = mujoco.MjSpec.from_file(str(bench.ARM_XML[arm]))
    spec.meshdir = str(bench.arm_meshdir(arm))
    model = spec.compile()
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    cam = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, "wrist_camera")
    body = model.cam_bodyid[cam]
    cam_pos = np.array(model.cam_pos[cam])
    cam_rot = Rotation.from_quat(np.roll(model.cam_quat[cam], -1)).as_matrix()  # in the parent body
    known = _ARMS.get(arm, {})
    tip_rotation = np.eye(3)
    if known.get("tip") is not None:
        tip, approach = np.array(known["tip"]), np.array(known["approach"])
    else:
        # the tip body of the arm (link_tcp, arm_tcp), expressed in the camera's parent body
        tip_body, approach_tip = {"xarm7": ("link_tcp", (0.0, 0.0, 1.0)), "openyam": ("arm_tcp", (1.0, 0.0, 0.0))}[arm]
        tip_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, tip_body)
        body_rot = data.xmat[body].reshape(3, 3)
        tip = body_rot.T @ (data.xpos[tip_id] - data.xpos[body])
        approach = body_rot.T @ data.xmat[tip_id].reshape(3, 3) @ np.array(approach_tip)
        tip_rotation = body_rot.T @ data.xmat[tip_id].reshape(3, 3)
        if arm == "openyam":  # the planner's `tcp` is arm_tcp turned (tulipulation/arms.py)
            tip_rotation = tip_rotation @ Rotation.from_euler("xyz", [math.pi, -math.pi / 2, 0.0]).as_matrix()
    approach = approach / np.linalg.norm(approach)
    up = cam_rot[:, 1] - np.dot(cam_rot[:, 1], approach) * approach  # the stock picture's up, across the approach
    up = up / np.linalg.norm(up)
    x = -up
    y = np.cross(approach, x)
    rotation = np.column_stack([x, y, approach])
    frame = GripperFrame(origin=tip, rotation=rotation, stock={}, tip_rotation=tip_rotation)
    frame.stock = mount_of(frame, cam_pos, cam_rot)
    return frame


def mount_of(frame: GripperFrame, position: np.ndarray, rotation: np.ndarray) -> dict:
    """The gripper mount that puts a camera at this pose (in the parent body's frame)."""
    local = frame.rotation.T @ (np.asarray(position) - frame.origin)
    in_g = Rotation.from_matrix(frame.rotation.T @ np.asarray(rotation))
    pan, minus_tilt, roll = (_BASE_G.inv() * in_g).as_euler("YXZ", degrees=True)
    return {
        "parent": "gripper",
        "fwd": round(float(local[2]) * 100, 1), "left": round(float(local[1]) * 100, 1), "up": round(float(-local[0]) * 100, 1),
        "tilt": round(float(-minus_tilt), 1), "pan": round(float(pan), 1), "roll": round(float(roll), 1),
    }


DEFAULT_TABLE = [
    {"parent": "table", "fwd": 95, "left": 0, "up": 42, "tilt": 30, "pan": 180, "roll": 0},
    {"parent": "table", "fwd": 95, "left": 0, "up": 42, "tilt": 30, "pan": 180, "roll": 0},
    {"parent": "table", "fwd": 30, "left": 70, "up": 40, "tilt": 28, "pan": -90, "roll": 0},
    {"parent": "table", "fwd": 28, "left": 0, "up": 95, "tilt": 90, "pan": 0, "roll": 0},
]


def default_mount(arm: str, index: int) -> dict:
    """Mounts are given in order: wrist (the arm's stock camera), front, side, top."""
    if index == 0:
        return dict(gripper_frame(arm).stock)
    return dict(DEFAULT_TABLE[min(index, 3)])


def resolve(arm: str, cameras: list[dict]) -> list[dict]:
    """The project's cameras with every missing mount filled in."""
    out = []
    for index, camera in enumerate(cameras[:4]):
        mount = camera.get("mount") or default_mount(arm, index)
        out.append({**camera, "mount": mount})
    return out


def optical_in_hand(arm: str, mount: dict) -> tuple[list[float], list[float]]:
    """A gripper mount as tf: hand (the planner's tip frame) <- camera optical frame: (xyz, quaternion xyzw)."""
    frame = gripper_frame(arm)
    position, wxyz = gripper_pose(frame, mount)
    camera = Rotation.from_quat(np.roll(wxyz, -1)).as_matrix() @ Rotation.from_euler("x", 180, degrees=True).as_matrix()
    rotation = frame.tip_rotation.T @ camera
    translation = frame.tip_rotation.T @ (np.array(position) - frame.origin)
    return [float(v) for v in translation], [float(v) for v in Rotation.from_matrix(rotation).as_quat()]


def optical_in_world(mount: dict) -> tuple[list[float], list[float]]:
    """A table mount as tf: world <- camera optical frame."""
    position, wxyz = table_pose(mount)
    rotation = Rotation.from_quat(np.roll(wxyz, -1)) * Rotation.from_euler("x", 180, degrees=True)
    return position, [float(v) for v in rotation.as_quat()]


def mount_of_hand(arm: str, translation, rotation_xyzw) -> dict:
    """The gripper mount that a calibrated hand <- camera optical transform amounts to."""
    frame = gripper_frame(arm)
    optical = Rotation.from_quat(rotation_xyzw).as_matrix()
    camera = frame.tip_rotation @ optical @ Rotation.from_euler("x", 180, degrees=True).as_matrix()
    position = frame.origin + frame.tip_rotation @ np.array(translation)
    return mount_of(frame, position, camera)


def mount_of_world(translation, rotation_xyzw) -> dict:
    """The table mount that a calibrated world <- camera optical transform amounts to."""
    camera = Rotation.from_quat(rotation_xyzw) * Rotation.from_euler("x", 180, degrees=True)
    pan, minus_tilt, roll = (_BASE_T.inv() * Rotation.from_euler("z", 0) * camera).as_euler("ZXZ", degrees=True) if False else _table_angles(camera)
    return {"parent": "table", "fwd": round(float(translation[0]) * 100, 1), "left": round(float(translation[1]) * 100, 1), "up": round(float(translation[2]) * 100, 1), "tilt": round(float(-minus_tilt), 1), "pan": round(float(pan), 1), "roll": round(float(roll), 1)}


def _table_angles(camera: Rotation) -> tuple[float, float, float]:
    """(pan, -tilt, roll) with camera = Rz(pan) * BASE_T * Rx(-tilt) * Rz(roll)."""
    look = camera.apply([0.0, 0.0, -1.0])
    pan = math.degrees(math.atan2(look[1], look[0]))
    rest = _BASE_T.inv() * Rotation.from_euler("z", -pan, degrees=True) * camera
    minus_tilt, roll = rest.as_euler("XZY", degrees=True)[:2]
    return pan, minus_tilt, roll
