#!/usr/bin/env python3
"""The reach check: how accurately the real arm reaches and sees, from near its base to the edge of its reach.

Why: the real OpenYAM reads its joints a few degrees off, and the miss that makes grows with how far the arm reaches
and how shallowly its wrist camera looks (docs/real-hardware.md: a pick at 69 cm dragged on the table on 2026-12-15).
A correction fitted at one distance can be right there and wrong farther out, so this measures six points from 25 to
55 cm, fits per-joint zero corrections on some of them, and checks the corrections on the others, which the fit
never saw. Only corrections that hold at every point, the farthest included, are worth applying.

At each point the arm holds its closed fingers 8 cm above the table. A person measures the gap under the finger ends
with a ruler, centres the test object under them, and reads where it is with a tape measure. Then the arm goes back
to its folded rest, where the agent scans from, and looks for the object: where the app sees it, against where the
fingers were, is what a pick there would miss by.

A person stands at the arm for all of it. Every step that moves the real arm takes --person-at-arm.

  reach_check.py setup [--base-front-mm 35] [--object-mm 40] [--object "small box"]    once, before the points
  reach_check.py points                       the points, what to lay on the table, and whether the planner reaches each
  reach_check.py go P45 --person-at-arm       gripper closed, finger ends to 8 cm above the point (from above)
  reach_check.py measure P45 --gap 61 --fwd 372 [--side -4]    the person's readings, in mm (below)
  reach_check.py scan P45 --person-at-arm     straight up, the folded rest, then look for the test object
  reach_check.py home --person-at-arm         straight up, then the folded rest
  reach_check.py report [--fit P25,P45]       the errors per point; corrections fitted on --fit, checked on the rest
  reach_check.py apply [--model elbow]        the corrections fitted on every point, and the reach that passed, into
                                              the project (it takes effect at the next start: Home, then Restart)

The readings: --gap, from the table up to the lowest point of the finger ends; --fwd, the object's centre straight
out from the front face of the arm's base (along a tape laid from the middle of that face, square to it); --side,
the centre's distance from that tape, left of it positive (left as seen from behind the arm, looking where it points).

Records: one JSON line each, in <state dir>/tulipulation/reach-check/<project>-<YYYYMMDD>.jsonl (--file to choose).
The report and apply need DimOS's Python (pinocchio) and this repo's src on PYTHONPATH; the other steps only talk to
the app through Desktop (TULIP_DESKTOP, default http://127.0.0.1:5575).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import time
import urllib.error
import urllib.request

BASE = os.environ.get("TULIP_DESKTOP", "http://127.0.0.1:5575")
APP = "apps/tulipulation/api/"
GW = "gateways/dimos/active/"

#: The points: (forward, left) of the joint 1 axis, in metres. Straight ahead every 10 cm out to 55 cm, and 45 cm out
#: turned 30 degrees each way (the error turned with joint 1 on 2026-12-14).
POINTS = {
    "P25": (0.25, 0.0),
    "P35": (0.35, 0.0),
    "P45": (0.45, 0.0),
    "P55": (0.55, 0.0),
    "L45": (round(0.45 * math.cos(math.radians(30)), 4), round(0.45 * math.sin(math.radians(30)), 4)),
    "R45": (round(0.45 * math.cos(math.radians(30)), 4), -round(0.45 * math.sin(math.radians(30)), 4)),
}
#: How high (m) the finger ends hold above the table: room for the test object under them with the arm's error.
HOVER = 0.08
#: How far up (m) the arm comes before it moves across, and lifts before it leaves.
CLEAR = 0.10
#: From the tcp (the grasp point between the pads) to the closed finger ends, along the approach (m):
#: arms.OPENYAM_AIM["fingertip_reach"].
FINGER = 0.021
#: The joint 1 axis to the front face of the base (mm): DimOS's OpenYAM base mesh is 7 cm deep. `setup` can change it.
BASE_FRONT_MM = 35.0
#: The planner's speed for these moves (a fraction of the arm's own), at most.
SPEED = 0.3
#: Pass marks after the correction: the finger ends' height (mm) and the miss across the table (mm).
PASS_HEIGHT_MM = 5.0
PASS_PLANE_MM = 10.0
#: The corrections tried: which joints each one turns ("elbow" is the 2026-12-14 board views' best fit).
# fewest joints first (the report recommends the fewest that do about as well as the best). The wrist: on 2026-12-17
# the arm at rest had its wrist piece resting on the shoulder motor, 4.9 mm apart in the model, and its fingers 1.5 cm
# lower than the model said; both fit the wrist 4.9 degrees off with the rest right, as well as other mixes
MODELS = {
    "elbow": ["yam_joint3"],
    "wrist": ["yam_joint4"],
    "shoulder+elbow": ["yam_joint2", "yam_joint3"],
    "elbow+wrist": ["yam_joint3", "yam_joint4"],
    "shoulder+elbow+wrist": ["yam_joint2", "yam_joint3", "yam_joint4"],
}


# ───────── talking to the app ─────────


def call(method: str, path: str, body: object = None, timeout: float = 120.0) -> object:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"{BASE}/{path.lstrip('/')}", data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{method} {path}: HTTP {error.code} {error.read().decode()[:300]}") from None
    except urllib.error.URLError as error:
        raise SystemExit(f"Desktop is not answering at {BASE}: {error.reason}") from None
    try:
        return json.loads(text)
    except ValueError:
        return text


_modules: dict[str, str] = {}


def module(role: str) -> str:
    """The running module that plays `role`, found by its RPCs as the page finds it (app.js)."""
    if not _modules:
        for m in call("GET", GW + "modules").get("modules", []):  # type: ignore[union-attr]
            names = {r.get("name") for r in m.get("rpcs") or []}
            if "plan_to_joints" in names:
                _modules["planner"] = m["id"]
            if "go_home" in names and "move_to_joints" in names:
                _modules["skills"] = m["id"]
            if "motor_health" in names:
                _modules["motors"] = m["id"]
            if "get_detected_objects" in names:
                _modules["scene"] = m["id"]
            if "table_depth_status" in names:
                _modules["table"] = m["id"]
    if role not in _modules:
        raise SystemExit(f"the running project has no {role} module")
    return _modules[role]


def rpc(role: str, name: str, *args: object, timeout: float = 120.0) -> object:
    out = call("POST", f"{GW}modules/{module(role)}/rpcs/{name}", {"args": list(args), "kwargs": {}}, timeout=timeout)
    if isinstance(out, dict) and out.get("ok") is False:
        raise SystemExit(f"{name}: {out.get('error') or 'failed'}")
    return out.get("result") if isinstance(out, dict) and "result" in out else out


def the_project() -> dict:
    """The project to report on: the running one, else the last one opened (the readings need no arm: on 2026-12-17
    the fit was made after the arm was switched off)."""
    run = call("GET", APP + "run")
    if isinstance(run, dict) and run.get("running"):
        return the_run(False, False)
    active = call("GET", APP + "active")
    if not isinstance(active, dict) or not active.get("id"):
        raise SystemExit("no project was opened yet")
    return {"id": active["id"], "name": active.get("name"), "mode": "off", "run_id": None}


def the_run(moving: bool, person: bool) -> dict:
    """The running project: what it is, and whether this step may move its arm."""
    run = call("GET", APP + "run")
    if not isinstance(run, dict) or not run.get("running"):
        raise SystemExit("no project runs: start the project on the real arm from the page first")
    active = call("GET", APP + "active")
    if not isinstance(active, dict) or not active.get("id"):
        raise SystemExit("the app does not say which project runs")
    connection = (active.get("real") or {}).get("connection")
    mode = "real" if connection and connection != "mock" else "mock" if connection == "mock" else "sim"
    if active.get("arm") != "openyam":
        raise SystemExit(f"the reach check is for the OpenYAM; this project's arm is {active.get('arm')}")
    if moving and mode == "real" and not person:
        raise SystemExit("this step moves the real arm: run it with --person-at-arm, with a person at the arm")
    return {"id": active["id"], "name": active.get("name"), "mode": mode, "run_id": run.get("run_id")}


def project(project_id: str) -> dict:
    return call("GET", f"{APP}projects/{project_id}")  # type: ignore[return-value]


def stale_run() -> None:
    """Refuse when the project's corrections were written after its run started: the run still has the old ones,
    and readings taken now would be filed under the new."""
    active = call("GET", APP + "active")
    stored = project(active["id"])  # type: ignore[index]
    written = (stored.get("reach_check") or {}).get("measured_at")
    started = (call("GET", GW.rstrip("/")) or {}).get("startedAt")  # type: ignore[union-attr]
    if written and started and dt.datetime.fromisoformat(written).timestamp() > dt.datetime.fromisoformat(started).timestamp():
        raise SystemExit(f"the corrections were written ({written}) after this run started ({started}): send the arm Home, "
                         "press Restart, then measure again")


# ───────── records ─────────


def records_file(args: argparse.Namespace, project_id: str) -> Path:
    if args.file:
        return Path(args.file).expanduser()
    state = Path(os.environ.get("XDG_STATE_HOME") or "~/.local/state").expanduser()
    return state / "tulipulation" / "reach-check" / f"{project_id}-{dt.date.today():%Y%m%d}.jsonl"


def record(path: Path, kind: str, **fields: object) -> dict:
    entry = {"kind": kind, "at": dt.datetime.now().isoformat(timespec="seconds"), **fields}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps(entry) + "\n")
    return entry


def read_records(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"no records yet in {path}")
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


# ───────── poses and moves ─────────


def quat_mul(a: tuple, b: tuple) -> tuple:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def axis_quat(axis: str, angle: float) -> tuple:
    s, c = math.sin(angle / 2), math.cos(angle / 2)
    return {"x": (s, 0.0, 0.0, c), "y": (0.0, s, 0.0, c), "z": (0.0, 0.0, s, c)}[axis]


def rotate(q: tuple, v: tuple) -> tuple:
    x, y, z, w = q
    vx, vy, vz = v
    # v + 2w(u x v) + 2u x (u x v), u = (x, y, z)
    cx, cy, cz = y * vz - z * vy, z * vx - x * vz, x * vy - y * vx
    return (vx + 2 * (w * cx + y * cz - z * cy), vy + 2 * (w * cy + z * cx - x * cz), vz + 2 * (w * cz + x * cy - y * cx))


def hand_orientations(x: float, y: float) -> list[tuple[str, tuple]]:
    """Ways to hold the closed fingers over (x, y), most natural first: pointing straight down, the jaws across the
    reach, the camera beyond the fingers or before them; then tipped out 15 and 30 degrees, for the far points."""
    heading = math.atan2(y, x)
    out = []
    for tilt in (0, 15, 30):
        for side, flip in (("camera out", axis_quat("x", math.pi)), ("camera in", axis_quat("y", math.pi))):
            q = quat_mul(axis_quat("z", heading), quat_mul(axis_quat("y", -math.radians(tilt)), flip))
            out.append((f"{side}, {tilt} deg out" if tilt else f"{side}, straight down", q))
    return out


def tcp_for(end: tuple, q: tuple) -> list[float]:
    """The tcp position that puts the finger ends at `end` with the hand turned `q` (the tcp's z is the approach)."""
    ax, ay, az = rotate(q, (0.0, 0.0, 1.0))
    return [end[0] - FINGER * ax, end[1] - FINGER * ay, end[2] - FINGER * az]


def pose(end: tuple, q: tuple) -> dict:
    return {"position": tcp_for(end, q), "orientation": list(q)}


def wait_still(target: list[float], seconds: float = 60.0) -> dict:
    """Until the planner is not executing and the arm has stopped near the plan's last joints (calibrate.js
    waitJoints: a real arm settles a few hundredths of a radian off its command under gravity)."""
    t0, last = time.time(), None
    while True:
        status = rpc("planner", "door_status")
        q = status["joints"]["position"]
        off = max(abs(a - b) for a, b in zip(q, target))
        still = last is not None and max(abs(a - b) for a, b in zip(q, last)) < 0.002
        if status.get("state") != "EXECUTING" and (off < 0.02 or (still and off < 0.15)):
            return status
        if time.time() - t0 > seconds:
            rpc("planner", "door_cancel")
            raise SystemExit("the arm did not arrive in time: stopped")
        last = q
        time.sleep(0.3)


def move(plan: str, target: object, what: str) -> dict:
    if plan == "cartesian":
        said = rpc("planner", "door_plan_pose", target, "cartesian")
    elif plan == "joint-pose":
        said = rpc("planner", "door_plan_pose", target, "joint")
    else:
        said = rpc("planner", "door_plan_joints", target)
    if not said or not said.get("ok"):  # type: ignore[union-attr]
        raise SystemExit(f"no plan {what}: {(said or {}).get('message')}")  # type: ignore[union-attr]
    path = said.get("path") or []  # type: ignore[union-attr]
    if not path:
        raise SystemExit(f"the plan {what} has no path")
    done = rpc("planner", "door_execute")
    if not done or not done.get("ok"):  # type: ignore[union-attr]
        raise SystemExit(f"the move {what} was not accepted: {(done or {}).get('message')}")  # type: ignore[union-attr]
    return wait_still(path[-1])


class slow:
    """The planner at most at SPEED while the check moves the arm; the person's speed again after."""

    def __enter__(self) -> None:
        self.before = float(rpc("planner", "door_status").get("speed") or 1.0)  # type: ignore[union-attr]
        rpc("planner", "door_set_speed", min(self.before, SPEED))

    def __exit__(self, *_: object) -> None:
        rpc("planner", "door_set_speed", self.before)


def lift() -> None:
    """Straight up by CLEAR when the hand is low (held over a point), so it leaves the test object behind untouched."""
    status = rpc("planner", "door_status")
    tip = status.get("tip")  # type: ignore[union-attr]
    if not tip or tip["position"][2] > 0.15:   # the folded rest's tcp is about 19 cm up; a hold's about 10
        return
    up = {"position": [tip["position"][0], tip["position"][1], tip["position"][2] + CLEAR], "orientation": tip["orientation"]}
    move("cartesian", up, "straight up")


def rest() -> dict:
    home = (rpc("planner", "door_status").get("presets") or {}).get("home")  # type: ignore[union-attr]
    if not home:
        raise SystemExit("the planner has no Home pose")
    return move("joints", home["position"], "to the folded rest (Home)")


# ───────── steps ─────────


def cmd_setup(args: argparse.Namespace) -> None:
    run = the_run(False, False)
    path = records_file(args, run["id"])
    record(path, "setup", project=run["id"], base_front_mm=args.base_front_mm, object_mm=args.object_mm, object=args.object)
    print(f"Recorded in {path}: the base's front face {args.base_front_mm:.0f} mm ahead of joint 1, the test object a "
          f"{args.object} {args.object_mm:.0f} mm tall.")


def setup_of(entries: list[dict]) -> dict:
    found = [e for e in entries if e["kind"] == "setup"]
    return found[-1] if found else {"base_front_mm": BASE_FRONT_MM, "object_mm": 40.0, "object": "small box"}


#: Where the inverse kinematics starts for every hold: the arm's ready pose (arms.py `ready_joints`), turned towards
#: the point. From the arm's present pose instead, the same point came out held another way after another point
#: (dry run, 2026-12-17), and the readings before and after a correction should be taken in the same posture.
READY = [0.0, 0.75, 1.10, -0.90, 0.0, 0.0]


def hold_for(x: float, y: float) -> tuple[str, tuple, list[float]] | None:
    """The first of the hand's ways over (x, y) that the planner reaches both above and down at the point: its name,
    its turn, and the joints above the point. The same answer whatever pose the arm is in now."""
    seed = [math.atan2(y, x), *READY[1:]]
    for label, q in hand_orientations(x, y):
        above = rpc("planner", "door_evaluate_pose", pose((x, y, HOVER + CLEAR), q), seed)
        if not above.get("feasible") or not above.get("joints"):  # type: ignore[union-attr]
            continue
        joints = above["joints"]["position"]  # type: ignore[index]
        low = rpc("planner", "door_evaluate_pose", pose((x, y, HOVER), q), joints)
        if low.get("feasible"):  # type: ignore[union-attr]
            return label, q, joints
    return None


def cmd_points(args: argparse.Namespace) -> None:
    the_run(False, False)
    print("On the table: a tape measure from the middle of the base's front face, square to it, out to 60 cm.")
    print(f"Each point: the closed finger ends {HOVER * 100:.0f} cm above it. Whether the planner reaches it (no motion):")
    for name, (x, y) in POINTS.items():
        found = hold_for(x, y)
        reach = math.hypot(x, y) * 100
        where = f"{(x * 1000 - BASE_FRONT_MM) / 10:.1f} cm along the tape, {y * 100:+.1f} cm to the side"
        print(f"  {name}: {reach:.0f} cm from the axis ({where}): {'reached, ' + found[0] if found else 'NOT reached'}")


HOT_ROTOR_C, HOT_MOS_C = 60, 70


def cool_enough() -> None:
    """Refuse to hold the arm out while a motor is warm or faulted. On 2026-12-17, after about an hour of holds out to
    55 cm, joint 2 (the shoulder, which carries the arm) stopped on rotor overtemperature about two minutes into the
    hold at 55 cm and the arm dropped onto the table. Only on a run with the motors panel (the real OpenYAM)."""
    try:
        module("motors")
    except SystemExit:
        return
    motors = rpc("motors", "motor_health")
    motors = motors.get("motors") if isinstance(motors, dict) else motors
    hot = []
    for i, m in enumerate(motors or [], start=1):
        if m.get("fault") or (m.get("rotor_c") or 0) >= HOT_ROTOR_C or (m.get("mos_c") or 0) >= HOT_MOS_C:
            hot.append(f"motor {i}: {m.get('state_text')}, rotor {m.get('rotor_c')} C, MOS {m.get('mos_c')} C")
    if hot:
        raise SystemExit("not holding the arm out now (" + "; ".join(hot) + f"): send it Home and let it cool below {HOT_ROTOR_C} C"
                         " (a fault needs the project restarted)")


def cmd_go(args: argparse.Namespace) -> None:
    run = the_run(True, args.person_at_arm)
    name = args.point.upper()
    if name not in POINTS:
        raise SystemExit(f"no point {name}: {', '.join(POINTS)}")
    x, y = POINTS[name]
    chosen = hold_for(x, y)
    if chosen is None:
        raise SystemExit(f"the planner reaches no hold of the fingers over {name}")
    label, q, above = chosen
    stale_run()
    cool_enough()
    print(f"{name} ({run['mode']} arm): closing the gripper, then above the point and down to {HOVER * 100:.0f} cm ({label}).")
    rpc("skills", "close_gripper", timeout=30)
    with slow():
        lift()
        move("joints", above, f"above {name}")
        move("cartesian", pose((x, y, HOVER), q), f"down over {name}")
    time.sleep(1.5)
    status = rpc("planner", "door_status")
    stored = project(run["id"])
    entry = record(records_file(args, run["id"]), "go", project=run["id"], run_id=run["run_id"], mode=run["mode"], point=name,
                   target=[x, y, HOVER], hold=label, orientation=list(q), q=status["joints"]["position"], tip=status.get("tip"),  # type: ignore[index]
                   offsets=stored.get("joint_offsets") or {})
    print(f"Holding. Now:\n  1. the gap from the table up to the lowest point of the finger ends (ruler, mm)\n"
          f"  2. centre the test object under the finger ends, without touching them\n"
          f"  3. read its centre on the tape (mm from the base's front face) and its distance to the side of the tape (mm, left +)\n"
          f"then: reach_check.py measure {name} --gap <mm> --fwd <mm> --side <mm>")
    if entry["mode"] != "real":
        print("(not the real arm: the readings would measure nothing)")


def cmd_measure(args: argparse.Namespace) -> None:
    run = the_run(False, False)
    name = args.point.upper()
    if name not in POINTS:
        raise SystemExit(f"no point {name}: {', '.join(POINTS)}")
    if not 0 <= args.gap <= 250 or not 100 <= args.fwd <= 700 or (args.side is not None and abs(args.side) > 400):
        raise SystemExit("those readings are not where the point is: --gap 0..250, --fwd 100..700, --side -400..400 (mm)")
    # the joints as the person reads the tape, not only as the arm arrived: a warm shoulder sinks while it holds
    # (2026-12-17, P55), and the readings then belong to where the arm is now
    q_now = None
    try:
        q_now = rpc("planner", "door_status")["joints"]["position"]  # type: ignore[index]
    except (SystemExit, KeyError, TypeError):
        pass
    arrived = next((e.get("q") for e in reversed(read_records(records_file(args, run["id"]))) if e["kind"] == "go" and e["point"] == name), None)
    record(records_file(args, run["id"]), "measure", project=run["id"], point=name, gap_mm=args.gap, fwd_mm=args.fwd, side_mm=args.side, q=q_now)
    print(f"{name}: gap {args.gap:.0f} mm (asked {HOVER * 1000:.0f}), object at {args.fwd:.0f} mm along the tape"
          + (f", {args.side:+.0f} mm to the side." if args.side is not None else "."))
    if q_now and arrived:
        moved = max(abs(a - b) for a, b in zip(q_now, arrived))
        if moved > math.radians(0.3):
            print(f"(the arm moved {math.degrees(moved):.1f} deg at a joint since it arrived: the readings go with where it is now; "
                  "check the motors' temperatures before the next point)")
    print(f"next: reach_check.py scan {name} --person-at-arm (the object stays where it is)")


def cmd_scan(args: argparse.Namespace) -> None:
    run = the_run(True, args.person_at_arm)
    name = args.point.upper()
    path = records_file(args, run["id"])
    entries = read_records(path) if path.exists() else []
    look = setup_of(entries)["object"]
    if not _has("scene"):
        raise SystemExit("this run does not see (no calibrated wrist camera in it): nothing moved. `home` takes the arm back.")
    with slow():
        lift()
        rest()
    time.sleep(2.0)   # a picture taken at rest
    status = rpc("planner", "door_status")
    said = rpc("scene", "scan_objects", [look], timeout=90)
    objects = rpc("scene", "get_detected_objects") or []
    table = rpc("table", "table_depth_status") if _has("table") else None
    stored = project(run["id"])
    camera = ((stored.get("cameras") or [{}])[0] or {}).get("calibration_real") or {}
    record(path, "scan", project=run["id"], run_id=run["run_id"], mode=run["mode"], point=name, prompt=look,
           q=status["joints"]["position"], said=said, objects=objects, table=table,  # type: ignore[index]
           camera={k: camera.get(k) for k in ("translation_xyz", "rotation_xyzw", "parent", "source")},
           offsets=stored.get("joint_offsets") or {})
    seen = [o for o in objects if o.get("position")]  # type: ignore[union-attr]
    if not seen:
        print(f"{name}: the {look} was not seen from the folded rest. Take it away before the next point.")
        return
    go = [e for e in entries if e["kind"] == "go" and e["point"] == name]
    if go:
        x, y = go[-1]["target"][:2]
        best = min(seen, key=lambda o: math.hypot(o["position"][0] - x, o["position"][1] - y))
        dx, dy = best["position"][0] - x, best["position"][1] - y
        print(f"{name}: the {look} seen at {math.hypot(*best['position'][:2]) * 100:.1f} cm from the axis; where the fingers were "
              f"asked to be is {math.hypot(x, y) * 100:.1f} cm: a pick there would miss by {math.hypot(dx, dy) * 100:.1f} cm.")
    else:
        print(f"{name}: seen {[(o['name'], o['position']) for o in seen]}")
    print("Take the object away before the next point.")


def _has(role: str) -> bool:
    try:
        module(role)
        return True
    except SystemExit:
        return False


def cmd_home(args: argparse.Namespace) -> None:
    the_run(True, args.person_at_arm)
    with slow():
        lift()
        rest()
    print("At the folded rest.")


# ───────── the fit (DimOS's Python) ─────────


class Arm:
    """The real OpenYAM's model as a run with `offsets_deg` builds it (arms.py), for forward kinematics."""

    def __init__(self, offsets_deg: dict[str, float]) -> None:
        import numpy as np
        import pinocchio as pin

        from tulipulation import arms

        spec = arms.spec("openyam", real=True, joint_offsets_deg=offsets_deg or None)
        self.np, self.pin = np, pin
        self.model = pin.buildModelFromXML(spec.model.model.load().xml)
        self.data = self.model.createData()
        self.tcp = self.model.getFrameId("tcp")
        self.idx = {f"yam_joint{k}": self.model.joints[self.model.getJointId(f"arm/yam_joint{k}")].idx_q for k in range(1, 7)}
        base = spec.model.base_pose.position
        self.base = np.array([float(base.x), float(base.y), float(base.z)])

    def tcp_pose(self, q: list[float], delta: dict[str, float] | None = None):
        np, pin = self.np, self.pin
        full = pin.neutral(self.model)
        for k, value in enumerate(q[:6]):
            full[self.idx[f"yam_joint{k + 1}"]] = value
        for name, value in (delta or {}).items():
            full[self.idx[name]] += value
        pin.framesForwardKinematics(self.model, self.data, full)
        out = np.array(self.data.oMf[self.tcp].homogeneous)
        out[:3, 3] += self.base
        return out

    def finger_end(self, q: list[float], delta: dict[str, float] | None = None):
        t = self.tcp_pose(q, delta)
        return t[:3, 3] + FINGER * t[:3, 2]


def points_of(entries: list[dict], offsets: dict) -> dict[str, dict]:
    """Per point, its last hold, the readings after it and the scan after it, taken with these offsets in effect."""
    out: dict[str, dict] = {}
    for e in entries:
        if e["kind"] == "go" and (e.get("offsets") or {}) == offsets:
            out[e["point"]] = {"go": e}
        elif e["kind"] in ("measure", "scan") and e["point"] in out:
            out[e["point"]][e["kind"]] = e
    return {name: got for name, got in out.items() if "measure" in got}


def observed(arm: Arm, setup: dict, got: dict) -> dict:
    """What the readings say at one point, in the arm's own directions: along the reach (out), across it (left), up."""
    np = arm.np
    m = got["measure"]
    q = m.get("q") or got["go"]["q"]   # where the arm was as the tape was read (older records: as it arrived)
    believed = arm.finger_end(q)
    true_xy = np.array([(setup["base_front_mm"] + m["fwd_mm"]) / 1000.0, (m["side_mm"] if m.get("side_mm") is not None else believed[1] * 1000) / 1000.0])
    heading = math.atan2(believed[1], believed[0])
    out_dir, left_dir = np.array([math.cos(heading), math.sin(heading)]), np.array([-math.sin(heading), math.cos(heading)])
    err_xy = true_xy - believed[:2]
    tip = (got["go"].get("tip") or {}).get("position")
    row = {
        # this model against the planner's own word for where the tcp was: they agree unless the run had other corrections
        "model_off_mm": None if not tip else float(np.linalg.norm(arm.tcp_pose(got["go"]["q"])[:3, 3] - np.array(tip))) * 1000,
        "reach_m": float(np.hypot(*believed[:2])),
        "up_mm": (m["gap_mm"] / 1000.0 - believed[2]) * 1000,
        "out_mm": float(err_xy @ out_dir) * 1000,
        "left_mm": float(err_xy @ left_dir) * 1000 if m.get("side_mm") is not None else None,
        "believed": believed, "true_xy": true_xy, "out_dir": out_dir, "left_dir": left_dir, "q": q,
    }
    scan = got.get("scan")
    seen = [o for o in (scan or {}).get("objects") or [] if o.get("position")]
    if seen:
        best = min(seen, key=lambda o: math.hypot(o["position"][0] - believed[0], o["position"][1] - believed[1]))
        miss = np.array(best["position"][:2]) - believed[:2]
        row.update(seen=np.array(best["position"][:3]), scan_q=scan["q"], plane_z=((scan.get("table") or {}).get("plane_z")),
                   camera=scan.get("camera") or {}, miss_out_mm=float(miss @ out_dir) * 1000, miss_left_mm=float(miss @ left_dir) * 1000,
                   seeing_mm=float(np.linalg.norm(np.array(best["position"][:2]) - true_xy)) * 1000)
    return row


def predicted(arm: Arm, row: dict, delta: dict[str, float]) -> tuple[float, float, float]:
    """The reach error (up, out, left, mm) that zero corrections `delta` (rad) would make at this hold."""
    e = arm.finger_end(row["q"], delta) - arm.finger_end(row["q"])
    return float(e[2]) * 1000, float(e[:2] @ row["out_dir"]) * 1000, float(e[:2] @ row["left_dir"]) * 1000


LIMIT_DEG = 10.0   # a joint read further off than this is a broken arm, not a zero to correct


def measured(row: dict, turn: float) -> tuple[float, float | None]:
    """The point measured on the tape (out, left of where the arm believes, mm) with the tape's line turned `turn`
    (rad) from the arm's straight ahead about joint 1. Joint 1's own zero looks the same; neither changes a pick, since
    the wrist camera turns with the arm."""
    x, y = row["true_xy"]
    c, s = math.cos(turn), math.sin(turn)
    e = (c * x - s * y - row["believed"][0], s * x + c * y - row["believed"][1])
    out = (e[0] * row["out_dir"][0] + e[1] * row["out_dir"][1]) * 1000
    left = (e[0] * row["left_dir"][0] + e[1] * row["left_dir"][1]) * 1000
    return float(out), (float(left) if row["left_mm"] is not None else None)


def fit(arm: Arm, rows: list[dict], joints: list[str]) -> tuple[dict[str, float], float, float]:
    """Zero corrections (rad) on `joints`, one constant height (mm, the base or the fingers not where the model has
    them) and the tape line's turn from the arm (rad, when sideways was measured) that best explain the readings at
    `rows`. A ruler reads height to about 1 mm, the tape across the table to about 3. Corrections stay within
    LIMIT_DEG: with few points, joints the readings cannot tell apart would otherwise run off to any angle."""
    from scipy.optimize import least_squares

    np = arm.np
    sideways = 1 if any(row["left_mm"] is not None for row in rows) else 0
    k = len(joints)

    def residuals(p):
        delta = dict(zip(joints, p[:k]))
        constant, turn = p[k], (p[k + 1] if sideways else 0.0)
        out = []
        for row in rows:
            up, along, left = predicted(arm, row, delta)
            m_out, m_left = measured(row, turn)
            out += [(up + constant - row["up_mm"]) / 1.0, (along - m_out) / 3.0]
            if m_left is not None:
                out.append((left - m_left) / 3.0)
        # the base or the fingers are a few mm off the model, not centimetres: without this pull, elbow and wrist
        # together traded for a constant of -34 mm (2026-12-17)
        out.append(constant / 5.0)
        return np.array(out)

    lim = math.radians(LIMIT_DEG)
    hi = np.r_[[lim] * k, 60.0, [lim] * sideways]
    # from several starts (each joint 3 degrees either way as well as none): from zero alone, three joints settled
    # in a worse fit than two of them (2026-12-17)
    starts = [np.zeros(k + 1 + sideways)]
    for i in range(k):
        for sign in (1, -1):
            x0 = np.zeros(k + 1 + sideways)
            x0[i] = sign * math.radians(3.0)
            starts.append(x0)
    solved = min((least_squares(residuals, x0, bounds=(-hi, hi), x_scale=np.r_[[0.02] * k, 2.0, [0.02] * sideways]) for x0 in starts), key=lambda r: r.cost)
    x = solved.x
    return dict(zip(joints, x[:k].tolist())), float(x[k]), (float(x[k + 1]) if sideways else 0.0)


def seen_predicted(arm: Arm, row: dict, delta: dict[str, float], object_mm: float):
    """Where the app would see the object (world x, y) if the arm's true joints were the readings plus `delta`: the
    object's middle seen from the true camera, placed on the app's flat-depth plane from the camera it believes in."""
    np = arm.np
    from scipy.spatial.transform import Rotation

    cam = row.get("camera") or {}
    if not cam.get("translation_xyz") or row.get("plane_z") is None:
        return None
    hand_camera = np.eye(4)
    hand_camera[:3, :3] = Rotation.from_quat(cam["rotation_xyzw"]).as_matrix()
    hand_camera[:3, 3] = cam["translation_xyz"]
    true_cam = arm.tcp_pose(row["scan_q"], delta) @ hand_camera
    believed_cam = arm.tcp_pose(row["scan_q"]) @ hand_camera
    middle = np.array([row["true_xy"][0], row["true_xy"][1], object_mm / 2000.0])
    ray = true_cam[:3, :3].T @ (middle - true_cam[:3, 3])
    direction = believed_cam[:3, :3] @ ray
    if direction[2] >= 0:
        return None
    hit = believed_cam[:3, 3] + direction * ((float(row["plane_z"]) - believed_cam[2, 3]) / direction[2])
    return hit[:2]


def evaluate(arm: Arm, rows: dict[str, dict], names_fit: list[str], joints: list[str]) -> dict:
    delta, constant, turn = fit(arm, [rows[n] for n in names_fit], joints)
    table = {}
    for name, row in rows.items():
        up, along, left = predicted(arm, row, delta)
        m_out, m_left = measured(row, turn)
        # the tape's turn is the bench's, not the arm's: taken out everywhere; the constant height stays an error
        after = {"up_mm": row["up_mm"] - up, "out_mm": m_out - along, "left_mm": None if m_left is None else m_left - left}
        table[name] = after
    return {"delta": delta, "constant_mm": constant, "turn_deg": math.degrees(turn), "after": table}


def worst(after: dict, names: list[str]) -> float:
    """The largest error, in pass marks (1.0: just at a mark), at these points."""
    score = 0.0
    for n in names:
        a = after[n]
        plane = math.hypot(a["out_mm"], a["left_mm"] or 0.0)
        score = max(score, abs(a["up_mm"]) / PASS_HEIGHT_MM, plane / PASS_PLANE_MM)
    return score


def load_rows(args: argparse.Namespace) -> tuple[Arm, dict, dict[str, dict], dict, dict]:
    run = the_project()
    entries = read_records(records_file(args, run["id"]))
    stored = project(run["id"])
    offsets = stored.get("joint_offsets") or {}
    if args.with_offsets is not None:
        offsets = json.loads(args.with_offsets)
    arm = Arm(offsets)
    setup = setup_of(entries)
    rows = {n: observed(arm, setup, got) for n, got in sorted(points_of(entries, offsets).items(), key=lambda kv: math.hypot(*POINTS[kv[0]]))}
    if not rows:
        raise SystemExit(f"no point measured yet with the corrections now in effect ({offsets or 'none'})")
    off = [n for n, r in rows.items() if r["model_off_mm"] is not None and r["model_off_mm"] > 2.0]
    if off:
        raise SystemExit(f"at {', '.join(off)} the planner placed the hand {max(rows[n]['model_off_mm'] for n in off):.0f} mm from where this "
                         f"model does: those readings were taken by a run with other corrections than {offsets or 'none'}")
    return arm, setup, rows, offsets, run


def left_out(arm: Arm, rows: dict[str, dict], joints: list[str]) -> dict[str, dict]:
    """Each point as a correction fitted on all the others sees it: the honest test once three or more are measured
    (2026-12-17: it picked the correction that held within 6 mm where a fixed pair of fit points could not tell)."""
    return {n: evaluate(arm, rows, [m for m in rows if m != n], joints)["after"][n] for n in rows}


def cmd_report(args: argparse.Namespace) -> None:
    arm, setup, rows, offsets, run = load_rows(args)
    print(f"{run['name']}: {len(rows)} point(s) measured with corrections {offsets or 'none'} in effect.\n")
    print("Errors as measured (mm; + means up, farther out, to the left of where the arm believes its finger ends are):")
    print(f"  {'point':6} {'reach':>6} {'height':>7} {'out':>6} {'side':>6} | {'pick miss out':>13} {'side':>6} | {'seeing':>7}")
    for n, r in rows.items():
        side = "" if r["left_mm"] is None else f"{r['left_mm']:+.0f}"
        miss = f"{r['miss_out_mm']:+13.0f} {r['miss_left_mm']:+6.0f}" if "seen" in r else f"{'not scanned':>13} {'':6}"
        seeing = f"{r['seeing_mm']:7.0f}" if "seen" in r else f"{'':7}"
        print(f"  {n:6} {r['reach_m'] * 100:5.0f}cm {r['up_mm']:+7.0f} {r['out_mm']:+6.0f} {side:>6} | {miss} | {seeing}")
    names = list(rows)
    each_left_out = not args.fit and len(names) >= 3
    fit_names = names if each_left_out else [n.strip().upper() for n in args.fit.split(",")] if args.fit else [n for n in ("P25", "P45") if n in rows]
    held = [] if each_left_out else [n for n in names if n not in fit_names]
    if len(fit_names) < 2 or any(n not in rows for n in fit_names):
        print(f"\nThe fit needs two measured points (--fit, now {fit_names}); measured: {names}.")
        return
    if each_left_out:
        print(f"\nCorrections fitted on all {len(names)} points; each point also judged by a fit on the others (left out):")
    else:
        print(f"\nCorrections fitted on {', '.join(fit_names)}, checked on {', '.join(held) or 'no other point yet'}:")
    best = None
    for label, joints in MODELS.items():
        if len(joints) + 1 > 2 * (len(fit_names) - (1 if each_left_out else 0)):
            continue
        got = evaluate(arm, rows, fit_names, joints)
        unseen = left_out(arm, rows, joints) if each_left_out else {n: got["after"][n] for n in held}
        score = worst(unseen, list(unseen)) if unseen else worst(got["after"], fit_names)
        offs = ", ".join(f"{j.replace('yam_', '')} {math.degrees(v):+.2f} deg" for j, v in got["delta"].items())
        at_limit = "  (AT THE LIMIT: these readings cannot tell its joints apart)" if any(abs(math.degrees(v)) > LIMIT_DEG - 0.05 for v in got["delta"].values()) else ""
        print(f"  {label:22} {offs:52} constant height {got['constant_mm']:+.1f} mm, tape line turned {got['turn_deg']:+.1f} deg"
              f" | worst {'unseen' if unseen else 'fitted'} point {score:.2f} of the pass mark{at_limit}")
        for n in names:
            a = got["after"][n]
            side = "" if a["left_mm"] is None else f", side {a['left_mm']:+.0f}"
            if each_left_out:
                u = unseen[n]
                mark = f"left out: height {u['up_mm']:+.0f}, out {u['out_mm']:+.0f}, {'pass' if worst(unseen, [n]) <= 1.0 else 'FAIL'}"
            else:
                mark = "fit" if n in fit_names else ("pass" if worst(got["after"], [n]) <= 1.0 else "FAIL")
            print(f"      {n}: after it, height {a['up_mm']:+.0f}, out {a['out_mm']:+.0f}{side} mm  [{mark}]")
        # the fewest joints that do about as well (within 0.15 of the mark) as the best: more joints fit the noise too
        # (of as many joints, the better one)
        if best is None or score < best[1] - 0.15 or (len(joints) == len(MODELS[best[0]]) and score < best[1]):
            best = (label, score, got)
    if best:
        label, score, got = best
        where = ("on each point left out of its fit" if each_left_out else "on the points it did not see" if held
                 else "on the points it was fitted on (none left to check it: measure another)")
        print(f"\nTo use: {label} ({'passes' if score <= 1.0 else 'does NOT pass'} {where}: worst {score:.2f} of the mark;"
              f" the fewest joints within 0.15 of the best). Write it with: reach_check.py apply --model {label}")
        scans = [n for n in names if "seen" in rows[n]]
        if scans:
            print("The camera, as a second check (where the app saw the object, cm off; plain readings vs the fitted correction):")
            for n in scans:
                r = rows[n]
                plain = seen_predicted(arm, r, {}, setup["object_mm"])
                corrected = seen_predicted(arm, r, got["delta"], setup["object_mm"])
                if plain is None or corrected is None:
                    continue
                off_plain = float(arm.np.linalg.norm(r["seen"][:2] - plain)) * 100
                off_fit = float(arm.np.linalg.norm(r["seen"][:2] - corrected)) * 100
                print(f"  {n}: seen {r['seeing_mm'] / 10:.1f} cm from the object; the model puts it {off_plain:.1f} cm off with no correction, {off_fit:.1f} cm with it")


def cmd_apply(args: argparse.Namespace) -> None:
    arm, setup, rows, offsets, run = load_rows(args)
    joints = MODELS[args.model]
    names = list(rows)
    if len(names) < 3:
        raise SystemExit("measure at least three points (two to fit, one to check) before applying")
    # first the honest test: does it hold where its fit did not look? Each point left out of a fit on the others, or
    # (with --fit) the points outside the given ones
    if args.fit:
        fit_names = [n.strip().upper() for n in args.fit.split(",")]
        held = [n for n in names if n not in fit_names]
        if len(fit_names) < 2 or not held:
            raise SystemExit(f"the check needs two points to fit on ({fit_names}) and at least one other; measured: {names}")
        unseen = {n: evaluate(arm, rows, fit_names, joints)["after"][n] for n in held}
        print(f"Fitted on {', '.join(fit_names)}, ", end="")
    else:
        unseen = left_out(arm, rows, joints)
        print("Each point left out of a fit on the others, ", end="")
    score = worst(unseen, list(unseen))
    print(f"the {args.model} correction is off by {score:.2f} of the pass mark at worst on {', '.join(unseen)}.")
    if score > 1.0 and not args.anyway:
        print("It does not hold on every point it was not fitted on: the pick reach stops before the first that fails.")
    got = evaluate(arm, rows, names, joints)
    # the reach is where the correction held unseen, not where it was fitted (it always fits there)
    passing = [n for n in names if (n in unseen and worst(unseen, [n]) <= 1.0) or (n not in unseen and worst(got["after"], [n]) <= 1.0)]
    if not passing and not args.anyway:
        raise SystemExit("It holds on no point it was not fitted on: nothing written (see `report`).")
    reach_cm = 0.0
    for n in names:   # nearest first: the reach ends at the first point that fails
        if n not in passing:
            break
        reach_cm = max(reach_cm, round(rows[n]["reach_m"] * 100))
    new = dict(offsets)
    for j, v in got["delta"].items():
        new[j] = round(float(new.get(j, 0.0)) + math.degrees(v), 3)
    body = {
        "joint_offsets": {j: v for j, v in new.items() if v},
        "reach_check": {"measured_at": dt.datetime.now().isoformat(timespec="seconds"), "model": args.model, "points": names,
                        "passing": passing, "constant_mm": round(got["constant_mm"], 1), "tape_turn_deg": round(got["turn_deg"], 2), "records": str(records_file(args, run["id"]))},
    }
    if reach_cm >= 15:
        body["pick_reach_cm"] = reach_cm
    print(f"Corrections ({args.model}, fitted on {', '.join(names)}): " + ", ".join(f"{j} {v:+.2f} deg" for j, v in body["joint_offsets"].items()))
    print(f"Points that pass with them: {', '.join(passing) or 'none'}; pick reach: {str(reach_cm) + ' cm' if reach_cm >= 15 else 'unchanged'}.")
    if not args.yes:
        print("Nothing written: add --yes to write these into the project.")
        return
    call("PUT", f"{APP}projects/{run['id']}", body)
    print("Written into the project. They take effect at the next start: Home, then Restart. Then measure two or three points again.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", help="the records file (default: one per project and day)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--base-front-mm", type=float, default=BASE_FRONT_MM)
    s.add_argument("--object-mm", type=float, default=40.0)
    s.add_argument("--object", default="small box")
    sub.add_parser("points")
    for name in ("go", "scan"):
        p = sub.add_parser(name)
        p.add_argument("point")
        p.add_argument("--person-at-arm", action="store_true")
    h = sub.add_parser("home")
    h.add_argument("--person-at-arm", action="store_true")
    m = sub.add_parser("measure")
    m.add_argument("point")
    m.add_argument("--gap", type=float, required=True)
    m.add_argument("--fwd", type=float, required=True)
    m.add_argument("--side", type=float)
    r = sub.add_parser("report")
    r.add_argument("--fit", help="the points to fit on, e.g. P25,P45 (the rest check it)")
    r.add_argument("--with-offsets", help=argparse.SUPPRESS)
    a = sub.add_parser("apply")
    a.add_argument("--model", choices=list(MODELS), required=True, help="the one the report recommends")
    a.add_argument("--fit", help="the points the honest test fits on (default: each point left out of a fit on the others)")
    a.add_argument("--yes", action="store_true")
    a.add_argument("--anyway", action="store_true", help=argparse.SUPPRESS)
    a.add_argument("--with-offsets", help=argparse.SUPPRESS)
    args = parser.parse_args()
    {"setup": cmd_setup, "points": cmd_points, "go": cmd_go, "measure": cmd_measure, "scan": cmd_scan, "home": cmd_home,
     "report": cmd_report, "apply": cmd_apply}[args.cmd](args)


if __name__ == "__main__":
    main()
