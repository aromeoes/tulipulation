"""The reach check: the real arm's joint zero corrections, measured from near its base to the edge of its reach, and
the pick held to the distance the arm is known to be accurate at.

The real OpenYAM reads its joints a few degrees off, and the miss grows with the reach (docs/real-hardware.md).
tools/reach_check.py measures six points with a ruler and a tape, fits corrections on two and checks them on the
others; the project keeps them (`joint_offsets`, degrees) and a run puts them in its model, so the hand and the wrist
camera are placed where they really are. A pick farther out than `pick_reach_cm` (50 cm on the OpenYAM until
measured) is refused before anything moves. Offline: no Desktop, no arm.
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "server"))

generator = pytest.importorskip("tulipulation.generator")
pin = pytest.importorskip("pinocchio")
import numpy as np  # noqa: E402
from scipy.optimize import least_squares  # noqa: E402

from tulipulation import arms, reach_limit  # noqa: E402

import api  # noqa: E402

_spec = importlib.util.spec_from_file_location("reach_check", REPO / "tools" / "reach_check.py")
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

ELBOW = {"yam_joint3": math.radians(-3.75)}   # the 2026-12-14 board views' best fit
WRIST = {"yam_joint4": math.radians(-4.9)}   # what the arm at rest suggested on 2026-12-17 (its wrist piece resting on the shoulder motor)
MIXED = {"yam_joint2": math.radians(4.04), "yam_joint3": math.radians(1.34), "yam_joint4": math.radians(-3.77)}
KIT_CAMERA = {"translation_xyz": [0.074, 0.001, -0.071], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0]}


def test_a_corrected_model_places_the_hand_at_the_reading_plus_the_correction():
    stock = rc.Arm({})
    fixed = rc.Arm({"yam_joint2": 1.5, "yam_joint3": -3.75})
    rng = np.random.default_rng(3)
    for _ in range(20):
        q = list(rng.uniform(-0.5, 1.5, 6))
        expect = stock.tcp_pose(q, {"yam_joint2": math.radians(1.5), "yam_joint3": math.radians(-3.75)})
        assert np.abs(fixed.tcp_pose(q) - expect).max() < 1e-9
    # the motors' limits stay (the readings and the commands are the motors'), as do the joint names
    real, corrected = arms.spec("openyam", real=True), arms.spec("openyam", real=True, joint_offsets_deg={"yam_joint3": -3.75})
    assert corrected.model.joint_names == real.model.joint_names
    a, b = (pin.buildModelFromXML(s.planner_model.model.load().xml) for s in (real, corrected))
    assert np.allclose(a.lowerPositionLimit, b.lowerPositionLimit) and np.allclose(a.upperPositionLimit, b.upperPositionLimit)


def test_corrections_are_for_the_real_arm_and_its_own_joints():
    with pytest.raises(ValueError, match="real arm"):
        arms.spec("openyam", joint_offsets_deg={"yam_joint3": -3.75})
    with pytest.raises(ValueError, match="no joint named"):
        arms.spec("openyam", real=True, joint_offsets_deg={"yam_joint9": 1.0})
    assert api.joint_offsets({"arm/yam_joint3": -3.7512, "yam_joint2": 0}) == {"yam_joint3": -3.751}
    assert api.joint_offsets({}) is None and api.joint_offsets(None) is None
    for bad in ({"yam_joint3": 12}, {"gripper": 1}, {"yam_joint3": "a lot"}, [1, 2]):
        with pytest.raises(api.ApiError):
            api.joint_offsets(bad)
    assert api.pick_reach_cm(55) == 55.0 and api.pick_reach_cm(None) is None
    with pytest.raises(api.ApiError):
        api.pick_reach_cm(150)


def test_a_launch_hands_the_run_its_corrections_and_reach(tmp_path, monkeypatch):
    # the run is built from what activate writes (active-project.json), not from the project file: the 2026-12-17 dry
    # run started without its corrections until activate wrote them there
    import json

    monkeypatch.setenv("TULIPULATION_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(api.CONFIG, "data_dir", tmp_path / "data")
    monkeypatch.setattr(api, "claim_launch", lambda token: None)
    (tmp_path / "data" / "projects").mkdir(parents=True)
    made = api.create_project({"name": "Reach", "arm": "openyam", "cameras": []})
    api.update_project(made["id"], {"joint_offsets": {"yam_joint3": -3.8}, "pick_reach_cm": 55})
    api.activate(made["id"], {"real": "mock"})
    active = json.loads((tmp_path / "state" / "active-project.json").read_text())
    assert active["joint_offsets"] == {"yam_joint3": -3.8} and active["pick_reach_cm"] == 55.0
    api.activate(made["id"], {})   # in simulation the arm reads its joints exactly: no corrections
    active = json.loads((tmp_path / "state" / "active-project.json").read_text())
    assert "joint_offsets" not in active and "pick_reach_cm" not in active


def _real_project(**extra):
    made = api.kit_calibration("openyam", {"type": "uvc", "mount": {"parent": "gripper", "fwd": -7, "left": 0, "up": 7.0, "tilt": 15, "pan": 0, "roll": 0}}, "fisheye", 0.0)
    camera = {"type": "uvc", "mount": {"parent": "gripper", "fwd": -7, "left": 0, "up": 7.0, "tilt": 15, "pan": 0, "roll": 0}, "calibration_real": made}
    return {"id": "reach", "name": "Reach", "arm": "openyam", "cameras": [camera], **extra}


def _pick_entry(project):
    asked = {"connection": "openyam", "can_port": "can0", "camera": "uvc", "camera_device": "/dev/video0"}
    entries = [e for e in generator.build_real(project, asked).blueprints if e.module.__name__ == "LimitedPick"]
    assert len(entries) == 1, "the real run's pick is the limited one"
    return entries[0]


def _config(entry):
    return entry.kwargs if isinstance(getattr(entry, "kwargs", None), dict) else vars(entry.config)


def test_the_real_pick_is_held_to_the_measured_reach_and_carries_the_corrections():
    stock = _config(_pick_entry(_real_project()))
    assert stock["pick_reach_m"] == pytest.approx(0.50) and stock["instance_name"] == "PickAndPlaceModule"
    measured = _config(_pick_entry(_real_project(pick_reach_cm=55, joint_offsets={"yam_joint3": -3.75})))
    assert measured["pick_reach_m"] == pytest.approx(0.55)
    # the pick plans with the corrected model: its elbow origin turned by the correction
    xml = measured["robot"].model.load().xml
    joint = xml[xml.find('name="arm/yam_joint3"'):]
    rpy = [float(v) for v in joint[joint.find('rpy="') + 5:].split('"')[0].split()]
    assert abs(abs(rpy[1]) - math.radians(3.75)) < 1e-6


class _Scene:
    def __init__(self, x, y):
        self.where = type("V", (), {"x": x, "y": y, "z": 0.02})()

    def get_position(self, object_id):
        return self.where


def _limited(x, y, reach=0.5):
    pick = object.__new__(reach_limit.LimitedPick)
    pick.config = reach_limit.LimitedPickConfig(pick_reach_m=reach)
    pick._scene = _Scene(x, y)
    pick._holding_object = False
    return pick


def test_a_pick_beyond_the_reach_is_refused_before_anything_moves(monkeypatch):
    started = []
    monkeypatch.setattr(reach_limit.PickAndPlaceModule.pick_object, "__wrapped__", lambda self, *a, **k: started.append(a) or "picked", raising=False)
    said = reach_limit.LimitedPick.pick_object.__wrapped__(_limited(0.69, -0.02), "96e2a504")
    assert "69 cm from the arm's base" in str(said) and "50 cm" in str(said) and not started
    assert reach_limit.LimitedPick.pick_object.__wrapped__(_limited(0.40, 0.1), "near") == "picked" and started
    assert reach_limit.beyond_reach((0.69, 0.0), None) is None


# ───────── the method, on readings made from a known error ─────────


def _hold(arm, x, y):
    """Joint readings that put the finger ends HOVER above (x, y), in the first of the tool's holds the arm reaches
    (straight down near the base; tipped out at 55 cm), as the planner would."""
    for _, turn in rc.hand_orientations(x, y):
        want = np.array(rc.tcp_for((x, y, rc.HOVER), turn))
        approach = np.array(rc.rotate(turn, (0.0, 0.0, 1.0)))

        def res(q, want=want, approach=approach):
            t = arm.tcp_pose(list(q))
            return np.r_[(t[:3, 3] - want) * 10, np.cross(t[:3, 2], approach)]

        lo = [arm.model.lowerPositionLimit[arm.idx[f"yam_joint{k}"]] for k in range(1, 7)]
        hi = [arm.model.upperPositionLimit[arm.idx[f"yam_joint{k}"]] for k in range(1, 7)]
        seeds = ([0, 1.2, 1.0, -0.6, 0, 0], [0, 0.7, 1.3, -1.4, 0, 0], [0, 1.6, 0.6, -0.2, 0, 0], [0, 1.9, 0.4, 0.3, 0, 0])
        best = min((least_squares(res, np.clip(s, lo, hi), bounds=(lo, hi)) for s in seeds), key=lambda f: f.cost)
        if best.cost < 1e-8:
            return list(best.x)
    raise AssertionError(f"no hold reaches ({x}, {y})")


def _session(truth, constant_mm=1.5, tape_turn_deg=0.0):
    """The records a session would leave if the arm's true joints were the readings plus `truth`, read on a tape whose
    line is turned `tape_turn_deg` from the arm's straight ahead."""
    arm = rc.Arm({})
    rng = np.random.default_rng(7)
    setup = {"kind": "setup", "base_front_mm": 35.0, "object_mm": 40.0, "object": "small box"}
    entries = [setup]
    c, s = math.cos(math.radians(tape_turn_deg)), math.sin(math.radians(tape_turn_deg))
    for name, (x, y) in rc.POINTS.items():
        q = _hold(arm, x, y)
        believed_tcp = arm.tcp_pose(q)[:3, 3]
        true_end = arm.finger_end(q, truth)
        on_tape = (c * true_end[0] + s * true_end[1], -s * true_end[0] + c * true_end[1])
        entries.append({"kind": "go", "point": name, "target": [x, y, rc.HOVER], "q": q, "tip": {"position": list(believed_tcp)}, "offsets": {}})
        noise = rng.uniform(-0.5, 0.5, 3)
        entries.append({"kind": "measure", "point": name, "gap_mm": true_end[2] * 1000 + constant_mm + noise[0],
                        "fwd_mm": on_tape[0] * 1000 - 35.0 + noise[1], "side_mm": on_tape[1] * 1000 + noise[2]})
    return arm, setup, entries


