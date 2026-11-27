"""The real OpenYAM's motors, as they report themselves: read by listening on the arm's CAN bus. It sends nothing.

What DimOS offers (checked on the DimOS the app runs on, 2026-11-27): `OpenYamConnection` (a `DamiaoConnection`)
publishes `joint_state` with the six arm joints' position, velocity and torque, and the jaw as its opening (no
velocity, no torque). The rest of what a Damiao motor says in each feedback frame stays inside its native motor layer
(can_motor_control 0.0.12, `DamiaoArm._arms` / `_grippers`): the temperatures are kept there, but no RPC or stream
gives them out, the motor's state nibble (enabled, or which fault) is dropped by its decoder (damiao-codec
`decode_state` keeps only position, velocity, torque and the temperatures, and every state frame clears `fault`), and
no time of the last frame is kept. So this module listens itself.

How: one raw SocketCAN socket on the arm's interface (`can0`), with a kernel filter that lets through only the
motors' reply ids (DimOS's robot data: 0x11 to 0x16 and 0x18 for the OpenYAM). It is only ever read: the socket is
wrapped so that receiving and closing are all it can do. The frames it reads are the answers DimOS's own control loop
already gets (each MIT command and each refresh request makes a motor answer, about 200 times a second each); with
no DimOS run the motors say nothing, and every motor shows as not answering.

A Damiao feedback frame (DM-J4310-2EC and DM-J4340P-2EC manuals, "Feedback frame"; DimOS's decoder reads it the same
way): byte 0 is the motor's id in the low nibble and its state in the high nibble; then position (16 bits), velocity
(12 bits) and torque (12 bits), each a linear map of [-max, max] for the motor model's P_MAX, V_MAX and T_MAX; byte 6
the average temperature of the driver's MOSFETs and byte 7 of the motor's coil (the rotor), in degrees C.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
import math
import re
import socket
import struct
import threading
import time
from typing import Any

from pydantic import field_validator

from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig

#: P_MAX (rad), V_MAX (rad/s), T_MAX (N m) of each stock Damiao model: the table DimOS's motor layer scales feedback
#: by (can_motor_control, crates/damiao-codec/src/limits.rs, "as published in the protocol manual"). DimOS's robot
#: data names each motor's model (openyam/config.py: DM4340 for joints 1 to 3, DM4310 for 4 to 6 and the jaw); a
#: motor with a custom firmware profile carries its own three numbers (DamiaoProfile).
DAMIAO_LIMITS: dict[str, tuple[float, float, float]] = {
    "DM3507": (12.5, 50.0, 5.0),
    "DM4310": (12.5, 30.0, 10.0),
    "DM4310_48V": (12.5, 50.0, 10.0),
    "DM4340": (12.5, 10.0, 28.0),
    "DM4340_48V": (12.5, 10.0, 28.0),
    "DM6006": (12.5, 45.0, 20.0),
    "DM8006": (12.5, 45.0, 40.0),
    "DM8009": (12.5, 45.0, 54.0),
}

#: The state in byte 0's high nibble (Damiao's manuals, "Feedback frame"); 0 and 1 are not faults.
STATES: dict[int, str] = {
    0x0: "disabled",
    0x1: "enabled",
    0x8: "overvoltage",
    0x9: "undervoltage",
    0xA: "overcurrent",
    0xB: "MOS overtemperature",
    0xC: "rotor overtemperature",
    0xD: "lost communication",
    0xE: "overload",
}

#: Damiao's temperature protection (DM-J4310-2EC and DM-J4340P-2EC manuals, "Key parameters"): the driver (its MOSFETs)
#: switches the motor out of enabled mode above 120 degrees C, a fixed threshold; the motor's coil (the rotor
#: temperature) above a threshold set per motor (register OT_Value, 80 to 200), recommended not above 100 degrees C.
#: This arm's OT_Value is not read (reading it would mean sending), so the recommendation stands for it.
MOS_LIMIT_C = 120.0
ROTOR_LIMIT_C = 100.0
#: Highlighted warm from 20 degrees below Damiao's limit and hot from 10 below (the app's margins, not Damiao's).
WARM_BELOW_C = 20.0
HOT_BELOW_C = 10.0

#: A motor whose last frame is older than this is shown as not answering (it answers about 200 times a second while
#: DimOS drives the arm).
SILENT_AFTER_S = 0.5

#: struct can_frame: 32-bit id with flags, length, 3 bytes of padding, 8 data bytes.
_CAN_FRAME = struct.Struct("=IB3x8s")
#: A filter entry (struct can_filter): matches a standard data frame with exactly this id (no extended or remote frames).
_FILTER_MASK = socket.CAN_SFF_MASK | socket.CAN_EFF_FLAG | socket.CAN_RTR_FLAG
#: An interface name as the launch accepts it for the OpenYAM (generator.real_request).
_INTERFACE = re.compile(r"[a-z]*can\d+")


def _from_uint(value: int, limit: float, bits: int) -> float:
    """Damiao's linear map of an unsigned field onto [-limit, limit] (damiao-codec bitpack.rs uint_to_float)."""
    return -limit + value * (2.0 * limit) / ((1 << bits) - 1)


