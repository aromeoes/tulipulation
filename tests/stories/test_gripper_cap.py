"""The real B601's gripper never opens fully (it would stall against its open stop and heat), offline.

- The planner clamps every opening asked of it to the cap; at or below the cap, and with no cap, nothing changes.
- Every path DimOS's skills and pick take to the gripper goes through the planner's set_gripper_position.
- The cap is in the real build only: the measured one when the project has it, else the arm's default 0.9; the
  simulated builds (B601, xArm7, OpenYAM) are not capped.
- After connecting, a gripper left fully open by DimOS's calibration is brought in to the cap once.
- The sweep finds the stop where the jaws stop following and the torque rises, and the cap one step before it.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

planner = pytest.importorskip("tulipulation.planner")
from dimos.manipulation.manipulation_module import ManipulationModule  # noqa: E402
from dimos.manipulation.manipulation_spec import CommandResult, CommandStatus  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def door(cap: float, sent: list):
    module = object.__new__(planner.PlannerDoor)
    module.config = planner.PlannerDoorConfig.model_construct(gripper_open_cap=cap)
    return module


@pytest.fixture()
def sent(monkeypatch):
    got: list = []
    monkeypatch.setattr(ManipulationModule, "set_gripper_position", lambda self, position, planning_group=None: got.append(position) or CommandResult(CommandStatus.SUCCEEDED, f"Gripper set to {position:.0%} open"))
    return got


def test_every_opening_is_clamped_to_the_cap(sent):
    module = door(0.9, sent)
    assert module.set_gripper_position(1.0).message == "Gripper open" and sent[-1] == 0.9
    module.set_gripper_position(0.95)
    assert sent[-1] == 0.9
    module.set_gripper_position(0.5)
    module.set_gripper_position(0.0)
    assert sent[-2:] == [0.5, 0.0]
    uncapped = door(1.0, sent)
    uncapped.set_gripper_position(1.0)
    assert sent[-1] == 1.0


def test_dimos_skills_and_pick_reach_the_gripper_only_through_the_planner():
    import dimos.manipulation.manipulation_skills as skills_module

    root = Path(skills_module.__file__).parent
    for name in ("manipulation_skills.py", "pick_and_place_module.py"):
        text = (root / name).read_text()
        assert "set_normalized" not in text and "gripper_command" not in text, f"{name} commands the gripper another way"
    skills = (root / "manipulation_skills.py").read_text()
    for skill in ("open_gripper", "set_gripper", "go_home"):
        body = skills[skills.index(f"def {skill}("):]
        body = body[: body.index("\n    @") if "\n    @" in body else len(body)]
        assert "set_gripper_position" in body or "self.go_" in body or skill == "go_home", skill
    assert "self.manipulation.set_gripper_position(1.0" in skills   # go_home opens first, through the planner
    assert "self._manipulation.set_gripper_position(position" in (root / "pick_and_place_module.py").read_text()


def caps(blueprint):
    return [entry.kwargs.get("gripper_open_cap", 1.0) for entry in blueprint.blueprints if entry.module.__name__ == "PlannerDoor"]


def test_no_cap_in_tulipulation():
    """2026-11-26: the owner moved the open limit into DimOS's B601 adapter; Tulipulation caps nothing, real or simulated."""
    generator = pytest.importorskip("tulipulation.generator")

    project = {"arm": "b601", "cameras": [], "features": {"agent": False, "recorder": False}}
    assert caps(generator.build_real(project, {"connection": "mock"})) == [1.0]
    measured = {**project, "gripper_open_cap": {"cap": 0.95, "measured_at": 1.0}}
    assert caps(generator.build_real(measured, {"connection": "mock"})) == [1.0]
    for arm in ("b601", "xarm7", "openyam"):
        sim = generator.build({"arm": arm, "cameras": [], "features": {"agent": False, "recorder": False}, "id": "p"})
        assert caps(sim) == [1.0], arm


def test_after_connecting_a_fully_open_gripper_is_brought_in_once(sent, monkeypatch):
    module = door(0.9, sent)
    readings = iter([None, 1.0, 1.0])
    monkeypatch.setattr(planner.time, "sleep", lambda s: None)

    class Groups:
        def list(self):
            return ["arm"]

    module._world_monitor = type("W", (), {"planning_groups": Groups()})()
    module._get_group_gripper_position = lambda group: next(readings)
    module._gripper_off_the_stop()
    assert sent == [0.9]
    sent.clear()
    readings = iter([0.85, 0.85])
    module._get_group_gripper_position = lambda group: next(readings)
    module._gripper_off_the_stop()
    assert sent == [], "a gripper already in was moved"


def test_the_sweep_finds_the_stop_and_the_cap():
    import sys

    sys.path.insert(0, str(REPO / "tests" / "manual"))
    import gripper_open_limit as g

    state = {"cmd": 0.8}

    def command(v):
        state["cmd"] = v

    def read():
        # the jaws follow up to 0.955, then press on the stop: the reading stays, the torque rises
        opening = min(state["cmd"], 0.955)
        torque = 0.04 if state["cmd"] <= 0.955 else 0.04 + (state["cmd"] - 0.955) * 20
        return {"opening": opening, "position_rad": opening * 6.39, "torque_nm": torque, "rotor_c": 35}

    rows = g.sweep(command, read, settle_s=0.0, wait=lambda s: None)
    assert [round(r["command"], 2) for r in rows][:3] == [0.8, 0.81, 0.82] and rows[-1]["command"] == 1.0
    found = g.find_cap(rows)
    assert found["stop_at"] == 0.97 and found["cap"] == 0.95, found
    # no stop at all: one step short of 1.0
    free = [{"command": round(0.8 + k / 100, 2), "opening": round(0.8 + k / 100, 2), "torque_nm": 0.04} for k in range(21)]
    assert g.find_cap(free)["cap"] == 0.99 and g.find_cap(free)["stop_at"] is None
