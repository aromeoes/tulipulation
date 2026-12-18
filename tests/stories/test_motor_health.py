"""The real OpenYAM's motors, offline (motor_health.py): no Desktop, no arm, no bus opened.

The frames below were heard on the owner's OpenYAM on 2026-11-27 (can0, read only, during a run of DimOS's
OpenYamConnection), and DimOS's own `joint_state` was read from the same run a moment later: where both are the same
frame, the decoding here gives DimOS's numbers to the last bit."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import time

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "server"))
os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-motor-health-"))

mh = pytest.importorskip("tulipulation.motor_health")

#: The last frame of each motor, heard on the real arm (enabled, holding a pose, the jaw closed on something).
HEARD = {
    0x11: "11797b7fe7e02121",
    0x12: "128dba7ff6402c31",
    0x13: "138c627ff9ad282b",
    0x14: "1471238007fe2221",
    0x15: "15801e7ff80c2120",
    0x16: "1679cb7ff7d02121",
    0x18: "18629a7fe6ec2425",
}
#: DimOS's joint_state of the same run (the native decoder of can_motor_control): joints 1 to 6.
DIMOS_POSITION = [-0.636491950865949, 1.34069581139849, 1.2094682230868994, -1.4513237201495386, 0.01163500419623098, -0.6059739070725563]
DIMOS_EFFORT = [-0.43076923076922924, -6.119658119658119, 5.85982905982906, -0.0073260073260073, 0.056166056166055967, -0.23199023199023117]
DIMOS_VELOCITY = [-0.0024420024420024333, -0.0024420024420024333, -0.0024420024420024333, -0.0219780219780219, -0.0073260073260073, -0.0219780219780219]


def _openyam_motors():
    from dimos.robot.manipulators.openyam.config import OPENYAM

    return mh.motors_of(OPENYAM)


def test_the_motors_and_their_ranges_come_from_dimos_openyam_robot_data():
    motors = _openyam_motors()
    assert [(m["joint"], m["model"], m["send_id"], m["reply_id"]) for m in motors] == [
        ("joint1", "DM4340", 0x01, 0x11), ("joint2", "DM4340", 0x02, 0x12), ("joint3", "DM4340", 0x03, 0x13),
        ("joint4", "DM4310", 0x04, 0x14), ("joint5", "DM4310", 0x05, 0x15), ("joint6", "DM4310", 0x06, 0x16),
        ("gripper", "DM4310", 0x08, 0x18),
    ]
    # can_motor_control's table for these models (damiao-codec limits.rs), which DimOS's motor layer decodes with
    assert {m["model"]: (m["p_max"], m["v_max"], m["t_max"]) for m in motors} == {"DM4340": (12.5, 10.0, 28.0), "DM4310": (12.5, 30.0, 10.0)}
    assert [m["label"] for m in motors] == ["Joint 1", "Joint 2", "Joint 3", "Joint 4", "Joint 5", "Joint 6", "Gripper"]


def test_heard_frames_decode_to_what_dimos_publishes():
    motors = {m["reply_id"]: m for m in _openyam_motors()}

    def read(reply):
        m = motors[reply]
        return mh.decode(bytes.fromhex(HEARD[reply]), m["p_max"], m["v_max"], m["t_max"])

    j2 = read(0x12)
    assert j2["state"] == 1 and j2["state_text"] == "enabled" and not j2["fault"]
    # the same frame as DimOS's sample: position, velocity and torque to the last bit (DM4340: V 10, T 28)
    assert j2["position_rad"] == pytest.approx(DIMOS_POSITION[1], abs=1e-12)
    assert j2["velocity_rad_s"] == pytest.approx(DIMOS_VELOCITY[1], abs=1e-12)
    assert j2["torque_nm"] == pytest.approx(DIMOS_EFFORT[1], abs=1e-12)
    assert (j2["mos_c"], j2["rotor_c"]) == (44, 49)
    j1, j4, j5, j6 = read(0x11), read(0x14), read(0x15), read(0x16)
    assert j1["position_rad"] == pytest.approx(DIMOS_POSITION[0], abs=1e-12) and j1["torque_nm"] == pytest.approx(DIMOS_EFFORT[0], abs=1e-12)
    # DM4310: T 10 (joints 4 and 6 the same frame as DimOS's), V 30 (joint 5's velocity the same frame)
    assert j4["position_rad"] == pytest.approx(DIMOS_POSITION[3], abs=1e-12) and j4["torque_nm"] == pytest.approx(DIMOS_EFFORT[3], abs=1e-12)
    assert j6["position_rad"] == pytest.approx(DIMOS_POSITION[5], abs=1e-12) and j6["torque_nm"] == pytest.approx(DIMOS_EFFORT[5], abs=1e-12)
    assert j5["velocity_rad_s"] == pytest.approx(DIMOS_VELOCITY[4], abs=1e-12)
    # every joint within one count of DimOS's sample (taken a moment apart)
    for index, reply in enumerate((0x11, 0x12, 0x13, 0x14, 0x15, 0x16)):
        got, m = read(reply), motors[reply]
        assert abs(got["position_rad"] - DIMOS_POSITION[index]) <= 2 * m["p_max"] / 65535 + 1e-12, reply
        assert abs(got["torque_nm"] - DIMOS_EFFORT[index]) <= 2 * m["t_max"] / 4095 + 1e-12, reply
    # the jaw: its motor's own angle (DimOS reports the jaw as its opening, not this)
    grip = read(0x18)
    assert grip["position_rad"] == pytest.approx(-2.8708, abs=1e-4) and grip["torque_nm"] == pytest.approx(-1.3456, abs=1e-4) and (grip["mos_c"], grip["rotor_c"]) == (36, 37)


def test_a_fault_is_said_in_words_and_marked():
    # joint 1's heard frame, its state nibble set to each fault code (byte 0 = id | state << 4)
    frame = bytearray.fromhex(HEARD[0x11])
    words = {0x8: "overvoltage", 0x9: "undervoltage", 0xA: "overcurrent", 0xB: "MOS overtemperature",
             0xC: "rotor overtemperature", 0xD: "lost communication", 0xE: "overload"}
    for code, text in words.items():
        frame[0] = code << 4 | 0x1
        got = mh.decode(bytes(frame), 12.5, 10.0, 28.0)
        assert got["state"] == code and got["state_text"] == text and got["fault"], got
        assert mh.is_feedback(bytes(frame), 0x01), "a fault frame is still the motor's feedback"
    frame[0] = 0x01
    assert mh.decode(bytes(frame), 12.5, 10.0, 28.0)["state_text"] == "disabled"
    frame[0] = 0x31
    got = mh.decode(bytes(frame), 12.5, 10.0, 28.0)
    assert got["state_text"] == "unknown state 3" and got["fault"]


def test_only_a_motor_s_own_feedback_counts():
    frame = bytes.fromhex(HEARD[0x12])
    assert mh.is_feedback(frame, 0x02)
    assert not mh.is_feedback(frame, 0x03), "another motor's id in byte 0"
    assert not mh.is_feedback(frame[:7], 0x02), "not 8 bytes"
    # a parameter reply on the same id (byte 2 0x33 read, 0x55 write), which DimOS's decoder skips too
    assert not mh.is_feedback(bytes.fromhex("0200330a01000000"), 0x02)
    assert not mh.is_feedback(bytes.fromhex("0200550a01000000"), 0x02)
    feedback = mh.MotorFeedback(_openyam_motors())
    assert not feedback.take(0x02, frame, 1.0), "a command id is not a reply id"
    assert not feedback.take(0x7FF, bytes.fromhex("0800cc0000000000"), 1.0), "a refresh request"
    assert feedback.take(0x12, frame, 1.0)


def test_hot_and_warm_come_from_damiao_s_limits():
    assert (mh.MOS_LIMIT_C, mh.ROTOR_LIMIT_C) == (120.0, 100.0)
    assert [mh.heat(c, mh.MOS_LIMIT_C) for c in (44, 99, 100, 109, 110, 121)] == ["ok", "ok", "warm", "warm", "hot", "hot"]
    assert [mh.heat(c, mh.ROTOR_LIMIT_C) for c in (49, 79, 80, 89, 90, 101)] == ["ok", "ok", "warm", "warm", "hot", "hot"]


def test_the_report_says_each_motor_with_the_age_of_its_last_frame():
    feedback = mh.MotorFeedback(_openyam_motors())
    t0 = 100.0
    for k in range(400):   # two seconds at 200 frames a second; joint 5 never answers, joint 3 stops after one second
        for reply, raw in HEARD.items():
            if reply == 0x15 or (reply == 0x13 and k >= 200):
                continue
            feedback.take(reply, bytes.fromhex(raw), t0 + k / 200.0)
    # the jaw's last frame says it is hot and in a fault
    hot = bytearray.fromhex(HEARD[0x18])
    hot[0], hot[6], hot[7] = 0xB8, 117, 92
    feedback.take(0x18, bytes(hot), t0 + 2.0)
    rows = {r["joint"]: r for r in feedback.report(t0 + 2.3)}
    assert len(rows) == 7
    assert rows["joint5"] == {**{k: rows["joint5"][k] for k in ("joint", "label", "motor", "model", "send_id", "reply_id")},
                              "answering": False, "age_s": None, "frames": 0, "rate_hz": 0.0, "raw": None}
    j3 = rows["joint3"]
    assert not j3["answering"] and j3["age_s"] == pytest.approx(1.305, abs=1e-6) and j3["rate_hz"] == 0.0, "heard 1.3 s ago: silent, last readings kept"
    assert j3["position_rad"] == 1.2095 and j3["state_text"] == "enabled"
    j2 = rows["joint2"]
    assert j2["answering"] and j2["age_s"] == pytest.approx(0.305, abs=1e-6)
    assert j2["position_rad"] == 1.3407 and j2["position_deg"] == 76.82 and j2["torque_nm"] == -6.12 and j2["frames"] == 400
    assert (j2["mos_c"], j2["mos_heat"], j2["rotor_c"], j2["rotor_heat"]) == (44, "ok", 49, "ok")
    grip = rows["gripper"]
    assert grip["answering"] and grip["fault"] and grip["state_text"] == "MOS overtemperature"
    assert (grip["mos_c"], grip["mos_heat"], grip["rotor_c"], grip["rotor_heat"]) == (117, "hot", 92, "hot")
    rows = {r["joint"]: r for r in feedback.report(t0 + 2.001)}
    assert rows["joint1"]["answering"] and rows["joint1"]["rate_hz"] == pytest.approx(200.0, rel=0.01)
    assert rows["joint1"]["raw"] == HEARD[0x11] and rows["joint1"]["mos_heat"] == "ok"


class _Socket:
    """socket.socket as the listener gets it: frames to hand out, every call recorded; sending is an error."""

    made: list["_Socket"] = []
    frames: list[bytes] = []

    def __init__(self, family, kind, proto):
        self.args, self.calls, self.closed = (family, kind, proto), [], False
        _Socket.made.append(self)

    def setsockopt(self, *args):
        self.calls.append(("setsockopt", args))

    def settimeout(self, value):
        self.calls.append(("settimeout", value))

    def bind(self, address):
        self.calls.append(("bind", address))

    def recv(self, size):
        self.calls.append(("recv", size))
        if _Socket.frames:
            return _Socket.frames.pop(0)
        time.sleep(0.01)
        raise socket.timeout()

    def close(self):
        self.closed = True

    def __getattr__(self, name):
        if name.startswith("send") or name in ("write", "sendfile"):
            raise AssertionError(f"the listener tried to send ({name})")
        raise AttributeError(name)


def test_the_listener_only_ever_receives(monkeypatch):
    monkeypatch.setattr(mh.socket, "socket", _Socket)
    _Socket.made, _Socket.frames = [], [struct.pack("=IB3x8s", reply, 8, bytes.fromhex(raw)) for reply, raw in HEARD.items()]
    feedback, stop, status = mh.MotorFeedback(_openyam_motors()), threading.Event(), {}
    thread = threading.Thread(target=mh.listen, args=(feedback, "can0", stop, status), daemon=True)
    thread.start()
    end = time.time() + 5
    while _Socket.frames and time.time() < end:
        time.sleep(0.02)
    time.sleep(0.05)
    assert status["listening"] and status["why"] is None
    stop.set()
    thread.join(3)
    assert not thread.is_alive() and status["listening"] is False and status["why"] == "stopped"
    (made,) = _Socket.made
    assert made.args == (socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW) and made.closed
    names = [call[0] for call in made.calls]
    assert set(names) == {"setsockopt", "settimeout", "bind", "recv"}, names
    assert ("bind", ("can0",)) in made.calls
    # the kernel filter: the seven reply ids, standard data frames only (nothing else is even received)
    (filters,) = [args[2] for name, args in made.calls if name == "setsockopt" and args[:2] == (socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER)]
    pairs = [struct.unpack_from("=II", filters, offset) for offset in range(0, len(filters), 8)]
    assert pairs == [(reply, socket.CAN_SFF_MASK | socket.CAN_EFF_FLAG | socket.CAN_RTR_FLAG) for reply in sorted(HEARD)], pairs
    rows = {r["reply_id"]: r for r in feedback.report(time.monotonic())}
    assert all(rows[reply]["raw"] == raw for reply, raw in HEARD.items())


def test_the_socket_it_keeps_cannot_send_and_the_module_has_no_send():
    listener = mh._ReceiveOnly(object())
    assert not [name for name in dir(listener) if "send" in name or "write" in name]
    with pytest.raises(AttributeError):
        listener.send  # noqa: B018
    # nothing in the module calls a send of any kind, on anything
    tree = ast.parse((REPO / "src" / "tulipulation" / "motor_health.py").read_text())
    called = {node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert not {name for name in called if name.startswith("send") or name in ("write", "sendfile")}, called


def test_an_interface_that_goes_away_is_said_and_opened_again(monkeypatch):
    tries = []

    def opener(interface, replies):
        tries.append(interface)
        raise OSError(19, "No such device")

    stop, status = threading.Event(), {}
    thread = threading.Thread(target=mh.listen, args=(mh.MotorFeedback(_openyam_motors()), "can0", stop, status), kwargs={"opener": opener, "retry_s": 0.05}, daemon=True)
    thread.start()
    time.sleep(0.3)
    assert status["listening"] is False and status["why"] == "cannot listen on can0: No such device"
    stop.set()
    thread.join(2)
    assert len(tries) >= 3


def test_the_module_answers_without_a_bus():
    module = object.__new__(mh.MotorHealth)
    module.config = mh.MotorHealthConfig(can_port="can0", motors=_openyam_motors())
    module._feedback = mh.MotorFeedback(module.config.motors)
    module._status = {"listening": False, "why": "not started"}
    said = module.motor_health()
    assert said["ok"] is False and said["why"] == "not started" and said["interface"] == "can0"
    assert [m["answering"] for m in said["motors"]] == [False] * 7
    assert said["limits"]["mos_c"] == 120.0 and said["limits"]["rotor_c"] == 100.0 and "Damiao" in said["limits"]["from"]
    with pytest.raises(ValueError):
        mh.MotorHealthConfig(can_port="can0; reboot", motors=[])


SHOTS = REPO / "docs" / "screens" / "real"
#: A real OpenYAM run as the gateway lists it (the stand-in's), with the listener.
REAL_OPENYAM_MODULES = [
    {"id": "controlcoordinator", "class": "ControlCoordinator", "rpcs": [{"name": "set_estop"}, {"name": "task_invoke"}]},
    {"id": "openyamconnection", "class": "OpenYamConnection", "rpcs": [{"name": "start"}, {"name": "stop"}]},
    {"id": "motorhealth", "class": "MotorHealth", "rpcs": [{"name": "start"}, {"name": "stop"}, {"name": "motor_health"}]},
]


def _report(frames: dict[int, str], silent: tuple[int, ...] = ()) -> dict:
    """What MotorHealth.motor_health() answers after hearing these frames (a motor in `silent` last heard 3 s ago)."""
    module = object.__new__(mh.MotorHealth)
    module.config = mh.MotorHealthConfig(can_port="can0", motors=_openyam_motors())
    module._feedback = mh.MotorFeedback(module.config.motors)
    module._status = {"listening": True, "why": None}
    now = time.monotonic()
    for k in range(250):
        for reply, raw in frames.items():
            at = now - 1.25 + k / 200.0 - (3.0 if reply in silent else 0.0)
            module._feedback.take(reply, bytes.fromhex(raw), at)
    return module.motor_health()


def test_the_motors_panel_is_in_the_dock_of_a_real_openyam_run_only(tmp_path):
    """On a stand-in Desktop (home_stand.py: this repository's server, a gateway that answers what the check says):
    no DimOS, no arm, no bus. The panel's rows are what motor_health() says of frames heard on the real arm."""
    from browser import Browser
    from test_home import Stand, arrive, free_port, get

    stand = Stand(tmp_path / "stand")
    try:
        project = get(f"{stand.url}/api/projects", "POST", {"name": "Bench OpenYAM", "task": "Put the block in the bin", "arm": "openyam", "cameras": []})
        stand.modules(REAL_OPENYAM_MODULES)
        stand.rpc("motorhealth", "motor_health", _report(HEARD))
        stand.says(running=project["id"], mode="real", since_s=60)
        with Browser.launch(port=free_port()) as chrome:
            page = arrive(chrome, stand, 1440, 900)
            page.click("#hrun-open")
            page.wait_js("tulip.ready && tulip.real === 'real'", 60, "the real run to be joined")
            page.wait_js("document.querySelectorAll('#motors-rows tr').length === 7", 10, "a row per motor")
            page.pump(0.6)
            # minimised by default (its header only), the header saying all is well, no warm circle at 44-49 °C
            start = page.js("""(() => { const p = document.querySelector('.panel[data-id="motors"]'), h = p.querySelector('.ph').getBoundingClientRect();
              return {height: p.getBoundingClientRect().height, head: h.height, sub: document.getElementById('motors-sub').textContent, dot: !document.getElementById('motors-hot').hidden}; })()""")
            assert start["height"] <= start["head"] + 4 and start["sub"] == "can0 · 7 motors answer, 200 frames/s each" and not start["dot"], start
            page.click('.panel[data-id="motors"] .ph .t')   # a minimised panel opens from its header
            page.wait_js("document.querySelector('.panel[data-id=\"motors\"]').getBoundingClientRect().height > 150", 5, "the panel open")
            page.pump(0.4)
            got = page.js("""(() => {
              const rows = [...document.querySelectorAll('#motors-rows tr')].map(tr => ({motor: tr.dataset.motor, state: tr.dataset.state, fault: tr.dataset.fault || '', silent: tr.dataset.silent || '',
                cells: [...tr.children].map(td => td.textContent), heat: [...tr.children].map(td => td.dataset.heat || '')}));
              const dock = document.getElementById('dock'), panel = document.querySelector('.panel[data-id="motors"]');
              const css = getComputedStyle(panel);
              return {rows, inDock: dock.contains(panel), sub: document.getElementById('motors-sub').textContent, alert: document.getElementById('motors-sub').dataset.alert || '',
                foot: document.getElementById('motors-foot').textContent, head: [...document.querySelectorAll('#motors-table th')].map(th => th.textContent),
                width: panel.getBoundingClientRect().width, height: panel.getBoundingClientRect().height, bg: css.backgroundColor}; })()""")
            assert got["inDock"] and got["width"] > 500 and got["height"] > 150, got
            assert got["head"] == ["Motor", "State", "Position", "Velocity", "Torque", "MOS", "Rotor", "Last frame"]
            assert [r["motor"] for r in got["rows"]] == ["joint1", "joint2", "joint3", "joint4", "joint5", "joint6", "gripper"]
            j2 = got["rows"][1]
            assert j2["cells"][:7] == ["Joint 2", "enabled", "1.341 rad76.8°", "0.00 rad/s", "-6.12 N·m", "44 °C", "49 °C"], j2
            assert j2["cells"][7].endswith(" ms") and not j2["fault"] and not j2["silent"] and j2["heat"] == [""] * 8, j2
            assert got["sub"] == "can0 · 7 motors answer, 200 frames/s each" and got["alert"] == "", got["sub"]
            assert "never asked" in got["foot"] and "sends nothing" in got["foot"] and "Amber from 100 °C MOS and 80 °C rotor, red from 110 and 90" in got["foot"], got["foot"]
            assert "—" not in got["foot"] + got["sub"] + "".join(c for r in got["rows"] for c in r["cells"]), "no dashes in what it says"
            page.shot(SHOTS / "motors.png")

            # a fault, a hot motor, a warm one and a silent one, from the same heard frames with their bytes changed
            odd = dict(HEARD)
            odd[0x12] = "e" + HEARD[0x12][1:]                 # joint 2: overload (state 0xE)
            odd[0x13] = HEARD[0x13][:12] + "6d" + "5c"        # joint 3: MOS 109 (warm), rotor 92 (hot)
            odd[0x18] = HEARD[0x18][:12] + "66" + "25"        # gripper: MOS 102 (warm)
            stand.rpc("motorhealth", "motor_health", _report(odd, silent=(0x15,)))
            page.wait_js("document.querySelector('#motors-rows tr[data-motor=\"joint2\"]').dataset.fault === '1'", 5, "the fault")
            got = page.js("""(() => [...document.querySelectorAll('#motors-rows tr')].map(tr => ({state: tr.children[1].textContent, fault: tr.dataset.fault || '', silent: tr.dataset.silent || '',
                age: tr.children[7].textContent, heat: [...tr.children].map(td => td.dataset.heat || ''), stateColor: getComputedStyle(tr.children[1]).color,
                mosColor: getComputedStyle(tr.children[5]).color, rotorColor: getComputedStyle(tr.children[6]).color})))()""")
            tokens = page.js("(() => { const s = getComputedStyle(document.documentElement); const c = v => { const e = document.createElement('i'); e.style.color = s.getPropertyValue(v); document.body.appendChild(e); const r = getComputedStyle(e).color; e.remove(); return r; }; return {stop: c('--stop'), real: c('--real'), faint: c('--faint')}; })()")
            assert got[1]["state"] == "overload" and got[1]["fault"] == "1" and got[1]["stateColor"] == tokens["stop"], got[1]
            assert got[2]["heat"][5:7] == ["warm", "hot"] and got[2]["mosColor"] == tokens["real"] and got[2]["rotorColor"] == tokens["stop"], got[2]
            assert got[6]["heat"][5] == "warm" and got[6]["mosColor"] == tokens["real"], got[6]
            assert got[4]["silent"] == "1" and got[4]["age"].startswith("no answer") and got[4]["age"].endswith(" s ago"), got[4]
            sub = page.js("({text: document.getElementById('motors-sub').textContent, alert: document.getElementById('motors-sub').dataset.alert})")
            assert sub == {"text": "Joint 2: overload · Joint 5: no answer · Joint 3: hot · Gripper: warm", "alert": "fault"}, sub
            dot = page.js("(() => { const i = document.querySelector('#motors-rows tr td.st i'); const s = getComputedStyle(i); return {radius: s.borderTopLeftRadius, w: i.offsetWidth}; })()")
            assert dot == {"radius": "50%", "w": 7}, dot
            # above 60 °C (joint 3 and the gripper here): the header's yellow circle, naming them
            warm = page.js("""(() => { const i = document.getElementById('motors-hot'), s = getComputedStyle(i), root = getComputedStyle(document.documentElement);
              const e = document.createElement('i'); e.style.color = root.getPropertyValue('--warm'); document.body.appendChild(e); const want = getComputedStyle(e).color; e.remove();
              return {shown: !i.hidden, bg: s.backgroundColor, want, radius: s.borderTopLeftRadius, title: i.title, warm: tulip.motors.warm}; })()""")
            assert warm["shown"] and warm["bg"] == warm["want"] and warm["radius"] == "50%", warm
            assert warm["warm"] == ["joint3", "gripper"] and "Joint 3 (MOS 109 °C, rotor 92 °C)" in warm["title"], warm
            # just above the line, nothing amber or red yet: the circle alone
            just = dict(HEARD)
            just[0x14] = HEARD[0x14][:12] + "3d" + HEARD[0x14][14:]   # joint 4: MOS 61 °C
            stand.rpc("motorhealth", "motor_health", _report(just))
            page.wait_js("tulip.motors.warm && tulip.motors.warm.join() === 'joint4'", 5, "the circle for 61 °C")
            assert not page.js("document.getElementById('motors-hot').hidden") and page.js("document.getElementById('motors-sub').dataset.alert || ''") == ""
            stand.rpc("motorhealth", "motor_health", _report(odd, silent=(0x15,)))
            page.wait_js("tulip.motors.warm && tulip.motors.warm.join() === 'joint3,gripper'", 5, "back to the odd frames")
            page.shot(SHOTS / "motors-alerts.png")
            assert {c["module"] for c in stand.calls() if c["name"] == "motor_health"} == {"motorhealth"}
            assert not [c for c in stand.calls() if c["module"] == "motorhealth" and c["name"] != "motor_health"], "the page only reads it"
            chrome.close_tab(page.ident)

            # the same project in simulation, and on DimOS's mock connection: no listener in the run, no panel, and the
            # Panels menu does not offer it
            for mode, modules in (("sim", [{"id": "mujocosimmodule", "class": "BenchSim", "rpcs": [{"name": n} for n in ("scene_path", "scene_things", "camera_views", "sim_status")]}]),
                                  ("real", [{"id": "mockjointconnection", "class": "MockJointConnection", "rpcs": []}])):
                stand.modules([REAL_OPENYAM_MODULES[0], *modules])
                stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
                stand.says(running=project["id"], mode=mode, since_s=60)
                page = arrive(chrome, stand, 1440, 900)
                page.click("#hrun-open")
                page.wait_js("tulip.ready", 60, f"the {mode} run to be joined")
                page.pump(1.2)
                page.click("#panels-btn")
                seen = page.js("({real: tulip.real, inDock: document.getElementById('dock').contains(document.querySelector('.panel[data-id=\"motors\"]')), offered: [...document.querySelectorAll('.menu [data-panel]')].map(b => b.dataset.panel)})")
                assert seen["real"] in ("", "mock") and not seen["inDock"] and "motors" not in seen["offered"] and "view" in seen["offered"], seen
                chrome.close_tab(page.ident)
    finally:
        stand.stop()


def _modules(blueprint) -> dict:
    return {entry.module.__name__: entry for entry in blueprint.blueprints}


def test_the_listener_is_in_the_real_openyam_launch_only():
    generator = pytest.importorskip("tulipulation.generator")
    real = _modules(generator.build_real({"arm": "openyam"}, {"connection": "openyam", "can_port": "can1"}))
    assert "MotorHealth" in real and "OpenYamConnection" in real
    assert real["MotorHealth"].kwargs == {"can_port": "can1", "motors": _openyam_motors()}, "the launch's own interface"
    # never on DimOS's mock connection, in Camera only, on the B601, or in simulation
    assert "MotorHealth" not in _modules(generator.build_real({"arm": "openyam"}, {"connection": "mock"}))
    assert "MotorHealth" not in _modules(generator.build_real({"arm": "openyam"}, {"connection": "mock", "camera_only": True}))
    assert "MotorHealth" not in _modules(generator.build_real({"arm": "b601"}, {"connection": "b601_dm", "can_port": "/dev/ttyACM0"}))
    # simulation, also from a project file that still asks for real hardware from an earlier launch
    stale = {"connection": "openyam", "can_port": "can0", "confirmed_at": time.time() - generator.REAL_WINDOW_S - 5}
    simulated = _modules(generator.build({"arm": "openyam", "cameras": [], "features": {"agent": False, "recorder": False}, "id": "p", "real": stale}))
    assert "BenchSim" in simulated and "MotorHealth" not in simulated and "OpenYamConnection" not in simulated
