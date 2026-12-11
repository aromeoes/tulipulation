"""The simulated arm behind DimOS's connection module (bench_arm.py), offline.

- The gripper range each arm declares (arms.ArmSpec.scene_gripper_range) is the range DimOS's simulator finds for the
  gripper in the bench's scene: the coordinator reports and takes the gripper in that range.
- The declared model carries that range for the gripper joint, so DimOS's gripper task opens and closes to the ends of
  what the simulated gripper travels.
- A scene whose finger runs the other way to the arm's model is mirrored both ways (the B601 and the OpenYAM), and
  only those: what is read back is what was written.
- The blueprint has the coordinator's ports for the robot wired onto the connection, and the connection finds the
  blueprint's simulator.

Which way each gripper opens is held live, on a running bench (test_slice4.py's gripper checks).
"""
from __future__ import annotations

from pathlib import Path

import pytest

bench_arm = pytest.importorskip("tulipulation.bench_arm")
from tulipulation import arms, bench, generator  # noqa: E402

ARMS = ("b601", "xarm7", "openyam")


@pytest.mark.parametrize("arm", ARMS)
def test_the_declared_gripper_range_is_the_scenes(arm):
    from dimos.simulation.engines.mujoco_engine import MujocoEngine

    spec = arms.spec(arm)
    mjcf = bench.write_arm(arm, [])
    engine = MujocoEngine(config_path=Path(mjcf), headless=True, model=bench.compose(arm, robot_mjcf=mjcf))
    dof = len(spec.arm_joints)
    assert len(engine.joint_names) == dof + 1, "the scene has the arm's joints and one gripper joint after them"
    assert engine.get_joint_range(dof) == pytest.approx(spec.scene_gripper_range)


@pytest.mark.parametrize("arm", ARMS)
def test_the_declared_model_has_the_scenes_gripper_range(arm):
    spec = arms.spec(arm)
    declared = bench_arm.declaration(spec)
    assert declared.source == arms.ROBOT
    assert list(declared.joint_commands) == [*spec.arm_joints, spec.gripper_joint]
    from dimos.control.contract.keys import Interface
    from dimos.control.contract.limits import limits

    allowed = limits(declared)[f"{spec.gripper_joint}/{Interface.POSITION}"]
    # the scene's range and a hair more (bench_arm.GRIPPER_SLACK): a gripper measured on its stop is still inside
    low, high = spec.scene_gripper_range
    assert (allowed.lo, allowed.hi) == pytest.approx((low - bench_arm.GRIPPER_SLACK, high + bench_arm.GRIPPER_SLACK), abs=1e-12)
    assert allowed.lo < low and allowed.hi > high and bench_arm.GRIPPER_SLACK <= 1e-5


def test_a_mirrored_gripper_reads_back_what_was_written():
    class Memory:
        def __init__(self):
            self.value = 0.0

        def read_gripper_position(self):
            return self.value

        def write_gripper_command(self, position):
            self.value = position

        def other(self):
            return "kept"

    memory = Memory()
    low, high = arms.spec("openyam").scene_gripper_range
    mirrored = bench_arm._Mirrored(memory, low + high)
    mirrored.write_gripper_command(high)
    assert memory.value == pytest.approx(low), "the model's upper end is the scene's lower end"
    assert mirrored.read_gripper_position() == pytest.approx(high)
    assert mirrored.other() == "kept"
    assert [arms.spec(arm).scene_gripper_mirrored for arm in ARMS] == [True, False, True]


@pytest.mark.parametrize("arm", ARMS)
def test_the_blueprint_wires_the_coordinator_onto_the_connection(arm):
    from dimos.core.coordination.module_coordinator import resolve_module_refs

    blueprint = generator.build({"arm": arm, "cameras": [], "features": {"agent": False, "recorder": False}, "id": "p"})
    names = [entry.module.__name__ for entry in blueprint.blueprints]
    assert names[:2] == ["BenchTwistCoordinator", "BenchArm"]
    connection = blueprint.blueprints[1].kwargs
    assert connection["source"] == arms.ROBOT and connection["gripper_joint"] == arms.spec(arm).gripper_joint
    assert connection["mirror_gripper"] is arms.spec(arm).scene_gripper_mirrored
    assert dict(blueprint.remapping_map) == {("bencharm", "position_command"): "arm_position_command", ("bencharm", "joint_state"): "arm_joint_state"}
    assert resolve_module_refs(blueprint)[("bencharm", "_mujoco_sim")] == "MujocoSimModule"


@pytest.mark.parametrize("arm", arms.REAL)
def test_the_real_variants_declaration_has_limits_for_every_joint(arm):
    """Composed only, on DimOS's mock connection: the coordinator's declaration for the real arm is DimOS's own
    model for it, and its limits can be worked out (they are, when the run starts) for every joint it drives."""
    from dimos.control.contract.keys import Interface
    from dimos.control.contract.limits import limits

    blueprint = generator.build_real({"arm": arm, "cameras": [], "features": {"agent": False, "recorder": False}}, {"connection": "mock"})
    (declared,) = blueprint.blueprints[0].kwargs["connections"]
    spec = arms.spec(arm, real=True)
    assert declared.source == arms.ROBOT
    assert {f"{joint}/{Interface.POSITION}" for joint in [*spec.arm_joints, spec.gripper_joint]} <= set(limits(declared))
    assert blueprint.blueprints[1].module.__name__ == "MockJointConnection" and blueprint.blueprints[1].kwargs["source"] == arms.ROBOT
