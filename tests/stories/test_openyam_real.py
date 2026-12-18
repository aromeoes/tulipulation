"""The OpenYAM on real hardware, offline: no Desktop, no arm, no bus opened.

The app runs the OpenYAM through DimOS's OpenYamConnection on a SocketCAN interface (a gs_usb USB-CAN adapter such
as the MKS CANable 2.0, `can0`), as DimOS's own openyam blueprints do. The server finds the adapter's interface in
sysfs and refuses a launch unless it is up at 1 Mbit/s (bringing it up needs root). Home on the real arm is the
folded rest pose, 0.02 rad above the elbow's stop, where the planner's collision shapes do not touch.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import time

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "server"))
os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-openyam-real-"))

generator = pytest.importorskip("tulipulation.generator")
from tulipulation import arms  # noqa: E402


def _modules(blueprint) -> list[str]:
    return sorted({entry.module.__name__ for entry in blueprint.blueprints})


def test_a_confirmed_openyam_launch_names_a_socketcan_interface():
    now = time.time()
    ok = generator.real_request({"real": {"connection": "openyam", "can_port": "can0", "confirmed_at": now}})
    assert ok and ok["can_port"] == "can0"
    for port in ("/dev/ttyACM0", "can0; reboot", "", "eth0"):
        assert generator.real_request({"real": {"connection": "openyam", "can_port": port, "confirmed_at": now}}) is None, port
    stale = now - generator.REAL_WINDOW_S - 5
    assert generator.real_request({"real": {"connection": "openyam", "can_port": "can0", "confirmed_at": stale}}) is None
    # the B601-DM's rule is unchanged: its bridge's serial port
    assert generator.real_request({"real": {"connection": "b601_dm", "can_port": "/dev/ttyACM0", "confirmed_at": now}})
    assert generator.real_request({"real": {"connection": "b601_dm", "can_port": "can0", "confirmed_at": now}}) is None


def test_the_real_variant_drives_the_openyam_through_dimos_openyam_connection():
    real = _modules(generator.build_real({"arm": "openyam"}, {"connection": "openyam", "can_port": "can0"}))
    mock = _modules(generator.build_real({"arm": "openyam"}, {"connection": "mock"}))
    assert "OpenYamConnection" in real and "B601DMConnection" not in real and "DamiaoTwistCoordinator" in real, real
    assert "MockJointConnection" in mock and "OpenYamConnection" not in mock, mock
    assert "B601DMConnection" in _modules(generator.build_real({"arm": "b601"}, {"connection": "b601_dm", "can_port": "/dev/ttyACM0"}))
    # an arm is only ever driven through its own connection, and an arm without one is refused
    with pytest.raises(ValueError):
        generator.build_real({"arm": "openyam"}, {"connection": "b601_dm", "can_port": "/dev/ttyACM0"})
    with pytest.raises(ValueError):
        generator.build_real({"arm": "b601"}, {"connection": "openyam", "can_port": "can0"})
    with pytest.raises(ValueError):
        generator.build_real({"arm": "xarm7"}, {"connection": "mock"})


def test_the_real_openyam_keeps_dimos_jaw_and_rests_folded():
    real, simulated = arms.spec("openyam", real=True), arms.spec("openyam")
    # DimOS's real gripper task (openyam/blueprints/basic.py) and the URDF's jaw range, which the connection maps onto
    assert real.gripper_task.params == {"open_at": "lower"} and not simulated.gripper_task.params
    jaw = {j.name: (j.lower, j.upper) for j in real.model.model.load().joints}["arm/joint7"]
    assert jaw == pytest.approx((0.01081, 0.0594641))
    # Home: folded, the elbow just above its stop
    assert real.view_joints == [0.0, 0.0, arms.REAL_OPENYAM_ELBOW_LIFT, 0.0, 0.0, 0.0] and 0.0 < arms.REAL_OPENYAM_ELBOW_LIFT <= 0.03
    assert simulated.view_joints != real.view_joints


def test_the_planner_accepts_the_real_home_and_still_guards_the_wrist_against_the_upper_arm():
    from dimos.manipulation.manipulation_module import ManipulationModuleConfig
    from dimos.manipulation.planning.factory import create_planning_specs, create_world
    from dimos.msgs.sensor_msgs.JointState import JointState

    spec = arms.spec("openyam", real=True)
    config = ManipulationModuleConfig(model=spec.model, planning_timeout=10.0, visualization={"backend": "none"}, world_frame="world", trajectory_parametrization={"backend": "simple_trapezoid"})
    world = create_world(backend=config.world_backend, visualization=config.visualization)
    specs = create_planning_specs(world=world, world_backend=config.world_backend, planner=config.planner, kinematics=config.kinematics, trajectory_parametrization=config.trajectory_parametrization)
    monitor = specs.world_monitor
    monitor.load_model(config.model)
    monitor.finalize(None, operator=None)
    names = list(next(iter(monitor.planning_groups.list())).joint_names)

    def free(q):
        return monitor.is_state_valid(JointState({"name": names, "position": [float(v) for v in q]}))

    assert free(spec.view_joints), "the real Home is in collision for the planner"
    # the arm at rest as it read on 2026-11-26 (elbow 0.006 rad above its stop)
    assert free([-0.123, -0.007, 0.006, 0.015, -0.011, 0.091])
    # exactly on the stop the upper arm's and the wrist's shapes touch: that is why Home is lifted, not the pair dropped
    assert not free([0.0] * 6)
    # with the elbow folded, tipping the wrist down into the upper arm is still refused
    assert not free([0.0, 0.0, 0.02, -0.14, 0.0, 0.0])


def test_the_real_planner_plans_from_the_arm_at_rest_on_its_stops():
    """The planner refuses a start outside its limits ("Invalid start configuration requested, cannot plan!", seen on
    the mock connection on 2026-11-26): the arm at rest reads joint 2 just below 0, and the jaw's closed and open ends
    come through the joint state's float32 just past the URDF's. The planner's model tolerates both; the coordinator's
    keeps the URDF's limits."""
    import numpy as np
    from dimos.manipulation.manipulation_module import ManipulationModuleConfig
    from dimos.manipulation.planning.factory import create_planning_specs, create_world

    spec = arms.spec("openyam", real=True)
    assert spec.planner_model is not None and arms.spec("openyam").planner_model is None and arms.spec("b601", real=True).planner_model is None
    exact = {j.name: (j.lower, j.upper) for j in spec.model.model.load().joints}
    assert exact["arm/yam_joint2"][0] == 0.0 and exact["arm/joint7"] == pytest.approx((0.01081, 0.0594641))

    def scene_for(model):
        config = ManipulationModuleConfig(model=model, planning_timeout=10.0, visualization={"backend": "none"}, world_frame="world", trajectory_parametrization={"backend": "simple_trapezoid"})
        world = create_world(backend=config.world_backend, visualization=config.visualization)
        specs = create_planning_specs(world=world, world_backend=config.world_backend, planner=config.planner, kinematics=config.kinematics, trajectory_parametrization=config.trajectory_parametrization)
        specs.world_monitor.load_model(config.model)
        specs.world_monitor.finalize(None, operator=None)
        context = specs.world_monitor.world.scratch_context()
        return specs.world_monitor.world, context

    rest = [-0.123, -0.007, 0.006, 0.015, -0.011, 0.091]
    closed, opened = float(np.float32(0.0594641)), float(np.float32(0.01081))
    # the planner's world holds the finger at 0 when it has no reading for it (the spike's finding; every plan was refused
    # on the mock connection until the planner's jaw range started at 0)
    starts = {"at rest, jaw closed": rest + [closed], "at rest, jaw open": rest + [opened], "DimOS's home, jaw closed": [0.0, 1.047, 1.047, 0.0, 0.0, 0.0, closed], "at rest, jaw at 0": rest + [0.0]}
    for model, accepts in ((spec.planner_model, True), (spec.model, False)):
        world, context = scene_for(model)
        with context as ctx:
            scene = world._query_context(ctx).getScene()
            verdicts = {label: bool(scene.isValidConfiguration(np.array(q, dtype=float))) for label, q in starts.items()}
        assert all(v == accepts for v in verdicts.values()), (accepts, verdicts)


