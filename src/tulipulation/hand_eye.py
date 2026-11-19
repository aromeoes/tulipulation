"""Camera calibration against the arm from a fixed AprilTag.

The solver and the capture step are seeed-arm-web's (`seeed_arm_web/hand_eye.py`, copied
here: DimOS has the marker detection, `dimos.perception.fiducial`, but no hand-eye solver).
Changes for Tulipulation: the steps are RPCs the app's guided step calls (not agent skills),
the camera to calibrate is chosen per call, a fixed camera is calibrated too (from the tag's
known place on the bench), and the result is returned to the app, which stores it with the
project. The same module and the same steps serve simulation and hardware: in simulation the
tag is the one in the scene and the picture is the simulated camera's.
"""

from __future__ import annotations

import threading
from typing import Any

import numpy as np
from reactivex.disposable import Disposable

from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig
from dimos.core.stream import In
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image
from dimos.msgs.tf2_msgs.TFMessage import TFMessage
from dimos.perception.fiducial.marker_pose import (
    camera_info_to_cv_matrices,
    create_aruco_detector,
    estimate_marker_pose,
)

MIN_SAMPLES = 6


def _matrix(rotation: np.ndarray, translation: np.ndarray) -> np.ndarray:
    out = np.eye(4)
    out[:3, :3] = rotation
    out[:3, 3] = np.asarray(translation).reshape(3)
    return out


def solve_hand_eye(samples: list[tuple[np.ndarray, np.ndarray]]) -> tuple[np.ndarray, float]:
    """Camera pose on the hand from (world <- hand, camera <- tag) pairs of a fixed tag.

    Returns the 4x4 hand <- camera transform and, in millimetres, how far apart the
    samples place the tag in the world with it.
    """
    import cv2

    rotation, translation = cv2.calibrateHandEye(
        [hand[:3, :3] for hand, _ in samples],
        [hand[:3, 3] for hand, _ in samples],
        [tag[:3, :3] for _, tag in samples],
        [tag[:3, 3] for _, tag in samples],
    )
    hand_T_camera = _matrix(rotation, translation)
    tag_positions = np.array([(hand @ hand_T_camera @ tag)[:3, 3] for hand, tag in samples])
    return hand_T_camera, float(np.linalg.norm(tag_positions.std(axis=0)) * 1000.0)


def refine(samples, views, hand_T_camera: np.ndarray, marker_length: float) -> tuple[np.ndarray, float]:
    """Refine hand <- camera on the pictures themselves.

    OpenCV's closed-form hand-eye works on one tag pose per view, and a small flat tag's pose is noisy in depth.
    Here the camera's pose on the hand and the tag's pose in the world are adjusted together so that the tag's
    four corners, projected into every view, land on the corners that were detected (least squares, robust to a
    bad view). Returns the refined transform and the RMS reprojection error in pixels.
    """
    import cv2
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation

    half = marker_length / 2.0
    corners_tag = np.array([[-half, half, 0.0], [half, half, 0.0], [half, -half, 0.0], [-half, -half, 0.0]])  # OpenCV's ArUco order
    world_T_tag = np.mean([hand @ hand_T_camera @ tag for hand, tag in samples], axis=0)
    world_T_tag[:3, :3] = (samples[0][0] @ hand_T_camera @ samples[0][1])[:3, :3]

    def pack(matrix: np.ndarray) -> np.ndarray:
        return np.concatenate([Rotation.from_matrix(matrix[:3, :3]).as_rotvec(), matrix[:3, 3]])

    def unpack(values: np.ndarray) -> np.ndarray:
        return _matrix(Rotation.from_rotvec(values[:3]).as_matrix(), values[3:6])

    def residuals(params: np.ndarray) -> np.ndarray:
        x, w = unpack(params[:6]), unpack(params[6:])
        out = []
        for (hand, _), (corners, camera_matrix, dist) in zip(samples, views, strict=True):
            camera_T_tag = np.linalg.inv(hand @ x) @ w
            projected, _ = cv2.projectPoints(corners_tag, cv2.Rodrigues(camera_T_tag[:3, :3])[0], camera_T_tag[:3, 3], camera_matrix, dist)
            out.append((projected.reshape(4, 2) - corners).ravel())
        return np.concatenate(out)

    start = np.concatenate([pack(hand_T_camera), pack(world_T_tag)])
    solved = least_squares(residuals, start, loss="soft_l1", f_scale=2.0, max_nfev=200)
    if not solved.success and solved.status <= 0:
        raise RuntimeError("refinement did not converge")
    before, after = float(np.sqrt(np.mean(residuals(start) ** 2))), float(np.sqrt(np.mean(solved.fun ** 2)))
    if after > before:
        raise RuntimeError("refinement made it worse")
    return unpack(solved.x[:6]), float(np.sqrt(np.mean(residuals(solved.x) ** 2)))


