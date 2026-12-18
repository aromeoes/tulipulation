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
goes with words that say why. Everything else is DimOS's PickAndPlaceModule unchanged.
"""

from __future__ import annotations

import dataclasses
import math
from typing import Any

from dimos.agents.annotation import skill
from dimos.agents.capabilities import CAP_MOVEMENT
from dimos.agents.skill_result import SkillResult
from dimos.manipulation.pick_and_place_module import PickAndPlaceModule, PickAndPlaceModuleConfig
from dimos.manipulation.planning.spec.models import PlanningGroupID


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


class LimitedPickConfig(PickAndPlaceModuleConfig):
    #: How far from the arm's base (m) a pick is started: None, no limit (the simulated arm).
    pick_reach_m: float | None = None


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
