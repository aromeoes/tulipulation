"""DimOS's pick, refused for a thing farther from the arm's base than the arm is known to pick accurately.

On 2026-12-15 the real OpenYAM picked at a charger the camera placed 69 cm from its base: the fingers came down on
the table short of it and dragged. The arm's joints read a few degrees off, and the error that makes grows with how far
the arm reaches and how shallowly the wrist camera looks (docs/real-hardware.md). Until the reach check
(tools/reach_check.py) has measured the arm out to some distance, a pick beyond it is refused with words the agent
can pass on, before anything moves.

DimOS's module also believes it holds a thing from a pick until its own place_at: a thing that left the gripper any
other way (the gripper opened from the page, the thing taken out by hand) stayed "held", and every pick after was
refused with "Still holding object ...; use place_at" (2026-12-18, the cup). Before a pick or a place, the gripper's
own reading decides: open, or closed on nothing, holds nothing (DimOS's grasp check's own thresholds), and the belief
goes with words that say why.

Into a container (2026-12-18): asked to put the bottle in the tray, the agent went to the saved pose "above tray" and
then called place_at at the simulator's bin (x 0.17, y 0), near the arm's home, where it let the bottle go. A place is a
point to the agent, and on the real desk a container's only known place is a pose saved above it. place_into goes to
that pose, lowers the thing straight down until it hangs `place_into_clearance_m` above the height it stood at when it
was gripped (the tip's height at the grasp says how far below the tip the thing reaches: nothing to measure), lets go
and rises back. Everything else is DimOS's PickAndPlaceModule unchanged.
"""

from __future__ import annotations

import dataclasses
import json
import math
from typing import Any
import urllib.request

from dimos.agents.annotation import skill
from dimos.agents.capabilities import CAP_MOVEMENT
from dimos.agents.skill_result import SkillResult
from dimos.manipulation.pick_and_place_module import PickAndPlaceModule, PickAndPlaceModuleConfig
from dimos.manipulation.planning.spec.models import PlanningGroupID
from dimos.msgs.sensor_msgs.JointState import JointState

from tulipulation import poses


def beyond_reach(position: Any, reach_m: float | None) -> float | None:
    """How far (m) a thing at `position` (world frame, the arm's base at its origin) is from the base, when that is
    past `reach_m`; None when it is within it, or when there is no limit."""
    if not reach_m:
        return None
    x, y = float(position[0]), float(position[1])
    distance = math.hypot(x, y)
    return distance if distance > reach_m else None


def too_far_words(object_id: str, distance_m: float, reach_m: float) -> str:
    return (
        f"Did not start the pick: object {object_id} is {distance_m * 100:.0f} cm from the arm's base, farther than the "
        f"{reach_m * 100:.0f} cm this arm picks accurately (the reach check measured it to there). Ask the person to move it "
        "closer to the arm, then scan again."
    )


def jaws_empty(position: float | None, verification: Any) -> str | None:
    """Why a gripper reading `position` (DimOS's travel: 0.0 closed, 1.0 open) cannot be holding anything, by the
    thresholds DimOS's grasp check uses after a close (GraspVerificationConfig): open, or closed on nothing. None
    when it may hold something, or gives no reading."""
    if position is None or not math.isfinite(position):
        return None
    if position >= verification.held_high:
        return f"the gripper is open (it reads {position:.2f}; a thing in it stops it below {verification.held_high:.2f})"
    if position <= verification.held_low:
        return f"the gripper is closed on nothing (it reads {position:.2f}, at or below {verification.held_low:.2f})"
    return None


def said_first(words: str | None, result: SkillResult) -> SkillResult:
    """`result` with `words` before its message (unchanged without words)."""
    return dataclasses.replace(result, message=f"{words} {result.message}") if words else result


def release_drop(tip_z: float, grasp_z: float, clearance: float) -> float:
    """How far (m) to lower a tip at height `tip_z`, straight down, so that a thing gripped with the tip at `grasp_z`
    (standing on the table then) hangs `clearance` above the height it stood at. 0 when it is that low already.

    A thing gripped from the side and lowered with the gripper pointing down lies in the jaws: it reaches less far
    below the tip than it did standing, so it is let go a little higher than `clearance`, never lower."""
    return max(0.0, tip_z - (grasp_z + clearance))


