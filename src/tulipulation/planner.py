"""The stock planner with a JSON door.

DimOS's planner panel (the viser Manipulation Panel) drives `ManipulationModule` through
`ManipulationOperator`, an in-process facade: target evaluation (inverse kinematics and a
collision check), plan to joints / pose / Cartesian, preview, execute, cancel, clear. None
of that is reachable from a web page: the module's RPCs take DimOS message objects and
there is no RPC for the evaluation. `PlannerDoor` is `ManipulationModule` unchanged, plus
RPCs that take and return plain JSON and call the same operator the viser panel calls, so
the app's Planner tab can draw the target and the plan itself (Three.js).
"""

from __future__ import annotations

from typing import Any

import math
import threading
import time

from dimos.core.core import rpc
from dimos.manipulation.manipulation_module import ManipulationModule, ManipulationModuleConfig
from dimos.manipulation.manipulation_spec import CommandResult, CommandStatus
from dimos.utils.logging_config import setup_logger

logger = setup_logger()
from dimos.manipulation.planning.planners.config import CartesianPathConfig
from dimos.manipulation.visualization.operator import (
    CartesianTargetRequest,
    JointTargetRequest,
    ManipulationOperator,
    PoseTargetRequest,
)
from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
from dimos.msgs.manipulation_msgs.GraspCandidateArray import GraspCandidateArray
from dimos.msgs.geometry_msgs.Quaternion import Quaternion
from dimos.msgs.geometry_msgs.Vector3 import Vector3
from dimos.msgs.sensor_msgs.JointState import JointState


#: A joint this near the end of its range (rad) is said to be at its limit.
NEAR_LIMIT = 0.12


def why_no_solution(names: list[str], joints: list[float], limits: dict[str, tuple[float, float]]) -> str:
    """Words for a target that has no joint solution, from where the arm (or the last solution) is."""
    near = []
    for name, value in zip(names, joints):
        low, high = limits.get(name, (float("-inf"), float("inf")))
        if high - value < NEAR_LIMIT or value - low < NEAR_LIMIT:
            limit = high if high - value < value - low else low
            near.append(f"{name.split('/')[-1]} is at the end of its range ({value:.2f} of {limit:.2f} rad)")
    if near:
        return "No joint solution: " + " and ".join(near) + ", so the arm cannot go further that way with the hand held like this. Turn the target with the rings, or move it another way."
    return "No joint solution: the target is out of the arm's reach, or the hand cannot be held like this there."


class PlannerDoorConfig(ManipulationModuleConfig):
    #: How far the gripper may open, as a fraction of its travel (arms.ArmSpec.real_open_cap; 1.0 in simulation).
    gripper_open_cap: float = 1.0


