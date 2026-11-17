"""Question 2: can pick_object pick an object up and place_at put it in the bin?

    ./run.sh scripts/q2_pick_place.py [--object duck] [--prompt "rubber duck"] [--grasp centered|stock]
                                      [--place 0.27,0.0,0.12]

Scans, picks the named object with the stock skills, checks against the simulator's true
pose whether it left the table, places it over the bin, and checks where it ended up.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

BIN_INNER = ((0.192, 0.348), (-0.100, 0.100))  # x and y ranges of the bin's inside


def fmt(pose: list[float]) -> str:
    return "(" + ", ".join(f"{v:.3f}" for v in pose[:3]) + ")"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--object", default="duck")
    parser.add_argument("--prompt", default="rubber duck")
    parser.add_argument("--grasp", default="centered")
    parser.add_argument("--place", default="0.27,0.0,0.12")
    parser.add_argument("--tag", default="")
    parser.add_argument("--at", default="", help="move the object to x,y before starting")
    parser.add_argument("--pregrasp", type=float, default=0.10)
    args = parser.parse_args()
    place = [float(v) for v in args.place.split(",")]

    from dimos.manipulation.pick_and_place_module import PickAndPlaceModule
    from tulip_spike.blueprint import b601_bench
    from tulip_spike.probe import BenchProbe

    images = session.SPIKE_DIR / "images"
    name = f"q2_{args.object}{args.tag}"
    positions = {args.object: tuple(float(v) for v in args.at.split(","))} if args.at else None
    blueprint = b601_bench(grasp=args.grasp, positions=positions, pregrasp_offset=args.pregrasp)
    print(f"object {args.object} prompt {args.prompt!r} grasp {args.grasp} pregrasp {args.pregrasp} at {args.at or 'bench position'}")
    with session.running(blueprint) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        pick = coordinator.get_instance(PickAndPlaceModule)
        session.wait_for(lambda: probe.counts()["color_image"] > 15, 60, "camera frames")
        time.sleep(2.0)
        start = probe.truth()[args.object]
        print(f"{args.object} starts at {fmt(start)}")

        prompts = [args.prompt]
        result = pick.scan_objects(prompts)
        if not result.metadata.get("objects"):
            time.sleep(1.0)
            result = pick.scan_objects(prompts)
        print("scan:", result.message, result.metadata.get("objects"))
        time.sleep(0.5)
        seen = probe.detections()["objects"]
        candidates = [
            (seen.get(obj["object_id"], {}).get("score", 0.0), obj["object_id"])
            for obj in result.metadata.get("objects", [])
        ]
        if not candidates:
            print("RESULT: failed at scan, nothing detected")
            return
        score, object_id = max(candidates)
        print(f"picking {object_id} (score {score:.2f}), estimated centre {seen.get(object_id, {}).get('center')}, size {seen.get(object_id, {}).get('size')}")

        started = time.time()
        result = pick.pick_object(object_id)
        print(f"pick_object ({time.time() - started:.1f} s): {result.message} {result.metadata}")
        for candidate in pick.get_grasp_candidates().candidates[:3]:
            p, q = candidate.pose.position, candidate.pose.orientation
            print(f"  grasp candidate: tcp at ({p.x:.3f}, {p.y:.3f}, {p.z:.3f}) quat xyzw ({q.x:.3f}, {q.y:.3f}, {q.z:.3f}, {q.w:.3f})")
        time.sleep(1.0)
        held = probe.truth()[args.object]
        lifted = held[2] - start[2]
        print(f"{args.object} after pick at {fmt(held)}: lifted {lifted * 100:.1f} cm; joints {probe.joints()}")
        probe.save_frame(str(images / f"{name}_after_pick"))
        if lifted < 0.02:
            print("RESULT: pick FAILED, the object did not leave the table")
            return

        started = time.time()
        result = pick.place_at(*place)
        print(f"place_at{tuple(place)} ({time.time() - started:.1f} s): {result.message} {result.metadata}")
        time.sleep(2.0)  # let it drop and settle
        end = probe.truth()[args.object]
        inside = BIN_INNER[0][0] < end[0] < BIN_INNER[0][1] and BIN_INNER[1][0] < end[1] < BIN_INNER[1][1] and end[2] < 0.06
        print(f"{args.object} ends at {fmt(end)}: {'INSIDE the bin' if inside else 'NOT in the bin'}")
        probe.save_frame(str(images / f"{name}_after_place"))
        print(f"RESULT: pick ok, place {'ok' if inside else 'FAILED'}")


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
