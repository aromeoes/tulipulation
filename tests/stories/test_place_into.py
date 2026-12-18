"""Put what the arm holds into a container, from a pose saved above it (2026-12-18).

Asked to put the bottle in the tray, the agent went to the saved pose "above tray", then called place_at at the
simulator's bin (x 0.17, y 0), near the arm's home, and let the bottle go there. On the real desk a container's only
known place is a pose saved above it: place_into (reach_limit.LimitedPick) moves to that pose, lowers the thing
straight down until it hangs 2 cm above the height it stood at when it was gripped, lets go and rises back. The real
arm's prompt names it and no longer gives the simulator's bin. Offline: no Desktop, no arm.
"""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

reach_limit = pytest.importorskip("tulipulation.reach_limit")

from tulipulation import arms, poses, prompts, turns  # noqa: E402

JOINTS = [f"arm/yam_joint{i}" for i in range(1, 7)]
#: The project's pose of 2026-12-18, as the Poses panel saved it.
ABOVE_TRAY = {"name": "above tray", "joints": [-0.664, 2.053, 2.261, -1.558, -0.001, -0.650], "joint_names": JOINTS,
              "tip": {"x": 0.3258, "y": -0.2550, "z": 0.1987, "roll": 177.5, "pitch": -3.3, "yaw": -0.8}}
DONE = SimpleNamespace(succeeded=True)


class Arm:
    """DimOS's manipulation module as LimitedPick sees it: what it was asked, in order."""

    def __init__(self, tip_z=0.1987, stop_at=None):
        self.calls, self.tip_z, self.stop_at = [], tip_z, stop_at

    def list_planning_groups(self):
        return [SimpleNamespace(id="manipulator", joint_names=JOINTS, has_gripper=True, tip_frame="arm/tcp")]

    def plan_to_joints(self, goal):
        self.calls.append(("plan", [round(v, 3) for v in goal["manipulator"].position]))
        return DONE

    def execute(self, blocking=True):
        self.calls.append(("execute",))
        return DONE

    def get_state(self):
        tip = SimpleNamespace(position=SimpleNamespace(x=0.3258, y=-0.255, z=self.tip_z))
        return SimpleNamespace(groups={"manipulator": SimpleNamespace(end_effector_pose=tip)})

    def move_linear(self, dx, dy, dz, group, check_collision=True):
        self.calls.append(("straight", round(dz, 3), check_collision))
        stopped = self.stop_at is not None and len([c for c in self.calls if c[0] == "straight"]) == self.stop_at
        execution = SimpleNamespace(succeeded=not stopped, status=SimpleNamespace(name="ABORTED"), message="E-STOP is on")
        return SimpleNamespace(plan=DONE, execution=execution)


def _holding(arm, reading=0.55, grasp_z=0.05, holding=True, saved=(ABOVE_TRAY,), opens=True):
    """LimitedPick after a pick of the bottle: gripped with the tip `grasp_z` high, the jaws reading `reading`."""
    pick = object.__new__(reach_limit.LimitedPick)
    pick.config = reach_limit.LimitedPickConfig(pick_reach_m=0.5, project_api="http://127.0.0.1:9/api/projects/p")
    pick._manipulation = arm
    pick._holding_object = holding
    pick._selected_object_id = "b9d0e318"
    pick._selected_grasp = SimpleNamespace(position=SimpleNamespace(x=0.45, y=0.17, z=grasp_z))
    pick.cleared = []
    pick._gripper_group = lambda group: group or "manipulator"
    pick._gripper_position = lambda group: reading
    pick._clear_selection = lambda: pick.cleared.append("selection")
    pick._clear_target_box = lambda: pick.cleared.append("box")
    pick._saved_poses = lambda: [dict(p) for p in saved]

    def open_gripper(group, step):
        arm.calls.append(("open",))
        return None if opens else SimpleNamespace(message="Commanded the gripper open to let the thing go. Final gripper position 0.40.")

    pick._open_gripper = open_gripper
    return pick


