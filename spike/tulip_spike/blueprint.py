"""The spike's blueprint: the bench in MuJoCo with the Seeed B601-DM on it.

Built from stock DimOS modules the way seeed-arm-web's simulated bench is (same planning
model with a `tcp` frame, same tasks, same detector settings), with three differences:

- the scene is two files, bench + arm, composed by MujocoSimModule (scene_xml / robot_mjcf);
- the coordinator also carries the stock operator-hold task (for the e-stop check);
- optional: the episode recorder (CollectionModule + EpisodeMonitorModule).

No cockpit, agent or MCP server: the driver scripts call the modules over RPC.
"""

from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path

from dimos.control.components import HardwareComponent, HardwareType
from dimos.control.coordinator import TaskConfig
from dimos.control.tasks.operator_hold_task.operator_hold_task import operator_hold_task
from dimos.control.tasks.trajectory_task.trajectory_task import joint_trajectory_task
from dimos.core.coordination.blueprints import Blueprint, autoconnect
from dimos.manipulation.manipulation_module import ManipulationModule
from dimos.manipulation.manipulation_skills import ManipulationSkills
from dimos.manipulation.pick_and_place_module import PickAndPlaceModule
from dimos.perception.experimental.object_scene_registration import ObjectSceneRegistrationModule
from dimos.robot.manipulators.common.coordinators import ArmTwistCoordinator
from dimos.robot.manipulators.common.topics import EEF_TWIST_TASK_NAME
from dimos.robot.manipulators.seeed_b601_dm.config import (
    b601_dm_gripper_task,
    b601_dm_model_config,
)
from dimos.robot.manipulators.seeed_b601_dm.joints import B601_DM_GRIPPER_JOINT
from dimos.simulation.engines.mujoco_sim_module import MujocoSimModule
from tulip_spike import bench
from tulip_spike.probe import BenchProbe

#: Wrist camera view of the whole bench, upright (far side of the table at the top): the
#: detector scores 0.6 to 0.8 here against 0.09 on the same scene turned a quarter turn.
SCAN_JOINTS = [0.0, -0.50, -1.25, 1.50, 0.3, 1.5708]
#: seeed-arm-web's measurements of the B601 gripper along the approach, from the fingertips.
GRIPPER_AIM = {"pad_behind_tcp": 0.03, "fingertip_reach": 0.0, "palm_behind_tcp": 0.064}
VISER_PORT = 8196  # 8095 is taken on this machine


def b601_model(home_joints: list[float] | None = None):
    """The planning model: the vendor URDF with a `tcp` frame whose Z is the approach axis."""
    vendor = b601_dm_model_config(robot="arm", home_joints=home_joints or SCAN_JOINTS)
    return vendor.model_copy(
        update={
            "model": vendor.model.with_fixed_frame("tcp", "link6", xyz=(0.0, 0.0, 0.15539)),
            "planning_groups": [replace(group, tip_link="tcp") for group in vendor.planning_groups],
        }
    )


