"""The blueprint generator: a project (arm, cameras, mounts, task) becomes a DimOS blueprint.

Everything here is stock DimOS, composed per project: the control coordinator with the
twist jog, trajectory, gripper and operator-hold tasks; MujocoSimModule with the bench and
the arm; the stock planner (ManipulationModule) and its skills; and, by feature flag, the
perception and pick stack, the episode recorder and the agent.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dimos.control.coordinator import TaskConfig
from dimos.control.tasks.operator_hold_task.operator_hold_task import operator_hold_task
from dimos.control.tasks.trajectory_task.trajectory_task import joint_trajectory_task
from dimos.core.coordination.blueprints import Blueprint, autoconnect
from dimos.manipulation.manipulation_skills import ManipulationSkills
from dimos.robot.manipulators.common.topics import EEF_TWIST_TASK_NAME
from tulipulation import arms, bench, bench_arm, mounts, seeing
from tulipulation.bench_sim import BenchSim
from tulipulation.primer import Primer
from tulipulation.planner import PlannerDoor

#: What a project turns on unless it says otherwise.
DEFAULT_FEATURES = {"perception": True, "recorder": True, "agent": True}
#: DimOS's default MCP port (9990) may belong to another DimOS on this machine. A second Desktop on the same machine
#: gives its projects another one (TULIPULATION_MCP_PORT in its environment): two runs cannot share a port.
MCP_PORT = int(os.environ.get("TULIPULATION_MCP_PORT") or 9995)
#: The WebXR teleop page (DimOS's default 8443 is taken on this machine). TULIPULATION_HEADSET_PORT, as above; the
#: app's server reads the same variable to tell the page (server/api.py).
HEADSET_PORT = int(os.environ.get("TULIPULATION_HEADSET_PORT") or 8453)


#: A launch on real hardware is honoured only this long after the page's confirmation wrote it (the server stamps
#: it). A project file left over from an earlier session, a relaunch by anything else, a check: all simulated.
REAL_WINDOW_S = 180.0


#: A real USB wrist camera (the OpenYAM's own, DimOS's WebcamModule): the picture size the recorder and the page use
#: for a real camera (as the OAK's), the rate (DimOS's OpenYAM blueprints: 30), and the prefix of its frame names.
WEBCAM_SIZE = (1280, 720)
WEBCAM_FPS = 30.0
WEBCAM_FRAME_PREFIX = "wrist"


#: The twist task's joint speed bound on the real arm, rad/s (DimOS's parameter, the value its A1Z teleop uses).
REAL_JOG_MAX_JOINT_VELOCITY = 2.0


#: Per arm the app runs on real hardware: the connection a confirmed launch names (server/api.py REAL_ARMS).
REAL_CONNECTIONS = {"b601": "b601_dm", "openyam": "openyam"}


def real_request(project: dict[str, Any]) -> dict[str, Any] | None:
    """What the person confirmed in the page for this launch: {"connection": "b601_dm" | "openyam" | "mock",
    "can_port", "confirmed_at"}, or None. Never from the environment, never by default."""
    import re
    import time

    asked = project.get("real")
    if not isinstance(asked, dict) or asked.get("connection") not in (*REAL_CONNECTIONS.values(), "mock"):
        return None
    if abs(time.time() - float(asked.get("confirmed_at") or 0.0)) > REAL_WINDOW_S:
        print("tulipulation: the project file asks for real hardware, but not for this launch (confirmed too long ago): building the simulated bench")
        return None
    port = str(asked.get("can_port") or "")
    # the B601-DM's bus is its Damiao bridge's serial port; the OpenYAM's a SocketCAN interface (can0)
    if asked["connection"] == "b601_dm" and not port.startswith("/dev/"):
        return None
    if asked["connection"] == "openyam" and not re.fullmatch(r"[a-z]*can\d+", port):
        return None
    return asked


def _scene_registration(perception: dict[str, Any], real: bool, knows_pose: bool, target_frame: str, flat_depth: bool = False, **settings: Any) -> Any:
    """DimOS's localize for manipulation with this app's scans and the Perception panel's tries in it
    (perception_tester.py): the module DimOS's pick skills read the scene from, so a try runs on the models the
    project already has in memory. `target_frame`: the world when the camera's place is known, else the camera's own.
    `flat_depth`: its depth is the table's (table_depth.py), see seeing.localize_settings."""
    from tulipulation.perception_tester import SceneRegistration

    return SceneRegistration.blueprint(
        real=real, knows_pose=knows_pose, describe_with=str(perception.get("describe_with") or "auto"),
        target_frame=target_frame, world_frame=target_frame,
        **seeing.module_settings(perception, real=real), **seeing.localize_settings(perception, real=real, flat_depth=flat_depth), **settings,
    )


def _project_api(project: dict[str, Any]) -> str:
    """The project as the app's server serves it (GET and PUT)."""
    return project.get("project_api") or f"http://127.0.0.1:5575/apps/tulipulation/api/projects/{project.get('id', 'default')}"


def _saved_poses(project: dict[str, Any]) -> Any:
    """The agent's tools for the project's saved poses: they read and write the project through the app's server."""
    from tulipulation.saved_poses import SavedPoses

    return SavedPoses.blueprint(project_api=_project_api(project))