def test_a_tape_turned_from_the_arm_is_not_taken_for_an_arm_error():
    # 2026-12-17: 9 mm left at 25 cm, 13 at 35: the tape's line about 2 degrees off the arm's straight ahead. The fit
    # takes it out (a pick does not feel it: the wrist camera turns with the arm) and finds the joint error under it
    arm, setup, entries = _session(ELBOW, tape_turn_deg=-2.1)
    rows = _rows(arm, setup, entries)
    assert rows["P55"]["left_mm"] > 15   # as measured, it grows with the reach
    got = rc.evaluate(arm, rows, ["P25", "P45"], rc.MODELS["elbow"])
    assert got["turn_deg"] == pytest.approx(-2.1, abs=0.3)
    assert math.degrees(got["delta"]["yam_joint3"]) == pytest.approx(-3.75, abs=0.3)
    assert rc.worst(got["after"], [n for n in rows if n not in ("P25", "P45")]) < 0.6


def test_corrections_stay_within_the_limit_when_two_points_cannot_tell_three_joints_apart():
    arm, setup, entries = _session(MIXED)
    rows = _rows(arm, setup, entries)
    got = rc.evaluate(arm, rows, ["P25", "P35"], rc.MODELS["shoulder+elbow+wrist"])
    assert all(abs(math.degrees(v)) <= rc.LIMIT_DEG + 1e-6 for v in got["delta"].values())


