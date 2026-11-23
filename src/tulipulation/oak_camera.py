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


#: Luxonis's USB vendor id, and the product id an OAK shows before it is started (afterwards it is another device).
OAK_VENDOR, OAK_UNSTARTED = "03e7", "2485"
#: Opening the device, building and starting the pipeline may take this long (s); it normally takes five to ten.
BRING_UP_S = 40.0


def let_go(held: dict[str, Any]) -> None:
    """Close what a bring-up that failed or hung had opened, without waiting for it (closing can hang as well)."""
    def close() -> None:
        for key in ("pipeline", "device"):
            thing = held.get(key)
            try:
                if thing is not None:
                    (thing.stop if key == "pipeline" else thing.close)()
            except Exception:
                pass

    threading.Thread(target=close, daemon=True, name="oak-let-go").start()


def oak_on_usb(root: str = "/sys/bus/usb/devices") -> list[str]:
    """The product ids of the Luxonis devices on the USB bus right now."""
    from pathlib import Path

    found = []
    for node in Path(root).glob("*/idVendor"):
        try:
            if node.read_text().strip() == OAK_VENDOR:
                found.append((node.parent / "idProduct").read_text().strip())
        except OSError:
            pass
    return found


def settled(stop: threading.Event, quiet_s: float = 2.0, within_s: float = 20.0, look: Any = oak_on_usb) -> bool:
    """Wait until an unstarted OAK has been on the USB bus for `quiet_s` without a break. False when that did not
    happen within `within_s` (no OAK on USB at all, or one that keeps coming and going): the caller tries anyway."""
    end, since = time.time() + within_s, None
    while time.time() < end and not stop.is_set():
        if OAK_UNSTARTED in look():
            since = since or time.time()
            if time.time() - since >= quiet_s:
                return True
        else:
            since = None
        stop.wait(0.25)
    return False


def open_within(opening: Any, seconds: float) -> Any:
    """Run `opening()` and return what it returns, or raise RuntimeError when it fails or does not come back in time
    (the call is left behind in its thread: it cannot be interrupted)."""
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["device"] = opening()
        except Exception as error:      # whatever depthai raises: it is said, and tried again
            box["error"] = error

    worker = threading.Thread(target=work, daemon=True, name="oak-open")
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        raise RuntimeError(f"the camera did not answer in {seconds:.0f} s")
    if "error" in box:
        raise RuntimeError(str(box["error"]))
    return box["device"]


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
        # After a stop the OAK leaves the USB bus and comes back unstarted, which takes seconds. A project that is
        # started again right away (a mount change, a relaunch) used to ask for the device in the middle of that, and
        # depthai then never returned, with no error: the run had no camera for good (2026-11-22 in Device(); in the
        # recorded run of 2026-11-23 after the device was open, before the pipeline ran). So the whole bring-up (open,
        # build, start) has a time limit; when it is not done in time, or fails, the device is let go and it is tried
        # again once the OAK is back and quiet on USB. Each step is logged, so a hang says where it was.
        device = pipeline = None
        tries = 0
        while pipeline is None and not self._stop_event.is_set():
            tries += 1
            settled(self._stop_event)
            held: dict[str, Any] = {}
            try:
                device, pipeline, color_queue, depth_queue = open_within(lambda: self._bring_up(dai, config, held, tries), BRING_UP_S)
            except RuntimeError as error:
                pipeline = None
                self._status["error"] = f"no OAK ready (try {tries}): {error}"
                logger.warning("OAK not ready on try %d (%s); letting it go and trying again in 4 s", tries, error)
                let_go(held)
                self._stop_event.wait(4.0)
        if pipeline is None:
            return
        self._status["error"] = None
        self._status.update(device=device.getDeviceName(), usb=str(device.getUsbSpeed()).split(".")[-1], tries=tries)
        logger.info(
            "OAK %s (USB %s): colour %dx%d @ %.0f Hz, depth @ %.0f Hz (try %d)",
            self._status["device"], self._status["usb"], config.width, config.height, config.fps, config.depth_fps, tries,
        )
        threading.Thread(target=self._depth_loop, args=(pipeline, depth_queue), daemon=True, name="oak-depth").start()
        self._color_loop(pipeline, color_queue)
        pipeline.stop()

    def _bring_up(self, dai: Any, config: Any, held: dict[str, Any], tries: int) -> tuple[Any, Any, Any, Any]:
        """Open the OAK, build the pipeline (colour as MJPEG, depth aligned to colour) and start it. What is open is
        kept in `held`, so that a bring-up that does not finish in time can be let go."""
        logger.info("OAK: opening the device (try %d)", tries)
        device = dai.Device(dai.DeviceInfo(config.device_id)) if config.device_id else dai.Device()
        held["device"] = device
        pipeline = dai.Pipeline(device)
        held["pipeline"] = pipeline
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
        logger.info("OAK: starting the pipeline")
        pipeline.start()
        return device, pipeline, color_queue, depth_queue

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
