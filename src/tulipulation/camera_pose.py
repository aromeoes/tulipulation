"""Where the app believes each camera is: published on tf for perception and for the 3D view.

Perception places what it sees with the transform world <- camera. In simulation DimOS's
MuJoCo module publishes that transform from the simulator's own state, which a real camera
never has. `CameraPoses` publishes it instead from what the project knows: the calibrated
pose once the camera is calibrated, the mount's numbers until then. A camera on the gripper
is published relative to the hand (so it moves with the arm), a fixed one relative to the world.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import numpy as np
from scipy.spatial.transform import Rotation

from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig
from dimos.core.stream import Out
from dimos.msgs.tf2_msgs.TFMessage import TFMessage
from dimos.simulation.engines import mujoco_sim_module as stock


class CameraPosesConfig(ModuleConfig):
    #: one per camera: {"frame": child frame, "parent": tf parent, "translation_xyz": [...], "rotation_xyzw": [...]}
    cameras: list[dict[str, Any]] = []
    rate_hz: float = 30.0


class CameraPoses(Module):
    config: CameraPosesConfig

    tf: Out[TFMessage]

    @rpc
    def start(self) -> None:
        super().start()
        self._stop = threading.Event()
        self._matrices = []
        for camera in self.config.cameras:
            matrix = np.eye(4)
            matrix[:3, :3] = Rotation.from_quat(camera["rotation_xyzw"]).as_matrix()
            matrix[:3, 3] = camera["translation_xyz"]
            self._matrices.append((camera["parent"], camera["frame"], matrix))
        self._thread = threading.Thread(target=self._run, daemon=True, name="camera-poses")
        self._thread.start()

    def _run(self) -> None:
        period = 1.0 / self.config.rate_hz
        while not self._stop.is_set():
            now = time.time()
            if self._matrices:
                self.tf.publish(TFMessage(*[stock._transform_from_matrix(matrix, frame_id=parent, child_frame_id=frame, ts=now) for parent, frame, matrix in self._matrices]))
            self._stop.wait(period)

    @rpc
    def stop(self) -> None:
        self._stop.set()
        super().stop()

    @rpc
    def camera_poses(self) -> list[dict[str, Any]]:
        return list(self.config.cameras)