def _fake_sys(root: Path, interface: str, usb: str) -> Path:
    """A sysfs with one USB device and its SocketCAN interface, as the kernel's gs_usb driver lays it out."""
    device = root / "devices/pci0000:80/0000:80:14.0/usb3/3-6"
    (device / "3-6:1.0").mkdir(parents=True)
    vendor, product = usb.split(":")
    (device / "idVendor").write_text(vendor + "\n")
    (device / "idProduct").write_text(product + "\n")
    (device / "product").write_text("canable gs_usb\n")
    usb_link = root / "bus/usb/devices/3-6"
    usb_link.parent.mkdir(parents=True)
    usb_link.symlink_to(device)
    net = root / "class/net" / interface
    net.mkdir(parents=True)
    (net / "device").symlink_to(device / "3-6:1.0")
    (root / "class/video4linux").mkdir(parents=True)
    return root


def test_the_server_finds_the_canable_and_its_interface(tmp_path):
    import hardware

    sys_root = _fake_sys(tmp_path / "sys", "can0", "1d50:606f")
    (tmp_path / "dev").mkdir()
    found = hardware.scan(sys_root=sys_root, dev_root=tmp_path / "dev")
    assert found["arms"]["openyam"]["found"] and "1d50:606f" in found["arms"]["openyam"]["how"], found["arms"]
    assert found["can"] == ["can0"]
    assert hardware.can_interface_of("1d50:606f", sys_root=sys_root) == "can0"
    assert hardware.can_interface_of("2e88:4603", sys_root=sys_root) is None
    # a CAN interface on another adapter: maybe an OpenYAM, not claimed as one
    other = hardware.scan(sys_root=_fake_sys(tmp_path / "other", "can1", "1234:5678"), dev_root=tmp_path / "dev")
    assert other["arms"]["openyam"]["found"] is False


