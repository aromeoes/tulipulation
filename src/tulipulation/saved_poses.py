"""The project's saved poses, as tools of the agent: list them, go to one, save where the arm is.

The poses are the Poses panel's (the project's `poses`, kept by the app's server). They are read when a tool is
called, through the app's server, never copied at launch: a pose saved a moment ago in the panel is known, and a pose
the agent saves is in the panel at once (the page reloads the project's poses when it sees this tool's answer).

Going to a pose is DimOS's own path, the same as the panel's Go and DimOS's move_to_joints skill: the manipulation
module plans to the pose's arm joints (with collisions) and executes the plan; the gripper is left as it is. The
move is the agent's running tool for as long as it runs (the chat's status line, "who has the arm"), stops under
E-STOP like any plan, and on real hardware is the same planned motion as the panel's Go.
"""

from __future__ import annotations

import json
from typing import Any
import urllib.request

from dimos.agents.annotation import skill
from dimos.agents.capabilities import CAP_MOVEMENT
from dimos.agents.skill_result import SkillResult
from dimos.core.module import Module, ModuleConfig
from dimos.manipulation.manipulation_spec import ManipulationSpec
from dimos.msgs.sensor_msgs.JointState import JointState

from tulipulation import poses


def _status(result: Any) -> str:
    """A DimOS result's status and message, as its own skills say them."""
    status = getattr(getattr(result, 'status', None), 'name', '')
    return f"{status}: {result.message}" if getattr(result, 'message', '') else status


class SavedPosesConfig(ModuleConfig):
    #: The project, as the app's server serves it (GET to read its poses, PUT to save them).
    project_api: str = ""


class SavedPoses(Module):
    """The agent's tools for the project's saved poses."""

    config: SavedPosesConfig
    manipulation: ManipulationSpec

    # ───────── the project, read and written through the app's server ─────────
    def _project(self) -> dict[str, Any]:
        with urllib.request.urlopen(self.config.project_api, timeout=10) as answer:
            return json.loads(answer.read())

    def _store(self, saved: list[dict[str, Any]]) -> None:
        request = urllib.request.Request(self.config.project_api, method="PUT", data=json.dumps({"poses": saved}).encode(), headers={"content-type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as answer:
            answer.read()

    def _group(self) -> tuple[str, list[str], Any]:
        group = self.manipulation.list_planning_groups()[0]
        state = self.manipulation.get_state().groups[group.id]
        return group.id, list(group.joint_names), state

    def _all(self) -> tuple[list[dict[str, Any]], str, list[str], Any]:
        group_id, names, state = self._group()
        home = state.joint_presets.get("home")
        listed = poses.with_home(list(self._project().get("poses") or []), {"name": list(home.name), "position": [float(v) for v in home.position]} if home is not None else None)
        return listed, group_id, names, state

    # ───────── the tools ─────────
    @skill
    def list_saved_poses(self) -> str:
        """The poses saved in this project (the Poses panel), with their names and joint values. Home is the arm's
        own home pose. Call this when the person names a place or a pose, before moving there.
        """
        listed, *_ = self._all()
        return poses.listing(listed)

    @skill(uses=[CAP_MOVEMENT])
    def go_to_saved_pose(self, name: str) -> SkillResult:
        """Move the arm to a pose saved in this project, by its name (as the Poses panel shows it; case and spacing
        do not matter, the beginning of a name is enough when only one fits). The gripper stays as it is.

        Args:
            name: The saved pose's name, for example "over the bin".
        """
        listed, group_id, names, _ = self._all()
        pose, why = poses.find(name, listed)
        if pose is None:
            return SkillResult(f"Not moved: {why}.\n{poses.listing(listed)}")
        try:
            values = poses.in_order(pose, names)
        except ValueError as error:
            return SkillResult(f"Not moved: {error}.")
        plan = self.manipulation.plan_to_joints({group_id: JointState(name=names, position=values)})
        if not plan.succeeded:
            return SkillResult(f"Not moved: no plan to {pose['name']!r} ({_status(plan)}).")
        done = self.manipulation.execute(blocking=True)
        if not done.succeeded:
            return SkillResult(f"The move to {pose['name']!r} ended early: {_status(done)}.")
        return SkillResult(f"The arm is at the saved pose {pose['name']!r}.")

    @skill
    def save_current_pose(self, name: str, replace: bool = False) -> str:
        """Save where the arm is now as a pose of this project, under a name; it appears in the Poses panel. A name
        is used once: to save over an existing pose, the person must say so (then replace=True).

        Args:
            name: The name to save the pose under, for example "over the bin".
            replace: True only when the person asked to replace a pose of that name.
        """
        _, names, state = self._group()
        if state.joints is None:
            return "Not saved: the arm's joint positions are not known yet."
        by_name = dict(zip(list(state.joints.name), [float(v) for v in state.joints.position]))
        values = [by_name[n] for n in names if n in by_name]
        if len(values) != len(names):
            return "Not saved: the arm's joint positions are incomplete."
        tip = None
        pose = state.end_effector_pose
        if pose is not None:
            roll, pitch, yaw = poses.rpy_degrees(pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w)
            tip = {"x": float(pose.position.x), "y": float(pose.position.y), "z": float(pose.position.z), "roll": roll, "pitch": pitch, "yaw": yaw}
        saved, said = poses.save(list(self._project().get("poses") or []), name, names, values, tip, replace=replace)
        if saved is None:
            return f"Not saved: {said}."
        self._store(saved)
        return said[:1].upper() + said[1:] + "; it is in the Poses panel."
