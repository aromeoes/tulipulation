"""From each arm's start pose the planner's target can be moved and turned: a small move in each of the six
directions and a small turn about each axis has a joint solution.

Offline, with the stock planner's own world and inverse kinematics built as `ManipulationModule` builds them
(`create_world`, `create_planning_specs`, DimOS's defaults: Pink IK), on the model the app's blueprint gives it. The
target is made as the Planner tab makes it when a user drags the handle: the handle starts on the tip (the pose the
planner reports for the arm's joints), is moved along the world's axes or turned about them in place, the hand's
orientation otherwise kept, and the inverse kinematics is seeded with the joints the ghost has (the arm's own).

Why this check exists: until 2026-11-20 the simulated B601 started with its wrist pitch 0.07 rad under its limit,
no target above the hand had a solution, and the story check of the planner (T3) only tried targets below and
beside the hand.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

pytest.importorskip("dimos.manipulation.manipulation_module")
from tulipulation import arms, planner  # noqa: E402

OUT = REPO / "tests" / "out"
#: A small move (m) and a small turn (rad): what a first drag of the handle does.
STEP, TURN = 0.03, 0.15
MOVES = {"forward": (STEP, 0, 0), "back": (-STEP, 0, 0), "left": (0, STEP, 0), "right": (0, -STEP, 0), "up": (0, 0, STEP), "down": (0, 0, -STEP)}
TURNS = {"about x": ((1, 0, 0), TURN), "about x, the other way": ((1, 0, 0), -TURN), "about y": ((0, 1, 0), TURN), "about y, the other way": ((0, 1, 0), -TURN),
         "about z": ((0, 0, 1), TURN), "about z, the other way": ((0, 0, 1), -TURN)}


def turned(axis, angle, q):
    """The orientation `q` (x, y, z, w) turned by `angle` about a world axis, as the handle's rings turn it."""
    s, c = math.sin(angle / 2), math.cos(angle / 2)
    ax, ay, az, aw = axis[0] * s, axis[1] * s, axis[2] * s, c
    bx, by, bz, bw = q
    return [aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz]


class Stock:
    """The stock planner's world and inverse kinematics for one arm, without a run."""

    def __init__(self, arm_id: str) -> None:
        from dimos.manipulation.manipulation_module import ManipulationModuleConfig
        from dimos.manipulation.planning.factory import create_planning_specs, create_world

        self.arm = arms._BUILDERS[arm_id]()
        # the settings the app's blueprint gives the planner (generator.py); everything else is DimOS's default
        config = ManipulationModuleConfig(model=self.arm.model, planning_timeout=10.0, visualization={"backend": "none"}, world_frame="world", trajectory_parametrization={"backend": "simple_trapezoid"})
        world = create_world(backend=config.world_backend, visualization=config.visualization)
        specs = create_planning_specs(world=world, world_backend=config.world_backend, planner=config.planner, kinematics=config.kinematics, trajectory_parametrization=config.trajectory_parametrization)
        self.monitor, self.kinematics = specs.world_monitor, specs.kinematics
        self.monitor.load_model(config.model)
        self.monitor.finalize(None, operator=None)
        self.group = next(iter(self.monitor.planning_groups.list()))
        self.names = list(self.group.joint_names)
        lower, upper = self.monitor.world.get_prepared_model().joint_space.select(tuple(self.names)).position_limits()
        self.limits = {name: (float(lo), float(hi)) for name, lo, hi in zip(self.names, lower, upper)}

    def state(self, joints):
        from dimos.msgs.sensor_msgs.JointState import JointState

        return JointState({"name": self.names, "position": [float(v) for v in joints]})

    def tip(self, joints):
        """Where the handle starts: the tip pose the planner reports for these joints."""
        pose = self.monitor.get_group_ee_pose(self.group.id, self.state(joints))
        return [pose.position.x, pose.position.y, pose.position.z], [pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w]

    def solve(self, seed, position, orientation):
        from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
        from dimos.msgs.geometry_msgs.Quaternion import Quaternion
        from dimos.msgs.geometry_msgs.Vector3 import Vector3

        pose = PoseStamped(frame_id="world", position=Vector3(*position), orientation=Quaternion(*orientation))
        return self.kinematics.solve_pose_targets(world=self.monitor.world, pose_targets={self.group: pose}, auxiliary_groups=(), seed=self.state(seed), check_collision=True)

    def drags(self, joints) -> dict[str, str]:
        """Every small drag of the handle from these joints: {drag: "ok" or what the planner said}."""
        position, orientation = self.tip(joints)
        out = {}
        for name, by in MOVES.items():
            answer = self.solve(joints, [position[k] + by[k] for k in range(3)], orientation)
            out[name] = "ok" if answer.is_success() else f"{answer.status.name}: {answer.message}"
        for name, (axis, angle) in TURNS.items():
            answer = self.solve(joints, position, turned(axis, angle, orientation))
            out["turn " + name] = "ok" if answer.is_success() else f"{answer.status.name}: {answer.message}"
        return out