def _taught_grasps(project: dict[str, Any]) -> Any:
    """The agent's tools to teach a grasp from the arm's pose and hear how the last pick used it (taught_grasp.py)."""
    from tulipulation.taught_grasp import TaughtGrasps

    return TaughtGrasps.blueprint(project_api=_project_api(project))


def real_pick_reach_m(project: dict[str, Any]) -> float | None:
    """How far from its base (m) the real arm picks: as far as the reach check found it accurate (the project's
    `pick_reach_cm`), else the arm's default (arms.REAL_PICK_REACH_CM); None: no limit."""
    try:
        given = float(project["pick_reach_cm"])
    except (KeyError, TypeError, ValueError):
        given = arms.REAL_PICK_REACH_CM.get(project.get("arm") or "")
    return None if not given else given / 100.0


def real_open_cap(project: dict[str, Any], arm: Any) -> float:
    """How far the real gripper may open: the limit measured on this project's arm (gripper_open_limit.py), else the
    arm's default (arms.py)."""
    # 2026-11-26: the owner decided the open limit belongs in DimOS's B601 adapter, not in Tulipulation: no cap here
    # (the measured value stays stored with the project only as a record)
    return 1.0
    measured = (project.get("gripper_open_cap") or {}).get("cap")
    try:
        if measured is not None and 0.5 <= float(measured) <= 1.0:
            return float(measured)
    except (TypeError, ValueError):
        pass
    return float(arm.real_open_cap)


def lens_usable(known: dict[str, Any] | None) -> bool:
    """A lens measured by the calibration (hand_eye.solve_with_lens) for the size the camera runs at."""
    lens = (known or {}).get("lens") or {}
    return bool(lens.get("fx") and lens.get("fy") and (lens.get("width"), lens.get("height")) == WEBCAM_SIZE and len(lens.get("distortion") or []) >= 4)


def calibrated_table(known: dict | None) -> float:
    """The table top's height, world z, as the camera's calibration measured it (the board lies on the table:
    hand_eye.target_height); 0 (the model's table) without one, or when it is not believable (beyond 6 cm)."""
    z = (known or {}).get("table_z")
    return float(z) if isinstance(z, (int, float)) and abs(float(z)) <= 0.06 else 0.0


def place_height(table_z: float, aim: dict) -> float:
    """The tool tip's height that sets a thing picked from the table back down on it, 5 mm above where it was picked:
    a top-down pick with the table depth takes the tip to the table + DimOS's 5 mm + the fingertips' reach
    (heuristic_grasp._tip_height with the grasp's support at the table)."""
    return round(table_z + 0.005 + float(aim.get("fingertip_reach") or 0.0) + 0.005, 3)


def lens_info(lens: dict[str, Any], frame_id: str) -> Any:
    """DimOS's CameraInfo for a measured lens, no rectification: its model ("plumb_bob", or "equidistant" for a fisheye
    such as the OpenYAM's own wrist camera) and coefficients as the calibration measured them."""
    from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo

    fx, fy, cx, cy = (float(lens[k]) for k in ("fx", "fy", "cx", "cy"))
    return CameraInfo(
        height=int(lens["height"]), width=int(lens["width"]), distortion_model=str(lens.get("model") or "plumb_bob"), D=[float(v) for v in lens["distortion"]],
        K=[fx, 0.0, cx, 0.0, fy, cy, 0.0, 0.0, 1.0], R=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0], P=[fx, 0.0, cx, 0.0, 0.0, fy, cy, 0.0, 0.0, 0.0, 1.0, 0.0],
        frame_id=frame_id,
    )


def real_calibration(camera: dict[str, Any], tip_frame: str) -> dict[str, Any] | None:
    """The camera's calibration made on the real arm, when it passed (or the person chose to use a rough one, which
    the page then marks `rough`) and is for the hand it sits on."""
    known = camera.get("calibration_real") or {}
    if known.get("ok") and (known.get("pass", True) or known.get("rough")) and known.get("parent") == tip_frame and (camera.get("mount") or {}).get("parent") == "gripper":
        return known
    return None