def is_feedback(data: bytes, send_id: int) -> bool:
    """Whether 8 bytes received on a motor's reply id are its feedback frame: 8 bytes, the motor's own id in byte 0's
    low nibble, and not a parameter reply (byte 2 0x33 or 0x55, skipped as DimOS's decoder skips it)."""
    return len(data) == 8 and (data[0] & 0x0F) == (send_id & 0x0F) and data[2] not in (0x33, 0x55)


def decode(data: bytes, p_max: float, v_max: float, t_max: float) -> dict[str, Any]:
    """One Damiao feedback frame, as the motor said it: state, position (rad), velocity (rad/s), torque (N m) and both
    temperatures (degrees C), unrounded."""
    state = data[0] >> 4
    return {
        "state": state,
        "state_text": STATES.get(state, f"unknown state {state:X}"),
        "fault": state not in (0, 1),
        "position_rad": _from_uint(data[1] << 8 | data[2], p_max, 16),
        "velocity_rad_s": _from_uint(data[3] << 4 | data[4] >> 4, v_max, 12),
        "torque_nm": _from_uint((data[4] & 0x0F) << 8 | data[5], t_max, 12),
        "mos_c": data[6],
        "rotor_c": data[7],
    }


def heat(celsius: float | None, limit_c: float) -> str:
    """"ok", "warm" (within 20 degrees of Damiao's limit) or "hot" (within 10)."""
    if celsius is None:
        return "ok"
    if celsius >= limit_c - HOT_BELOW_C:
        return "hot"
    if celsius >= limit_c - WARM_BELOW_C:
        return "warm"
    return "ok"


def motors_of(robot: Any) -> list[dict[str, Any]]:
    """Every motor of a DimOS Damiao robot (its robot data, e.g. openyam/config.py OPENYAM), in joint order then the
    jaw: the joint it drives, its model and ids, and the ranges its feedback is scaled by."""

    def one(motor: Any, joint: str, label: str) -> dict[str, Any]:
        if motor.profile is not None:
            model = f"profile 0x{motor.profile.code:04X}"
            p_max, v_max, t_max = motor.profile.p_max, motor.profile.v_max, motor.profile.t_max
        elif motor.type in DAMIAO_LIMITS:
            model = motor.type
            p_max, v_max, t_max = DAMIAO_LIMITS[motor.type]
        else:
            raise ValueError(f"no Damiao limits for {motor.name!r}'s model {motor.type!r}")
        return {"joint": joint, "label": label, "motor": motor.name, "model": model, "send_id": int(motor.send_id),
                "reply_id": int(motor.reply_id), "p_max": float(p_max), "v_max": float(v_max), "t_max": float(t_max)}

    out: list[dict[str, Any]] = []
    single = len(robot.buses) == 1
    for bus in robot.buses:
        prefix = "" if single else f"{bus.name}/"
        for index, motor in enumerate(bus.arm, start=1):
            out.append(one(motor, f"{prefix}joint{index}", f"{prefix}Joint {index}"))
        if bus.gripper is not None:
            out.append(one(bus.gripper.motor, f"{prefix}gripper", f"{prefix}Gripper"))
    return out


