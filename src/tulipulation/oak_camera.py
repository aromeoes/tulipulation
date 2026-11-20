"""A real Luxonis OAK as the project's wrist camera: colour, depth aligned to colour, camera info.

DimOS has no OAK or DepthAI module (not at the app's tag, not on upstream main, checked 2026-11-19), so this is
the driver of the owner's earlier project on this bench (`seeed-arm-web/seeed_arm_web/oak_camera.py`, which ran
there on an OAK-D-S2), as a module of the app. It publishes what the simulated wrist camera publishes: the same
stream names and types (`color_image`, `depth_image`, `camera_info`) in the same frame, so the camera panel, the
recorder and DimOS's scene registration work unchanged.

Colour is MJPEG-encoded and undistorted on the camera, so colour and depth share one pinhole model and the
stream fits a USB 2 link: 1280x720 colour at 15 pictures a second and depth at 5 (measured on this bench's
OAK-D-S2 on USB 2 on 2026-11-19: 89 colour and 29 depth frames in 6 s). The camera's pose is not published here:
it comes from the project's mount or calibration (camera_pose.py), as for the simulated camera.

Needs the `depthai` package (3.x) and the Luxonis udev rule, or DepthAI reports "Insufficient permissions".
"""

from __future__ import annotations

from datetime import timedelta
import threading
import time
from typing import Any

from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig
from dimos.core.stream import Out
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat
from dimos.utils.logging_config import setup_logger

logger = setup_logger()


class OakCameraConfig(ModuleConfig):
    device_id: str | None = None  # None: the first OAK found
    width: int = 1280
    height: int = 720
    fps: float = 15.0
    depth_fps: float = 5.0
    mjpeg_quality: int = 90
    #: the frame of both pictures (depth is aligned to colour): the simulated wrist camera's colour frame
    frame_id: str = "wrist_camera_color_optical_frame"


class OakCamera(Module):
    config: OakCameraConfig

    color_image: Out[Image]
    depth_image: Out[Image]
    camera_info: Out[CameraInfo]

    _info: CameraInfo | None = None
    _status: dict[str, Any] | None = None

    @rpc
    def start(self) -> None:
        super().start()
        self._status = {"device": None, "usb": None, "colour": 0, "depth": 0, "error": None, "since": time.time()}
        self._stop_event = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="oak-camera").start()

    @rpc
    def stop(self) -> None:
        # The capture threads see the event within 0.2 s and close the camera themselves:
        # closing takes a few seconds, and a blueprint stop only has five in total.
        self._stop_event.set()
        super().stop()

    @rpc
    def oak_status(self) -> dict[str, Any]:
        """The camera found, its USB speed, and how many pictures were published."""
        return dict(self._status or {})

    def _run(self) -> None:
        try:
            import depthai as dai
        except ImportError as error:
            self._status["error"] = f"the depthai package is not installed: {error}"
            logger.error("OAK camera: %s", self._status["error"])
            return

        config = self.config
        # After an unclean stop the OAK needs several seconds to re-enumerate.
        device = None
        while device is None and not self._stop_event.is_set():
            try:
                device = dai.Device(dai.DeviceInfo(config.device_id)) if config.device_id else dai.Device()
            except RuntimeError as error:
                self._status["error"] = f"no OAK ready: {error}"
                logger.warning("OAK not ready (%s); retrying in 4 s", error)
                self._stop_event.wait(4.0)
        if device is None:
            return
        self._status["error"] = None

        pipeline = dai.Pipeline(device)
        size = (config.width, config.height)
        color = (
            pipeline.create(dai.node.Camera)
            .build(dai.CameraBoardSocket.CAM_A)
            .requestOutput(size, dai.ImgFrame.Type.NV12, fps=config.fps, enableUndistortion=True)
        )
        stereo = pipeline.create(dai.node.StereoDepth)
        stereo.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
        stereo.setLeftRightCheck(True)
        for socket, stereo_input in (
            (dai.CameraBoardSocket.CAM_B, stereo.left),
            (dai.CameraBoardSocket.CAM_C, stereo.right),
        ):
            mono = pipeline.create(dai.node.Camera).build(socket)
            mono.requestOutput((640, 400), fps=config.depth_fps).link(stereo_input)
        color.link(stereo.inputAlignTo)
        depth_queue = stereo.depth.createOutputQueue(maxSize=2, blocking=False)
        encoder = pipeline.create(dai.node.VideoEncoder).build(
            color,
            frameRate=config.fps,
            profile=dai.VideoEncoderProperties.Profile.MJPEG,
            quality=config.mjpeg_quality,
        )
        color_queue = encoder.out.createOutputQueue(maxSize=4, blocking=False)
        pipeline.start()
        self._status.update(device=device.getDeviceName(), usb=str(device.getUsbSpeed()).split(".")[-1])
        logger.info(
            "OAK %s (USB %s): colour %dx%d @ %.0f Hz, depth @ %.0f Hz",
            self._status["device"], self._status["usb"], config.width, config.height, config.fps, config.depth_fps,
        )
        threading.Thread(target=self._depth_loop, args=(pipeline, depth_queue), daemon=True, name="oak-depth").start()
        self._color_loop(pipeline, color_queue)
        pipeline.stop()

    def _frames(self, pipeline: Any, queue: Any):  # type: ignore[no-untyped-def]
        """Yield (frame, wall-clock capture time) until the pipeline or the module stops."""
        import depthai as dai

        while not self._stop_event.is_set() and pipeline.isRunning():
            try:
                frame = queue.get(timedelta(seconds=0.2))
            except Exception:
                break
            if frame is not None:
                # Device timestamps are on the host steady clock: shift them to wall time.
                age = (dai.Clock.now() - frame.getTimestamp()).total_seconds()
                yield frame, time.time() - age
        if not self._stop_event.is_set():
            self._status["error"] = "the OAK's pipeline stopped (camera unplugged or crashed)"
            logger.error("OAK pipeline stopped (camera unplugged or crashed)")

    def _color_loop(self, pipeline: Any, queue: Any) -> None:
        import cv2

        last_info = 0.0
        for frame, ts in self._frames(pipeline, queue):
            rgb = cv2.cvtColor(cv2.imdecode(frame.getData(), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
            self.color_image.publish(Image.from_numpy(rgb, format=ImageFormat.RGB, frame_id=self.config.frame_id, ts=ts))
            self._status["colour"] += 1
            if self._info is not None and ts - last_info > 1.0:
                last_info = ts
                self.camera_info.publish(self._info.with_ts(ts))

    def _depth_loop(self, pipeline: Any, queue: Any) -> None:
        for frame, ts in self._frames(pipeline, queue):
            if self._info is None:
                # Undistorted colour and aligned depth share the frame's pinhole model.
                k = frame.getTransformation().getIntrinsicMatrix()
                fx, fy, cx, cy = k[0][0], k[1][1], k[0][2], k[1][2]
                self._info = CameraInfo(
                    height=self.config.height,
                    width=self.config.width,
                    distortion_model="plumb_bob",
                    D=[0.0] * 5,
                    K=[fx, 0.0, cx, 0.0, fy, cy, 0.0, 0.0, 1.0],
                    R=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
                    P=[fx, 0.0, cx, 0.0, 0.0, fy, cy, 0.0, 0.0, 0.0, 1.0, 0.0],
                    frame_id=self.config.frame_id,
                )
            self.depth_image.publish(Image.from_numpy(frame.getFrame(), format=ImageFormat.DEPTH16, frame_id=self.config.frame_id, ts=ts))
            self._status["depth"] += 1