def build_real(project: dict[str, Any], asked: dict[str, Any]) -> Blueprint:
    """The same project on the real arm: DimOS's stock connection for the arm in place of the simulator.

    Everything is DimOS's own, composed as DimOS's blueprints for Damiao arms compose it
    (dimos/robot/manipulators/seeed_b601_dm/blueprints/basic.py for the connection, the trajectory and the
    gripper; dimos/robot/manipulators/openyam/blueprints/teleop.py for the twist coordinator over a Damiao
    connection): DamiaoTwistCoordinator, the arm's Damiao connection (B601DMConnection on the B601-DM's serial
    bridge, OpenYamConnection on the OpenYAM's SocketCAN interface), the stock planner and its skills. No gains,
    limits or speeds are set here: they are the robot data's and the model's (seeed_b601_dm/config.py,
    openyam/config.py). Nothing of ours commands the arm: no start pose, no priming.

    `asked["connection"] == "mock"` composes DimOS's MockJointConnection instead (what DimOS's own blueprints do
    under --simulation): it opens no bus, and is how this variant is checked without an arm.
    """
    from dimos.control.connection.connection_module import ConnectionConfig
    from dimos.control.contract.keys import Interface
    from dimos.robot.manipulators.damiao.damiao_blueprint import DamiaoTwistCoordinator, mock_initial_positions

    arm_id = project.get("arm") or "b601"
    if arm_id not in REAL_CONNECTIONS:
        raise ValueError(f"the {arm_id} cannot be run on real hardware by this app yet (can: {sorted(REAL_CONNECTIONS)})")
    if asked["connection"] not in ("mock", REAL_CONNECTIONS[arm_id]):
        raise ValueError(f"the {arm_id} is not driven through the {asked['connection']!r} connection")
    # the joints' zero corrections the reach check measured on this arm (tools/reach_check.py), in every part of the
    # run that places the hand or the wrist camera from the joint readings (arms.with_joint_offsets)
    arm = arms.spec(arm_id, real=True, joint_offsets_deg=project.get("joint_offsets") or None)
    # the planner's model: the arm's own, or one that tolerates the real arm resting on its stops (arms.ArmSpec)
    planner_model = arm.planner_model or arm.model
    tasks = [
        TaskConfig(
            name=EEF_TWIST_TASK_NAME,
            type="eef_twist",
            joint_names=arm.arm_joints,
            priority=20,
            # `max_joint_velocity_rad_s`: the twist task's own bound on how fast it may move each joint's command
            # (default 5.0). 2.0 is what DimOS's A1Z teleop sets (a1z/blueprints/teleop.py). The owner's choice
            # on 2026-11-19, after one jolt near the folded pose with the manufacturer's velocity limits in the
            # model. It bounds the jog only: planned trajectories, Home and the gripper are other tasks.
            params={"robot_model": arm.model, "target_frame": arm.tip_frame, "max_joint_velocity_rad_s": REAL_JOG_MAX_JOINT_VELOCITY},
        ),
        joint_trajectory_task(arm.arm_joints, priority=10),
        arm.gripper_task,
        operator_hold_task(),
    ]
    # Headset teleop on the real OpenYAM, as DimOS's teleop_webxr_openyam has it: ArmTeleopModule serves the WebXR page,
    # DimOS's OpenYAM teleop_ik task follows the right controller while its grip is held, above the jog and planned moves
    # (priority 30, as on the simulated bench); the coordinator takes both the headset's poses and the keyboard's twists.
    wants_headset = bool({**DEFAULT_FEATURES, **(project.get("features") or {})}.get("headset")) and arm_id == "openyam"
    coordinator_class: Any = DamiaoTwistCoordinator
    headset_parts: list[Blueprint] = []
    headset_remaps: list[tuple[Any, str, str]] = []
    if wants_headset:
        from dimos.robot.manipulators.openyam.blueprints.teleop import openyam_quest_tasks
        from dimos.teleop.webxr.extensions import ArmTeleopModule

        from tulipulation.headset import real_teleop_coordinator

        # On the arm, as DimOS's teleop_webxr_openyam: the task hands the controller's pose to the connection
        # (`ee_pose_command`, below), whose policy moves the arm to it, and holds the joints meanwhile. A mock
        # connection takes joint positions only: there the task solves the joints itself (DimOS's openyam_webxr_ik).
        stock = openyam_quest_tasks(direct_pose=asked["connection"] != "mock")[0]
        # with the planner's model: the folded arm rests on its stops a little past zero (joint 2 read -0.0097 on 2026-11-30)
        # and DimOS's stock model allows 0.001 there, so every grip was refused ("Measured joint feedback exceeds Pink
        # limit tolerance"); the planner's model allows 0.015 at joints 2 and 3 (arms.REAL_OPENYAM_STOP_TOLERANCE)
        params = {**stock.params, "robot_model": planner_model}
        tasks.insert(0, TaskConfig(name=stock.name, type=stock.type, joint_names=list(stock.joint_names), priority=30, params=params))
        coordinator_class = real_teleop_coordinator()
        headset_parts = [ArmTeleopModule.blueprint(server_port=HEADSET_PORT)]
        headset_remaps = [
            (ArmTeleopModule, "right_controller_output", "right_cartesian_command"),
            (ArmTeleopModule, "right_gripper_command", "gripper_command"),   # the trigger: the same stream as the keyboard's [ and ]
        ]
    if arm_id == "openyam":
        from dimos.robot.manipulators.openyam.config import OPENYAM as robot
    else:
        from dimos.robot.manipulators.seeed_b601_dm.config import B601_DM as robot
    # The coordinator's declaration of the robot named "arm" (as DimOS's arm_declaration): every joint of the arm
    # driven by position, with this app's model of it (arms.py: the `tcp` frame the jog moves, and for the B601-DM the
    # manufacturer's velocity limits), its joints under the model's names ("arm/joint1"). The connection below keeps
    # DimOS's own model and declaration (its defaults), as it has run on the arm so far.
    declaration = ConnectionConfig(
        source=arms.ROBOT, model=arm.model.model, joint_commands={name: (Interface.POSITION,) for name in [*arm.arm_joints, arm.gripper_joint]}
    )
    coordinator = coordinator_class.blueprint(
        instance_name="ControlCoordinator",
        connections=[declaration],
        tasks=tasks,
        zero_stiffness_joints=[],
    )
    # modules that only listen to the arm's bus (the real OpenYAM's motors): none on a mock connection
    listeners: list[Blueprint] = []
    if asked["connection"] == "mock":
        from dimos.control.connection.mock_joint_connection import MockJointConnection

        connection_class: Any = MockJointConnection
        connection = MockJointConnection.blueprint(source=arms.ROBOT, model=robot.model, initial_positions=mock_initial_positions(robot))
    elif arm_id == "openyam":
        # DimOS's connection for the OpenYAM: its Damiao motors on one SocketCAN interface (already up at 1 Mbit/s;
        # the server checks that before it writes the launch), gravity compensated as DimOS's robot data says
        from dimos.robot.manipulators.openyam.connection import OpenYamConnection

        connection_class = OpenYamConnection
        # DimOS's defaults: the arm follows its commands through DimOS's learned policy (`use_rl_policy`), which takes
        # the coordinator's joint positions as its goal, and the headset's poses directly
        connection = OpenYamConnection.blueprint(source=arms.ROBOT, can_port=str(asked["can_port"]))
        if wants_headset:
            headset_remaps.append((OpenYamConnection, "ee_pose_command", "ee_pose_command"))
        # What each motor reports (state, temperatures, torque), heard on the same interface: it only listens, and
        # sends nothing (motor_health.py). DimOS's connection does not give these out. The motors are DimOS's robot data.
        from dimos.robot.manipulators.openyam.config import OPENYAM

        from tulipulation.motor_health import MotorHealth, motors_of

        listeners.append(MotorHealth.blueprint(can_port=str(asked["can_port"]), motors=motors_of(OPENYAM)))
    else:
        # DimOS's connection, with the motors' temperatures readable (b601_connection.py; the same class name)
        from tulipulation.b601_connection import B601DMConnection

        connection_class = B601DMConnection
        connection = B601DMConnection.blueprint(source="arm", can_port=str(asked["can_port"]))
    parts: list[Blueprint] = [
        coordinator,
        connection,
        *listeners,
        *headset_parts,
        PlannerDoor.blueprint(
            instance_name="ManipulationModule",
            gripper_tasks={"manipulator": arm.gripper_task.name},
            model=planner_model,
            planning_timeout=10.0,
            visualization={"backend": "none"},
            world_frame="world",
            trajectory_parametrization={"backend": "simple_trapezoid"},
            # never fully open on the real arm: the motor would stall against its open stop (arms.py says why)
            gripper_open_cap=real_open_cap(project, arm),
        ),
        ManipulationSkills.blueprint(),
        _saved_poses(project),
    ]
    # The wrist camera, when the launch names a real one (the server looks at what is plugged in): the OAK driver
    # in place of the simulated camera, publishing the same streams in the same frame; where the camera sits comes
    # from the project's mount, for the 3D view only. A real camera's place is never trusted for picking: DimOS's
    # scene registration runs in the camera's own frame (names of what is in the picture, no positions).
    cameras = mounts.resolve(arm.arm, list(project.get("cameras") or []))[:1]
    # A calibration made on this real arm (calibrate.js, with the printed chessboard) places the camera; one made on
    # the simulated bench says nothing about the real camera and is not used here.
    known = real_calibration(cameras[0], arm.tip_frame) if cameras else None
    sees = False
    # which real wrist camera the server found for this launch: an OAK, or a USB camera ("uvc", the OpenYAM's own)
    camera_kind = asked.get("camera") if asked.get("camera") in ("oak", "uvc") else None
    # a USB camera's depth from the table it looks at (table_depth.py): its picture undistorted and the depth of the
    # table under it, for DimOS's scene registration; and its remaps (the registration reads those streams)
    table_depth, more_remaps = False, []
    table_top = 0.0
    if camera_kind and cameras and (cameras[0].get("mount") or {}).get("parent") == "gripper":
        from tulipulation.camera_pose import CameraPoses
        from tulipulation.hand_eye import HandEyeCalibration
        from tulipulation.oak_camera import OakCamera
        from tulipulation.preview import PicturePreview

        name = bench.CAMERA_NAMES[0]
        if known:
            translation, rotation = known["translation_xyz"], known["rotation_xyzw"]
        else:
            translation, rotation = mounts.optical_in_hand(arm.arm, cameras[0]["mount"])
        poses = [
            {"frame": frame, "parent": arm.tip_frame, "translation_xyz": list(translation), "rotation_xyzw": list(rotation)}
            for frame in (f"{name}_color_optical_frame", f"{name}_depth_optical_frame", f"{WEBCAM_FRAME_PREFIX}/camera_optical")
        ]
        if camera_kind == "oak":
            parts += [
                OakCamera.blueprint(frame_id=f"{name}_color_optical_frame"),
                CameraPoses.blueprint(cameras=poses),
                PicturePreview.blueprint(),
                # the guided calibration against the real arm (calibrate.js): it only looks; the page moves the arm
                # through the planner, one view per press
                HandEyeCalibration.blueprint(hand_frame=arm.tip_frame, arm=arm.arm),
            ]
        else:
            # A USB camera on the wrist, as DimOS's OpenYAM blueprints run the OpenYAM's own (learning_collection.py,
            # learning_rollout.py): DimOS's WebcamModule, here at the size the recorder and the page use. It publishes
            # no transform of its own (`transform=None`): CameraPoses places its frame from the project's mount, or from
            # its calibration. It has no depth: the scene registration below runs on colour alone. Its lens is not
            # known until the calibration measures it (with the camera's place on the hand, from the same chessboard
            # views); a measured lens kept with the project is what the camera reports from then on.
            from dimos.hardware.sensors.camera.module import WebcamModule
            from dimos.hardware.sensors.camera.webcam import WebcamConfig

            parts += [
                WebcamModule.blueprint(
                    instance_name="WristCamera",
                    hardware=WebcamConfig(
                        camera_index=str(asked["camera_device"]), width=WEBCAM_SIZE[0], height=WEBCAM_SIZE[1], fps=WEBCAM_FPS, frame_id_prefix=WEBCAM_FRAME_PREFIX,
                        **({"camera_info": lens_info(known["lens"], f"{WEBCAM_FRAME_PREFIX}/camera_optical")} if lens_usable(known) else {}),
                    ),
                    frame_id=f"{WEBCAM_FRAME_PREFIX}/camera_optical",
                    transform=None,
                ),
                CameraPoses.blueprint(cameras=poses),
                PicturePreview.blueprint(),
                # the guided calibration against the real arm, measuring the lens first (hand_eye.solve_with_lens)
                HandEyeCalibration.blueprint(hand_frame=arm.tip_frame, arm=arm.arm, estimate_lens=True),
            ]
            # Calibrated on the arm (rough or not): depth from the table, so DimOS's seeing and pick skills run on this
            # camera too. AprilTags on the table, when the project gives their size, set the table's height as seen
            # (DimOS's MarkerDetectionStreamModule, fisheye aware, with the measured lens).
            perceives = {**DEFAULT_FEATURES, **(project.get("features") or {})}["perception"]
            table_top = calibrated_table(known)
            table_depth = bool(known and perceives and not asked.get("camera_only"))
            if table_depth:
                from tulipulation.table_depth import TableDepth

                looks = project.get("perception") or {}
                parts.append(TableDepth.blueprint(table_z=table_top, object_mid_height=float(looks.get("object_mid_height") or 0.02)))
                tags = looks.get("table_tags") or {}
                if tags.get("size_m") and lens_usable(known):
                    from dimos.perception.fiducial.marker_detection_stream_module import MarkerDetectionStreamModule

                    parts.append(MarkerDetectionStreamModule.blueprint(
                        marker_length_m=float(tags["size_m"]), aruco_dictionary=str(tags.get("dictionary") or "DICT_APRILTAG_36h11"),
                        camera_info=lens_info(known["lens"], f"{WEBCAM_FRAME_PREFIX}/camera_optical"), world_frame="world",
                    ))
                    more_remaps.append((MarkerDetectionStreamModule, "detections", "table_markers"))
        features = {**DEFAULT_FEATURES, **(project.get("features") or {})}
        sees = bool(known and features["perception"] and not asked.get("camera_only") and (camera_kind == "oak" or table_depth))
        if sees:
            # Calibrated on this arm: the same seeing and pick skills as the simulated bench's, in the world frame.
            # DimOS's pick, refused beyond the distance the arm is known to pick accurately (reach_limit.py)
            from tulipulation.grasp_preview import GraspPreview
            from tulipulation.reach_limit import LimitedPick
            from tulipulation.scene_facts import SceneFacts
            from tulipulation.standing_grasp import StandingGrasp

            seen_with = project.get("perception") or {}
            parts += [
                GraspPreview.blueprint(),
                SceneFacts.blueprint(),
                LimitedPick.blueprint(instance_name="PickAndPlaceModule", planning_frame="world", robot=planner_model, pick_reach_m=real_pick_reach_m(project),
                                      project_api=_project_api(project)),   # place_into reads the saved poses
                StandingGrasp.blueprint(instance_name="HeuristicGraspModule", project_api=_project_api(project), **arm.grasp_aim,
                                        **({"support_z": table_top} if table_depth else {})),
                _taught_grasps(project),
                _scene_registration(
                    seen_with, real=True, knows_pose=True,
                    target_frame="world", flat_depth=table_depth,
                    max_distance=float(seen_with.get("max_distance") or 0.8),
                    # a round thing standing on the table: its own shape from its outline (standing_shape.py)
                    **({"standing_table_z": table_top} if table_depth and seen_with.get("standing_shapes", True) else {}),
                ),
            ]
            if table_depth:   # the registration reads the undistorted picture and the table's depth
                from tulipulation.perception_tester import SceneRegistration

                more_remaps += [(SceneRegistration, "color_image", "table_color_image"), (SceneRegistration, "camera_info", "table_camera_info"),
                                (SceneRegistration, "depth_image", "table_depth_image")]
        elif features["perception"]:
            from tulipulation.scene_facts import PictureFacts

            seen_with = project.get("perception") or {}
            parts += [
                PictureFacts.blueprint(),
                # a real camera's place is not known: the camera's own frame, and tries give no positions. A USB camera
                # has no depth: the Perception panel's tries and description use its colour picture alone (color_only)
                _scene_registration(
                    seen_with, real=True, knows_pose=False,
                    color_only=camera_kind == "uvc",
                    target_frame=f"{name}_color_optical_frame" if camera_kind == "oak" else f"{WEBCAM_FRAME_PREFIX}/camera_optical",
                    max_distance=1.5,
                ),
            ]
    features = {**DEFAULT_FEATURES, **(project.get("features") or {})}
    has_camera = bool(camera_kind and cameras and (cameras[0].get("mount") or {}).get("parent") == "gripper")
    # The agent, as in the simulated project: DimOS's MCP server and agent, the app's chat module. On real hardware
    # the camera's place is never trusted, so it has the picture-only notes (it names what is in the picture
    # through the scene registration's detect skill; pick, place and positions ask for calibration), or the
    # no-camera notes. Its tools that move the arm move the real arm.
    if features["agent"] and os.environ.get("OPENAI_API_KEY"):
        from dimos.agents.agent import Agent
        from dimos.agents.mcp.mcp_server import McpServer
        from tulipulation.agent_chat import AgentChat
        from tulipulation.prompts import system_prompt

        # with `sees`, the seeing notes instead; a USB camera has no detect skill (no depth): the blind notes
        picture = bool(has_camera and camera_kind == "oak" and features["perception"])
        parts += [
            McpServer.blueprint(port=MCP_PORT),
            # a USB camera has no depth: the agent describes its picture (describe_picture), calibrated or not
            Agent.blueprint(system_prompt=system_prompt(arm, sees=sees, cameras=1 if has_camera else 0, picture=picture and not sees, look_for=seeing.look_for(project.get("perception"), None), real=True, stand_in=bool(asked.get("camera_only")),
                                                        depthless=bool(has_camera and camera_kind == "uvc" and features["perception"] and not sees),
                                                        table_place_z=place_height(table_top, arm.grasp_aim) if (sees and table_depth) else None)),
            # a real bench: the list is only what the user said is on it (it starts empty), never the simulated bench's words
            AgentChat.blueprint(objects={}, bin_inner=[[0.0, 0.0], [0.0, 0.0]], look_for=seeing.look_for(project.get("perception"), None)),
        ]
    # The recorder and the episode monitor, as in the simulated project: the same streams, the real camera's size.
    if features["recorder"] and project.get("session_dir"):
        from dimos.imitation.collection.episode_monitor import EpisodeMonitorModule
        from tulipulation.recorder import bench_recorder

        parts = [
            bench_recorder(
                [*arm.arm_joints, arm.gripper_joint],
                Path(project["session_dir"]),
                robot_type=arm.robot_type,
                cameras=1 if has_camera else 0,
                picture_shape=(720, 1280, 3),
                action_stream="arm_position_command",
            ),
            EpisodeMonitorModule.blueprint(instance_name="episodes", task=project.get("task") or "Task"),
            *parts,
        ]
    # as DimOS's arm_remaps: the connection's command stream and the coordinator's joint state
    remappings = [
        (connection_class, "position_command", "arm_position_command"),
        (coordinator_class, "arm_joint_state", "joint_state"),
        *headset_remaps,
        *more_remaps,
    ]
    return autoconnect(*parts).remappings(remappings).global_config(n_workers=6).solidify()


