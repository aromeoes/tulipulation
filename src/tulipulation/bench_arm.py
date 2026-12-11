"""The simulated arm as DimOS drives every arm: through a connection module.

Since DimOS #5542 a coordinator has no hardware adapters: each robot sits behind a connection module, and the
coordinator's ports `<robot>_position_command` and `<robot>_joint_state` are wired onto it. For an arm in the
blueprint's MuJoCo scene that module is DimOS's `MujocoArmConnection` (it reads and writes the simulator's shared
memory, as the `sim_mujoco` adapter did).

Two things of this bench on top of it:

- The gripper as the bench's scenes have it. DimOS's connection reports and takes the gripper as the scene's joint
  value. The B601's and the OpenYAM's bench MJCFs run their finger joint the other way to the arm's URDF (the scene's
  finger is open at the lower end of its range, the URDF's at the upper end), and the adapter this replaces reported
  and took the gripper mirrored in the scene joint's range, which is the URDF's sense: `mirror_gripper` keeps exactly
  that. The xArm7's scene joint runs as its URDF's `drive_joint` (0 rad open), so it is not mirrored, as in DimOS's
  own xArm simulation.
- The gripper's range. DimOS's gripper task opens and closes to the ends of the declared model's range; the adapter
  gave it the scene's. `declaration` declares the model with the scene's gripper range (arms.ArmSpec), so half open
  is still half of what the simulated gripper travels.
"""

from __future__ import annotations

from typing import Any

from dimos.control.connection.connection_module import ConnectionConfig
from dimos.control.contract.keys import Interface
from dimos.core.stream import In, Out
from dimos.msgs.sensor_msgs.JointState import JointState
from dimos.robot.manipulators.common.coordinators import ArmTwistCoordinator
from dimos.simulation.engines.mujoco_arm_connection import MujocoArmConnection, MujocoArmConnectionConfig

from tulipulation.arms import ROBOT


#: How far past the scene's gripper range the coordinator's declared range goes, metres or radians (`declaration`).
GRIPPER_SLACK = 1e-6


class _Mirrored:
    """The simulator's shared memory with the gripper mirrored in its joint range, both ways."""

    def __init__(self, shm: Any, span: float) -> None:
        self._shm, self._span = shm, span

    def __getattr__(self, name: str) -> Any:
        return getattr(self._shm, name)

    def read_gripper_position(self) -> float:
        return self._span - self._shm.read_gripper_position()

    def write_gripper_command(self, position: float) -> None:
        self._shm.write_gripper_command(self._span - position)


class BenchArmConfig(MujocoArmConnectionConfig):
    #: The scene's gripper joint runs the other way to the model's: report and take it mirrored in its range.
    mirror_gripper: bool = False


class BenchArm(MujocoArmConnection):
    config: BenchArmConfig

    def connect(self) -> None:
        super().connect()
        if self.config.mirror_gripper and self._gripper is not None and self._shm is not None:
            self._shm = _Mirrored(self._shm, self._gripper_span)  # type: ignore[assignment]


class BenchTwistCoordinator(ArmTwistCoordinator):
    """The keyboard jog's coordinator (twists in, tf out) over the one simulated arm."""

    arm_position_command: Out[JointState]
    arm_joint_state: In[JointState]


def declaration(arm: Any) -> ConnectionConfig:
    """What the coordinator and the connection agree on for the simulated `arm` (arms.ArmSpec): its model, with the
    gripper's range as the scene has it, and every joint driven by position."""
    low, high = arm.scene_gripper_range
    base = arm.scene_model if arm.scene_model is not None else arm.model.model
    # a hair wider than the scene's range: the simulator reports a gripper resting on its stop a little past it
    # (4.7e-12 m and 1.2e-10 m seen on 2026-12-10), the gripper task holds what was measured, and the coordinator
    # refuses a whole command (the arm's joints with it) for one value past a declared limit
    model = base.with_joint_position_limits(arm.gripper_joint.split("/")[-1], lower=low - GRIPPER_SLACK, upper=high + GRIPPER_SLACK)
    return ConnectionConfig(
        source=ROBOT, model=model, joint_commands={name: (Interface.POSITION,) for name in [*arm.arm_joints, arm.gripper_joint]}
    )


def connection(arm: Any, declared: ConnectionConfig) -> Any:
    """The connection for the simulated `arm`: it finds the blueprint's MujocoSimModule itself."""
    return BenchArm.blueprint(**declared.model_dump(), gripper_joint=arm.gripper_joint, mirror_gripper=arm.scene_gripper_mirrored)


def ports(module: Any) -> list[tuple[Any, str, str]]:
    """The connection's ports onto the coordinator's for the robot named "arm" (as DimOS's xArm blueprints wire them)."""
    return [(module, "position_command", f"{ROBOT}_position_command"), (module, "joint_state", f"{ROBOT}_joint_state")]