class LimitedPickConfig(PickAndPlaceModuleConfig):
    #: How far from the arm's base (m) a pick is started: None, no limit (the simulated arm).
    pick_reach_m: float | None = None
    #: The project, as the app's server serves it: place_into reads the project's saved poses from it.
    project_api: str = ""
    #: place_into lets a thing go this high (m) above the height it stood at when it was picked: clear of a tray's
    #: floor, low enough that it does not tip over as it drops.
    place_into_clearance_m: float = 0.02


class LimitedPick(PickAndPlaceModule):
    """PickAndPlaceModule that refuses a pick beyond `pick_reach_m`, and holds nothing while its gripper is empty."""

    config: LimitedPickConfig

    def _let_go_if_empty(self, planning_group: PlanningGroupID | None) -> str | None:
        """When this module believes it holds a thing but the gripper reads empty, nothing is held: the belief goes as
        a place lets it go (the chosen grasp shown, the selection, the thing's box riding with the tool), and the
        words say why. None when nothing changed, or when the gripper gives no reading (DimOS's own checks decide)."""
        if not self._holding_object:
            return None
        try:
            why = jaws_empty(self._gripper_position(self._gripper_group(planning_group)), self.config.grasp_verification)
        except Exception:   # no group or no reading: the belief stands
            return None
        if why is None:
            return None
        held = self._selected_object_id
        self._holding_object = False
        self._clear_selection()
        self._clear_target_box()
        return f"Object {held} is not held any more: {why}."

    @skill(uses=[CAP_MOVEMENT])
    def pick_object(
        self,
        object_id: str,
        planning_group: PlanningGroupID | None = None,
        grasp: dict[str, Any] | None = None,
    ) -> SkillResult:
        """Pick one object that localize found.

        To choose the grasp, get one from propose_grasps and pass it as
        ``grasp``: the pick tries that grasp, exactly where it is, and no other.
        Without ``grasp``, ranked grasps are generated and tried in order.
        A thing farther from the arm's base than the arm picks accurately is not
        picked: the answer says how far it is and how far the arm reaches.
        An open gripper holds nothing: a thing picked earlier that is no longer
        in the gripper does not stop this pick.

        Args:
            object_id: An id localize gave, or a label only one localized object has.
            planning_group: Gripper-capable pose group; omitted only when unambiguous.
            grasp: One entry of propose_grasps's ``grasps``; only ``position``
                and ``orientation`` are needed.
        """
        let_go = self._let_go_if_empty(planning_group)
        reach = self.config.pick_reach_m
        if reach and not self._holding_object:
            try:
                where = self._scene.get_position(object_id)
                distance = beyond_reach((where.x, where.y), reach)
            except (LookupError, ValueError):
                distance = None   # DimOS's pick says what is wrong with the id
            if distance is not None:
                return said_first(let_go, SkillResult(
                    too_far_words(str(object_id), distance, reach),
                    metadata={"object_id": object_id, "distance_m": round(distance, 3), "pick_reach_m": reach},
                ))
        # DimOS's own pick, unwrapped: this method is already the skill (its wrapper keeps the agent's call context and
        # logs the skill once); calling the wrapped one again would do both a second time
        stock = getattr(PickAndPlaceModule.pick_object, "__wrapped__", PickAndPlaceModule.pick_object)
        return said_first(let_go, stock(self, object_id, planning_group=planning_group, grasp=grasp))

    @skill(uses=[CAP_MOVEMENT])
    def place_at(
        self,
        x: float,
        y: float,
        z: float,
        planning_group: PlanningGroupID | None = None,
    ) -> SkillResult:
        """Place the held object at an explicit planning-frame position.

        An open gripper holds nothing: then nothing is placed, and the answer
        says so.

        Args:
            x: Planning-frame X coordinate in meters.
            y: Planning-frame Y coordinate in meters.
            z: Planning-frame Z coordinate in meters.
            planning_group: Gripper-capable pose group; omitted only when unambiguous.
        """
        let_go = self._let_go_if_empty(planning_group)
        stock = getattr(PickAndPlaceModule.place_at, "__wrapped__", PickAndPlaceModule.place_at)
        return said_first(let_go, stock(self, x, y, z, planning_group=planning_group))

    @skill(uses=[CAP_MOVEMENT])
    def place_into(self, pose: str, planning_group: PlanningGroupID | None = None) -> SkillResult:
        """Put what the arm holds into a container with walls (a tray, a basket, a box, a bin), from a pose saved
        above it. The arm moves to that pose, lowers the thing straight down until it is just above the height it
        stood at when it was picked, lets go, and rises back to the pose. Use this, not place_at, for a container.

        Args:
            pose: The saved pose above the container, as list_saved_poses names it, for example "above tray".
            planning_group: Gripper-capable pose group; omitted only when unambiguous.
        """
        let_go = self._let_go_if_empty(planning_group)
        if not self._holding_object or self._selected_grasp is None:
            return said_first(let_go, SkillResult(f"Not holding any object; nothing was put into the container below {pose!r}. Use pick_object first."))
        try:
            group = self._gripper_group(planning_group)
            saved = self._saved_poses()
        except (LookupError, ValueError, OSError) as error:
            return SkillResult(f"Not moved: {error}.")
        found, why = poses.find(pose, saved)
        if found is None:
            return SkillResult(f"Not moved: {why}.\n{poses.listing(saved)}")
        name = found["name"]
        joint_names = next(list(g.joint_names) for g in self._manipulation.list_planning_groups() if g.id == group)
        try:
            values = poses.in_order(found, joint_names)
        except ValueError as error:
            return SkillResult(f"Not moved: {error}.")
        # DimOS's planned move, collision-checked, the thing riding with the tool: the same as go_to_saved_pose
        plan = self._manipulation.plan_to_joints({group: JointState(name=joint_names, position=values)})
        if not plan.succeeded:
            return self._stopped(f"Move to the saved pose {name!r}", plan)
        done = self._manipulation.execute(blocking=True)
        if not done.succeeded:
            return self._stopped(f"Move to the saved pose {name!r}", done)
        tip = self._manipulation.get_state().groups[group].end_effector_pose
        tip_z = float(tip.position.z) if tip is not None else float((found.get("tip") or {}).get("z", 0.0))
        held = self._selected_object_id
        drop = release_drop(tip_z, float(self._selected_grasp.position.z), self.config.place_into_clearance_m)
        if drop > 0 and (blocked := self._straight(-drop, group)):
            return self._stopped(f"Lowering object {held} {drop * 100:.0f} cm below {name!r}", blocked)
        if not_open := self._open_gripper(group, "to let the thing go"):
            return SkillResult(f"{not_open.message} The arm stayed {drop * 100:.0f} cm below {name!r}.")
        self._holding_object = False
        self._clear_selection()
        self._clear_target_box()
        if drop > 0 and (blocked := self._straight(drop, group)):
            return self._stopped(f"Let go of object {held}; rising back to {name!r}", blocked)
        return said_first(let_go, SkillResult(
            f"Placed object {held} into the container below {name!r}: lowered {drop * 100:.0f} cm from the pose, let go "
            "and rose back to it.",
            metadata={"object_id": held, "pose": name, "lowered_m": round(drop, 3)},
        ))

    def _saved_poses(self) -> list[dict[str, Any]]:
        """The project's saved poses, read now through the app's server (the Poses panel's)."""
        if not self.config.project_api:
            raise LookupError("this run has no project to read saved poses from")
        with urllib.request.urlopen(self.config.project_api, timeout=10) as answer:
            return list(json.loads(answer.read()).get("poses") or [])

    def _straight(self, dz: float, group: PlanningGroupID) -> Any:
        """Move the tip straight up (dz > 0) or down by `dz` m, as DimOS's pick does its last leg (_servo): no
        collision check, the leg ends near the container's floor. The result that stopped it, or None."""
        result = self._manipulation.move_linear(0.0, 0.0, dz, group, check_collision=False)
        if not result.plan.succeeded:
            return result.plan
        if result.execution is None:
            raise RuntimeError("Linear move was planned but never executed")
        return None if result.execution.succeeded else result.execution
