"""The bench's simulator: DimOS's MujocoSimModule plus what a multi-camera bench needs.

`MujocoSimModule` publishes one camera. Its engine can render several (it takes a list of
cameras), so `BenchSim` registers the project's other cameras with the same engine and
publishes each on its own streams (`cam1_color_image`, `cam1_camera_info`, tf frame
`cam1_color_optical_frame`, ...). The first camera stays on DimOS's stock streams.

Two scene tools for the app and its checks: `move_body` puts a free object somewhere, and
`reset` (stock) puts everything back.
"""

from __future__ import annotations

import math
import os
import threading
import time
from typing import Any

import numpy as np
from scipy.spatial.transform import Rotation

from dimos.core.core import rpc
from dimos.core.stream import Out
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat
from dimos.msgs.tf2_msgs.TFMessage import TFMessage
from dimos.simulation.engines import mujoco_sim_module as stock
from dimos.simulation.engines.mujoco_engine import CameraConfig
from dimos.simulation.engines.mujoco_sim_module import MujocoSimModule, MujocoSimModuleConfig

_RX180 = Rotation.from_euler("x", 180, degrees=True)


class BenchSimConfig(MujocoSimModuleConfig):
    #: Names of the MJCF cameras beyond the first (camera_name), each published on <name>_* streams.
    extra_cameras: list[str] = []
    #: The no-GPU mode for this run, when not taken from the environment: {"camera_hz": 5, "shadows": False}.
    software: dict[str, Any] | None = None
    #: The scene's own data for the things that can be on this bench (bench.on_the_bench): body -> {label, look_for, ...}.
    things: dict[str, dict[str, Any]] = {}


