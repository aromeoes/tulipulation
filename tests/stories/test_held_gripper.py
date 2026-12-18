"""An open gripper holds nothing (2026-12-18).

DimOS's pick module believed it held the cup from a pick until its own place_at; the cup left the gripper another way
(the gripper opened from the page), and every pick after was refused with "Still holding object ...; use place_at".
The run's pick (reach_limit.LimitedPick) now asks the gripper first: open, or closed on nothing, by DimOS's own grasp
check thresholds, holds nothing, and the belief goes with words that say why. Offline: no Desktop, no arm.
"""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

reach_limit = pytest.importorskip("tulipulation.reach_limit")
from dimos.agents.skill_result import SkillResult  # noqa: E402
from dimos.manipulation.grasp_verification import GraspVerificationConfig  # noqa: E402

from tulipulation import prompts  # noqa: E402

CHECK = GraspVerificationConfig()


def _pick(reading, holding=True):
    """LimitedPick as it stands after a pick of the cup, its gripper reading `reading` (0 closed, 1 open)."""
    pick = object.__new__(reach_limit.LimitedPick)
    pick.config = reach_limit.LimitedPickConfig(pick_reach_m=None)
    pick._holding_object = holding
    pick._selected_object_id = "cup-7"
    pick._selected_grasp = object()
    pick.cleared = []
    pick._gripper_group = lambda group: group or "manipulator"
    pick._gripper_position = lambda group: reading
    pick._clear_selection = lambda: pick.cleared.append("selection")
    pick._clear_target_box = lambda: pick.cleared.append("box")
    return pick


def test_open_or_closed_on_nothing_holds_nothing_and_in_between_may_hold():
    assert "open" in reach_limit.jaws_empty(0.9999, CHECK)        # the real OpenYAM's open reading, 2026-12-18
    assert "closed on nothing" in reach_limit.jaws_empty(0.02, CHECK)
    assert reach_limit.jaws_empty(0.55, CHECK) is None              # jaws stopped on a thing
    assert reach_limit.jaws_empty(None, CHECK) is None              # no reading: no opinion
    assert reach_limit.jaws_empty(float("nan"), CHECK) is None


def test_a_pick_after_the_gripper_opened_is_not_refused(monkeypatch):
    seen = []

    def stock(self, object_id, planning_group=None, grasp=None):
        seen.append(self._holding_object)
        return SkillResult("Pick complete" if not self._holding_object else "Still holding object cup-7")

    monkeypatch.setattr(reach_limit.PickAndPlaceModule.pick_object, "__wrapped__", stock, raising=False)
    pick = _pick(0.9999)
    said = reach_limit.LimitedPick.pick_object.__wrapped__(pick, "bottle-2")
    assert seen == [False] and pick.cleared == ["selection", "box"]
    assert said.message.startswith("Object cup-7 is not held any more: the gripper is open") and said.message.endswith("Pick complete")


def test_a_thing_still_in_the_jaws_stays_held(monkeypatch):
    monkeypatch.setattr(reach_limit.PickAndPlaceModule.pick_object, "__wrapped__",
                        lambda self, *a, **k: SkillResult("Still holding object cup-7"), raising=False)
    pick = _pick(0.55)
    said = reach_limit.LimitedPick.pick_object.__wrapped__(pick, "bottle-2")
    assert pick._holding_object and not pick.cleared and said.message == "Still holding object cup-7"


def test_a_place_with_the_gripper_open_says_nothing_is_held(monkeypatch):
    def stock(self, x, y, z, planning_group=None):
        return SkillResult("Place complete" if self._holding_object else f"Not holding any object; nothing was placed at ({x:.2f}, {y:.2f}, {z:.2f}).")

    monkeypatch.setattr(reach_limit.PickAndPlaceModule.place_at, "__wrapped__", stock, raising=False)
    said = reach_limit.LimitedPick.place_at.__wrapped__(_pick(1.0), 0.3, -0.25, 0.08)
    assert "the gripper is open" in said.message and "Not holding any object" in said.message
    assert reach_limit.LimitedPick.place_at.__wrapped__(_pick(0.5), 0.3, -0.25, 0.08).message == "Place complete"


def test_no_reading_leaves_the_belief_to_dimos():
    pick = _pick(None)
    assert pick._let_go_if_empty(None) is None and pick._holding_object
    broken = _pick(1.0)
    broken._gripper_group = lambda group: (_ for _ in ()).throw(ValueError("two gripper groups"))
    assert broken._let_go_if_empty(None) is None and broken._holding_object


def test_the_agent_is_told_the_gripper_decides():
    text = prompts.__dict__.get("SYSTEM_PROMPT") or "".join(v for v in vars(prompts).values() if isinstance(v, str))
    assert "an open gripper holds nothing" in text.replace("\\\n", "").replace("\n", " ")
