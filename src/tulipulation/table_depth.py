"""Depth for a camera that has none (the OpenYAM's own fisheye wrist camera), from the table it looks at.

What is on the table stands on a known plane: the table top, world z = 0 (bench.MOUNT_Z puts each arm's origin above
it), or, when AprilTags lie on the table, the height DimOS's MarkerDetectionStreamModule sees them at. Each picture is
undistorted with DimOS's own rectifier (dimos/evals/vqa/pointcloud_frame.py), and for every pixel the line of sight
is followed to that plane lifted to the middle of a typical object: that distance is the pixel's depth. The undistorted
picture, its pinhole camera info and this depth image are what an RGB-D camera publishes, so DimOS's scene
registration, its pick-and-place and the agent's pick tools run on them unchanged.

It knows only things standing on the table: a stacked or held thing is placed as if it stood on the table under it,
and a thing much taller or flatter than `object_mid_height` lands a little behind or in front of where it stands.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import numpy as np
from reactivex.disposable import Disposable

from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig
from dimos.core.stream import In, Out
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat
from dimos.msgs.tf2_msgs.TFMessage import TFMessage
from dimos.msgs.vision_msgs.Detection3DArray import Detection3DArray


def plane_depth(rays_x: np.ndarray, rays_y: np.ndarray, world_T_camera: np.ndarray, plane_z: float, max_range_m: float) -> np.ndarray:
    """Depth (camera z, metres) of the plane world z = `plane_z` along each pixel's line of sight; 0 where the line of
    sight does not come down to it in front of the camera or meets it beyond `max_range_m`. `rays_x`, `rays_y`: each
    pixel's (u - cx) / fx and (v - cy) / fy in the undistorted picture."""
    rotation, origin = world_T_camera[:3, :3], world_T_camera[:3, 3]
    # a pixel's ray is (x, y, 1) in the camera; its height gain per unit of camera z is the world z row applied to it
    rise = rotation[2, 0] * rays_x + rotation[2, 1] * rays_y + rotation[2, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        depth = (plane_z - origin[2]) / rise
    depth[~np.isfinite(depth) | (depth <= 0.0) | (depth > max_range_m)] = 0.0
    return depth


def clear_base(depth: np.ndarray, rays_x: np.ndarray, rays_y: np.ndarray, world_T_camera: np.ndarray, centre_xy: tuple[float, float], radius_m: float) -> np.ndarray:
    """`depth` with no depth (0) where its table point lies within `radius_m` of the arm's base (`centre_xy`, world):
    the arm's own base is not a thing on the table. DimOS's scene registration builds each thing from its depth points
    and skips one with fewer than 10, so a detection there (on the real OpenYAM on 2026-11-27 the detector named
    the base's black connector "charger") gives no thing to pick."""
    if radius_m <= 0:
        return depth
    rotation, origin = world_T_camera[:3, :3], world_T_camera[:3, 3]
    x = origin[0] + depth * (rotation[0, 0] * rays_x + rotation[0, 1] * rays_y + rotation[0, 2])
    y = origin[1] + depth * (rotation[1, 0] * rays_x + rotation[1, 1] * rays_y + rotation[1, 2])
    depth[(x - centre_xy[0]) ** 2 + (y - centre_xy[1]) ** 2 < radius_m ** 2] = 0.0
    return depth


def table_height(markers: list[tuple[float, float]], now: float, window_s: float, default: float) -> float:
    """The table top's height: the tags' mean height when some were seen in the last `window_s`, else `default`.
    `markers`: (time, height) of tags seen."""
    recent = [z for t, z in markers if now - t <= window_s]
    return float(np.mean(recent)) if recent else float(default)


class TableDepthConfig(ModuleConfig):
    world_frame: str = "world"
    #: the table top's height in the world frame (each arm's origin stands bench.MOUNT_Z above it)
    table_z: float = 0.0
    #: things are placed at this height above the table top: the middle of a typical thing to pick (a 4 cm block)
    object_mid_height: float = 0.02
    #: depth pictures a second (the picture is undistorted and the depth computed for each)
    rate_hz: float = 5.0
    max_range_m: float = 2.0
    #: the arm's own base, in the world frame (each arm's origin), and how far around it is not the table: on the
    #: OpenYAM the base's black connector, seen from the table view, spread to 16 cm from the origin
    base_xy: tuple[float, float] = (0.0, 0.0)
    base_clear_radius_m: float = 0.16
    #: tags seen this recently set the table top's height
    marker_window_s: float = 5.0


class TableDepth(Module):
    """The camera's picture undistorted, its pinhole camera info, and the depth of the table under it (see above)."""

    config: TableDepthConfig

    color_image: In[Image]
    camera_info: In[CameraInfo]
    tf: In[TFMessage]
    #: DimOS's MarkerDetectionStreamModule's tags, in the world frame (only when the table has them)
    table_markers: In[Detection3DArray]

    table_color_image: Out[Image]
    table_camera_info: Out[CameraInfo]
    table_depth_image: Out[Image]

    @rpc
    def start(self) -> None:
        super().start()
        from dimos.evals.vqa.pointcloud_frame import _ImageRectifier   # DimOS's own, as its VQA evals undistort

        self._rectifier = _ImageRectifier()
        self._lock = threading.Lock()
        self._info: CameraInfo | None = None
        self._rays: tuple[tuple[Any, ...], np.ndarray, np.ndarray] | None = None
        self._markers: list[tuple[float, float]] = []
        self._last = 0.0
        self._sent = 0
        self._why = ""
        self.tfbuffer  # start buffering transforms now
        self.register_disposable(Disposable(self.camera_info.subscribe(lambda info: setattr(self, "_info", info))))
        self.register_disposable(Disposable(self.table_markers.subscribe(self._on_markers)))
        self.register_disposable(Disposable(self.color_image.subscribe(self._on_image)))

    def _on_markers(self, found: Detection3DArray) -> None:
        now = time.time()
        with self._lock:
            for detection in getattr(found, "detections", []) or []:
                position = detection.bbox.center.position
                self._markers.append((now, float(position.z)))
            self._markers = [m for m in self._markers if now - m[0] <= self.config.marker_window_s]

    def _on_image(self, image: Image) -> None:
        now = time.time()
        if now - self._last < 1.0 / self.config.rate_hz:
            return
        self._last = now
        info = self._info
        if info is None or not info.K or info.K[0] <= 0:
            self._why = "no camera info yet"
            return
        try:
            picture, pinhole = self._rectifier.rectify(image, info)
        except ValueError as error:
            self._why = f"cannot undistort: {error}"
            return
        camera = self.tfbuffer.get(self.config.world_frame, pinhole.frame_id, image.ts, 0.3)
        if camera is None:
            self._why = f"no {self.config.world_frame} -> {pinhole.frame_id} transform at the picture's time"
            return
        key = (pinhole.width, pinhole.height, tuple(pinhole.K))
        if self._rays is None or self._rays[0] != key:
            fx, fy, cx, cy = pinhole.K[0], pinhole.K[4], pinhole.K[2], pinhole.K[5]
            u, v = np.meshgrid(np.arange(pinhole.width, dtype=np.float64), np.arange(pinhole.height, dtype=np.float64))
            self._rays = (key, (u - cx) / fx, (v - cy) / fy)
        with self._lock:
            table = table_height(self._markers, now, self.config.marker_window_s, self.config.table_z)
        pose = camera.to_matrix()
        depth = plane_depth(self._rays[1], self._rays[2], pose, table + self.config.object_mid_height, self.config.max_range_m)
        depth = clear_base(depth, self._rays[1], self._rays[2], pose, self.config.base_xy, self.config.base_clear_radius_m)
        millimetres = np.clip(np.round(depth * 1000.0), 0, 65535).astype(np.uint16)
        self.table_color_image.publish(picture)
        self.table_camera_info.publish(pinhole)
        self.table_depth_image.publish(Image.from_numpy(millimetres, format=ImageFormat.DEPTH16, frame_id=pinhole.frame_id, ts=image.ts))
        self._sent += 1
        self._why = ""

    @rpc
    def table_depth_status(self) -> dict[str, Any]:
        """How many depth pictures were sent, the table height in use, and why none are sent, if so."""
        with self._lock:
            table = table_height(self._markers, time.time(), self.config.marker_window_s, self.config.table_z)
            tags = len(self._markers)
        return {"sent": self._sent, "table_z": round(table, 4), "from_tags": tags > 0, "plane_z": round(table + self.config.object_mid_height, 4), "why": self._why}