@pytest.mark.parametrize(
    "link, says",
    [
        ({"up": True, "bitrate": 1_000_000, "state": "ERROR-ACTIVE"}, None),
        ({"up": False, "bitrate": None, "state": None}, "is down"),
        ({"up": True, "bitrate": 500_000, "state": "ERROR-ACTIVE"}, "up at 500000 bit/s"),
        ({"up": True, "bitrate": 1_000_000, "state": "BUS-OFF"}, "BUS-OFF"),
    ],
)
def test_a_real_openyam_launch_needs_its_interface_up_at_1_mbit(monkeypatch, link, says):
    import api

    monkeypatch.setattr(api.hardware, "can_interface_of", lambda usb: "can0" if usb == "1d50:606f" else None)
    monkeypatch.setattr(api.hardware, "can_link", lambda interface: dict(link))
    if says is None:
        real = api.real_launch({"arm": "openyam"}, {"real": True})
        assert real["connection"] == "openyam" and real["can_port"] == "can0"
        assert generator.real_request({"real": real}) == real
        return
    with pytest.raises(api.ApiError) as refused:
        api.real_launch({"arm": "openyam"}, {"real": True})
    assert refused.value.status == 409 and says in refused.value.message, refused.value.message
    if not link["up"] or link["bitrate"] != 1_000_000:
        assert "sudo ip link set can0 type can bitrate 1000000" in refused.value.message


def test_a_real_openyam_launch_without_the_adapter_is_refused(monkeypatch):
    import api

    monkeypatch.setattr(api.hardware, "can_interface_of", lambda usb: None)
    with pytest.raises(api.ApiError) as refused:
        api.real_launch({"arm": "openyam"}, {"real": True})
    assert refused.value.status == 409 and "1d50:606f" in refused.value.message
    with pytest.raises(api.ApiError) as xarm:
        api.real_launch({"arm": "xarm7"}, {"real": True})
    assert xarm.value.status == 400 and "Seeed B601-DM and the OpenYAM" in xarm.value.message, xarm.value.message


def test_the_page_knows_the_openyam_connection_as_real():
    page = (REPO / "frontend" / "app.js").read_text()
    assert "var REAL_CONNECTIONS = ['B601DMConnection', 'OpenYamConnection'];" in page
    assert "p.arm === 'b601'" not in page and "p.arm !== 'b601'" not in page
    import api

    assert {a["id"] for a in api.ARMS if a.get("real")} == set(api.REAL_ARMS) == set(generator.REAL_CONNECTIONS)
    assert {known["connection"] for known in api.REAL_ARMS.values()} == set(generator.REAL_CONNECTIONS.values())


# ───────── the OpenYAM's own wrist camera: a USB camera through DimOS's WebcamModule ─────────

