"""Measure how far the real B601's gripper opens before it presses against its open stop, and store it with the
project as its open limit (the cap the planner and the page apply on real hardware: planner.PlannerDoor).

Why: DimOS's adapter maps 1.0 to the calibrated open stop and holds the jaws with a constant current, so at 1.0 the
motor stalls against the stop and heats (65 C at 1.0 on 2026-11-25). The owner wants the actual limit, not a guess.

What it does, against a RUNNING real project, through this app's Desktop gateway; it moves ONLY the gripper:
from 0.80 to 1.00 in steps of 0.01 it commands the opening (the coordinator's gripper task, set_normalized), waits
until the jaws settle (at least 0.5 s, until the reading stops changing), and records the command, the measured
opening, the gripper motor's raw position, torque and winding temperature. The stop is the first step where the
measured opening no longer follows the command while the torque rises above its free-motion level; the cap is the
last opening before that step, minus one step of margin. It then sets the gripper to the cap (never leaves it at
1.0), and stores {cap, measured_at, the table} as the project's `gripper_open_cap`.

usage: gripper_open_limit.py PROJECT_ID --the-owner-agreed   (only with the owner's go-ahead, at the arm)
"""
from __future__ import annotations

import json
import statistics
import sys
import time
import urllib.request
from typing import Any, Callable

DESKTOP = "http://127.0.0.1:5575"
START, END, STEP = 0.80, 1.00, 0.01
#: a settled reading this far short of the command no longer follows it
SHORT = 0.015
#: the winding temperature at which the sweep stops at once and the jaws go back in
TOO_HOT_C = 70


def find_cap(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The stop and the cap from a sweep's rows ({command, opening, torque_nm, ...})."""
    free = [abs(r["torque_nm"]) for r in rows if r["command"] <= START + 0.05 + 1e-9 and r.get("torque_nm") is not None]
    level = statistics.median(free) if free else 0.0
    spread = statistics.median([abs(t - level) for t in free]) if free else 0.0
    threshold = level + max(0.1, 4.0 * spread)
    stop = None
    for row in rows:
        not_following = row["command"] - row["opening"] > SHORT
        pressing = row.get("torque_nm") is not None and abs(row["torque_nm"]) > threshold
        if not_following and pressing:
            stop = row
            break
    if stop is None:
        cap = round(rows[-1]["command"] - STEP, 3) if rows else 0.9
        how = "the jaws followed every command up to the last: the cap is one step short of it"
    else:
        before = [r for r in rows if r["command"] < stop["command"] - 1e-9]
        cap = round((before[-1]["command"] if before else stop["command"]) - STEP, 3)
        how = (f"at {stop['command']:.2f} the jaws stayed at {stop['opening']:.3f} with {stop['torque_nm']:.2f} N·m "
               f"(free motion {level:.2f} N·m): the cap is the opening before it minus {STEP:.2f}")
    return {"cap": max(0.5, cap), "stop_at": None if stop is None else stop["command"], "free_torque_nm": round(level, 3), "threshold_nm": round(threshold, 3), "how": how}


def sweep(command: Callable[[float], None], read: Callable[[], dict[str, Any]], settle_s: float = 0.5, wait: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:
    """Command each opening and record the settled reading. `read()` -> {opening, position_rad, torque_nm, rotor_c}."""
    rows = []
    steps = int(round((END - START) / STEP))
    for k in range(steps + 1):
        target = round(START + k * STEP, 3)
        command(target)
        began, last, still = time.time(), None, 0.0
        while True:
            wait(0.1)
            now = read()
            if last is not None and abs(now["opening"] - last["opening"]) < 0.002:
                still += 0.1
            else:
                still = 0.0
            last = now
            if (time.time() - began >= settle_s and still >= 0.3) or time.time() - began > 4.0:
                break
        rows.append({"command": target, **{k2: last.get(k2) for k2 in ("opening", "position_rad", "torque_nm", "rotor_c")}})
        if (last.get("rotor_c") or 0) >= TOO_HOT_C:
            rows[-1]["stopped"] = f"winding at {last['rotor_c']} C"
            break
    return rows


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[2] != "--the-owner-agreed":
        print(__doc__)
        return 2
    project = sys.argv[1]

    def call(method: str, path: str, body: Any = None) -> Any:
        request = urllib.request.Request(f"{DESKTOP}/{path}", method=method, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json"})
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.loads(answer.read())

    def rpc(module: str, name: str, *args: Any) -> Any:
        answer = call("POST", f"gateways/dimos/active/modules/{module}/rpcs/{name}", {"args": list(args), "kwargs": {}})
        if answer.get("ok") is False:
            raise RuntimeError(f"{module}.{name}: {answer.get('error')}")
        return answer.get("result")

    classes = {m["id"]: m["class"] for m in call("GET", "gateways/dimos/active/modules")["modules"]}
    if "B601DMConnection" not in classes.values():
        print("refused: the running project is not on the real B601")
        return 3
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))
    from tulipulation import arms

    task = arms.spec("b601", real=True).gripper_task.name

    def command(value: float) -> None:
        if not rpc("controlcoordinator", "task_invoke", task, "set_normalized", {"values": [value]}):
            raise RuntimeError(f"the gripper task refused {value}")

    def read() -> dict[str, Any]:
        opening = rpc("controlcoordinator", "task_invoke", task, "get_normalized", {})
        motors = rpc("b601dmconnection", "motor_temperatures").get("motors") or []
        grip = next((m for m in motors if m["joint"] == "gripper"), {})
        return {"opening": float(opening[0]) if opening else float("nan"), "position_rad": grip.get("position_rad"), "torque_nm": grip.get("torque_nm"), "rotor_c": grip.get("rotor_c")}

    rows: list[dict[str, Any]] = []
    try:
        rows = sweep(command, read)
    finally:
        found = find_cap(rows) if rows else {"cap": 0.9}
        command(min(0.9, found["cap"]) if not rows else found["cap"])   # never left against the stop
    print(f"{'command':>8} {'opening':>8} {'raw rad':>8} {'torque':>7} {'rotor C':>7}")
    for r in rows:
        print(f"{r['command']:8.2f} {r['opening']:8.3f} {r['position_rad'] if r['position_rad'] is not None else float('nan'):8.3f} {r['torque_nm'] if r['torque_nm'] is not None else float('nan'):7.2f} {r['rotor_c'] if r['rotor_c'] is not None else -1:7d}")
    print(json.dumps(found))
    stored = {**found, "measured_at": time.time(), "table": rows}
    call("PUT", f"apps/tulipulation/api/projects/{project}", {"gripper_open_cap": stored})
    rpc("manipulationmodule", "door_set_gripper_cap", found["cap"])   # this run too
    print(f"stored as {project}'s gripper open limit: {found['cap']:.2f} (the planner uses it from the next start)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
