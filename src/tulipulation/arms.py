"""The arms a project can use, each with what the bench blueprint needs to drive it.

Every arm differs in its planning model, joints, gripper task, tip frame, start pose and
view pose (spike/README.md, section 6); everything else in the blueprint is shared.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import math
from typing import Any

#: The robot's name in front of every joint ("arm/joint1") and of the coordinator's ports for it.
ROBOT = "arm"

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
    #: Where the simulated arm starts: the hand over the table, with every joint well inside its limits, so that from
    #: here the planner's target can be moved a hand's width in every direction and turned about every axis
    #: (tests/stories/test_planner_reach.py holds each arm to that).
    ready_joints: list[float]
    #: The planner's "home": the wrist camera sees the whole bench, upright.
    view_joints: list[float]
    grasp_aim: dict[str, float] = field(default_factory=dict)
    robot_type: str = ""
    #: How far the gripper may open on the REAL arm, as a fraction of its travel (1.0: fully). The B601's adapter
    #: maps 1.0 to the calibrated open stop and holds the jaws there with a constant current: held fully open the
    #: gripper motor stalls against the stop and heats (winding 65 C at 1.0, cooled to 37 C at 0.9 within 25 min,
    #: measured on the owner's arm on 2026-11-25). Simulation is not capped. The real fix belongs in DimOS's adapter.
    #: This is the default until the arm's own limit is measured (tests/manual/gripper_open_limit.py stores it with
    #: the project as `gripper_open_cap`, and that wins).
    real_open_cap: float = 1.0
    #: The planner's model when it must differ from `model` (which the coordinator and the jog use): the real OpenYAM's
    #: tolerates the arm resting on its stops (`_openyam`). None: `model`.
    planner_model: Any = None
    #: The gripper joint as the simulated bench's scene has it (scene/arms/<arm>.xml): its range, which is the range
    #: the coordinator reports the gripper in and takes it in, and whether the scene's joint runs the other way to the
    #: model's (bench_arm.py; tests/stories/test_bench_arm.py holds the range to the scene, the live gripper checks the way).
    scene_gripper_range: tuple[float, float] = (0.0, 0.0)
    scene_gripper_mirrored: bool = False
    #: The model the simulated coordinator declares the gripper's range on, when `model`'s own already has that
    #: joint's limits replaced for the planner (a model takes one replacement per joint). None: `model`'s.
    scene_model: Any = None


def _b601(real: bool = False) -> ArmSpec:
    from dimos.robot.manipulators.seeed_b601_dm.config import (
        b601_dm_gripper_task,
        b601_dm_model_config,
    )
    from dimos.robot.manipulators.seeed_b601_dm.joints import B601_DM_GRIPPER_JOINT

    # the hand over the base, pointing forward and down: the camera on top of it sees the whole bench, upright,
    # with its own fingers at the bottom of the picture
    # (Until 2026-11-20 the hand was 5 cm further back, [0, -0.50, -1.25, 1.50, 0, 0]: the wrist pitch 0.07 rad under
    # its limit, and the planner had no answer for a target behind, beside or turned. The camera looks the same way
    # from the same height; the bin's near edge leaves the picture.)
    view = [0.0, -0.62, -1.20, 1.33, 0.0, 0.0]
    if real:
        # On the real arm Home is DimOS's own home for this arm: all joints at zero, its folded rest pose (the
        # pose to be in before the motors are switched off: the arm has no brakes).
        view = [0.0] * 6
    vendor = b601_dm_model_config(robot="arm", home_joints=view)
    if real:
        vendor = _b601_vendor_velocity_limits(view)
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
        # The hand 20 cm over the table, 29 cm in front of the base, tilted 45 degrees forward. Until 2026-11-20 the
        # start was the hand straight down at the same place ([0, -1.61, -1.63, 1.5, 0, 0]): that needs the wrist
        # pitch (joint4) at 1.50 of its 1.57 rad, so no target above the hand had a joint solution.
        ready_joints=[0.0, -0.94, -0.86, 0.71, 0.0, 0.0],
        view_joints=view,
        # seeed-arm-web's measurements of the B601 gripper along the approach.
        grasp_aim={"pad_behind_tcp": 0.03, "fingertip_reach": 0.0, "palm_behind_tcp": 0.064},
        robot_type="seeed_b601_dm",
        scene_gripper_range=(0.0, 0.0285),
        scene_gripper_mirrored=True,
        real_open_cap=1.0,  # 2026-11-26: the owner wants the limit in DimOS's adapter, not in Tulipulation (no cap here)
    )


def _b601_vendor_velocity_limits(home_joints: list[float]):
    """DimOS's planning config for the B601-DM with the manufacturer's joint velocity limits.

    DimOS's stock model for this arm (`B601_DM_MODEL`, seeed_b601_dm/config.py) replaces the URDF's velocity limits
    (50 rad/s on joints 1 to 3, 200 rad/s on joints 4 to 6) by 0.2 and 0.8 rad/s. With those, DimOS's twist task
    cannot follow a keyboard jog at DimOS's own 0.05 m/s: its target runs ahead and the hand leaves the commanded
    line (measured on the real arm on 2026-11-19, docs/real-hardware.md). The owner, who wrote that override,
    decided on 2026-11-19 to run the real arm without it. This builds the same model with DimOS's model API, from
    the same URDF and with everything else the stock config applies (joint 2's position limits, the 0.5 rad/s2
    default acceleration limit, planning group, collision pair, names under "arm"), only without
    `.with_joint_velocity_limits(...)`. The DimOS checkout is not changed.
    """
    from dimos.robot.assets.model import RobotModel
    from dimos.robot.manipulators._modeling import named_for_robot
    from dimos.robot.manipulators.seeed_b601_dm.config import (
        B601_DM_ACCELERATION_LIMIT,
        B601_DM_FINGER_JOINTS,
        B601_DM_JOINT2_LIMITS,
        B601_DM_SOURCE,
        b601_dm_model_config,
    )

    model = (
        RobotModel.from_file(B601_DM_SOURCE / "Rebot_Arm_description/DM/urdf/ReBot_Arm_DM.urdf")
        .with_joint_position_limits("joint2", lower=B601_DM_JOINT2_LIMITS[0], upper=B601_DM_JOINT2_LIMITS[1])
        .with_default_joint_acceleration_limit(B601_DM_ACCELERATION_LIMIT)
    )
    stock = b601_dm_model_config(home_joints=home_joints)   # DimOS's config, joints named as in the URDF
    return named_for_robot(stock.model_copy(update={"model": model}), "arm", fingers=B601_DM_FINGER_JOINTS)


def _xarm7() -> ArmSpec:
    from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
    from dimos.robot.manipulators.xarm.blueprints.basic import xarm_gripper_task
    from dimos.robot.manipulators.xarm.config import XARM_HEURISTIC_AIM, make_xarm7_sim_robot_config

    # The hand 45 cm above the table at x 0.15, camera straight down: objects, bin and tag in one picture
    # (DimOS's own xArm scan pose is over x 0.42 and its gripper hides what is nearer than x 0.36).
    view = [0.0, -0.8866, 0.0, 1.162, 0.0, 2.047, 0.0]
    # Joints named under the robot "arm" ("arm/joint1" ... "arm/drive_joint"), as DimOS's own xArm blueprints name
    # them: its coordinator drives every arm through a connection module, and the declared model names the joints.
    model = make_xarm7_sim_robot_config(base_pose=PoseStamped(frame_id="world"), tf_extra_links=[], robot=ROBOT)
    model = model.model_copy(update={"home_joints": view})
    gripper = xarm_gripper_task()   # DimOS's: arm/drive_joint, open at its lower end (0 rad)
    return ArmSpec(
        arm="xarm7",
        model=model,
        arm_joints=list(model.joint_names),
        gripper_joint=gripper.joint_names[0],
        gripper_task=gripper,
        tip_frame="link_tcp",
        ready_joints=view,
        view_joints=view,
        grasp_aim=dict(XARM_HEURISTIC_AIM),
        robot_type="xarm7",
        scene_gripper_range=(0.0, 0.85),
    )


#: Where the OpenYAM gripper's parts sit along its approach from the tip frame (spike: measured on the vendor meshes).
OPENYAM_AIM = {"pad_behind_tcp": 0.005, "fingertip_reach": 0.021, "palm_behind_tcp": 0.05}
#: The OpenYAM hand's collision meshes that overlap at every pose (siblings: the planner's adjacent-link rule misses them).
OPENYAM_HAND_EXCLUSIONS = [("hand", "hand_right_finger"), ("hand", "hand_left_finger"), ("hand_right_finger", "hand_left_finger")]
#: The real OpenYAM's Home: how far (rad) joint 3 stays above its stop (`_openyam` says why).
REAL_OPENYAM_ELBOW_LIFT = 0.02
#: How far past its URDF range the real OpenYAM's planner accepts a reading: joints 2 and 3 at rest on their stops
#: (rad; the owner's arm read joint 2 at -0.007 on 2026-11-26), and the jaw past its closed end (m; after the joint
#: state's float32 it falls just outside the URDF's limit). The planner's jaw range starts at 0 (`_openyam`).
REAL_OPENYAM_STOP_TOLERANCE = 0.015
REAL_OPENYAM_JAW_TOLERANCE = 0.002


def _openyam(real: bool = False) -> ArmSpec:
    """The OpenYAM as the spike fixed it: DimOS's model alone is refused by the planner at every pose
    (the finger joint sits outside its URDF limits in the planner's world, and the hand meshes always collide).

    `real`: the arm on its CAN bus through DimOS's OpenYamConnection. Home is the folded rest pose, and the jaw keeps
    its URDF range and DimOS's own gripper task, so the coordinator and the connection agree on what "open" is."""
    from dimos.control.coordinator import TaskConfig
    from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
    from dimos.msgs.geometry_msgs.Vector3 import Vector3
    from dimos.robot.manipulators.openyam.config import make_openyam_model_config
    from dimos.robot.manipulators.openyam.joints import OPENYAM_GRIPPER_JOINT
    from tulipulation import bench

    view = [0.0, 0.39, 1.21, -1.38, 0.0, 0.0]   # until 2026-11-20 [0, 0.3, 1.35, -1.6, 0, 0]: the hand 6 cm further back, the wrist pitch at its limit
    if real:
        # On the real arm Home is the folded rest pose (the pose to be in before the motors are switched off: the arm
        # has no brakes), with the elbow 0.02 rad (about 1 degree, 5 mm at the wrist) above its stop. At exactly zero
        # the planner's collision shapes of the upper arm (link_2) and the wrist (link_4) touch, so the planner
        # refuses zero as a goal. That pair is kept: with the elbow folded it is what stops a plan from tipping the
        # wrist down into the upper arm (measured 2026-11-26: it alone decides poses up to joint3 0.05, joint4 -0.4).
        # DimOS's own OPENYAM_HOME_JOINTS (joints 2 and 3 at 60 degrees) holds the arm up, it is not a rest.
        view = [0.0, 0.0, REAL_OPENYAM_ELBOW_LIFT, 0.0, 0.0, 0.0]
    vendor = make_openyam_model_config(robot="arm", home_joints=view)
    # The simulator reports the finger below the URDF's 0.0108 m, so the simulated planner gets the range from 0. The
    # real jaw is DimOS's OpenYamConnection's: it maps the motor onto the URDF range, and DimOS's gripper task opens
    # to the end of the coordinator model's range, so a wider range there would command the jaw past its travel.
    robot_model = vendor.model if real else vendor.model.with_joint_position_limits("joint7", lower=0.0, upper=0.0594641)
    # The model's tip (arm_tcp) has X along the approach; grasping wants Z along it and the jaws closing
    # along Y: a quarter turn about Y, then half a turn about the approach so a top-down grasp keeps the
    # wrist roll inside its limits.
    def with_tip(base: Any) -> Any:
        return base.with_fixed_frame("tcp", "arm_tcp", rpy=(math.pi, -math.pi / 2, 0.0))

    model = vendor.model_copy(
        update={
            "model": with_tip(robot_model),
            "planning_groups": [replace(group, tip_link="tcp") for group in vendor.planning_groups],
            "base_pose": PoseStamped(frame_id="world", position=Vector3(z=bench.MOUNT_Z["openyam"])),
            "collision_exclusion_pairs": list(OPENYAM_HAND_EXCLUSIONS),
        }
    )
    planner_model = None
    if real:
        # The planner refuses to plan from a start outside its limits ("Invalid start configuration"), and the real arm
        # rests just past them: joints 2 and 3 on their stops, the jaw at the end of its travel. Only the planner gets
        # the tolerance; the coordinator and the jog keep the URDF's limits. DimOS's trajectory task does not clamp, so
        # a plan may end up to the tolerance past a stop: pressing on it with at most kp * 0.015 = 1.2 N m.
        urdf = {j.name.split("/")[-1]: (j.lower, j.upper) for j in model.model.load().joints if j.lower is not None}
        tolerant = model.model
        for joint in ("yam_joint2", "yam_joint3"):
            tolerant = tolerant.with_joint_position_limits(joint, lower=urdf[joint][0] - REAL_OPENYAM_STOP_TOLERANCE, upper=urdf[joint][1])
        # The jaw from 0, as the simulated planner's: the planner's world holds the finger at 0 (the spike's finding),
        # outside the URDF's 0.0108 m, and refused every plan from that start on the mock connection (2026-11-26).
        tolerant = tolerant.with_joint_position_limits("joint7", lower=0.0, upper=urdf["joint7"][1] + REAL_OPENYAM_JAW_TOLERANCE)
        planner_model = model.model_copy(update={"model": tolerant})
    return ArmSpec(
        arm="openyam",
        planner_model=planner_model,
        model=model,
        arm_joints=list(model.joint_names),
        gripper_joint=OPENYAM_GRIPPER_JOINT,
        # In this simulation joint7 is open at its upper end (the vendor model's geometry). On the real arm it is open
        # at its lower end: DimOS's OPENYAM robot data and its openyam blueprints (basic.py `_gripper_task`).
        gripper_task=(
            TaskConfig(name="arm_gripper", type="gripper", joint_names=[OPENYAM_GRIPPER_JOINT], priority=20, params={"open_at": "lower"})
            if real
            else TaskConfig(name="arm_gripper", type="gripper", joint_names=[OPENYAM_GRIPPER_JOINT], priority=20)
        ),
        tip_frame="tcp",
        # The home pose's hand, 14 cm further forward: more room to every side for a first drag of the planner's target.
        ready_joints=[0.0, 0.75, 1.10, -0.90, 0.0, 0.0],
        view_joints=view,
        grasp_aim=dict(OPENYAM_AIM),
        robot_type="openyam",
        scene_gripper_range=(0.01081, 0.0594641),
        scene_gripper_mirrored=True,
        # the simulated planner's joint7 runs from 0 (above); the coordinator's keeps the scene's own range
        scene_model=None if real else with_tip(vendor.model),
    )


_BUILDERS = {"b601": _b601, "xarm7": _xarm7, "openyam": _openyam}


#: How far from its base (cm) a real arm picks until the reach check (tools/reach_check.py) has measured it further:
#: the project's `pick_reach_cm` wins. The OpenYAM's joints read a few degrees off, and the miss that makes grows with
#: the reach (a pick at 69 cm dragged on the table on 2026-12-15; docs/real-hardware.md). 50 cm: where the 2026-12-14
#: board views put the error near 1.5 cm, before any correction.
REAL_PICK_REACH_CM = {"openyam": 50.0}

#: Arms the app can run on real hardware, each through DimOS's stock connection for it. The xArm7 is not one yet:
#: DimOS drives it over the network (its IP address), and none has been here to try it on.
REAL = ("b601", "openyam")


def spec(arm: str, real: bool = False, joint_offsets_deg: dict[str, float] | None = None) -> ArmSpec:
    """The arm as a project runs it. `joint_offsets_deg` (real arms only): the project's `joint_offsets`, the joints'
    zero corrections the reach check measured (`with_joint_offsets`), in degrees."""
    if arm not in _BUILDERS:
        raise ValueError(f"arm {arm!r} has no simulated bench yet (have: {sorted(_BUILDERS)})")
    if real:
        if arm not in REAL:
            raise ValueError(f"arm {arm!r} cannot be run on real hardware by this app yet (can: {sorted(REAL)})")
        built = _BUILDERS[arm](real=True)
        offsets = {name: math.radians(float(value)) for name, value in (joint_offsets_deg or {}).items() if float(value) != 0.0}
        if not offsets:
            return built
        return replace(
            built,
            model=built.model.model_copy(update={"model": with_joint_offsets(built.model.model, offsets)}),
            planner_model=None
            if built.planner_model is None
            else built.planner_model.model_copy(update={"model": with_joint_offsets(built.planner_model.model, offsets)}),
        )
    if any(float(value) != 0.0 for value in (joint_offsets_deg or {}).values()):
        raise ValueError("joint zero corrections are for a real arm: the simulated one reads its joints exactly")
    return _BUILDERS[arm]()


def with_joint_offsets(model: Any, offsets: dict[str, float]) -> Any:
    """`model` (a DimOS RobotModel) with each named joint's zero moved: the joint's true angle is its reading plus
    `offsets[name]` (rad; a name with or without the robot's prefix, "yam_joint3" or "arm/yam_joint3").

    Why: the real OpenYAM reads its joints a few degrees off (tools/reach_check.py measures it; docs/real-hardware.md).
    Every part of a run places the hand, and the wrist camera on it, from the joint readings through this model: the
    coordinator's frames, the planner, the jog and the pick. Turning the joint's origin by the offset about the
    joint's own axis gives, for every reading q, the hand where it really is: origin * R(axis, offset) * R(axis, q)
    = origin * R(axis, q + offset). The limits stay as they are: they are the motors' readings, as the commands are.
    DimOS's RobotModel has no joint-zero setting, so this rewrites the model's materialized URDF (its meshes already
    resolved to absolute paths) and makes a model of that. Apply it last: the result names its joints as loaded."""
    import xml.etree.ElementTree as ET

    from dimos.robot.assets.model import RobotModel
    from scipy.spatial.transform import Rotation

    wanted = {name: float(value) for name, value in offsets.items() if float(value) != 0.0}
    if not wanted:
        return model
    loaded = model.load()
    root = ET.fromstring(loaded.xml)
    done: set[str] = set()
    for joint in root.findall("joint"):
        name = str(joint.get("name") or "")
        short = name.split("/")[-1]
        key = name if name in wanted else short if short in wanted else None
        if key is None:
            continue
        if joint.get("type") not in ("revolute", "continuous"):
            raise ValueError(f"{name} is a {joint.get('type')} joint: only a turning joint has a zero to correct")
        axis_element = joint.find("axis")
        axis = [float(v) for v in (axis_element.get("xyz") if axis_element is not None else "1 0 0").split()]
        length = math.sqrt(sum(v * v for v in axis))
        origin = joint.find("origin")
        if origin is None:
            origin = ET.SubElement(joint, "origin", xyz="0 0 0", rpy="0 0 0")
        rpy = [float(v) for v in (origin.get("rpy") or "0 0 0").split()]
        # URDF's rpy turns about the fixed axes x, then y, then z: scipy's extrinsic "xyz"
        turned = Rotation.from_euler("xyz", rpy) * Rotation.from_rotvec([v / length * wanted[key] for v in axis])
        origin.set("rpy", " ".join(repr(float(v)) for v in turned.as_euler("xyz")))
        done.add(key)
    missing = sorted(set(wanted) - done)
    if missing:
        raise ValueError(f"the model has no joint named {', '.join(missing)}")
    return RobotModel.from_urdf_string(ET.tostring(root, encoding="unicode"), package_paths=dict(loaded.package_paths))