WRIST = {"type": "uvc", "mount": {"parent": "gripper", "fwd": -5.0, "left": 0.0, "up": 5.0, "tilt": 20.0, "pan": 0.0, "roll": 0.0}}


def test_the_real_openyam_runs_its_usb_wrist_camera_through_dimos_webcam_module():
    """As DimOS's OpenYAM blueprints (learning_collection.py, learning_rollout.py): WebcamModule on the wrist camera,
    here with the device's stable path, no transform of its own (the app's CameraPoses places its frame), no depth, so
    no hand-eye calibration and no scene registration."""
    device = "/dev/v4l/by-id/usb-USB_CAMERA_4K_USB_CAMERA_4K_01.00.00-video-index0"
    project = {"arm": "openyam", "cameras": [WRIST], "features": {"agent": False, "recorder": False}}
    bp = generator.build_real(project, {"connection": "openyam", "can_port": "can0", "camera": "uvc", "camera_device": device})
    entries = {entry.module.__name__: entry for entry in bp.blueprints}
    assert {"WebcamModule", "CameraPoses", "PicturePreview", "OpenYamConnection"} <= set(entries), sorted(entries)
    assert "OakCamera" not in entries, sorted(entries)
    # the calibration measures this camera's lens first (test_usb_camera_calibration.py)
    assert entries["HandEyeCalibration"].kwargs["estimate_lens"] is True
    # the Perception panel's tester (the app's scene registration) on the colour picture alone, in the camera's frame
    registration = entries["ObjectSceneRegistrationModule"].kwargs
    assert registration["color_only"] is True and registration["knows_pose"] is False, registration
    assert registration["target_frame"] == f"{generator.WEBCAM_FRAME_PREFIX}/camera_optical" and "PictureFacts" in entries
    oak_registration = {e.module.__name__: e for e in generator.build_real({**project, "cameras": [{**WRIST, "type": "oak"}]}, {"connection": "openyam", "can_port": "can0", "camera": "oak"}).blueprints}["ObjectSceneRegistrationModule"].kwargs
    assert oak_registration["color_only"] is False
    webcam = entries["WebcamModule"].kwargs
    assert str(webcam["hardware"].camera_index) == device and webcam["transform"] is None
    assert (webcam["hardware"].width, webcam["hardware"].height) == generator.WEBCAM_SIZE
    poses = {pose["frame"] for pose in entries["CameraPoses"].kwargs["cameras"]}
    assert f"{generator.WEBCAM_FRAME_PREFIX}/camera_optical" in poses
    # without a camera found, the same project runs without one; the OAK path is unchanged
    assert "WebcamModule" not in _modules(generator.build_real(project, {"connection": "openyam", "can_port": "can0", "camera": None}))
    oak = _modules(generator.build_real({**project, "cameras": [{**WRIST, "type": "oak"}]}, {"connection": "openyam", "can_port": "can0", "camera": "oak"}))
    assert "OakCamera" in oak and "HandEyeCalibration" in oak and "WebcamModule" not in oak


def test_the_server_gives_a_real_run_the_usb_wrist_camera_by_its_stable_name(tmp_path, monkeypatch):
    import api
    import hardware

    dev = tmp_path / "dev"
    (dev / "v4l/by-id").mkdir(parents=True)
    (dev / "video2").touch()
    (dev / "video3").touch()
    (dev / "v4l/by-id/usb-USB_CAMERA_4K-video-index0").symlink_to(dev / "video2")
    (dev / "v4l/by-id/usb-USB_CAMERA_4K-video-index1").symlink_to(dev / "video3")
    assert hardware.video_device("video2", dev_root=dev) == str(dev / "v4l/by-id/usb-USB_CAMERA_4K-video-index0")
    assert hardware.video_device("video9", dev_root=dev) is None and hardware.video_device(None, dev_root=dev) is None

    monkeypatch.setattr(api.hardware, "scan", lambda: {"cameras": {"uvc": {"found": True, "node": "video2"}}})
    monkeypatch.setattr(api.hardware, "video_device", lambda node: f"/dev/v4l/by-id/cam-{node}")
    real = {"connection": "openyam", "can_port": "can0"}
    assert api.real_camera([WRIST], real, {}) == [WRIST]
    assert real["camera"] == "uvc" and real["camera_device"] == "/dev/v4l/by-id/cam-video2"
    # a simulated-only camera, or one that is not on the wrist, stays out
    for cameras in ([{**WRIST, "type": "d435i"}], [{**WRIST, "mount": {"parent": "table"}}]):
        real = {"connection": "openyam", "can_port": "can0"}
        assert api.real_camera(cameras, real, {}) == [] and real["camera"] is None
    # Camera only takes the USB camera too since 2026-11-26 (test_camera_only_runs_the_usb_wrist_camera_with_no_arm)