def build(project: dict[str, Any]) -> Blueprint:
    """The bench for `project` (see tulipulation.project for its fields): simulated, unless this launch was
    confirmed for real hardware in the page (`real_request`)."""
    asked = real_request(project)
    if asked is not None:
        return build_real(project, asked)
    os.environ.setdefault("MUJOCO_GL", "egl")
    bench.build_tag()
    features = {**DEFAULT_FEATURES, **(project.get("features") or {})}
    # A check on a machine with a GPU can ask for a run that behaves as one without: the models on the CPU and the
    # pictures drawn in software (the workers started from here inherit this environment).
    if (features.get("software_sim") or {}).get("cpu_only"):
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        if (features.get("software_sim") or {}).get("gl"):
            os.environ["MUJOCO_GL"] = str(features["software_sim"]["gl"])
    arm = arms.spec(project.get("arm") or "b601")
    cameras = mounts.resolve(arm.arm, list(project.get("cameras") or []))
    tasks = [
        # Twist jog preempts a planned trajectory and lets go 0.3 s after the last twist.
        TaskConfig(
            name=EEF_TWIST_TASK_NAME,
            type="eef_twist",
            joint_names=arm.arm_joints,
            priority=20,
            params={"robot_model": arm.model, "target_frame": arm.tip_frame},
        ),
        joint_trajectory_task(arm.arm_joints, priority=10),
        arm.gripper_task,
        # The e-stop latch the DimOS demos use: set_estop + this task's acknowledge.
        operator_hold_task(),
    ]
    # The simulated arm's connection (bench_arm.py): it attaches to the MujocoSimModule below, no real device.
    declaration = bench_arm.declaration(arm)
    remappings: list[tuple[Any, str, str]] = bench_arm.ports(bench_arm.BenchArm)
    coordinator: Any = bench_arm.BenchTwistCoordinator
    headset: list[Blueprint] = []
    if features.get("headset"):
        # Headset teleop as DimOS's teleop-webxr-* blueprints do it: ArmTeleopModule serves the WebXR page
        # (https, HEADSET_PORT, /teleop) and publishes the right controller's pose; the coordinator's teleop_ik
        # task follows it while the grip is held (it preempts the keyboard jog and planned moves). The trigger
        # drives the same gripper stream the keyboard uses; the buttons go to the episode monitor (B, Y).
        from dimos.teleop.webxr.extensions import ArmTeleopModule
        from tulipulation.headset import BenchTeleopCoordinator

        coordinator = BenchTeleopCoordinator
        tasks.insert(
            0,
            TaskConfig(
                name="teleop_arm",
                type="teleop_ik",
                joint_names=arm.arm_joints,
                priority=30,
                params={"robot_model": arm.model, "bindings": [{"hand": "right", "target_frame": arm.tip_frame}]},
            ),
        )
        headset = [ArmTeleopModule.blueprint(server_port=HEADSET_PORT)]
        remappings += [
            (ArmTeleopModule, "right_controller_output", "right_cartesian_command"),
            (ArmTeleopModule, "right_gripper_command", "gripper_command"),
        ]
    parts: list[Blueprint] = [
        coordinator.blueprint(
            instance_name="ControlCoordinator", connections=[declaration], tasks=tasks
        ),
        bench_arm.connection(arm, declaration),
        *headset,
        # DimOS's MuJoCo module, publishing every camera of the project (see bench_sim.py).
        BenchSim.blueprint(
            instance_name="MujocoSimModule",
            scene_xml=str(bench.write_scene(cameras, arm=arm.arm)),
            robot_mjcf=str(bench.write_arm(arm.arm, cameras)),
            robot_meshdir=str(bench.arm_meshdir(arm.arm)),
            spawn_z=bench.MOUNT_Z[arm.arm],
            headless=True,
            dof=len(arm.arm_joints),
            camera_name=bench.CAMERA_NAMES[0],
            extra_cameras=[bench.CAMERA_NAMES[i] for i in range(1, len(cameras))],
            software=features.get("software_sim") or None,   # the no-GPU mode asked for this run (else the environment decides)
            enable_color=bool(cameras),
            enable_depth=bool(cameras),
            fps=30,  # DimOS's dataset preparation wants 30 Hz pictures
            base_frame_id="world",  # the simulator's own camera pose, in the planning frame
            reset_joint_positions=list(arm.ready_joints),
            tracked_bodies=bench.tracked(bench.layout_for(arm.arm)),
            things=bench.on_the_bench(bench.layout_for(arm.arm)),   # the scene's own data: the page reads the list's start from the run
        ),
        Primer.blueprint(),
        # The stock planner, with JSON RPCs over its operator facade for the app's Planner tab.
        PlannerDoor.blueprint(
            instance_name="ManipulationModule",
            gripper_tasks={"manipulator": arm.gripper_task.name},
            model=arm.model,
            planning_timeout=10.0,
            visualization={"backend": "none"},
            world_frame="world",
            trajectory_parametrization={"backend": "simple_trapezoid"},
        ),
        ManipulationSkills.blueprint(),
        _saved_poses(project),
    ]
    # Where each camera is, for perception: its calibration once it has one, its mount's numbers until then.
    from tulipulation.camera_pose import CameraPoses
    from tulipulation.hand_eye import HandEyeCalibration

    poses, calibrated = [], bool(cameras)
    for index, camera in enumerate(cameras):
        name = bench.CAMERA_NAMES[index]
        gripper = camera["mount"].get("parent") == "gripper"
        known = camera.get("calibration") or {}
        if known.get("ok") and known.get("parent") == (arm.tip_frame if gripper else "world"):
            translation, rotation = known["translation_xyz"], known["rotation_xyzw"]
        else:
            calibrated = False
            translation, rotation = mounts.optical_in_hand(arm.arm, camera["mount"]) if gripper else mounts.optical_in_world(camera["mount"])
        for frame in (f"{name}_color_optical_frame", f"{name}_depth_optical_frame"):
            poses.append({"frame": frame, "parent": arm.tip_frame if gripper else "world", "translation_xyz": list(translation), "rotation_xyzw": list(rotation)})
    if cameras:
        parts += [
            CameraPoses.blueprint(cameras=poses),
            HandEyeCalibration.blueprint(hand_frame=arm.tip_frame, tag_position=bench.TAG_POSITION, marker_length_m=bench.TAG_SIZE_M, arm=arm.arm),
        ]
    # Skills that act on what the camera sees (scan, pick, place) exist only once every camera is calibrated.
    # `trust_mount` (set by the app's server: yes for a simulated project unless it switched it off): in simulation
    # the mount's numbers are where the camera is, so the project sees with them until a calibration replaces them.
    # Real hardware always needs the calibration.
    sees = bool(features["perception"] and cameras and (calibrated or project.get("trust_mount")))
    seen_with = project.get("perception") or {}
    # what this run looks for: the words of the things on its simulated bench, with the user's changes (seeing.py)
    looked_for = seeing.look_for(seen_with, bench.words(bench.layout_for(arm.arm)))
    # ... and until then DimOS's scene registration still says what is in the picture (below)
    picture = bool(features["perception"] and cameras and not sees)
    if cameras:
        from tulipulation.preview import PicturePreview

        # JPEG copies of the camera pictures for the page (preview.py)
        parts.append(PicturePreview.blueprint())
    if sees:
        from tulipulation.standing_grasp import StandingGrasp
        from dimos.manipulation.pick_and_place_module import PickAndPlaceModule

        from tulipulation.grasp_preview import GraspPreview
        from tulipulation.scene_facts import SceneFacts

        parts += [
            GraspPreview.blueprint(),
            # where the scanned objects are, as a read-only skill for the agent (scene_facts.py)
            SceneFacts.blueprint(),
            PickAndPlaceModule.blueprint(planning_frame="world", robot=arm.model),
            # DimOS's stock grasp provider, aimed with the arm's gripper measurements.
            # DimOS's heuristic grasp provider, told what the object stands on (standing_grasp.py says why).
            StandingGrasp.blueprint(instance_name="HeuristicGraspModule", project_api=_project_api(project), **arm.grasp_aim),
            # grasps taught from the arm's pose: the agent's teach_grasp and grasp_report (taught_grasp.py)
            _taught_grasps(project),
            # DimOS's localize, with the project's detector (seeing.py: the default is what DimOS's own simulated
            # grasp bench ran).
            _scene_registration(
                seen_with, real=False, knows_pose=True,
                target_frame="world",
                # Nothing whose centre is further than this from the arm's base is an object.
                # At confidence 0.07 the detector sometimes boxes the whole picture as "cube" (a "cube" 2.7 m wide,
                # centred 0.9 m away under the table), and the agent then sees two cubes and asks which one.
                max_distance=float(seen_with.get("max_distance") or 0.8),
            ),
        ]
    elif picture:
        # A camera whose place on the arm is not known (not calibrated, and the mount is not taken for it): the same
        # module with the same detector, in the camera's own frame, which needs no transform. Its own skill
        # `detect` then names what is in the picture. Without a place in the world there is nothing to pick by, so
        # the pick skills, the grasp provider and the positions skill stay out.
        from tulipulation.scene_facts import PictureFacts

        # what the look found, counted by name, without what is not a thing on the table (scene_facts.py)
        parts.append(PictureFacts.blueprint())
        parts.append(
            _scene_registration(
                seen_with, real=False, knows_pose=False,
                target_frame=f"{bench.CAMERA_NAMES[0]}_color_optical_frame",
                max_distance=1.5,   # from the camera here: the bench is within a metre of it
            )
        )
    if features["agent"] and os.environ.get("OPENAI_API_KEY"):
        # As DimOS's own agentic manipulation blueprints: the MCP server exposes every skill of the
        # blueprint, the agent uses them; `dimos humancli` (and the app's chat) talk to that agent.
        from dimos.agents.agent import Agent
        from dimos.agents.mcp.mcp_server import McpServer
        from tulipulation.agent_chat import AgentChat
        from tulipulation.prompts import system_prompt

        parts += [
            McpServer.blueprint(port=MCP_PORT),
            Agent.blueprint(system_prompt=system_prompt(arm, sees=sees, cameras=len(cameras), watch=bool(features.get("watch")), picture=picture, look_for=looked_for, things=bench.on_the_bench(bench.layout_for(arm.arm)))),
            AgentChat.blueprint(objects=bench.labels(bench.layout_for(arm.arm)), look_for=looked_for, bin_inner=[list(bench.BIN_INNER[0]), list(bench.BIN_INNER[1])]),
        ]
        if features.get("watch") and cameras:
            # DimOS's skills that watch the camera: look_out_for / stop_looking_out (a local moondream model,
            # loaded when first asked) and query (TemporalMemory, which asks OpenAI about the picture every
            # stride, so it costs while the project runs: a project turns it on itself).
            from dimos.perception.experimental.perceive_loop_skill import PerceiveLoopSkill
            from dimos.perception.experimental.temporal_memory.temporal_memory import TemporalMemory

            parts += [
                PerceiveLoopSkill.blueprint(detection_model="moondream"),
                TemporalMemory.blueprint(
                    window_s=4.0, stride_s=20.0, max_frames_per_window=2, summary_interval_s=120.0,
                    enable_distance_estimation=False, use_clip_filtering=False, new_memory=True, visualize=False,
                    # beside the session folder: the recorder makes that one itself and wants it new
                    db_dir=project["session_dir"] + "-memory" if project.get("session_dir") else None,
                ),
            ]
    if features["recorder"] and project.get("session_dir"):
        from dimos.imitation.collection.episode_monitor import EpisodeMonitorModule
        from tulipulation.recorder import bench_recorder

        # The recorder goes first so it stops after the producers.
        parts = [
            bench_recorder(
                [*arm.arm_joints, arm.gripper_joint],
                Path(project["session_dir"]),
                robot_type=arm.robot_type,
                cameras=len(cameras),
            ),
            EpisodeMonitorModule.blueprint(
                instance_name="episodes", task=project.get("task") or "Task"
            ),
            *parts,
        ]
    return autoconnect(*parts).remappings(remappings).global_config(n_workers=6).solidify()