class BenchSim(MujocoSimModule):
    config: BenchSimConfig

    cam1_color_image: Out[Image]
    cam1_camera_info: Out[CameraInfo]
    cam2_color_image: Out[Image]
    cam2_camera_info: Out[CameraInfo]
    cam3_color_image: Out[Image]
    cam3_camera_info: Out[CameraInfo]

    @rpc
    def start(self) -> None:
        # Without a GPU the pictures are drawn in software inside the physics loop, and the simulation waits for
        # each one. The container's entrypoint then asks for fewer pictures (shared between the cameras) and for
        # no shadow maps, which are most of a picture's cost (docs/docker.md, "Without a GPU"). In that mode the
        # simulation also makes up the time each picture took (sim_keep_time.py). Unset: stock, as before.
        # A run can be given the same mode through its config (`software`), which is how the checks exercise it.
        chosen = dict(self.config.software or {})
        hz = int(float(chosen.get("camera_hz") or os.environ.get("TULIP_SIM_CAMERA_HZ") or 0))
        no_shadows = chosen.get("shadows") is False or (not chosen and os.environ.get("TULIP_SIM_SHADOWS") == "0")
        keep_time = bool(chosen) or os.environ.get("TULIP_SIM_SHADOWS") == "0" or os.environ.get("TULIP_SIM_MODE") == "software"
        self._software = {"camera_hz": hz, "shadows": not no_shadows, "keeps_time": keep_time} if (hz > 0 or no_shadows or keep_time) else None
        if hz > 0:
            self.config.fps = max(1, hz // (1 + len(self.config.extra_cameras)))
        extra = [
            CameraConfig(name=name, width=self.config.width, height=self.config.height, fps=float(self.config.fps), base_body_name=self.config.base_frame_id)
            for name in self.config.extra_cameras
        ]
        # MujocoSimModule builds its engine with the one camera it publishes; the engine takes a list.
        original = stock.MujocoEngine

        def engine_with_cameras(**kwargs: Any):
            kwargs["cameras"] = [*kwargs.get("cameras", []), *extra]
            if no_shadows and kwargs.get("model") is not None:
                kwargs["model"].light_castshadow[:] = 0
            if keep_time:
                from tulipulation.sim_keep_time import keeping_time

                return keeping_time(original, make_up=chosen.get("make_up", True) is not False, pretend_draw_s=float(chosen.get("pretend_draw_ms") or 0) / 1000.0)(**kwargs)
            return original(**kwargs)

        stock.MujocoEngine = engine_with_cameras  # type: ignore[assignment]
        try:
            super().start()
        finally:
            stock.MujocoEngine = original  # type: ignore[assignment]
        self._extra_threads = []
        for name in self.config.extra_cameras:
            thread = threading.Thread(target=self._publish_extra, args=(name,), daemon=True, name=f"bench-sim-{name}")
            thread.start()
            self._extra_threads.append(thread)

    def _publish_tf(self, ts: float, frame: Any) -> None:
        """The simulator's own camera pose goes out as `<camera>_truth_optical_frame` only: where the camera is
        for perception is the project's business (its mount or its calibration, see camera_pose.py), as on hardware."""
        if frame is not None:
            rotation = Rotation.from_matrix(frame.cam_mat.reshape(3, 3)) * _RX180
            matrix = np.eye(4)
            matrix[:3, :3] = rotation.as_matrix()
            matrix[:3, 3] = frame.cam_pos
            self.tf.publish(TFMessage(stock._transform_from_matrix(matrix, frame_id="world", child_frame_id=f"{self.config.camera_name}_truth_optical_frame", ts=ts)))
        bodies = self._body_transforms()
        if bodies:
            self.body_poses.publish(TFMessage(*bodies))

    def _publish_extra(self, name: str) -> None:
        engine = self._engine
        color: Out[Image] = getattr(self, f"{name}_color_image")
        info_out: Out[CameraInfo] = getattr(self, f"{name}_camera_info")
        frame_id = f"{name}_color_optical_frame"
        truth_id = f"{name}_truth_optical_frame"
        interval = 1.0 / self.config.fps
        last, last_info, info = 0.0, 0.0, None
        while not self._stop_event.is_set() and engine is not None:
            try:
                frame = engine.read_camera(name) if engine.connected else None
            except RuntimeError:
                return
            if frame is None or frame.timestamp <= last:
                self._stop_event.wait(timeout=interval * 0.25)
                continue
            last = frame.timestamp
            color.publish(Image(data=frame.rgb, format=ImageFormat.RGB, frame_id=frame_id, ts=frame.timestamp))
            rotation = Rotation.from_matrix(frame.cam_mat.reshape(3, 3)) * _RX180
            matrix = np.eye(4)
            matrix[:3, :3] = rotation.as_matrix()
            matrix[:3, 3] = frame.cam_pos
            self.tf.publish(TFMessage(stock._transform_from_matrix(matrix, frame_id="world", child_frame_id=truth_id, ts=frame.timestamp)))
            if info is None:
                height, width = self.config.height, self.config.width
                focal = height / (2.0 * math.tan(math.radians(frame.fovy) / 2.0))
                info = CameraInfo.from_intrinsics(fx=focal, fy=focal, cx=width / 2.0, cy=height / 2.0, width=width, height=height, frame_id=frame_id)
            if time.monotonic() - last_info > 1.0:
                last_info = time.monotonic()
                info_out.publish(CameraInfo(height=info.height, width=info.width, distortion_model=info.distortion_model, D=info.D, K=info.K, P=info.P, frame_id=frame_id, ts=frame.timestamp))
            self._stop_event.wait(timeout=interval * 0.5)

    @rpc
    def move_body(self, name: str, position: list[float]) -> bool:
        """Put a free object (block35, box_tall, ...) at [x, y, z] in the world, upright and at rest."""
        import mujoco

        engine = self._engine
        if engine is None:
            return False
        model, data = engine.model, engine.data
        body = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name)
        if body < 0 or model.body_jntnum[body] != 1:
            return False
        joint = model.body_jntadr[body]
        if model.jnt_type[joint] != mujoco.mjtJoint.mjJNT_FREE:
            return False
        q, v = model.jnt_qposadr[joint], model.jnt_dofadr[joint]
        with engine._lock:
            data.qpos[q : q + 3] = [float(x) for x in position]
            data.qvel[v : v + 6] = 0.0
        return True

    @rpc
    def scene_things(self) -> dict[str, Any]:
        """What is on the simulated bench now, with the words each thing is looked for by.

        Only bodies that exist in the running scene are named: when the scene's objects change, this follows.
        `words` is what a project looks for before the user changes anything."""
        import mujoco

        engine = self._engine
        present = {}
        for name, entry in self.config.things.items():
            if engine is None or mujoco.mj_name2id(engine.model, mujoco.mjtObj.mjOBJ_BODY, name) >= 0:
                present[name] = entry
        words: list[str] = []
        for entry in present.values():
            for word in entry.get("look_for") or []:
                if word.lower() not in [w.lower() for w in words]:
                    words.append(word)
        return {"things": present, "words": words, "running": engine is not None}

    @rpc
    def sim_status(self) -> dict[str, Any]:
        """The simulator's mode and how it keeps time: stock, or the no-GPU mode with its made-up steps."""
        engine = self._engine
        out: dict[str, Any] = {"mode": "software" if self._software else "stock", "settings": self._software, "camera_hz": float(self.config.fps),
                               "sim_time": float(engine.data.time) if engine is not None else None, "wall_time": time.time()}
        kept = getattr(engine, "kept", None)
        if kept is not None:
            elapsed = max(1e-6, time.time() - kept["since"])
            out.update(steps=kept["steps"], made_up_steps=kept["made_up"], skipped_s=round(kept["skipped_s"], 3), hook_errors=kept["hook_errors"],
                       real_time_factor=round(kept["steps"] / float(engine._control_frequency) / elapsed, 3), since_s=round(elapsed, 1))
        return out

    @rpc
    def sim_clock(self) -> list[float]:
        """[simulated seconds, wall seconds, pictures a second asked for]: two calls tell how fast the simulation runs."""
        return [float(self._engine.data.time) if self._engine is not None else 0.0, time.time(), float(self.config.fps)]

    @rpc
    def camera_views(self) -> list[str]:
        """The cameras this simulator publishes, first one first."""
        return [self.config.camera_name, *self.config.extra_cameras]
