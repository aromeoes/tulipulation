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

#: The hand 45 cm above the table at x 0.15, camera straight down: objects, bin and tag in one
#: picture. DimOS's own scan pose for its xArm grasp scene ([0, -0.046, 0, 1.839, 0, 1.871, 0])
#: is over x 0.42 and its gripper hides everything nearer than x 0.36, where this bench's
#: objects are (within the B601's reach).
XARM7_SCAN_JOINTS = [0.0, -0.8866, 0.0, 1.162, 0.0, 2.047, 0.0]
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
    layout: dict[str, tuple[float, ...]] | None,
    pregrasp_offset: float,
    grasp_depth_search: float,
) -> Blueprint:
    os.environ.setdefault("MUJOCO_GL", "egl")
    layout = bench.layout_for(arm) if layout is None else layout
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
            scene_xml=str(bench.bench_xml(layout)),
            robot_mjcf=str(robot_mjcf),
            robot_meshdir=str(meshdir),
            spawn_z=bench.MOUNT_Z[arm],
            headless=True,
            dof=len(arm_joints),
            camera_name=bench.CAMERA_NAME,
            base_frame_id="world",
            reset_joint_positions=list(scan_joints),
            tracked_bodies=bench.tracked(layout),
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
    layout: dict[str, tuple[float, ...]] | None = None,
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
        layout,
        pregrasp_offset,
        grasp_depth_search,
    )


#: Where the OpenYAM gripper's parts sit along its approach from the `tcp` frame (arm_tcp,
#: 13 cm in front of link 6), measured on the vendor meshes (scripts/build_openyam_arm.py):
#: the pads run from 3 cm behind the tip frame to 2.1 cm past it, the carriage's front face
#: is 5 cm behind it. DimOS has no such numbers for the OpenYAM (it has them for the xArm).
OPENYAM_AIM = {"pad_behind_tcp": 0.005, "fingertip_reach": 0.021, "palm_behind_tcp": 0.05}
#: Which way round the OpenYAM's `tcp` frame sits about the approach axis (see openyam_model).
#: TULIP_OPENYAM_HALF_TURN=0 gives the other way, for comparison.
OPENYAM_HALF_TURN = os.environ.get("TULIP_OPENYAM_HALF_TURN", "1") != "0"
#: The OpenYAM hand's collision meshes that overlap at every pose. They are siblings (the hand
#: and both fingers hang off arm_link_6), so the planner's adjacent-link rule does not cover them.
OPENYAM_HAND_EXCLUSIONS = [
    ("hand", "hand_right_finger"),
    ("hand", "hand_left_finger"),
    ("hand_right_finger", "hand_left_finger"),
]


def openyam_model(scan_joints: list[float], *, fixed: bool | str = True):
    """The OpenYAM planning model for the bench.

    fixed=False gives DimOS's model with only the bench's mount height and tip frame, which
    the planner refuses at every pose ("Invalid start configuration"), for two reasons that
    `scripts/diag_openyam_planner.py` shows:

    1. The planner's world holds the six arm joints only. The finger joint (arm/joint7) stays
       at 0 in its scene, and the URDF limits it to 0.0108 .. 0.0595 m: out of limits.
    2. The hand and finger collision meshes overlap each other at every finger position and
       no exclusion is configured: always in collision.

    fixed=True widens the finger joint's lower limit to 0 and excludes the three hand pairs.
    fixed="limits" or "exclusions" applies one of the two (each alone still fails).
    """
    from dimos.robot.manipulators.openyam.config import make_openyam_model_config

    vendor = make_openyam_model_config(robot="arm", home_joints=list(scan_joints))
    robot_model = vendor.model
    update = {}
    if fixed in (True, "limits"):
        # "joint7", not "arm/joint7": on a view that renames joints, the limits are applied
        # before the rename (RobotModel._materialize).
        robot_model = robot_model.with_joint_position_limits("joint7", lower=0.0, upper=0.0594641)
    if fixed in (True, "exclusions"):
        update["collision_exclusion_pairs"] = list(OPENYAM_HAND_EXCLUSIONS)
    # The model's tip (arm_tcp) has X along the approach; the grasp and pick modules expect Z
    # along the approach and the jaws closing along Y: a quarter turn about Y. Then a half
    # turn about the approach, so that a top-down grasp with jaw yaw 0 has the wrist roll
    # (joint 6, limits -135 .. +105 degrees) at 0. HeuristicGraspModule gives yaws from -90 to
    # +90 degrees and never the same grasp turned half a turn: without this half turn, yaws
    # between about -45 and +75 degrees need joint 6 beyond its limits and IK fails.
    return vendor.model_copy(
        update={
            "model": robot_model.with_fixed_frame(
                "tcp", "arm_tcp", rpy=(math.pi, -math.pi / 2, 0.0) if OPENYAM_HALF_TURN else (0.0, math.pi / 2, 0.0)
            ),
            "planning_groups": [replace(group, tip_link="tcp") for group in vendor.planning_groups],
            # The arm's origin is 7.6 cm above the underside of its base.
            "base_pose": PoseStamped(
                frame_id="world", position=Vector3(z=bench.MOUNT_Z["openyam"])
            ),
            **update,
        }
    )


def openyam_bench(
    *,
    layout: dict[str, tuple[float, ...]] | None = None,
    pregrasp_offset: float = 0.10,
    grasp_depth_search: float = 0.0,
    grasp: str = "stock",
    scan_joints: list[float] | None = None,
    fixed: bool = True,
) -> Blueprint:
    """The bench with the OpenYAM (scene/arms/openyam.xml, built from the vendor MJCF)."""
    from dimos.robot.manipulators.openyam.joints import OPENYAM_GRIPPER_JOINT

    scan = list(scan_joints or OPENYAM_SCAN_JOINTS)
    model = openyam_model(scan, fixed=fixed)
    return _assemble(
        "openyam",
        model,
        list(model.joint_names),
        OPENYAM_GRIPPER_JOINT,
        # In this simulation joint7 is open at its upper end (0.0595 m, the vendor model's
        # geometry). DimOS's OpenYAM teleop blueprints say open_at="lower", which is the real
        # motor's convention: with it here, "open" closed the jaws.
        TaskConfig(
            name="arm_gripper",
            type="gripper",
            joint_names=[OPENYAM_GRIPPER_JOINT],
            priority=20,
        ),
        "tcp",
        scan,
        (TopGraspModule if grasp == "top" else HeuristicGraspModule).blueprint(**OPENYAM_AIM),
        layout,
        pregrasp_offset,
        grasp_depth_search,
    )


BENCHES = {"xarm7": xarm7_bench, "openyam": openyam_bench}


def bench_for(arm: str, **options) -> Blueprint:
    """The bench with any of the three arms; options as the arm's own function takes them."""
    if arm == "b601":
        from tulip_spike.blueprint import b601_bench

        options.pop("grasp_depth_search", None)
        return b601_bench(**options)
    return BENCHES[arm](**options)