def test_the_tester_looks_at_the_colour_picture_alone_when_the_camera_has_no_depth():
    """The panel's tries take the newest colour picture with no depth (no positions): the USB camera's case. Without
    `color_only` the tester waits for DimOS's colour and depth pair, as before."""
    import types

    import numpy as np
    from dimos.msgs.sensor_msgs.Image import Image, ImageFormat

    from tulipulation import perception_tester

    picture = Image.from_numpy(np.zeros((72, 128, 3), dtype=np.uint8), format=ImageFormat.RGB, frame_id="wrist/camera_optical")
    module = types.SimpleNamespace(_latest_aligned_frames=None, _latest_color=picture, config=types.SimpleNamespace(color_only=True))
    frames = perception_tester.ObjectSceneRegistrationModule._frames(module)
    assert frames == (picture, None)
    module.config.color_only = False
    assert perception_tester.ObjectSceneRegistrationModule._frames(module) is None
    module.config.color_only = True
    module._frames = lambda: perception_tester.ObjectSceneRegistrationModule._frames(module)
    color, depth_m, said = perception_tester.ObjectSceneRegistrationModule._picture(module)
    assert color is picture and depth_m is None and said["width"] == 128 and said["frame"] == "wrist/camera_optical"


def test_restart_starts_the_project_again_in_its_mode_and_the_real_arm_asks_again():
    """The band's Restart: in simulation, mock or Camera only the project starts again in the same mode; on the real
    arm it warns (the motors switch off and the arm drops) and then asks for the held confirmation, as opening does."""
    page = (REPO / "frontend" / "app.js").read_text()
    html = (REPO / "frontend" / "index.html").read_text()
    assert '<button class="btn" id="restart" hidden' in html and 'id="to-sim"' not in html, "no Back to simulation (2026-11-30)"
    assert "$('restart').hidden = busy || !proj || !launched;" in page
    flow = page[page.index("if (then === 'restart' && proj) {"):]
    flow = flow[: flow.index("return;\n    }") + len("return;\n    }")]
    assert "if (tulip.real === 'real') { askReal(rp); return; }" in flow
    assert "startLaunch(rp, tulip.cameraOnly ? { real: 'camera' } : tulip.real === 'mock' ? { real: 'mock' } : {});" in flow
    assert "the arm DROPS from where it is" in page[page.index("$('restart').addEventListener"):]


def test_the_agent_with_the_usb_camera_describes_the_picture_and_does_not_ask_for_a_calibration(monkeypatch):
    """A USB camera gives no depth: the agent describes the picture (describe_picture) and says it cannot locate or pick
    by sight; it never says the camera has to be calibrated first (the owner saw that with a calibrated camera)."""
    from tulipulation import prompts

    monkeypatch.setenv("OPENAI_API_KEY", "not-used-offline")
    device = "/dev/v4l/by-id/cam-video-index0"
    calibrated = {**WRIST, "calibration_real": {"ok": True, "pass": False, "rough": True, "parent": "tcp", "translation_xyz": [0.07, -0.02, -0.07], "rotation_xyzw": [0, 0, 0, 1.0]}}
    for camera in (WRIST, calibrated):
        project = {"arm": "openyam", "cameras": [camera], "features": {"agent": True, "recorder": False, "perception": True}}
        entries = {e.module.__name__: e for e in generator.build_real(project, {"connection": "openyam", "can_port": "can0", "camera": "uvc", "camera_device": device}).blueprints}
        said = entries["Agent"].kwargs["system_prompt"]
        assert "has to be calibrated first" not in said, said[-800:]
        if camera is WRIST:   # not calibrated: the picture described
            assert "describe_picture" in said and prompts.DEPTHLESS_ANSWER in said, said[-800:]
        else:                 # calibrated: depth from the table (test_table_depth.py), DimOS's seeing and pick skills
            assert prompts.TABLE_ONLY_NOTE.strip()[:40] in said and prompts.DEPTHLESS_ANSWER not in said, said[-800:]
    # the OAK keeps its notes
    oak = {e.module.__name__: e for e in generator.build_real({"arm": "openyam", "cameras": [{**WRIST, "type": "oak"}], "features": {"agent": True, "recorder": False, "perception": True}},
                                                              {"connection": "openyam", "can_port": "can0", "camera": "oak"}).blueprints}
    assert prompts.DEPTHLESS_ANSWER not in oak["Agent"].kwargs["system_prompt"]