class MotorFeedback:
    """The last feedback frame of each motor, from frames handed to it, and what it says. No input or output here."""

    def __init__(self, motors: Iterable[dict[str, Any]], rate_window_s: float = 1.0) -> None:
        self.motors = [dict(motor) for motor in motors]
        self._by_reply = {int(motor["reply_id"]): motor for motor in self.motors}
        self._window = rate_window_s
        self._lock = threading.Lock()
        self._last: dict[int, tuple[float, bytes]] = {}
        self._frames: dict[int, int] = {}
        self._window_start: dict[int, tuple[float, int]] = {}
        self._rate: dict[int, float] = {}
        self.ignored = 0

    @property
    def reply_ids(self) -> list[int]:
        return list(self._by_reply)

    def take(self, can_id: int, data: bytes, at: float) -> bool:
        """One frame received at `at` (time.monotonic()); True when it was a motor's feedback and was kept."""
        motor = self._by_reply.get(can_id)
        if motor is None or not is_feedback(data, motor["send_id"]):
            self.ignored += 1
            return False
        with self._lock:
            self._last[can_id] = (at, bytes(data))
            count = self._frames[can_id] = self._frames.get(can_id, 0) + 1
            start = self._window_start.get(can_id)
            if start is None:
                self._window_start[can_id] = (at, count)
            elif at - start[0] >= self._window:
                self._rate[can_id] = (count - start[1]) / (at - start[0])
                self._window_start[can_id] = (at, count)
        return True

    def report(self, now: float, silent_after_s: float = SILENT_AFTER_S) -> list[dict[str, Any]]:
        """Each motor in order: who it is, and what its last frame said with how old that frame is. A motor never
        heard from has no readings; one silent for longer than `silent_after_s` keeps its last readings, marked."""
        with self._lock:
            last, frames, rate = dict(self._last), dict(self._frames), dict(self._rate)
        out: list[dict[str, Any]] = []
        for motor in self.motors:
            reply = int(motor["reply_id"])
            row: dict[str, Any] = {key: motor[key] for key in ("joint", "label", "motor", "model", "send_id", "reply_id")}
            seen = last.get(reply)
            if seen is None:
                out.append({**row, "answering": False, "age_s": None, "frames": 0, "rate_hz": 0.0, "raw": None})
                continue
            age = max(0.0, now - seen[0])
            answering = age <= silent_after_s
            reading = decode(seen[1], motor["p_max"], motor["v_max"], motor["t_max"])
            position = reading["position_rad"]
            out.append({
                **row, **reading,
                "position_rad": round(position, 4),
                "position_deg": round(math.degrees(position), 2),
                "velocity_rad_s": round(reading["velocity_rad_s"], 3),
                "torque_nm": round(reading["torque_nm"], 3),
                "mos_heat": heat(reading["mos_c"], MOS_LIMIT_C),
                "rotor_heat": heat(reading["rotor_c"], ROTOR_LIMIT_C),
                "answering": answering,
                "age_s": round(age, 3),
                "frames": frames.get(reply, 0),
                "rate_hz": round(rate.get(reply, 0.0), 1) if answering else 0.0,
                "raw": seen[1].hex(),
            })
        return out


class _ReceiveOnly:
    """A CAN socket that can be read and closed, and nothing else: there is no way to send through it."""

    __slots__ = ("_socket",)

    def __init__(self, sock: Any) -> None:
        self._socket = sock

    def recv(self, size: int) -> bytes:
        return self._socket.recv(size)

    def close(self) -> None:
        self._socket.close()


