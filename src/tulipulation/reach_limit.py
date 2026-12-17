"""DimOS's pick, refused for a thing farther from the arm's base than the arm is known to pick accurately.

On 2026-12-15 the real OpenYAM picked at a charger the camera placed 69 cm from its base: the fingers came down on
the table short of it and dragged. The arm's joints read a few degrees off, and the error that makes grows with how far
the arm reaches and how shallowly the wrist camera looks (docs/real-hardware.md). Until the reach check
(tools/reach_check.py) has measured the arm out to some distance, a pick beyond it is refused with words the agent
can pass on, before anything moves. Everything else is DimOS's PickAndPlaceModule unchanged.
"""

from __future__ import annotations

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


class LimitedPickConfig(PickAndPlaceModuleConfig):
    #: How far from the arm's base (m) a pick is started: None, no limit (the simulated arm).
    pick_reach_m: float | None = None


class LimitedPick(PickAndPlaceModule):
    """PickAndPlaceModule that refuses a pick beyond `pick_reach_m`."""

    config: LimitedPickConfig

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

        Args:
            object_id: An id localize gave, or a label only one localized object has.
            planning_group: Gripper-capable pose group; omitted only when unambiguous.
            grasp: One entry of propose_grasps's ``grasps``; only ``position``
                and ``orientation`` are needed.
        """
        reach = self.config.pick_reach_m
        if reach and not self._holding_object:
            try:
                where = self._scene.get_position(object_id)
                distance = beyond_reach((where.x, where.y), reach)
            except (LookupError, ValueError):
                distance = None   # DimOS's pick says what is wrong with the id
            if distance is not None:
                return SkillResult(
                    too_far_words(str(object_id), distance, reach),
                    metadata={"object_id": object_id, "distance_m": round(distance, 3), "pick_reach_m": reach},
                )
        # DimOS's own pick, unwrapped: this method is already the skill (its wrapper keeps the agent's call context and
        # logs the skill once); calling the wrapped one again would do both a second time
        stock = getattr(PickAndPlaceModule.pick_object, "__wrapped__", PickAndPlaceModule.pick_object)
        return stock(self, object_id, planning_group=planning_group, grasp=grasp)