def test_camera_only_runs_the_usb_wrist_camera_with_no_arm(monkeypatch):
    """Camera only with the OpenYAM's own USB camera (the arm unplugged): DimOS's mock connection and the real camera,
    the colour-only tester, the agent with the stand-in and no-depth notes; the lens step's board is moved by hand."""
    import api
    from tulipulation import prompts

    monkeypatch.setattr(api.hardware, "scan", lambda: {"cameras": {"uvc": {"found": True, "node": "video2"}}})
    monkeypatch.setattr(api.hardware, "video_device", lambda node: f"/dev/v4l/by-id/cam-{node}")
    real = {"connection": "mock", "can_port": None, "camera_only": True}
    assert api.real_camera([WRIST], real, {}) == [WRIST] and real["camera"] == "uvc" and real["camera_device"] == "/dev/v4l/by-id/cam-video2"
    monkeypatch.setattr(api.hardware, "scan", lambda: {"cameras": {}})
    with pytest.raises(api.ApiError) as missing:
        api.real_camera([WRIST], {"connection": "mock", "can_port": None, "camera_only": True}, {})
    assert "no USB camera is plugged" in missing.value.message
    monkeypatch.setenv("OPENAI_API_KEY", "not-used-offline")
    project = {"arm": "openyam", "cameras": [WRIST], "features": {"agent": True, "recorder": False, "perception": True}}
    entries = {e.module.__name__: e for e in generator.build_real(project, {"connection": "mock", "can_port": None, "camera": "uvc", "camera_device": "/dev/v4l/by-id/cam", "camera_only": True}).blueprints}
    assert "MockJointConnection" in entries and "OpenYamConnection" not in entries and "WebcamModule" in entries
    assert entries["ObjectSceneRegistrationModule"].kwargs["color_only"] is True
    said = entries["Agent"].kwargs["system_prompt"]
    assert prompts.DEPTHLESS_ANSWER in said and prompts.STAND_IN_NOTE.strip()[:40] in said
    page = (REPO / "frontend" / "app.js").read_text()
    assert "(c.type === 'oak' || c.type === 'uvc') && m.parent === 'gripper' && !!camOf(c.type).found" in page
    assert "function byArm() { return !tulip.cameraOnly &&" in (REPO / "frontend" / "calibrate.js").read_text()


def test_the_page_counts_dimos_webcam_module_as_the_real_camera():
    page = (REPO / "frontend" / "app.js").read_text()
    assert "if (has('oak_status') || m['class'] === 'WebcamModule') mods.oak = m.id;" in page


