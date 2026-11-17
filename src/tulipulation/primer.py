"""Fill the coordinator's command stream at start, without moving anything.

`coordinator_joint_command` names a joint only after that joint has been commanded once. A
dataset's action is read from that stream, so an episode recorded before the first jog (or
before the first gripper command) has frames with no action and fails DimOS's dataset check.
`Primer` sends, once, a twist too small to see (a few micrometres; the jog task then holds the arm where it is)
and "open" to the gripper (the arms start open). Simulation only: nothing here commands a real robot.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from reactivex.disposable import Disposable

from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.core.stream import In, Out
from dimos.msgs.geometry_msgs.TwistStamped import TwistStamped
from dimos.msgs.sensor_msgs.JointState import JointState
from dimos.msgs.std_msgs.Float32 import Float32
from dimos.core.module import ModuleConfig


class PrimerConfig(ModuleConfig):
    #: The opening sent once (1 = open): the arms start with the gripper open.
    opening: float = 1.0


class Primer(Module):
    config: PrimerConfig

    coordinator_joint_state: In[JointState]
    ee_twist_command: Out[TwistStamped]
    gripper_command: Out[Float32]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._done = threading.Event()
        self._count = 0

    @rpc
    def start(self) -> None:
        super().start()
        self.register_disposable(Disposable(self.coordinator_joint_state.subscribe(self._on_state)))

    def _on_state(self, state: JointState) -> None:
        if self._done.is_set():
            return
        self._count += 1
        if self._count < 100:  # about a second of joint states: the coordinator's tasks are up
            return
        self._done.set()
        # The jog task is idle until its first non-zero twist: three twists of a tenth of a millimetre a
        # second (a few micrometres in all), then zero. From then on the coordinator names every arm joint.
        for _ in range(3):
            self.ee_twist_command.publish(TwistStamped(linear=[0.0, 0.0, 1e-4], angular=[0.0, 0.0, 0.0]))
            time.sleep(0.02)
        self.ee_twist_command.publish(TwistStamped(linear=[0.0, 0.0, 0.0], angular=[0.0, 0.0, 0.0]))
        self.gripper_command.publish(Float32(data=float(self.config.opening)))

    @rpc
    def primed(self) -> bool:
        return self._done.is_set()