def _rows(arm, setup, entries):
    return {n: rc.observed(arm, setup, got) for n, got in sorted(rc.points_of(entries, {}).items(), key=lambda kv: math.hypot(*rc.POINTS[kv[0]]))}


def test_an_elbow_error_is_found_on_two_points_and_holds_on_the_four_it_did_not_see():
    arm, setup, entries = _session(ELBOW)
    rows = _rows(arm, setup, entries)
    assert all(r["model_off_mm"] < 0.01 for r in rows.values())
    # uncorrected, the finger ends are lower than the arm believes, more so farther out
    assert rows["P25"]["up_mm"] < -5 and rows["P55"]["up_mm"] < rows["P25"]["up_mm"]
    got = rc.evaluate(arm, rows, ["P25", "P45"], rc.MODELS["elbow"])
    assert math.degrees(got["delta"]["yam_joint3"]) == pytest.approx(-3.75, abs=0.2)
    assert got["constant_mm"] == pytest.approx(1.5, abs=1.0)
    held = [n for n in rows if n not in ("P25", "P45")]
    assert rc.worst(got["after"], held) < 0.6


def test_a_correction_of_the_wrong_joints_is_caught_where_it_was_not_fitted():
    # the error the 2026-12-14 views could not tell from the elbow's: shoulder, elbow and wrist together
    arm, setup, entries = _session(MIXED, constant_mm=0.0)
    rows = _rows(arm, setup, entries)
    held = [n for n in rows if n not in ("P25", "P45")]
    elbow = rc.evaluate(arm, rows, ["P25", "P45"], rc.MODELS["elbow"])
    full = rc.evaluate(arm, rows, ["P25", "P45"], rc.MODELS["shoulder+elbow+wrist"])
    # fitted on 25 and 45 cm, the elbow alone looks fine there and fails farther out (18 mm low at 55 cm): the points
    # the fit did not see are what catch it; the right joints pass on them
    assert rc.worst(elbow["after"], held) > 2.0 and rc.worst(full["after"], held) < 0.6
    assert elbow["after"]["P55"]["up_mm"] < -10