_stock: dict[str, Stock] = {}


def stock(arm_id: str) -> Stock:
    if arm_id not in _stock:
        _stock[arm_id] = Stock(arm_id)
    return _stock[arm_id]


@pytest.mark.parametrize("pose", ["start", "home"])
@pytest.mark.parametrize("arm_id", ["b601", "xarm7", "openyam"])
def test_from_the_start_and_the_home_pose_the_target_can_be_moved_and_turned_every_way(arm_id, pose):
    s = stock(arm_id)
    joints = list(s.arm.ready_joints if pose == "start" else s.arm.view_joints)
    # the pose is inside the arm's range with room to spare, joint by joint
    tight = {name: (value, s.limits[name]) for name, value in zip(s.names, joints) if min(s.limits[name][1] - value, value - s.limits[name][0]) < planner.NEAR_LIMIT}
    assert not tight, f"the {arm_id}'s {pose} pose has a joint at the end of its range: {tight}"
    drags = s.drags(joints)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"planner_reach_{arm_id}_{pose}.json").write_text(json.dumps({"joints": joints, "tip": s.tip(joints), "drags": drags}, indent=1))
    failed = {name: said for name, said in drags.items() if said != "ok"}
    assert not failed, f"from the {arm_id}'s {pose} pose the planner has no answer for: {failed}"


def test_the_real_b601_keeps_dimos_own_home():
    """On the real arm Home is DimOS's home for this arm (all joints at zero): the app's simulated poses do not reach it."""
    assert list(arms._BUILDERS["b601"](True).view_joints) == [0.0] * 6


def test_the_old_b601_start_had_no_answer_above_the_hand_and_the_panel_now_says_why():
    """The owner's report (2026-11-20): from the hand-straight-down start, every target above the hand was infeasible."""
    s = stock("b601")
    old = [0.0, -1.61, -1.63, 1.5, 0.0, 0.0]
    drags = s.drags(old)
    assert drags["up"] != "ok" and drags["down"] == "ok" and drags["forward"] == "ok" and drags["left"] == "ok", drags
    old_home = s.drags([0.0, -0.50, -1.25, 1.50, 0.0, 0.0])
    assert sum(said != "ok" for said in old_home.values()) >= 6, f"the old home pose: {old_home}"
    why = planner.why_no_solution(s.names, old, s.limits)
    assert why.startswith("No joint solution: joint4 is at the end of its range (1.50 of 1.57 rad)") and "Turn the target with the rings" in why, why
    # where no joint is at its limit the words do not blame one
    roomy = planner.why_no_solution(s.names, list(s.arm.ready_joints), s.limits)
    assert "out of the arm's reach" in roomy and "joint" not in roomy.split(":", 1)[1], roomy
    assert planner.why_no_solution(s.names, old, {}) == roomy, "limits that cannot be read must not be guessed"
