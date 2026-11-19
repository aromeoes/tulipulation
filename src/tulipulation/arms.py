"""The arms a project can use, each with what the bench blueprint needs to drive it.

Every arm differs in its planning model, joints, gripper task, tip frame, start pose and
view pose (spike/README.md, section 6); everything else in the blueprint is shared.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import math
from typing import Any

#: id -> what the app shows. `sim` says the arm runs on the bench in simulation.
CATALOG = {
    "b601": {"name": "Seeed B601-DM", "robot_type": "seeed_b601_dm"},
    "xarm7": {"name": "UFACTORY xArm7", "robot_type": "xarm7"},
    "openyam": {"name": "OpenYAM", "robot_type": "openyam"},
}


@dataclass
class ArmSpec:
    arm: str
    model: Any  # RobotModelConfig: the planning model, tip frame `tip_frame`
    arm_joints: list[str]
    gripper_joint: str
    gripper_task: Any  # TaskConfig
    tip_frame: str
    #: Where the arm starts: hand over the table pointing down, good for jogging.
    ready_joints: list[float]
    #: The planner's "home": the wrist camera sees the whole bench, upright.
    view_joints: list[float]
    grasp_aim: dict[str, float] = field(default_factory=dict)
    robot_type: str = ""


def _b601(real: bool = False) -> ArmSpec:
    from dimos.robot.manipulators.seeed_b601_dm.config import (
        b601_dm_gripper_task,
        b601_dm_model_config,
    )
    from dimos.robot.manipulators.seeed_b601_dm.joints import B601_DM_GRIPPER_JOINT

    # the hand over the base, pointing forward and down: the camera on top of it sees the whole bench, upright,
    # with its own fingers at the bottom of the picture
    view = [0.0, -0.50, -1.25, 1.50, 0.0, 0.0]
    if real:
        # On the real arm Home is DimOS's own home for this arm: all joints at zero, its folded rest pose (the
        # pose to be in before the motors are switched off: the arm has no brakes).
        view = [0.0] * 6
    vendor = b601_dm_model_config(robot="arm", home_joints=view)
    # The vendor URDF with a `tcp` frame at the fingertips whose Z is the approach axis.
    model = vendor.model_copy(
        update={
            "model": vendor.model.with_fixed_frame("tcp", "link6", xyz=(0.0, 0.0, 0.15539)),
            "planning_groups": [replace(group, tip_link="tcp") for group in vendor.planning_groups],
        }
    )
    return ArmSpec(
        arm="b601",
        model=model,
        arm_joints=list(model.joint_names),
        gripper_joint=B601_DM_GRIPPER_JOINT,
        gripper_task=b601_dm_gripper_task(),
        tip_frame="tcp",
        ready_joints=[0.0, -1.61, -1.63, 1.5, 0.0, 0.0],
        view_joints=view,
        # seeed-arm-web's measurements of the B601 gripper along the approach.
        grasp_aim={"pad_behind_tcp": 0.03, "fingertip_reach": 0.0, "palm_behind_tcp": 0.064},
        robot_type="seeed_b601_dm",
    )


def _xarm7() -> ArmSpec:
    from dimos.control.coordinator import TaskConfig
    from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
    from dimos.robot.manipulators.xarm.config import (
        XARM_HEURISTIC_AIM,
        make_xarm7_sim_hardware,
        make_xarm7_sim_robot_config,
    )

    # The hand 45 cm above the table at x 0.15, camera straight down: objects, bin and tag in one picture
    # (DimOS's own xArm scan pose is over x 0.42 and its gripper hides what is nearer than x 0.36).
    view = [0.0, -0.8866, 0.0, 1.162, 0.0, 2.047, 0.0]
    model = make_xarm7_sim_robot_config(base_pose=PoseStamped(frame_id="world"), tf_extra_links=[])
    model = model.model_copy(update={"home_joints": view})
    stock = make_xarm7_sim_hardware(home_joints=view)
    return ArmSpec(
        arm="xarm7",
        model=model,
        arm_joints=list(stock.joints[:7]),
        gripper_joint=stock.joints[7],
        gripper_task=TaskConfig(
            name="arm_gripper", type="gripper", joint_names=[stock.joints[7]], priority=20
        ),
        tip_frame="link_tcp",
        ready_joints=view,
        view_joints=view,
        grasp_aim=dict(XARM_HEURISTIC_AIM),
        robot_type="xarm7",
    )


#: Where the OpenYAM gripper's parts sit along its approach from the tip frame (spike: measured on the vendor meshes).
OPENYAM_AIM = {"pad_behind_tcp": 0.005, "fingertip_reach": 0.021, "palm_behind_tcp": 0.05}
#: The OpenYAM hand's collision meshes that overlap at every pose (siblings: the planner's adjacent-link rule misses them).
OPENYAM_HAND_EXCLUSIONS = [("hand", "hand_right_finger"), ("hand", "hand_left_finger"), ("hand_right_finger", "hand_left_finger")]


def _openyam() -> ArmSpec:
    """The OpenYAM as the spike fixed it: DimOS's model alone is refused by the planner at every pose
    (the finger joint sits outside its URDF limits in the planner's world, and the hand meshes always collide)."""
    from dimos.control.coordinator import TaskConfig
    from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
    from dimos.msgs.geometry_msgs.Vector3 import Vector3
    from dimos.robot.manipulators.openyam.config import make_openyam_model_config
    from dimos.robot.manipulators.openyam.joints import OPENYAM_GRIPPER_JOINT
    from tulipulation import bench

    view = [0.0, 0.3, 1.35, -1.6, 0.0, 0.0]
    vendor = make_openyam_model_config(robot="arm", home_joints=view)
    robot_model = vendor.model.with_joint_position_limits("joint7", lower=0.0, upper=0.0594641)
    # The model's tip (arm_tcp) has X along the approach; grasping wants Z along it and the jaws closing
    # along Y: a quarter turn about Y, then half a turn about the approach so a top-down grasp keeps the
    # wrist roll inside its limits.
    model = vendor.model_copy(
        update={
            "model": robot_model.with_fixed_frame("tcp", "arm_tcp", rpy=(math.pi, -math.pi / 2, 0.0)),
            "planning_groups": [replace(group, tip_link="tcp") for group in vendor.planning_groups],
            "base_pose": PoseStamped(frame_id="world", position=Vector3(z=bench.MOUNT_Z["openyam"])),
            "collision_exclusion_pairs": list(OPENYAM_HAND_EXCLUSIONS),
        }
    )
    return ArmSpec(
        arm="openyam",
        model=model,
        arm_joints=list(model.joint_names),
        gripper_joint=OPENYAM_GRIPPER_JOINT,
        # In this simulation joint7 is open at its upper end (the vendor model's geometry).
        gripper_task=TaskConfig(name="arm_gripper", type="gripper", joint_names=[OPENYAM_GRIPPER_JOINT], priority=20),
        tip_frame="tcp",
        ready_joints=view,
        view_joints=view,
        grasp_aim=dict(OPENYAM_AIM),
        robot_type="openyam",
    )


_BUILDERS = {"b601": _b601, "xarm7": _xarm7, "openyam": _openyam}


#: Arms the app can run on real hardware, each through DimOS's stock connection for it.
REAL = ("b601",)


def spec(arm: str, real: bool = False) -> ArmSpec:
    if arm not in _BUILDERS:
        raise ValueError(f"arm {arm!r} has no simulated bench yet (have: {sorted(_BUILDERS)})")
    if real:
        if arm not in REAL:
            raise ValueError(f"arm {arm!r} cannot be run on real hardware by this app yet (can: {sorted(REAL)})")
        return _BUILDERS[arm](real=True)
    return _BUILDERS[arm]()
