"""Measure what the wrist camera's perception does on the simulated bench, per arm.

For each arm, with the camera pose taken from the mount's numbers (project setting `trust_mount`) and after the
guided calibration: detections per scan, the 3D position error of each detected bench object against the
simulator's truth, scan time, GPU memory, and pick success over several tries per object. With `--detector NAME`
(and `--segmenter NAME`) the same scans run with another backend of DimOS's ObjectSceneRegistrationModule.

    <venv python> tests/manual/perception_bench.py [--arms b601,xarm7,openyam] [--scans 20] [--picks 5]
        [--modes mount,calibrated] [--detector owlv2] [--segmenter yolo] [--poses home,start,left] [--tag NAME]

Writes tests/out/perception_<tag>.json. Simulation only.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
import statistics
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "stories"))

from browser import Browser  # noqa: E402
from conftest import APP, OUT, Dimos, api, ensure_calibrated, open_project, wait_until  # noqa: E402
from test_slice4 import project_named  # noqa: E402

PROMPTS = ["blue cube", "brown box", "red can", "black box"]
TRUTH = {"blue cube": "block35", "brown box": "box_tall", "red can": "can_small"}   # prompt -> simulated body
BIN = (0.17, 0.0)
BIN_WORD = "black box"


def gpu_mb() -> int:
    done = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20)
    return int(done.stdout.strip().splitlines()[0])


def relaunch(page) -> None:
    page.js("tulip.relaunch()")
    page.pump(3.0)
    page.wait_js("tulip.ready && tulip.live.images[0] > 3", 400, "the project to restart")
    page.pump(4.0)


def scan(dimos) -> dict:
    t0 = time.time()
    result = dimos.rpc("objectsceneregistrationmodule", "scan_objects", PROMPTS)
    took = time.time() - t0
    objects = result["metadata"]["objects"]
    centres = {d["object_id"]: d for d in dimos.rpc("manipulationmodule", "door_detections")}
    return {"seconds": took, "objects": [{**o, "center": (centres.get(o["object_id"]) or {}).get("center"), "size": (centres.get(o["object_id"]) or {}).get("size")} for o in objects]}


def judge(found: dict, bodies: dict) -> dict:
    """Per bench object: seen or not, how far the detection's centre is from the simulator's object; and the rest."""
    out = {"seen": {}, "error_mm": {}, "false": [], "count": len(found["objects"])}
    used = set()
    for prompt, body in TRUTH.items():
        truth = bodies[body][:3]   # the simulator reports the object's base point: compare across the table (x, y)
        best = None
        for index, obj in enumerate(found["objects"]):
            if obj["name"] != prompt or obj["center"] is None or index in used:
                continue
            distance = math.dist(obj["center"][:2], truth[:2])
            if best is None or distance < best[0]:
                best = (distance, index)
        if best and best[0] < 0.06:
            used.add(best[1])
            out["seen"][prompt] = True
            out["error_mm"][prompt] = round(best[0] * 1000, 1)
            out.setdefault("height_mm", {})[prompt] = round((found["objects"][best[1]]["center"][2] - truth[2]) * 1000, 1)
        else:
            out["seen"][prompt] = False
    # the bin answers to "black box": anything of that name whose centre is over the bin
    bins = [i for i, o in enumerate(found["objects"]) if o["name"] == BIN_WORD and o["center"] and math.dist(o["center"][:2], BIN) < 0.13]
    out["seen"]["bin"] = bool(bins)
    used.update(bins[:1])
    for index, obj in enumerate(found["objects"]):
        if index not in used:
            near = min(((math.dist(obj["center"][:2], bodies[b][:2]), p) for p, b in TRUTH.items()), default=(9, "")) if obj["center"] else (9, "")
            out["false"].append({"name": obj["name"], "center": [round(v, 3) for v in obj["center"]] if obj["center"] else None, "nearest": near[1], "mm": round(near[0] * 1000)})
    return out


def pose(dimos, name: str, home: list[float]) -> None:
    if name == "home":
        dimos.rpc("manipulationskills", "go_home")
    elif name == "start":
        dimos.rpc("manipulationskills", "go_init")
    else:   # the home pose turned a little to the left
        dimos.rpc("manipulationskills", "go_home")
        time.sleep(0.5)
        turned = list(home)
        turned[0] += 0.25
        dimos.rpc("manipulationskills", "move_to_joints", ", ".join(f"{v:.4f}" for v in turned))   # the skill takes text
    time.sleep(2.0)


def scans(dimos, count: int, where: str, home: list[float]) -> dict:
    pose(dimos, where, home)
    scan(dimos)   # the first scan after a start can come back empty: not counted
    runs = []
    for _ in range(count):
        found = scan(dimos)
        verdict = judge(found, dimos.bodies())
        verdict["seconds"] = round(found["seconds"], 2)
        runs.append(verdict)
    names = [*TRUTH, "bin"]
    errors = {p: [r["error_mm"][p] for r in runs if p in r["error_mm"]] for p in TRUTH}
    return {
        "pose": where, "scans": count,
        "seen_rate": {p: round(sum(1 for r in runs if r["seen"][p]) / count, 2) for p in names},
        "error_mm_median": {p: round(statistics.median(v), 1) if v else None for p, v in errors.items()},
        "error_mm_max": {p: round(max(v), 1) if v else None for p, v in errors.items()},
        "false_per_scan": round(sum(len(r["false"]) for r in runs) / count, 2),
        "false_examples": [f for r in runs for f in r["false"]][:6],
        "detections_per_scan": round(sum(r["count"] for r in runs) / count, 2),
        "scan_seconds_median": round(statistics.median(r["seconds"] for r in runs), 2),
        "centre_height_mm_median": {p: round(statistics.median(r["height_mm"][p] for r in runs if p in r.get("height_mm", {})), 1) if any(p in r.get("height_mm", {}) for r in runs) else None for p in TRUTH},
        "false_names": sorted({f["name"] + (" (the tag plate)" if f["center"] and math.dist(f["center"][:2], (0.17, -0.21)) < 0.04 else "") for r in runs for f in r["false"]}),
    }


def picks(page, dimos, tries: int) -> dict:
    out = {}
    for prompt, body in TRUTH.items():
        results = []
        for _ in range(tries):
            dimos.rpc("mujocosimmodule", "reset")
            dimos.rpc("manipulationskills", "go_home")
            time.sleep(2.0)
            found = scan(dimos)
            if not found["objects"]:
                found = scan(dimos)
            start = dimos.bodies()[body]
            mine = [o for o in found["objects"] if o["name"] == prompt and o["center"]]
            mine.sort(key=lambda o: math.dist(o["center"][:2], start[:2]))
            if not mine:
                results.append({"ok": False, "why": "not detected"})
                continue
            wrong = math.dist(mine[0]["center"][:2], start[:2]) > 0.06
            try:
                answer = dimos.rpc("pickandplacemodule", "pick_object", mine[0]["object_id"])
            except Exception as error:   # the call itself failed
                results.append({"ok": False, "why": f"error: {str(error)[:120]}"})
                continue
            time.sleep(1.0)
            now = dimos.bodies()[body]
            lifted = now[2] - start[2] > 0.03
            message = str(answer.get("message", ""))[:160]
            results.append({"ok": bool(lifted), "said": message, "said_complete": "Pick complete" in message, "detection_off_target": wrong})
            if "Pick complete" in message:
                # put it down again so that DimOS's pick module stops believing it holds something
                placed = None
                for z in (start[2] + 0.04, start[2] + 0.06, 0.08):
                    placed = dimos.rpc("pickandplacemodule", "place_at", start[0], start[1], z)
                    if "Place complete" in json.dumps(placed):
                        break
                if "Place complete" not in json.dumps(placed):
                    relaunch(page)
        out[prompt] = {
            "tries": tries, "lifted": sum(1 for r in results if r["ok"]),
            "said_complete_but_not_lifted": sum(1 for r in results if r.get("said_complete") and not r["ok"]),
            "not_detected": sum(1 for r in results if r.get("why") == "not detected"),
            "messages_when_failed": sorted({r.get("said") or r.get("why") for r in results if not r["ok"]})[:4],
        }
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arms", default="b601,xarm7,openyam")
    parser.add_argument("--modes", default="mount,calibrated")
    parser.add_argument("--poses", default="home")
    parser.add_argument("--scans", type=int, default=20)
    parser.add_argument("--picks", type=int, default=5)
    parser.add_argument("--detector", default="")
    parser.add_argument("--segmenter", default="")
    parser.add_argument("--confidence", type=float, default=0.0)
    parser.add_argument("--prompt-mode", default="")
    parser.add_argument("--tag", default="default")
    parser.add_argument("--prompts", default="", help="four prompts in the order block, box, can, bin; default: blue cube,brown box,red can,black box")
    args = parser.parse_args()
    if args.prompts:
        words = [w.strip() for w in args.prompts.split(",")]
        PROMPTS[:] = words
        bodies = list(TRUTH.values())
        TRUTH.clear()
        TRUTH.update(dict(zip(words[:3], bodies)))
        global BIN_WORD
        BIN_WORD = words[3]
    dimos = Dimos()
    report: dict = {"date": time.strftime("%Y-%m-%d %H:%M"), "settings": vars(args), "arms": {}}
    out_file = OUT / f"perception_{args.tag}.json"
    with Browser.launch() as browser:
        page = browser.open(APP, 1440, 900)
        page.wait_js("!!window.tulip", 30)
        made: list[str] = []
        for arm in args.arms.split(","):
            name = f"Perception {arm}" + (f" {args.tag}" if args.tag != "default" else "")
            project = project_named(name) or api("POST", "projects", {"name": name, "arm": arm, "cameras": [{"type": "oak"}]})
            made.append(project["id"])
            seeing = {k: v for k, v in (("detector", args.detector), ("segmenter", args.segmenter), ("detector_confidence", args.confidence), ("prompt_mode", args.prompt_mode)) if v}
            report["arms"][arm] = {}
            for mode in args.modes.split(","):
                stored = api("GET", f"projects/{project['id']}")
                if mode == "mount":
                    api("PUT", f"projects/{project['id']}", {"trust_mount": True, "perception": seeing, "cameras": [{"type": c["type"], "mount": c.get("mount"), "calibration": None} for c in stored["cameras"]]})
                else:
                    api("PUT", f"projects/{project['id']}", {"trust_mount": False, "perception": seeing})
                if dimos.active().get("running"):
                    dimos.stop()
                    wait_until(lambda: not dimos.active().get("running"), 60, "the run to stop")
                page.goto(APP)
                open_project(page, dimos, api("GET", f"projects/{project['id']}"))
                if mode == "calibrated":
                    ensure_calibrated(page, dimos, api("GET", f"projects/{project['id']}"))
                wait_until(lambda: any(m["id"] == "pickandplacemodule" for m in dimos.active_modules()), 120, "the pick skills")
                home = [dimos.joints()[n] for n in sorted(n for n in dimos.joints() if re.search(r"joint\d+$", n))]
                dimos.rpc("manipulationskills", "go_home")
                time.sleep(2.0)
                home = [dimos.joints()[n] for n in sorted(n for n in dimos.joints() if re.search(r"joint\d+$", n))]
                entry: dict = {"calibration": (api("GET", f"projects/{project['id']}")["cameras"][0].get("calibration") or None)}
                entry["scans"] = [scans(dimos, args.scans, where, home) for where in args.poses.split(",")]
                entry["gpu_mb_with_project"] = gpu_mb()
                if args.picks:
                    entry["picks"] = picks(page, dimos, args.picks)
                report["arms"][arm][mode] = entry
                out_file.write_text(json.dumps(report, indent=1))
                print(arm, mode, json.dumps({"scans": entry["scans"], "picks": entry.get("picks")})[:1500], flush=True)
        dimos.stop()
        import cleanup
        wait_until(lambda: not dimos.active().get("running"), 60, "the last project to stop")
        for project_id in made:
            cleanup.remove_project(project_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
