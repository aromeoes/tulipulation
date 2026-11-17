"""The same bench with other arms: UFACTORY xArm7 and OpenYAM.

Each arm brings its own MJCF (scene/arms/), planning model, gripper task, tip frame and
scan pose; everything else (bench scene, perception, pick-and-place, probe) is shared.
"""

from __future__ import annotations

from dataclasses import replace
import math
import os

from dimos.control.components import HardwareComponent, HardwareType
from dimos.control.coordinator import TaskConfig
from dimos.control.tasks.operator_hold_task.operator_hold_task import operator_hold_task
from dimos.control.tasks.trajectory_task.trajectory_task import joint_trajectory_task
from dimos.core.coordination.blueprints import Blueprint, autoconnect
from dimos.manipulation.grasping.heuristic_grasp import HeuristicGraspModule
from dimos.manipulation.manipulation_module import ManipulationModule
from dimos.manipulation.manipulation_skills import ManipulationSkills
from dimos.manipulation.pick_and_place_module import PickAndPlaceModule
from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
from dimos.msgs.geometry_msgs.Vector3 import Vector3
from dimos.perception.experimental.object_scene_registration import ObjectSceneRegistrationModule
from dimos.robot.manipulators.common.coordinators import ArmTwistCoordinator
from dimos.robot.manipulators.common.topics import EEF_TWIST_TASK_NAME
from dimos.simulation.engines.mujoco_sim_module import MujocoSimModule
from tulip_spike import bench
from tulip_spike.grasp import TopGraspModule
from tulip_spike.probe import BenchProbe

#: DimOS's scan pose for its xArm grasp scene: the hand above the table, camera straight down.
XARM7_SCAN_JOINTS = [0.0, -0.04609, 0.0, 1.83940, 0.0, 1.87106, 0.0]
#: Wrist camera view of the whole bench (scripts/find_scan_pose.py logic, OpenYAM joints).
OPENYAM_SCAN_JOINTS = [0.0, 0.3, 1.35, -1.6, 0.0, 0.0]


def _assemble(
    arm: str,
    model,
    arm_joints: list[str],
    gripper_joint: str,
    gripper_task: TaskConfig,
    tip_frame: str,
    scan_joints: list[float],
    grasp: Blueprint,
    positions: dict[str, tuple[float, float]] | None,
    pregrasp_offset: float,
    grasp_depth_search: float,
) -> Blueprint:
    os.environ.setdefault("MUJOCO_GL", "egl")
    robot_mjcf, meshdir = bench.arm_files(arm)
    tasks = [
        TaskConfig(
            name=EEF_TWIST_TASK_NAME,
            type="eef_twist",
            joint_names=arm_joints,
            priority=20,
            params={"robot_model": model, "target_frame": tip_frame},
        ),
        joint_trajectory_task(arm_joints, priority=10),
        gripper_task,
        operator_hold_task(),
    ]
    hardware = HardwareComponent(
        hardware_id="arm",
        hardware_type=HardwareType.MANIPULATOR,
        joints=[*arm_joints, gripper_joint],
        adapter_type="sim_mujoco",
    )
    return autoconnect(
        ArmTwistCoordinator.blueprint(
            instance_name="ControlCoordinator", hardware=[hardware], tasks=tasks
        ),
        MujocoSimModule.blueprint(
            scene_xml=str(bench.bench_xml(positions)),
            robot_mjcf=str(robot_mjcf),
            robot_meshdir=str(meshdir),
            spawn_z=bench.MOUNT_Z[arm],
            headless=True,
            dof=len(arm_joints),
            camera_name=bench.CAMERA_NAME,
            base_frame_id="world",
            reset_joint_positions=list(scan_joints),
            tracked_bodies=list(bench.OBJECTS),
        ),
        ManipulationModule.blueprint(
            gripper_tasks={"manipulator": gripper_task.name},
            model=model,
            planning_timeout=10.0,
            visualization={"backend": "none"},
            world_frame="world",
        ),
        ManipulationSkills.blueprint(),
        PickAndPlaceModule.blueprint(
            planning_frame="world",
            robot=model,
            pregrasp_offset=pregrasp_offset,
            grasp_depth_search=grasp_depth_search,
        ),
        grasp,
        ObjectSceneRegistrationModule.blueprint(
            target_frame="world",
            detector_backend="owlv2",
            segmentation_backend="yolo",
            detector_confidence=0.07,
            segmentation_confidence=0.05,
            distance_threshold=0.05,
            detect_on_request=True,
            min_detections_for_permanent=1,
        ),
        BenchProbe.blueprint(),
    ).global_config(n_workers=6)


