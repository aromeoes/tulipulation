"""A test probe module: what a keyboard teleop publishes, plus taps for evidence.

It publishes the two streams `KeyboardTeleopModule` publishes (`ee_twist_command`,
`gripper_command`), so a jog here goes through the same wiring as a key press, and it
listens to the camera, the simulator's true body poses and the coordinator's joint state
so a driver script can read them back over RPC.
"""

from __future__ import annotations

from pathlib import Path
import threading
import time
from typing import Any

import numpy as np
from reactivex.disposable import Disposable

from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.core.stream import In, Out
from dimos.msgs.geometry_msgs.TwistStamped import TwistStamped
from dimos.msgs.sensor_msgs.Image import Image
from dimos.msgs.sensor_msgs.JointState import JointState
from dimos.msgs.std_msgs.Float32 import Float32
from dimos.msgs.tf2_msgs.TFMessage import TFMessage
from dimos.msgs.vision_msgs.Detection2DArray import Detection2DArray
from dimos.msgs.vision_msgs.Detection3DArray import Detection3DArray


class BenchProbe(Module):
    ee_twist_command: Out[TwistStamped]
    gripper_command: Out[Float32]

    color_image: In[Image]
    depth_image: In[Image]
    body_poses: In[TFMessage]
    coordinator_joint_state: In[JointState]
    coordinator_joint_command: In[JointState]
    detections_2d: In[Detection2DArray]
    detections_3d: In[Detection3DArray]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._lock = threading.Lock()
        self._color: Image | None = None
        self._depth: Image | None = None
        self._bodies: dict[str, list[float]] = {}
        self._lowest: dict[str, list[float]] = {}
        self._history: list[tuple[float, dict[str, list[float]], dict[str, float]]] = []
        self._history_at = 0.0
        self._joints: dict[str, float] = {}
        self._boxes: list[dict[str, Any]] = []
        self._objects: dict[str, dict[str, Any]] = {}
        self._counts = {"color_image": 0, "depth_image": 0, "joint_state": 0, "joint_command": 0}

    @rpc
    def start(self) -> None:
        super().start()
        for port, handler in (
            (self.color_image, self._on_color),
            (self.depth_image, self._on_depth),
            (self.body_poses, self._on_bodies),
            (self.coordinator_joint_state, self._on_joints),
            (self.coordinator_joint_command, self._on_command),
            (self.detections_2d, self._on_boxes),
            (self.detections_3d, self._on_objects),
        ):
            self.register_disposable(Disposable(port.subscribe(handler)))

    def _on_color(self, image: Image) -> None:
        with self._lock:
            self._color = image
            self._counts["color_image"] += 1

    def _on_depth(self, image: Image) -> None:
        with self._lock:
            self._depth = image
            self._counts["depth_image"] += 1

    def _on_bodies(self, message: TFMessage) -> None:
        with self._lock:
            now = time.time()
            if now - self._history_at >= 0.1:
                self._history_at = now
                row = {t.child_frame_id: [t.translation.x, t.translation.y, t.translation.z] for t in message.transforms}
                self._history.append((now, row, dict(self._joints)))
                del self._history[:-3000]
            for transform in message.transforms:
                t, q = transform.translation, transform.rotation
                self._bodies[transform.child_frame_id] = [t.x, t.y, t.z, q.x, q.y, q.z, q.w]
                low = self._lowest.get(transform.child_frame_id)
                if low is None or t.z < low[2]:
                    self._lowest[transform.child_frame_id] = [t.x, t.y, t.z]

    def _on_joints(self, state: JointState) -> None:
        with self._lock:
            self._joints.update(zip(state.name, state.position, strict=False))
            self._counts["joint_state"] += 1

    def _on_command(self, _command: JointState) -> None:
        with self._lock:
            self._counts["joint_command"] += 1

    def _on_boxes(self, message: Detection2DArray) -> None:
        boxes = []
        for detection in message.detections:
            hypothesis = detection.results[0].hypothesis if detection.results else None
            center = detection.bbox.center.position
            boxes.append(
                {
                    "class_id": str(hypothesis.class_id) if hypothesis else "",
                    "score": float(hypothesis.score) if hypothesis else 0.0,
                    "box_xywh": [center.x, center.y, detection.bbox.size_x, detection.bbox.size_y],
                }
            )
        with self._lock:
            self._boxes = boxes

    def _on_objects(self, message: Detection3DArray) -> None:
        objects = {}
        for detection in message.detections:
            hypothesis = detection.results[0].hypothesis if detection.results else None
            center, size = detection.bbox.center.position, detection.bbox.size
            objects[str(detection.id)] = {
                "name": str(hypothesis.class_id) if hypothesis else "",
                "score": float(hypothesis.score) if hypothesis else 0.0,
                "center": [center.x, center.y, center.z],
                "size": [size.x, size.y, size.z],
            }
        with self._lock:
            self._objects = objects

    @rpc
    def detections(self) -> dict[str, Any]:
        """The scene registration's latest output: 2D boxes of the last pass, 3D objects by id."""
        with self._lock:
            return {"boxes": list(self._boxes), "objects": dict(self._objects)}

    @rpc
    def truth(self) -> dict[str, list[float]]:
        """The simulator's true body poses: name -> [x, y, z, qx, qy, qz, qw] in the world."""
        with self._lock:
            return {name: list(pose) for name, pose in self._bodies.items()}

    @rpc
    def lowest(self, reset: bool = True) -> dict[str, list[float]]:
        """Each tracked body's position when it was lowest since the last call: name -> [x, y, z]."""
        with self._lock:
            lowest = {name: list(pose) for name, pose in self._lowest.items()}
            if reset:
                self._lowest = {}
        return lowest

    @rpc
    def history(self, reset: bool = True) -> list[tuple[float, dict[str, list[float]], dict[str, float]]]:
        """Samples at 10 Hz since the last call: (time, body positions, joint positions)."""
        with self._lock:
            history = list(self._history)
            if reset:
                self._history = []
        return history

    @rpc
    def joints(self) -> dict[str, float]:
        """The coordinator's latest joint positions."""
        with self._lock:
            return dict(self._joints)

    @rpc
    def counts(self) -> dict[str, int]:
        """Messages seen so far on each tapped stream."""
        with self._lock:
            return dict(self._counts)

    @rpc
    def save_frame(self, prefix: str) -> dict[str, Any]:
        """Write the latest colour picture to <prefix>.png and depth (metres) to <prefix>_depth.npy."""
        import cv2

        with self._lock:
            color, depth = self._color, self._depth
        if color is None:
            return {"saved": False}
        Path(prefix).parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(f"{prefix}.png", cv2.cvtColor(np.asarray(color.data), cv2.COLOR_RGB2BGR))
        result: dict[str, Any] = {"saved": True, "ts": color.ts, "shape": list(color.data.shape)}
        if depth is not None:
            np.save(f"{prefix}_depth.npy", np.asarray(depth.data, dtype=np.float32))
            result["depth_range_m"] = [float(np.nanmin(depth.data)), float(np.nanmax(depth.data))]
        return result

    @rpc
    def jog(self, linear: list[float], angular: list[float], seconds: float) -> int:
        """Publish one end-effector twist (m/s, rad/s) at 50 Hz for `seconds`, then a zero twist."""
        sent = 0
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.ee_twist_command.publish(TwistStamped(linear=list(linear), angular=list(angular)))
            sent += 1
            time.sleep(0.02)
        self.ee_twist_command.publish(TwistStamped(linear=[0.0] * 3, angular=[0.0] * 3))
        return sent

    @rpc
    def gripper(self, opening: float) -> None:
        """Publish a normalized gripper opening: 1.0 open, 0.0 closed."""
        self.gripper_command.publish(Float32(data=float(opening)))