def test_a_wrist_error_is_told_from_an_elbow_error():
    arm, setup, entries = _session(WRIST)
    rows = _rows(arm, setup, entries)
    held = [n for n in rows if n not in ("P25", "P45")]
    wrist = rc.evaluate(arm, rows, ["P25", "P45"], rc.MODELS["wrist"])
    elbow = rc.evaluate(arm, rows, ["P25", "P45"], rc.MODELS["elbow"])
    assert math.degrees(wrist["delta"]["yam_joint4"]) == pytest.approx(-4.9, abs=0.3)
    assert rc.worst(wrist["after"], held) < 0.6 and rc.worst(elbow["after"], held) > 1.0


def test_each_point_left_out_tells_the_right_joints_from_the_wrong():
    # with three or more points the report judges a correction on each point left out of its fit (2026-12-17)
    arm, setup, entries = _session(MIXED, constant_mm=0.0)
    rows = _rows(arm, setup, entries)
    rows = {n: rows[n] for n in ("P25", "P35", "P45", "P55")}
    right = rc.left_out(arm, rows, rc.MODELS["shoulder+elbow+wrist"])
    wrong = rc.left_out(arm, rows, rc.MODELS["elbow"])
    assert max(abs(a["up_mm"]) for a in right.values()) < 3
    assert max(abs(a["up_mm"]) for a in wrong.values()) > 10


def test_the_camera_agrees_with_the_fitted_correction():
    arm, setup, entries = _session(ELBOW, constant_mm=0.0)
    rows = _rows(arm, setup, entries)
    got = rc.evaluate(arm, rows, ["P25", "P45"], rc.MODELS["elbow"])
    rest = [0.0, 0.0, 0.02, 0.0, 0.0, 0.0]
    for name in ("P35", "P55"):
        row = {**rows[name], "scan_q": rest, "camera": KIT_CAMERA, "plane_z": 0.02}
        seen = rc.seen_predicted(arm, row, ELBOW, setup["object_mm"])
        assert seen is not None
        plain = rc.seen_predicted(arm, row, {}, setup["object_mm"])
        fitted = rc.seen_predicted(arm, row, got["delta"], setup["object_mm"])
        # with no correction the app's own view of the arm misplaces the object; the fitted correction explains it
        assert np.linalg.norm(seen - plain) > 0.01 and np.linalg.norm(seen - fitted) < 0.005
