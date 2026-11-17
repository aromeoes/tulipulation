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

from dimos.core.core import rpc
from dimos.manipulation.manipulation_module import ManipulationModule
from dimos.manipulation.planning.planners.config import CartesianPathConfig
from dimos.manipulation.visualization.operator import (
    CartesianTargetRequest,
    JointTargetRequest,
    ManipulationOperator,
    PoseTargetRequest,
)
from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
from dimos.msgs.geometry_msgs.Quaternion import Quaternion
from dimos.msgs.geometry_msgs.Vector3 import Vector3
from dimos.msgs.sensor_msgs.JointState import JointState


class PlannerDoor(ManipulationModule):
    """ManipulationModule + JSON RPCs over its operator facade."""

    _door_operator: ManipulationOperator | None = None
    _door_plan: Any = None

    def _operator(self) -> ManipulationOperator:
        if self._door_operator is None:
            if self._world_monitor is None:
                raise RuntimeError("the planner has not started")
            self._door_operator = ManipulationOperator(self, self._world_monitor)
        return self._door_operator

    def _group(self) -> str:
        return next(iter(group.id for group in self._world_monitor.planning_groups.list()))

    def _pose(self, pose: dict[str, Any]) -> PoseStamped:
        x, y, z = (float(v) for v in pose["position"])
        qx, qy, qz, qw = (float(v) for v in pose["orientation"])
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
    def door_evaluate_pose(self, pose: dict[str, Any], seed: list[float] | None = None) -> dict[str, Any]:
        """Is this tip pose (world frame) reachable without collision? Answers the joint solution too."""
        group = self._group()
        seed_state = None
        if seed:
            names = list(self.get_state().groups[group].joints.name)
            seed_state = JointState({"name": names, "position": list(seed)})
        result = self._operator().evaluate_pose_target(PoseTargetRequest({group: self._pose(pose)}, seed=seed_state))
        return {
            "feasible": bool(result.success and result.collision_free),
            "status": result.status,
            "message": result.message,
            "joints": self._joints(result.target_joints),
        }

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
