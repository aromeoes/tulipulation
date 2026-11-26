"""DimOS's B601-DM connection, with the motors' temperatures readable (read only).

The stock class (dimos/robot/manipulators/seeed_b601_dm/connection.py) talks to the arm through can_motor_control.
Every feedback frame a Damiao motor sends back carries its MOSFET and rotor temperatures, and the native motor
objects keep the last ones; nothing of the stock class exposes them. This subclass adds one RPC that reads them
from those objects: no extra CAN traffic, no change to how the arm is driven. It keeps the stock class's name, so
the page, the gateway and the coordinator see the module as they see the stock one (as scene_registration.py does).

On 2026-11-24 the gripper got hot stalling against its open stop: the app shows the hottest motor in the Teleop
panel, with every motor in its tooltip.
"""

from __future__ import annotations

from typing import Any

from dimos.core.core import rpc
from dimos.robot.manipulators.seeed_b601_dm.connection import B601DMConnection as StockB601DMConnection


def _reading(native: Any) -> dict[str, Any]:
    if native is None:
        return {"mos_c": None, "rotor_c": None, "position_rad": None, "velocity_rad_s": None, "torque_nm": None}

    def number(name: str) -> float | None:
        value = getattr(native, name, None)
        return None if value is None else round(float(value), 4)

    return {"mos_c": int(native.temperature_mos), "rotor_c": int(native.temperature_rotor),
            "position_rad": number("position"), "velocity_rad_s": number("velocity"), "torque_nm": number("torque")}


def temperatures_of(arm: Any, robot: Any) -> list[dict[str, Any]]:
    """[{motor, joint, mos_c, rotor_c, position_rad, velocity_rad_s, torque_nm}] for every arm motor and gripper of a
    connected DamiaoArm, as last read (a stalled motor shows as torque without motion)."""
    out: list[dict[str, Any]] = []
    for bus in robot.buses:
        group = arm._arms.get(bus.name)
        for index, motor in enumerate(bus.arm):
            native = group[motor.name] if group is not None else None
            out.append({"motor": motor.name, "joint": f"joint{index + 1}" if len(robot.buses) == 1 else f"{bus.name}/joint{index + 1}", **_reading(native)})
        if bus.gripper is not None:
            gripper = arm._grippers.get(bus.gripper.name)
            native = gripper.motor if gripper is not None else None
            out.append({"motor": bus.gripper.motor.name, "joint": "gripper", **_reading(native)})
    return out


class B601DMConnection(StockB601DMConnection):
    @rpc
    def motor_temperatures(self) -> dict[str, Any]:
        """The temperatures (degrees C) of the seven motors, MOSFET and rotor, from their last feedback. Read only."""
        arm = self._arm
        if arm is None:
            return {"ok": False, "why": "the arm is not connected", "motors": []}
        try:
            return {"ok": True, "motors": temperatures_of(arm, self.robot)}
        except Exception as error:
            return {"ok": False, "why": f"{type(error).__name__}: {error}", "motors": []}