def open_listener(interface: str, reply_ids: Iterable[int], timeout_s: float = 0.2) -> _ReceiveOnly:
    """A raw CAN socket on `interface` that receives only standard data frames with these ids (a kernel filter).
    Opening it sends nothing; no privileges are needed."""
    ids = sorted({int(reply) for reply in reply_ids})
    if not ids:
        raise ValueError("no reply ids to listen for")
    sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
    try:
        sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER, b"".join(struct.pack("=II", reply, _FILTER_MASK) for reply in ids))
        sock.settimeout(timeout_s)
        sock.bind((interface,))
    except BaseException:
        sock.close()
        raise
    return _ReceiveOnly(sock)


def listen(feedback: MotorFeedback, interface: str, stop: threading.Event, status: dict[str, Any],
           opener: Callable[[str, Iterable[int]], Any] = open_listener, retry_s: float = 1.0) -> None:
    """Read frames into `feedback` until `stop` is set; an interface that goes away (unplugged, down) is opened again
    every `retry_s`. `status` says whether it is listening, and why not."""
    while not stop.is_set():
        try:
            listener = opener(interface, feedback.reply_ids)
        except OSError as error:
            status.update(listening=False, why=f"cannot listen on {interface}: {error.strerror or error}")
            stop.wait(retry_s)
            continue
        status.update(listening=True, why=None, since=time.time())
        try:
            while not stop.is_set():
                try:
                    frame = listener.recv(_CAN_FRAME.size)
                except (socket.timeout, TimeoutError, BlockingIOError):
                    continue
                if len(frame) < _CAN_FRAME.size:
                    continue
                can_id, length, data = _CAN_FRAME.unpack(frame)
                feedback.take(can_id, data[: min(length, 8)], time.monotonic())
        except OSError as error:
            status.update(listening=False, why=f"stopped listening on {interface}: {error.strerror or error}")
        finally:
            listener.close()
        stop.wait(retry_s)
    status.update(listening=False, why="stopped")


class MotorHealthConfig(ModuleConfig):
    #: The arm's SocketCAN interface, from the launch the person confirmed (generator.build_real).
    can_port: str
    #: The motors to listen for (motors_of(DimOS's robot data)).
    motors: list[dict[str, Any]]
    silent_after_s: float = SILENT_AFTER_S

    @field_validator("can_port")
    @classmethod
    def _interface(cls, value: str) -> str:
        if not _INTERFACE.fullmatch(value):
            raise ValueError(f"not a SocketCAN interface name: {value!r}")
        return value


class MotorHealth(Module):
    """Listens on the arm's CAN bus (receive only) and says what each motor last reported: motor_health()."""

    config: MotorHealthConfig

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._feedback = MotorFeedback(self.config.motors)
        self._stop_listening = threading.Event()
        self._listener: threading.Thread | None = None
        self._status: dict[str, Any] = {"listening": False, "why": "not started"}

    @rpc
    def start(self) -> None:
        super().start()
        self._stop_listening.clear()
        self._listener = threading.Thread(
            target=listen, args=(self._feedback, self.config.can_port, self._stop_listening, self._status),
            daemon=True, name="motor-health-listen",
        )
        self._listener.start()

    @rpc
    def stop(self) -> None:
        self._stop_listening.set()
        listener = self._listener
        if listener is not None and listener.is_alive() and listener is not threading.current_thread():
            listener.join(timeout=1.0)
        super().stop()

    @rpc
    def motor_health(self) -> dict[str, Any]:
        """What each motor of the arm last reported on its CAN bus (heard, never asked): state, position, velocity,
        torque, MOSFET and rotor temperatures, and how old that frame is. Read only."""
        status = dict(self._status)
        return {
            "ok": bool(status.get("listening")),
            "why": status.get("why"),
            "interface": self.config.can_port,
            "motors": self._feedback.report(time.monotonic(), self.config.silent_after_s),
            "limits": {
                "mos_c": MOS_LIMIT_C, "rotor_c": ROTOR_LIMIT_C, "warm_below_c": WARM_BELOW_C, "hot_below_c": HOT_BELOW_C,
                "silent_after_s": self.config.silent_after_s,
                "from": "Damiao's DM-J4310-2EC and DM-J4340P-2EC manuals: the driver stops at 120 °C (MOS, fixed); the coil "
                        "(rotor) at its set threshold, recommended not above 100 °C",
            },
        }