def test_headset_teleop_on_the_real_openyam_is_dimos_webxr_teleop_and_the_button_restarts_safely(monkeypatch):
    """2026-11-30: "Turn on headset teleop" did nothing on the real arm: the real build had no headset teleop, and the
    page's relaunch refuses on the real arm. Now the real build has it as DimOS's teleop_webxr_openyam (ArmTeleopModule,
    the OpenYAM teleop_ik task, a Damiao teleop coordinator that also takes the keyboard's twists), and the button goes
    through the band's Restart (fold first, hold again)."""
    from collections import defaultdict

    from dimos.core.coordination.module_coordinator import stream_name_types

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    asked = {"connection": "openyam", "can_port": "can0", "camera": None}
    plain = generator.build_real({"arm": "openyam", "cameras": [], "features": {"headset": False}}, asked)
    with_headset = generator.build_real({"arm": "openyam", "cameras": [], "features": {"headset": True}}, asked)
    names = {e.module.__name__ for e in plain.blueprints}
    assert "ArmTeleopModule" not in names and "DamiaoTwistCoordinator" in names
    entries = {e.module.__name__: e for e in with_headset.blueprints}
    assert {"ArmTeleopModule", "RealTeleopCoordinator", "OpenYamConnection"} <= set(entries), sorted(entries)
    assert entries["ArmTeleopModule"].kwargs["server_port"] == generator.HEADSET_PORT
    tasks = entries["RealTeleopCoordinator"].kwargs["tasks"]
    assert (tasks[0].name, tasks[0].type, tasks[0].priority) == ("teleop_openyam", "teleop_ik", 30) and [t.name for t in tasks[1:]] == ["eef_twist_arm", "joint_trajectory", "arm_gripper", "operator_hold"]
    # the folded arm rests a little past joint 2's zero: the headset task takes the planner's tolerant model, or no grip
    # engages from Home (2026-11-30)
    limits = {x.name: x.lower for x in tasks[0].params["robot_model"].model._joint_position_limits}
    assert limits["yam_joint2"] <= -0.0097 and limits["yam_joint3"] <= -0.0097, limits
    remaps = {(k[0], k[1]): v for k, v in with_headset.remapping_map.items()}
    assert remaps[("armteleopmodule", "right_controller_output")] == "right_cartesian_command" and remaps[("armteleopmodule", "right_gripper_command")] == "gripper_command"
    assert remaps[("ControlCoordinator", "arm_joint_state")] == "joint_state" and remaps[("openyamconnection", "position_command")] == "arm_position_command"
    types = defaultdict(set)
    for name, kind in stream_name_types(with_headset):
        types[name].add(kind)
    assert not {n: t for n, t in types.items() if len(t) > 1}, "a stream with two types"
    for needed in ("right_cartesian_command", "ee_twist_command", "gripper_command", "arm_position_command", "joint_state"):
        assert needed in types, needed
    # every module class can be imported by its path, as DimOS hands it to a worker (a local class failed to start)
    import importlib

    for e in with_headset.blueprints:
        cls = e.module
        assert "<locals>" not in cls.__qualname__ and getattr(importlib.import_module(cls.__module__), cls.__qualname__) is cls, f"{cls.__module__}.{cls.__qualname__}"
    page = (REPO / "frontend" / "headset.js").read_text()
    assert "if (tulip.real === 'real') $('restart').click(); else tulip.relaunch();" in page
    assert "Go back to simulation first" not in (REPO / "frontend" / "app.js").read_text()


def test_the_real_jaw_is_drawn_open_when_dimos_says_open():
    """DimOS's OpenYAM connections report joint7 open at the LOWER end (0.01081); the drawn model opens at the upper
    end. On 2026-11-30 the real jaw was open and drawn closed. The page mirrors it in the range, on real and mock runs."""
    import json
    import shutil
    import subprocess

    import api

    jaw = next(a for a in api.ARMS if a["id"] == "openyam")["real_jaw"]
    assert jaw == {"range": [0.01081, 0.0594641], "open_at": "lower"}
    page = (REPO / "frontend" / "app.js").read_text()
    start = page.index("  function drawnJaw(info, v) {")
    source = page[start: page.index("\n  }\n", start) + 4]
    assert "drawnJaw(armInfo, positions[i])" in page and "gripText(drawnJaw(armOf(proj.arm), live.joints[grip]))" in page
    if not shutil.which("node"):
        pytest.skip("no node to run the page's function")
    script = "var tulip;" + source + """
    var info = {real_jaw: %s}, out = {};
    tulip = {real: 'real'}; out.open = drawnJaw(info, 0.01081); out.closed = drawnJaw(info, 0.0594641); out.mid = drawnJaw(info, 0.035);
    tulip = {real: 'mock'}; out.mock = drawnJaw(info, 0.01081);
    tulip = {real: ''}; out.sim = drawnJaw(info, 0.01081);
    out.other = drawnJaw({}, 0.01081);
    console.log(JSON.stringify(out));""" % json.dumps(jaw)
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["open"] == pytest.approx(0.0594641) and out["closed"] == pytest.approx(0.01081) and out["mid"] == pytest.approx(0.0352741)
    assert out["mock"] == pytest.approx(0.0594641) and out["sim"] == 0.01081 and out["other"] == 0.01081