def b601_bench(
    *,
    scan_joints: list[float] | None = None,
    detector_confidence: float = 0.07,
    grasp: str = "centered",
    recording: Path | None = None,
    recording_format: str = "mcap",
    task: str = "Put the duck in the bin",
    hold: bool = True,
    viser: bool = False,
    positions: dict[str, tuple[float, float]] | None = None,
    pregrasp_offset: float = 0.10,
    camera_fps: int = 15,
) -> Blueprint:
    """The simulated bench with the B601.

    Args:
        scan_joints: Start (and home) pose of the arm.
        detector_confidence: OWLv2 box threshold; 0.07 is DimOS's simulation setting.
        grasp: "centered" (seeed-arm-web's footprint-centred grasp), "stock" (DimOS's
            HeuristicGraspModule) or "top" (the spike's grasp on the object's highest part).
        recording: Directory for an episode recording (must not exist); None for no recorder.
        recording_format: "mcap" or "sqlite".
        task: The task text the episode monitor stamps on every episode event.
        hold: Add the operator-hold task to the coordinator.
        viser: Serve the planner's 3D page on VISER_PORT.
        positions: Move objects from their bench positions: {"duck": (x, y)}.
        pregrasp_offset: How far above the grasp the hand goes first, metres (stock: 0.10).
        camera_fps: Simulated camera rate (MujocoSimModule's default is 15; DimOS's dataset
            preparation wants 30).
    """
    os.environ.setdefault("MUJOCO_GL", "egl")
    bench.build_tag()
    scan = list(scan_joints or SCAN_JOINTS)
    model = b601_model(scan)
    arm_joints = list(model.joint_names)
    tasks = [
        # Twist jog preempts a planned trajectory and lets go 0.3 s after the last twist.
        TaskConfig(
            name=EEF_TWIST_TASK_NAME,
            type="eef_twist",
            joint_names=arm_joints,
            priority=20,
            params={"robot_model": model, "target_frame": "tcp"},
        ),
        joint_trajectory_task(arm_joints, priority=10),
        b601_dm_gripper_task(),
    ]
    if hold:
        tasks.append(operator_hold_task())
    hardware = HardwareComponent(
        hardware_id="arm",
        hardware_type=HardwareType.MANIPULATOR,
        joints=[*arm_joints, B601_DM_GRIPPER_JOINT],
        adapter_type="sim_mujoco",  # attaches to the MujocoSimModule below
    )
    if grasp == "centered":
        from seeed_arm_web.grasp import CenteredGraspModule as GraspModule
    elif grasp == "top":
        from tulip_spike.grasp import TopGraspModule as GraspModule
    else:
        from dimos.manipulation.grasping.heuristic_grasp import (
            HeuristicGraspModule as GraspModule,
        )
    parts = [
        ArmTwistCoordinator.blueprint(
            instance_name="ControlCoordinator", hardware=[hardware], tasks=tasks
        ),
        MujocoSimModule.blueprint(
            scene_xml=str(bench.bench_xml(positions)),
            robot_mjcf=str(bench.B601_XML),
            robot_meshdir=str(bench.b601_meshdir()),
            headless=True,
            dof=len(arm_joints),
            camera_name=bench.CAMERA_NAME,
            fps=camera_fps,
            base_frame_id="world",  # the simulator's own camera pose, in the planning frame
            reset_joint_positions=scan,
            tracked_bodies=list(bench.OBJECTS),
        ),
        ManipulationModule.blueprint(
            gripper_tasks={"manipulator": "b601_dm_gripper"},
            model=model,
            planning_timeout=10.0,
            visualization={"backend": "viser", "port": VISER_PORT} if viser else {"backend": "none"},
            world_frame="world",
            trajectory_parametrization={"backend": "simple_trapezoid"},
        ),
        ManipulationSkills.blueprint(),
        PickAndPlaceModule.blueprint(
            planning_frame="world", robot=model, pregrasp_offset=pregrasp_offset
        ),
        GraspModule.blueprint(**GRIPPER_AIM),
        # DimOS's simulation settings (dimos/robot/manipulators/xarm/blueprints/grasp.py).
        ObjectSceneRegistrationModule.blueprint(
            target_frame="world",
            detector_backend="owlv2",
            segmentation_backend="yolo",
            detector_confidence=detector_confidence,
            segmentation_confidence=0.05,
            distance_threshold=0.05,
            detect_on_request=True,
            min_detections_for_permanent=1,
        ),
        BenchProbe.blueprint(),
    ]
    if recording is not None:
        from dimos.imitation.collection.episode_monitor import EpisodeMonitorModule
        from tulip_spike.recorder import bench_recorder

        # The recorder goes first so it stops after the producers.
        parts = [
            bench_recorder(
                [*arm_joints, B601_DM_GRIPPER_JOINT],
                recording,
                robot_type="seeed_b601_dm",
                format=recording_format,
            ),
            EpisodeMonitorModule.blueprint(instance_name="episodes", task=task),
            *parts,
        ]
    return autoconnect(*parts).global_config(n_workers=6)
