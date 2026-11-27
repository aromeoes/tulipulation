"""The B601 connection's motor temperatures, offline: read from the native motor objects of a connected arm (stand-ins
with the same attributes as can_motor_control's), nothing sent; the stock class's name is kept."""
from __future__ import annotations

import types

import pytest

conn = pytest.importorskip("tulipulation.b601_connection")


def test_the_seven_motors_temperatures_come_from_the_last_feedback():
    from dimos.robot.manipulators.seeed_b601_dm.config import B601_DM

    class Motor:
        def __init__(self, mos, rotor):
            self.temperature_mos, self.temperature_rotor = mos, rotor
            self.position, self.velocity, self.torque = 1.5, 0.0, 0.03 if mos < 70 else 0.41

    class Group(dict):
        pass

    bus = B601_DM.buses[0]
    arms = {bus.name: Group({m.name: Motor(40 + k, 38 + k) for k, m in enumerate(bus.arm)})}
    grippers = {bus.gripper.name: types.SimpleNamespace(motor=Motor(71, 66))}
    arm = types.SimpleNamespace(_arms=arms, _grippers=grippers)
    got = conn.temperatures_of(arm, B601_DM)
    assert [m["joint"] for m in got] == ["joint1", "joint2", "joint3", "joint4", "joint5", "joint6", "gripper"]
    assert got[3] == {"motor": "joint4", "joint": "joint4", "mos_c": 43, "rotor_c": 41, "position_rad": 1.5, "velocity_rad_s": 0.0, "torque_nm": 0.03}, got[3]
    assert got[6]["mos_c"] == 71 and got[6]["torque_nm"] == 0.41, got[6]
    module = object.__new__(conn.B601DMConnection)
    module._arm = None
    assert conn.B601DMConnection.__name__ == "B601DMConnection" and module.motor_temperatures() == {"ok": False, "why": "the arm is not connected", "motors": []}
    module._arm = arm
    assert module.motor_temperatures()["ok"] and len(module.motor_temperatures()["motors"]) == 7