class PlannerDoor(ManipulationModule):
    """ManipulationModule + JSON RPCs over its operator facade."""

    config: PlannerDoorConfig
    _door_operator: ManipulationOperator | None = None
    _door_plan: Any = None

    # ───────── the gripper's opening cap (real B601: arms.py says why) ─────────
    # Every opening asked of the planner comes here: the agent's open_gripper, set_gripper and go_home
    # (ManipulationSkills), pick_object and place_at (PickAndPlaceModule opens through this before a grasp and after
    # a place). The page's keys and buttons publish gripper_command themselves and send the cap (app.js).
    @rpc
    def set_gripper_position(self, position: float, planning_group: Any = None) -> CommandResult:
        cap = float(self.config.gripper_open_cap)
        if cap >= 1.0 or not math.isfinite(position) or position <= cap:
            return super().set_gripper_position(position, planning_group)
        result = super().set_gripper_position(cap, planning_group)
        if result.status == CommandStatus.SUCCEEDED:
            return CommandResult(CommandStatus.SUCCEEDED, "Gripper open" if position >= 1.0 else f"Gripper set to {position:.0%} open")
        return result

    @rpc
    def door_gripper_cap(self) -> float:
        """How far the gripper may open (1.0 unless capped on the real arm)."""
        return float(self.config.gripper_open_cap)

    @rpc
    def door_set_gripper_cap(self, cap: float) -> float:
        """A newly measured open limit (tests/manual/gripper_open_limit.py), for this run; the project keeps it for the
        next. Only ever lowers what a run that was not capped may do on a capped arm: 0.5 to 1.0."""
        if 0.5 <= float(cap) <= 1.0 and float(self.config.gripper_open_cap) < 1.0:
            self.config.gripper_open_cap = float(cap)
        return float(self.config.gripper_open_cap)

    @rpc
    def start(self) -> None:
        super().start()
        if float(self.config.gripper_open_cap) < 1.0:
            threading.Thread(target=self._gripper_off_the_stop, daemon=True, name="gripper-cap").start()

    def _gripper_off_the_stop(self) -> None:
        """Once the arm is connected (DimOS's connect calibrates the gripper and leaves it fully open), bring it in to
        the cap: a fresh project never sits against the open stop."""
        cap = float(self.config.gripper_open_cap)
        end = time.time() + 120.0
        while time.time() < end:
            try:
                group = next(iter(self._world_monitor.planning_groups.list())) if self._world_monitor is not None else None
                opening = self._get_group_gripper_position(group) if group is not None else None
            except Exception:
                opening = None
            if opening is not None:
                time.sleep(2.0)   # the connection's own gripper calibration ends before its readings start; a margin
                opening = self._get_group_gripper_position(group)
                if opening is not None and opening > cap + 0.02:
                    result = self.set_gripper_position(cap)
                    logger.info("Gripper brought in from its open stop", opening=round(opening, 3), cap=cap, result=str(result.message))
                return
            time.sleep(1.0)
        logger.warning("Gripper opening not read within 120 s: not brought in to the cap")

    def _operator(self) -> ManipulationOperator:
        if self._door_operator is None:
            if self._world_monitor is None:
                raise RuntimeError("the planner has not started")
            self._door_operator = ManipulationOperator(self, self._world_monitor)
        return self._door_operator

    def _group(self) -> str:
        return next(iter(group.id for group in self._world_monitor.planning_groups.list()))

    _door_last_pose: dict[str, Any] | None = None

    def _pose(self, pose: dict[str, Any]) -> PoseStamped:
        x, y, z = (float(v) for v in pose["position"])
        qx, qy, qz, qw = (float(v) for v in pose["orientation"])
        self._door_last_pose = {"position": [x, y, z], "orientation": [qx, qy, qz, qw], "count": int((self._door_last_pose or {}).get("count", 0)) + 1}
        return PoseStamped(
            frame_id=self.config.world_frame,
            position=Vector3(x, y, z),
            orientation=Quaternion(qx, qy, qz, qw),
        )

    @staticmethod
    def _joints(state: JointState | None) -> dict[str, Any] | None:
        if state is None:
            return None
        return {"name": list(state.name), "position": [float(v) for v in state.position]}

    def _plan_json(self, plan: Any) -> dict[str, Any]:
        if plan is None or not plan.is_success():
            self._door_plan = None
            return {
                "ok": False,
                "message": (plan.message if plan is not None else "") or self.get_error() or "No plan found",
            }
        self._door_plan = plan
        duration = 0.0
        points = getattr(plan.trajectory, "points", None) or []
        if points:
            duration = float(getattr(points[-1], "time_from_start", 0.0) or 0.0)
        return {
            "ok": True,
            "plan_id": plan.plan_id,
            "message": plan.message,
            "planning_time": float(plan.planning_time),
            "duration": duration,
            "joint_names": list(plan.path[0].name) if plan.path else [],
            "path": [[float(v) for v in state.position] for state in plan.path],
        }

    @rpc
    def door_status(self) -> dict[str, Any]:
        """State, error, whether a plan is pending, the speed for the next plan, the groups and joint presets."""
        operator = self._operator()
        status = operator.status()
        state = self.get_state()
        group = self._group()
        info = state.groups[group]
        pose = info.end_effector_pose
        return {
            "state": status.state,
            "error": status.error,
            "has_plan": status.has_plan and self._door_plan is not None,
            "speed": operator.get_motion_speed(),
            "groups": [g.id for g in self._world_monitor.planning_groups.list()],
            "joints": self._joints(info.joints),
            "presets": {name: self._joints(js) for name, js in (info.joint_presets or {}).items()},
            "tip": None
            if pose is None
            else {
                "position": [pose.position.x, pose.position.y, pose.position.z],
                "orientation": [pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w],
            },
        }

    @rpc
    def door_reach(self, poses: list[dict[str, Any]]) -> list[bool]:
        """For each tip pose (world frame): does the arm reach it? Inverse kinematics only, no collision check: a
        grasp pose lies inside its object's mapped cells, which the pick leaves out only once it starts. For ranking
        grasp candidates (standing_grasp.py)."""
        group = self._group()
        # The inverse kinematics is local: from the arm's present joints it can miss a pose that is reachable (seen
        # 2026-11-24 in simulation: the same grasps reachable in one run, not in the next). So it starts from the
        # present joints, then from each joint preset (home, init), then from the answer of the pose before.
        info = self.get_state().groups[group]
        names = list(info.joints.name)
        seeds: list[JointState | None] = [None] + [JointState({"name": names, "position": list(js.position)}) for js in (info.joint_presets or {}).values()]
        out, last = [], None
        for pose in poses:
            x, y, z = (float(v) for v in pose["position"])
            qx, qy, qz, qw = (float(v) for v in pose["orientation"])
            target = PoseStamped(frame_id=self.config.world_frame, position=Vector3(x, y, z), orientation=Quaternion(qx, qy, qz, qw))
            ok = False
            for seed in seeds + ([last] if last is not None else []):
                try:
                    result = self.inverse_kinematics({group: target}, seed=seed, check_collision=False)
                except Exception:
                    continue
                if result.is_success() and result.joint_state is not None:
                    ok, last = True, result.joint_state
                    break
            out.append(ok)
        return out

    @rpc
    def door_evaluate_pose(self, pose: dict[str, Any], seed: list[float] | None = None) -> dict[str, Any]:
        """Is this tip pose (world frame) reachable without collision? Answers the joint solution too."""
        group = self._group()
        seed_state = None
        if seed:
            names = list(self.get_state().groups[group].joints.name)
            seed_state = JointState({"name": names, "position": list(seed)})
        result = self._operator().evaluate_pose_target(PoseTargetRequest({group: self._pose(pose)}, seed=seed_state))
        feasible = bool(result.success and result.collision_free)
        return {
            "feasible": feasible,
            "status": result.status,
            "message": result.message,
            "why": None if feasible else self._why(group, list(seed) if seed else None, result),
            "joints": self._joints(result.target_joints),
        }

    def _limits(self, names: list[str]) -> dict[str, tuple[float, float]]:
        """The position limits the planner holds each of these joints to; {} when they cannot be read."""
        try:
            lower, upper = self._world_monitor.world.get_prepared_model().joint_space.select(tuple(names)).position_limits()
            return {name: (float(lo), float(hi)) for name, lo, hi in zip(names, lower, upper)}
        except Exception:
            return {}

    def _why(self, group: str, seed: list[float] | None, result: Any) -> str:
        """Why a target has no answer, in words a person can act on. DimOS's inverse kinematics says only that it
        did not converge; the usual reason on a small arm is a joint at the end of its range."""
        if getattr(result, "success", False) and not getattr(result, "collision_free", True):
            return "The arm would touch something there."
        joints = self.get_state().groups[group].joints
        names = list(joints.name)
        at = seed if seed and len(seed) == len(names) else [float(v) for v in joints.position]
        return why_no_solution(names, at, self._limits(names))

    @rpc
    def door_last_pose(self) -> dict[str, Any] | None:
        """The last tip pose this module was asked to evaluate or plan to, as it arrived (world frame)."""
        return self._door_last_pose

    @rpc
    def door_evaluate_joints(self, positions: list[float]) -> dict[str, Any]:
        """Is this joint target valid and collision free? Answers the tip pose it gives."""
        group = self._group()
        names = list(self.get_state().groups[group].joints.name)
        result = self._operator().evaluate_joint_target(
            JointTargetRequest((group,), JointState({"name": names, "position": list(positions)}))
        )
        pose = result.group_poses.get(group) if result.group_poses else None
        return {
            "feasible": bool(result.success and result.collision_free),
            "status": result.status,
            "message": result.message,
            "joints": self._joints(result.target_joints),
            "tip": None
            if pose is None
            else {
                "position": [pose.position.x, pose.position.y, pose.position.z],
                "orientation": [pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w],
            },
        }

    @rpc
    def door_set_speed(self, speed: float) -> bool:
        return self._operator().set_motion_speed(float(speed))

    @rpc
    def door_plan_pose(self, pose: dict[str, Any], mode: str = "joint") -> dict[str, Any]:
        """Plan to a tip pose: "joint" (free path) or "cartesian" (straight line of the tip)."""
        group = self._group()
        operator = self._operator()
        if mode == "cartesian":
            plan = operator.plan_cartesian(CartesianTargetRequest({group: self._pose(pose)}, CartesianPathConfig()))
        else:
            plan = operator.plan_to_pose(PoseTargetRequest({group: self._pose(pose)}))
        return self._plan_json(plan)

    @rpc
    def door_plan_joints(self, positions: list[float]) -> dict[str, Any]:
        group = self._group()
        names = list(self.get_state().groups[group].joints.name)
        plan = self._operator().plan_to_joints(
            JointTargetRequest((group,), JointState({"name": names, "position": list(positions)}))
        )
        return self._plan_json(plan)

    @rpc
    def door_execute(self) -> dict[str, Any]:
        """Execute the plan made last (it is consumed)."""
        plan, self._door_plan = self._door_plan, None
        if plan is None:
            return {"ok": False, "message": "No plan to execute"}
        ok = self._operator().execute(plan)
        return {"ok": bool(ok), "message": "" if ok else (self.get_error() or "The plan was not accepted")}

    @rpc
    def door_cancel(self) -> dict[str, Any]:
        return {"ok": bool(self._operator().cancel())}

    @rpc
    def door_clear(self) -> dict[str, Any]:
        self._door_plan = None
        return {"ok": bool(self._operator().clear_plan())}

    # ───────── what the planner believes is in the way, and how it means to grasp ─────────

    @rpc
    def door_obstacles(self) -> dict[str, Any]:
        """The planning world's obstacles (what DimOS's viser panel draws under manipulation/obstacles), as JSON.

        Boxes, spheres and cylinders come with their dimensions; a mesh or an occupancy grid comes with the
        box around its points in its own frame (`dimensions` and `center`), so a page can outline it.
        """
        if self._world_monitor is None:
            return {"obstacles": [], "perception": {}}
        out = []
        for obstacle in self._world_monitor.world.get_obstacles():
            pose = obstacle.pose
            kind = str(getattr(obstacle.obstacle_type, "name", obstacle.obstacle_type)).lower()
            item: dict[str, Any] = {
                "id": obstacle.name,
                "type": kind,
                "frame": getattr(pose, "frame_id", "") or self.config.world_frame,
                "position": [float(pose.position.x), float(pose.position.y), float(pose.position.z)],
                "orientation": [float(pose.orientation.x), float(pose.orientation.y), float(pose.orientation.z), float(pose.orientation.w)],
                "dimensions": [float(v) for v in (obstacle.dimensions or ())],
                "center": [0.0, 0.0, 0.0],
            }
            points = getattr(obstacle, "points", None)
            if kind == "octree" and points is not None and len(points):
                low, high = points.min(axis=0), points.max(axis=0)
                cell = float(getattr(obstacle, "octree_resolution", 0.0) or 0.0)
                item["dimensions"] = [float(high[i] - low[i]) + cell for i in range(3)]
                item["center"] = [float((high[i] + low[i]) / 2) for i in range(3)]
                item["cells"] = int(len(points))
            out.append(item)
        return {"obstacles": out, "perception": self._world_monitor.get_perception_status()}

    @rpc
    def door_detections(self) -> list[dict[str, Any]]:
        """The scanned objects the planner has been told about (id, name, centre, size, whether it is an obstacle)."""
        return self._world_monitor.list_cached_detections() if self._world_monitor is not None else []

    @rpc
    def door_clear_obstacles(self) -> int:
        """Take the scanned objects out of the planning world again."""
        return int(self._world_monitor.clear_perception_obstacles()) if self._world_monitor is not None else 0

    _door_grasps: dict[str, Any] | None = None
    _door_grasp_seq: int = 0

    @rpc
    def show_grasp_proposals(self, candidates: GraspCandidateArray) -> None:
        """As the stock module (it hands the ranked proposals to its visualizer), and keeps them for door_grasps."""
        grasps = []
        for rank, candidate in enumerate(getattr(candidates, "candidates", None) or []):
            pose = candidate.pose
            grasps.append({
                "rank": rank,
                "score": float(candidate.score),
                "position": [float(pose.position.x), float(pose.position.y), float(pose.position.z)],
                "orientation": [float(pose.orientation.x), float(pose.orientation.y), float(pose.orientation.z), float(pose.orientation.w)],
            })
        self._door_grasp_seq += 1
        header = getattr(candidates, "header", None)
        self._door_grasps = {"seq": self._door_grasp_seq, "frame": getattr(header, "frame_id", "") or self.config.world_frame, "grasps": grasps}
        super().show_grasp_proposals(candidates)

    @rpc
    def door_grasps(self) -> dict[str, Any]:
        """The grasp proposals the planner was last given to show (ranked, best first); empty once cleared."""
        return self._door_grasps or {"seq": 0, "frame": self.config.world_frame, "grasps": []}