def xarm7_bench(
    *,
    positions: dict[str, tuple[float, float]] | None = None,
    pregrasp_offset: float = 0.10,
    grasp_depth_search: float = 0.0,
    grasp: str = "stock",
    scan_joints: list[float] | None = None,
) -> Blueprint:
    """The bench with DimOS's simulated xArm7 (xArm Gripper, wrist camera).

    grasp: "stock" (HeuristicGraspModule) or "top" (the spike's grasp on the highest part).
    """
    from dimos.robot.manipulators.xarm.config import (
        XARM_HEURISTIC_AIM,
        make_xarm7_sim_hardware,
        make_xarm7_sim_robot_config,
    )

    # As DimOS's xarm-grasp in simulation: the arm's base on the world origin.
    model = make_xarm7_sim_robot_config(base_pose=PoseStamped(frame_id="world"), tf_extra_links=[])
    scan = list(scan_joints or XARM7_SCAN_JOINTS)
    stock = make_xarm7_sim_hardware(home_joints=scan)
    model = model.model_copy(update={"home_joints": scan})
    return _assemble(
        "xarm7",
        model,
        list(stock.joints[:7]),
        stock.joints[7],
        TaskConfig(name="arm_gripper", type="gripper", joint_names=[stock.joints[7]], priority=20),
        "link_tcp",
        scan,
        (TopGraspModule if grasp == "top" else HeuristicGraspModule).blueprint(**XARM_HEURISTIC_AIM),
        positions,
        pregrasp_offset,
        grasp_depth_search,
    )


def openyam_bench(
    *,
    positions: dict[str, tuple[float, float]] | None = None,
    pregrasp_offset: float = 0.10,
    grasp_depth_search: float = 0.0,
    grasp: str = "stock",
    scan_joints: list[float] | None = None,
) -> Blueprint:
    """The bench with the OpenYAM (scene/arms/openyam.xml, built from the vendor MJCF)."""
    from dimos.robot.manipulators.openyam.config import make_openyam_model_config
    from dimos.robot.manipulators.openyam.joints import OPENYAM_GRIPPER_JOINT

    scan = list(scan_joints or OPENYAM_SCAN_JOINTS)
    vendor = make_openyam_model_config(robot="arm", home_joints=scan)
    # The model's tip (arm_tcp) has X along the approach; the grasp and pick modules expect Z
    # along the approach and the jaws closing along Y: a quarter turn about Y.
    model = vendor.model_copy(
        update={
            "model": vendor.model.with_fixed_frame("tcp", "arm_tcp", rpy=(0.0, math.pi / 2, 0.0)),
            "planning_groups": [replace(group, tip_link="tcp") for group in vendor.planning_groups],
            # The arm's origin is 7.6 cm above the underside of its base.
            "base_pose": PoseStamped(
                frame_id="world", position=Vector3(z=bench.MOUNT_Z["openyam"])
            ),
        }
    )
    return _assemble(
        "openyam",
        model,
        list(model.joint_names),
        OPENYAM_GRIPPER_JOINT,
        # joint7 is open at its lower end (DimOS's OpenYAM teleop blueprints).
        TaskConfig(
            name="arm_gripper",
            type="gripper",
            joint_names=[OPENYAM_GRIPPER_JOINT],
            priority=20,
            params={"open_at": "lower"},
        ),
        "tcp",
        scan,
        (TopGraspModule if grasp == "top" else HeuristicGraspModule).blueprint(),
        positions,
        pregrasp_offset,
        grasp_depth_search,
    )


BENCHES = {"xarm7": xarm7_bench, "openyam": openyam_bench}
