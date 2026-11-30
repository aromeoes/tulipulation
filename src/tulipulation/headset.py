"""The coordinator for headset teleop: DimOS's TeleopControlCoordinator (the pose, gripper and button ports the
teleop_ik task reads) with the `tf` output the twist-jog coordinator has, so the keyboard jog keeps working."""

from __future__ import annotations

from dimos.control.teleop_coordinator import TeleopControlCoordinator
from dimos.core.stream import Out
from dimos.msgs.tf2_msgs.TFMessage import TFMessage


class BenchTeleopCoordinator(TeleopControlCoordinator):
    tf: Out[TFMessage]


def real_teleop_coordinator():
    """The same for the real OpenYAM: DimOS's DamiaoTeleopCoordinator (the connection's command and joint state streams,
    the headset's poses and the keyboard's twists) with the tf output."""
    from dimos.robot.manipulators.damiao.damiao_blueprint import DamiaoTeleopCoordinator

    class RealTeleopCoordinator(DamiaoTeleopCoordinator):
        tf: Out[TFMessage]

    return RealTeleopCoordinator
