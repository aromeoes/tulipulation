"""The no-GPU mode on a machine that has a GPU: the same logic (fewer pictures, no shadows, the simulation makes
up the time each picture takes), not the same speed. Launches the story project in that mode and tries picks.

    <venv python> tests/manual/software_mode.py [camera_hz] [tries]
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
import sys
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "stories"))

from conftest import OUT, Dimos, api, call, story_project, wait_until  # noqa: E402

PROMPTS = ["blue cube", "brown box", "red can", "black box"]


def _ancestors(pid: int, parents: dict[int, int]) -> list[int]:
    out = []
    while pid in parents and parents[pid] not in out and parents[pid] > 1:
        pid = parents[pid]
        out.append(pid)
    return out


def launch(dimos: Dimos, project: dict, features: dict) -> None:
    answer = api("POST", f"projects/{project['id']}/activate", {"features": features})
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    call("POST", "apps/@launcher/launch", {"blueprint": answer["blueprint"], "config": answer["config"]})
    wait_until(lambda: dimos.active().get("running") and (dimos.active().get("launch") or {}).get("phase") in (None, "running"), 300, "the run")
    wait_until(lambda: any(m["id"] == "pickandplacemodule" for m in dimos.active_modules()), 300, "the pick skills")
    time.sleep(6.0)
    cores = (features.get("software_sim") or {}).get("cores")
    if cores:   # as on a small server: every process of the run on these cores only
        import subprocess
        root = dimos.active()["pid"]
        listing = subprocess.run(["ps", "-eo", "pid,ppid"], capture_output=True, text=True).stdout.split("\n")[1:]
        parents = {int(a): int(b) for a, b in (line.split() for line in listing if line.strip())}
        family = [pid for pid in parents if pid == root or any(p == root for p in _ancestors(pid, parents))]
        for pid in family:
            subprocess.run(["taskset", "-a", "-cp", str(cores), str(pid)], capture_output=True)
        print(f"{len(family)} processes of the run put on cores {cores}", flush=True)


def main() -> int:
    hz = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    tries = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    dimos = Dimos()
    project = story_project()
    extra = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}   # e.g. '{"pretend_draw_ms": 150, "make_up": false}'
    launch(dimos, project, {"software_sim": {"camera_hz": hz, "shadows": False, **extra}} if hz else {})
    report = {"camera_hz": hz, "status_start": dimos.rpc("mujocosimmodule", "sim_status"), "picks": []}
    for _ in range(tries):
        dimos.rpc("mujocosimmodule", "reset")
        dimos.rpc("manipulationskills", "go_home")
        time.sleep(3.0)
        t0 = time.time()
        found = dimos.rpc("objectsceneregistrationmodule", "scan_objects", PROMPTS)["metadata"]["objects"]
        if not found:
            found = dimos.rpc("objectsceneregistrationmodule", "scan_objects", PROMPTS)["metadata"]["objects"]
        centres = {d["object_id"]: d for d in dimos.rpc("manipulationmodule", "door_detections")}
        start = dimos.bodies()["block35"]
        cubes = [o for o in found if o["name"] == "blue cube"]
        entry: dict = {"scan_s": round(time.time() - t0, 1), "detected": [o["name"] for o in found]}
        if cubes:
            centre = centres.get(cubes[0]["object_id"], {}).get("center")
            entry["scan_error_mm"] = round(1000 * ((centre[0] - start[0]) ** 2 + (centre[1] - start[1]) ** 2) ** 0.5, 1) if centre else None
            entry["detection"] = {k: centres.get(cubes[0]["object_id"], {}).get(k) for k in ("center", "size")}
            entry["block"] = [round(v, 4) for v in start[:3]]
            try:
                shown = dimos.rpc("grasppreview", "preview_grasps", cubes[0]["object_id"])
                entry["grasps"] = [{"p": [round(v, 4) for v in g["position"]], "q": [round(v, 3) for v in g["orientation"]]} for g in shown.get("grasps", [])[:2]]
            except Exception as error:
                entry["grasps"] = f"error: {str(error)[:120]}"
            trace: list = []
            running = threading.Event()
            running.set()

            def sample() -> None:
                watcher = Dimos()
                t_begin = time.time()
                while running.is_set():
                    try:
                        cam, _ = watcher.camera_pose(settle=False)
                        fingers = [round(v, 4) for k, v in watcher.joints().items() if "joint" not in k]
                        block = watcher.bodies()["block35"]
                        trace.append([round(time.time() - t_begin, 2), *[round(v, 3) for v in cam], *fingers, round(block[2], 3)])
                    except Exception:
                        pass
                    time.sleep(0.2)

            thread = threading.Thread(target=sample, daemon=True)
            thread.start()
            t0 = time.time()
            try:
                answer = dimos.rpc("pickandplacemodule", "pick_object", cubes[0]["object_id"])
                entry["said"] = str(answer.get("message"))[:200]
                entry["facts"] = {k: v for k, v in (answer.get("metadata") or {}).items() if k != "object_id"}
            except Exception as error:
                entry["said"] = f"error: {str(error)[:200]}"
            entry["pick_s"] = round(time.time() - t0, 1)
            try:
                entry["standing"] = dimos.rpc("heuristicgraspmodule", "standing")
            except Exception as error:
                entry["standing"] = f"error: {str(error)[:100]}"
            running.clear()
            thread.join(3)
            entry["trace"] = trace
            time.sleep(1.5)
            now = dimos.bodies()["block35"]
            entry["lifted_cm"] = round(100 * (now[2] - start[2]), 1)
            entry["gripper"] = {k: round(v, 4) for k, v in dimos.joints().items() if "joint" not in k}
            if "Pick complete" in entry["said"]:   # put it down again, or the module refuses the next pick
                for z in (0.08, 0.07, 0.09):
                    try:
                        if "Place complete" in json.dumps(dimos.rpc("pickandplacemodule", "place_at", 0.17, 0.0, z)):
                            break
                    except Exception:
                        pass
        report["picks"].append(entry)
        print(json.dumps({k: v for k, v in entry.items() if k != "trace"}), flush=True)
        for row in entry.get("trace", []):
            print("   t", row, flush=True)
    report["status_end"] = dimos.rpc("mujocosimmodule", "sim_status")
    report["extra"] = extra
    (OUT / f"software_mode_{hz}{'_' + '_'.join(f'{k}-{v}' for k, v in extra.items()) if extra else ''}.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: report["status_end"].get(k) for k in ("mode", "settings", "camera_hz", "real_time_factor", "made_up_steps", "steps", "skipped_s", "hook_errors")}))
    dimos.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