class HandEyeCalibrationConfig(ModuleConfig):
    marker_length_m: float = 0.06  # the tag's black square edge
    aruco_dictionary: str = "DICT_APRILTAG_36h11"
    world_frame: str = "world"
    hand_frame: str = "tcp"
    #: where the tag's centre is on the bench (world frame), flat on the table, for fixed cameras
    tag_position: tuple[float, float, float] = (0.17, -0.21, 0.001)
    #: the arm, to say the result in mount terms as well
    arm: str = "b601"


class HandEyeCalibration(Module):
    config: HandEyeCalibrationConfig

    color_image: In[Image]
    camera_info: In[CameraInfo]
    cam1_color_image: In[Image]
    cam1_camera_info: In[CameraInfo]
    cam2_color_image: In[Image]
    cam2_camera_info: In[CameraInfo]
    cam3_color_image: In[Image]
    cam3_camera_info: In[CameraInfo]
    tf: In[TFMessage]

    @rpc
    def start(self) -> None:
        super().start()
        self._lock = threading.Lock()
        self._images: dict[int, Image] = {}
        self._infos: dict[int, CameraInfo] = {}
        # per camera: (world <- hand, camera optical <- tag), 4x4 each
        self._samples: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
        # per camera, per sample: the tag's four corners in the picture, the camera matrix, the distortion
        self._views: dict[int, list[tuple[np.ndarray, np.ndarray, np.ndarray | None]]] = {}
        self._last_view: tuple[np.ndarray, np.ndarray, np.ndarray | None] | None = None
        self.tfbuffer  # start buffering transforms now, not at the first capture
        for index, prefix in enumerate(("", "cam1_", "cam2_", "cam3_")):
            image_port: In[Image] = getattr(self, f"{prefix}color_image")
            info_port: In[CameraInfo] = getattr(self, f"{prefix}camera_info")
            self.register_disposable(Disposable(image_port.subscribe(lambda image, i=index: self._images.__setitem__(i, image))))
            self.register_disposable(Disposable(info_port.subscribe(lambda info, i=index: self._infos.__setitem__(i, info))))

    def _tag(self, camera: int) -> tuple[np.ndarray, Image, int]:
        """camera optical <- tag (4x4) in the camera's latest picture."""
        import cv2

        image, info = self._images.get(camera), self._infos.get(camera)
        if image is None or info is None:
            raise RuntimeError("No camera image or camera info yet")
        camera_matrix, dist_coeffs = camera_info_to_cv_matrices(info)
        detector = create_aruco_detector(self.config.aruco_dictionary)
        corners, ids, _ = detector.detectMarkers(image.to_grayscale().as_numpy())
        if ids is None or len(ids) != 1:
            raise RuntimeError(f"Need exactly one tag in view, saw {0 if ids is None else len(ids)}")
        pose = estimate_marker_pose(corners[0], self.config.marker_length_m, camera_matrix, dist_coeffs, distortion_model=info.distortion_model)
        if pose is None:
            raise RuntimeError("Tag pose could not be solved")
        rvec, tvec = pose
        self._last_view = (np.asarray(corners[0], dtype=np.float64).reshape(4, 2), np.asarray(camera_matrix, dtype=np.float64), None if dist_coeffs is None else np.asarray(dist_coeffs, dtype=np.float64))
        return _matrix(cv2.Rodrigues(rvec)[0], tvec), image, int(ids[0][0])

    @rpc
    def calibration_capture(self, camera: int = 0) -> dict[str, Any]:
        """One sample for a camera on the gripper: the hand's pose and the tag as the camera sees it. Hold still first."""
        try:
            tag, image, ident = self._tag(int(camera))
        except RuntimeError as error:
            return {"ok": False, "message": str(error), "samples": len(self._samples.get(int(camera), []))}
        hand = self.tfbuffer.get(self.config.world_frame, self.config.hand_frame, image.ts, 0.2, forward_tolerance=0.2)
        if hand is None:
            return {"ok": False, "message": f"No {self.config.world_frame} -> {self.config.hand_frame} transform at the picture's time", "samples": len(self._samples.get(int(camera), []))}
        with self._lock:
            samples = self._samples.setdefault(int(camera), [])
            samples.append((hand.to_matrix(), tag))
            self._views.setdefault(int(camera), []).append(self._last_view)
            count = len(samples)
        return {"ok": True, "samples": count, "needed": max(0, MIN_SAMPLES - count), "tag": ident, "distance_m": float(np.linalg.norm(tag[:3, 3]))}

    @rpc
    def calibration_reset(self, camera: int = 0) -> dict[str, Any]:
        with self._lock:
            self._samples.pop(int(camera), None)
            self._views.pop(int(camera), None)
        return {"ok": True, "samples": 0}

    @rpc
    def calibration_solve(self, camera: int = 0) -> dict[str, Any]:
        """The gripper camera's pose on the hand from the captured samples: hand <- camera optical, and the tag's spread in mm."""
        from scipy.spatial.transform import Rotation

        with self._lock:
            samples = list(self._samples.get(int(camera), []))
            views = list(self._views.get(int(camera), []))
        if len(samples) < MIN_SAMPLES:
            return {"ok": False, "message": f"Need at least {MIN_SAMPLES} samples, have {len(samples)}"}
        hand_T_camera, spread_mm = solve_hand_eye(samples)
        pixels = None
        if len(views) == len(samples):
            try:
                hand_T_camera, pixels = refine(samples, views, hand_T_camera, self.config.marker_length_m)
                places = np.array([(hand @ hand_T_camera @ tag)[:3, 3] for hand, tag in samples])
                spread_mm = float(np.linalg.norm(places.std(axis=0)) * 1000.0)
            except Exception:  # keep the closed-form answer
                pixels = None
        # A flat tag seen at a slant can be solved "flipped": such a view puts the tag somewhere else than the
        # others do. Drop the view that disagrees most, as long as that helps and enough views remain.
        dropped = 0
        while pixels is None and len(samples) > MIN_SAMPLES and spread_mm > 3.0:
            places = np.array([(hand @ hand_T_camera @ tag)[:3, 3] for hand, tag in samples])
            worst = int(np.argmax(np.linalg.norm(places - np.median(places, axis=0), axis=1)))
            trial = samples[:worst] + samples[worst + 1 :]
            trial_T, trial_spread = solve_hand_eye(trial)
            if trial_spread > spread_mm * 0.85:
                break
            samples, hand_T_camera, spread_mm, dropped = trial, trial_T, trial_spread, dropped + 1
        tag_world = np.mean([(hand @ hand_T_camera @ tag)[:3, 3] for hand, tag in samples], axis=0)
        mount = None
        try:
            from tulipulation import mounts

            mount = mounts.mount_of_hand(self.config.arm, hand_T_camera[:3, 3], Rotation.from_matrix(hand_T_camera[:3, :3]).as_quat())
        except Exception:  # the pose itself is the result; the mount wording is a convenience
            mount = None
        return {
            "ok": True,
            "mount": mount,
            "parent": self.config.hand_frame,
            "samples": len(samples),
            "dropped": dropped,
            "reprojection_px": None if pixels is None else round(pixels, 2),
            "error_mm": round(spread_mm, 2),
            "translation_xyz": [round(float(v), 5) for v in hand_T_camera[:3, 3]],
            "rotation_xyzw": [round(float(v), 6) for v in Rotation.from_matrix(hand_T_camera[:3, :3]).as_quat()],
            "tag_world": [round(float(v), 4) for v in tag_world],
        }

    @rpc
    def calibration_fixed(self, camera: int) -> dict[str, Any]:
        """A fixed camera's pose in the world from one look at the tag, whose place on the bench is known."""
        from scipy.spatial.transform import Rotation

        views = []
        for _ in range(5):
            try:
                tag, _, _ = self._tag(int(camera))
            except RuntimeError as error:
                return {"ok": False, "message": str(error)}
            views.append(tag)
        world_T_tag = _matrix(np.eye(3), np.array(self.config.tag_position))
        poses = [world_T_tag @ np.linalg.inv(tag) for tag in views]
        position = np.mean([p[:3, 3] for p in poses], axis=0)
        spread = float(np.linalg.norm(np.std([p[:3, 3] for p in poses], axis=0)) * 1000.0)
        from tulipulation import mounts

        rotation_xyzw = Rotation.from_matrix(poses[-1][:3, :3]).as_quat()
        return {
            "ok": True,
            "mount": mounts.mount_of_world(position, rotation_xyzw),
            "parent": self.config.world_frame,
            "samples": len(views),
            "error_mm": round(spread, 2),
            "translation_xyz": [round(float(v), 5) for v in position],
            "rotation_xyzw": [round(float(v), 6) for v in Rotation.from_matrix(poses[-1][:3, :3]).as_quat()],
        }
