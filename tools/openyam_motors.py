"""Read-only check of an OpenYAM's CAN bus: which Damiao motors answer, their control mode and where each one is.

Nothing moves and no setting is written: it only sends Damiao's read-parameter request (CAN id 0x7FF, command 0x33)
for register 10 (CTRL_MODE, 1 = MIT) and register 80 (p_m, the motor's position in radians). Safe while a run drives
the arm. Joints 1-6 are motor ids 0x01-0x06, the gripper 0x08; each answers on its id + 0x10.

Usage: python3 tools/openyam_motors.py [can0]
Exit code 0 when all seven motors answer, 1 otherwise (no power, CAN wiring, or the interface not up).
"""

from __future__ import annotations

import socket
import struct
import sys
import time

MOTORS = {0x01: "joint1", 0x02: "joint2", 0x03: "joint3", 0x04: "joint4", 0x05: "joint5", 0x06: "joint6", 0x08: "gripper"}
READ = 0x33          # Damiao: read a parameter register
CTRL_MODE, POSITION = 10, 80
FRAME = "=IB3x8s"    # SocketCAN classic frame: id, length, padding, 8 data bytes


def request(motor: int, register: int) -> bytes:
    """The read-parameter request for one motor's register: the only frame this tool ever sends."""
    return struct.pack(FRAME, 0x7FF, 8, bytes([motor & 0xFF, motor >> 8, READ, register, 0, 0, 0, 0]))


def answer(frame: bytes, motor: int, register: int) -> bytes | None:
    """The 4 value bytes when `frame` is that motor's answer for that register, else None."""
    can_id, _length, data = struct.unpack(FRAME, frame)
    if can_id != 0x7FF and data[2] == READ and data[3] == register and (data[0] | data[1] << 8) == motor:
        return data[4:8]
    return None


def read(sock: socket.socket, motor: int, register: int, tries: int = 3, wait_s: float = 0.15) -> bytes | None:
    for _ in range(tries):
        sock.send(request(motor, register))
        end = time.time() + wait_s
        while time.time() < end:
            try:
                value = answer(sock.recv(16), motor, register)
            except socket.timeout:
                continue
            if value is not None:
                return value
    return None


def main(iface: str) -> int:
    try:
        sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
        sock.bind((iface,))
        sock.settimeout(0.05)
        sock.send(request(0x01, CTRL_MODE))   # the first request: says at once when the interface is down
    except OSError as error:
        print(f"{iface}: {error.strerror or error}. Bring it up at 1 Mbit/s first:\n"
              f"  sudo ip link set dev {iface} down; sudo ip link set dev {iface} type can bitrate 1000000; "
              f"sudo ip link set dev {iface} txqueuelen 1000; sudo ip link set dev {iface} up")
        return 1
    silent = 0
    for motor, name in MOTORS.items():
        mode = read(sock, motor, CTRL_MODE)
        if mode is None:
            silent += 1
            print(f"{name:8s} id 0x{motor:02x}: NO ANSWER")
            continue
        where = read(sock, motor, POSITION)
        position = struct.unpack("<f", where)[0] if where is not None else float("nan")
        print(f"{name:8s} id 0x{motor:02x}: answers, CTRL_MODE {struct.unpack('<I', mode)[0]} (1 = MIT), "
              f"position {position:+.3f} rad ({position * 57.2958:+.1f} deg)")
    if silent:
        print(f"{silent} motor(s) silent: check the 24 V supply, CANH/CANL wiring, the 120 ohm switch, and that "
              f"{iface} is up at 1 Mbit/s (ip -details link show {iface})")
    return 1 if silent else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "can0"))