def place_into(pick, pose):
    return reach_limit.LimitedPick.place_into.__wrapped__(pick, pose)


def test_the_release_height_comes_from_the_grasp():
    assert reach_limit.release_drop(0.1987, 0.05, 0.02) == pytest.approx(0.1287)
    assert reach_limit.release_drop(0.06, 0.05, 0.02) == 0.0, "a pose already that low is not gone below"


def test_it_goes_to_the_pose_lowers_lets_go_and_rises_back():
    arm = Arm()
    pick = _holding(arm)
    said = place_into(pick, "Above Tray")
    assert arm.calls == [("plan", ABOVE_TRAY["joints"]), ("execute",), ("straight", -0.129, False), ("open",), ("straight", 0.129, False)]
    assert not pick._holding_object and pick.cleared == ["selection", "box"]
    assert said.message == "Placed object b9d0e318 into the container below 'above tray': lowered 13 cm from the pose, let go and rose back to it."
    assert said.metadata == {"object_id": "b9d0e318", "pose": "above tray", "lowered_m": 0.129}


def test_nothing_moves_without_a_held_thing_or_a_saved_pose():
    arm = Arm()
    said = place_into(_holding(arm, holding=False), "above tray")
    assert "Not holding any object" in said.message and arm.calls == []
    said = place_into(_holding(arm, reading=0.9999), "above tray")      # believed held, the gripper reads open
    assert said.message.startswith("Object b9d0e318 is not held any more: the gripper is open") and "Use pick_object first" in said.message
    assert arm.calls == []
    said = place_into(_holding(arm), "over the basket")
    assert said.message.startswith("Not moved:") and "- above tray: the gripper at x 0.33, y -0.26, z 0.20 m;" in said.message
    assert arm.calls == []
    unread = _holding(arm)
    unread._saved_poses = lambda: (_ for _ in ()).throw(OSError("connection refused"))
    assert place_into(unread, "above tray").message == "Not moved: connection refused." and arm.calls == []


def test_a_pose_at_the_release_height_lets_go_where_it_is():
    arm = Arm(tip_z=0.065)
    said = place_into(_holding(arm), "above tray")
    assert arm.calls == [("plan", ABOVE_TRAY["joints"]), ("execute",), ("open",)] and "lowered 0 cm" in said.message


def test_a_stopped_lowering_does_not_let_go():
    arm = Arm(stop_at=1)
    pick = _holding(arm)
    said = place_into(pick, "above tray")
    assert ("open",) not in arm.calls and pick._holding_object, "the thing was let go part way down"
    assert said.message.startswith("Lowering object b9d0e318 13 cm below 'above tray' did not complete") and "E-STOP is on" in said.message


def test_a_gripper_that_does_not_open_keeps_the_thing_held():
    arm = Arm()
    pick = _holding(arm, opens=False)
    said = place_into(pick, "above tray")
    assert pick._holding_object and arm.calls[-1] == ("open",) and said.message.endswith("The arm stayed 13 cm below 'above tray'.")


def test_the_real_arm_is_told_place_into_and_not_the_simulator_s_bin():
    real = " ".join(prompts.system_prompt(arms.spec("openyam", real=True), sees=True, real=True, look_for=["cup", "pill bottle"]).split())
    assert "place_into with the pose saved above that container" in real and "Never place_at into a container" in real
    assert "x = 0.17" not in real and "Its centre is at" not in real, "the real arm is still given the simulator's bin"
    sim = " ".join(prompts.system_prompt(arms.spec("openyam"), sees=True, look_for=["red can"]).split())
    assert "Its centre is at x = 0.17, y = 0.00" in sim and "place_into with the pose" not in sim, "the simulator lost its bin"


def test_place_into_moves_the_arm_and_the_list_says_where_the_gripper_is():
    assert "place_into" in turns.MOVES
    text = poses.listing([ABOVE_TRAY, {"name": "no tip", "joints": [0.0] * 6}])
    assert "- above tray: the gripper at x 0.33, y -0.26, z 0.20 m; joints [-0.664, 2.053" in text and "- no tip: joints [0.000" in text
