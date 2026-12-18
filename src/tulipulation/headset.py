"""The coordinator for headset teleop: DimOS's TeleopControlCoordinator (the pose, gripper and button ports the
teleop_ik task reads, and the keyboard's twists) with the `tf` output the twist-jog coordinator has, so the keyboard
jog keeps working."""

from __future__ import annotations

from dimos.control.teleop_coordinator import TeleopControlCoordinator
from dimos.robot.manipulators.damiao.damiao_blueprint import DamiaoTeleopCoordinator
from dimos.core.stream import In, Out
from dimos.msgs.sensor_msgs.JointState import JointState
from dimos.msgs.tf2_msgs.TFMessage import TFMessage


class BenchTeleopCoordinator(TeleopControlCoordinator):
    """On the simulated bench: with the ports of the one robot named "arm", which the blueprint wires onto the arm's
    connection (bench_arm.py)."""

    tf: Out[TFMessage]
    arm_position_command: Out[JointState]
    arm_joint_state: In[JointState]


class RealTeleopCoordinator(DamiaoTeleopCoordinator):
    """The same for the real OpenYAM: DimOS's DamiaoTeleopCoordinator (the connection's command and joint state streams,
    the headset's poses and the keyboard's twists) with the tf output. At module level: DimOS hands a module's class to
    its worker by import path (a class made inside a function cannot start: seen 2026-11-30)."""

    tf: Out[TFMessage]


def real_teleop_coordinator():
    return RealTeleopCoordinator
