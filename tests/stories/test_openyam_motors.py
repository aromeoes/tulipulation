"""tools/openyam_motors.py, the README's read-only bus check: the only frame it can send is Damiao's read-parameter
request, and it reads the answers right. Checked live on the real OpenYAM on 2026-11-27 (all seven answered with no
run up; silent with the arm's power off)."""

from __future__ import annotations

import ast
from pathlib import Path
import struct
import sys

TOOL = Path(__file__).resolve().parents[2] / "tools" / "openyam_motors.py"
sys.path.insert(0, str(TOOL.parent))
import openyam_motors as tool  # noqa: E402


def test_the_request_is_a_read_of_one_register():
    can_id, length, data = struct.unpack(tool.FRAME, tool.request(0x03, tool.POSITION))
    assert (can_id, length) == (0x7FF, 8) and list(data) == [0x03, 0x00, 0x33, 80, 0, 0, 0, 0]


def test_it_sends_nothing_but_that_request():
    tree = ast.parse(TOOL.read_text())
    sends = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("send", "sendto", "sendall")]
    assert sends and all(ast.unparse(s.args[0]).startswith("request(") for s in sends), [ast.unparse(s.args[0]) for s in sends]


def test_answers_are_matched_by_motor_and_register():
    value = struct.pack("<f", 1.25)
    reply = struct.pack(tool.FRAME, 0x13, 8, bytes([0x03, 0x00, 0x33, 80]) + value)
    assert struct.unpack("<f", tool.answer(reply, 0x03, 80))[0] == 1.25
    assert tool.answer(reply, 0x04, 80) is None and tool.answer(reply, 0x03, 10) is None
    assert tool.answer(tool.request(0x03, 80), 0x03, 80) is None, "its own request is not an answer"
