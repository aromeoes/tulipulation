"""Which prompt words find which object, from one arm's scan pose? Stock perception settings.

    ./run.sh scripts/perception_trial.py --arm b601|xarm7|openyam [--layout "..."]
                                         [--prompts "cube,brown box,red can;block,box,can"]

For each prompt list (separated by ;) calls PickAndPlaceModule.scan_objects and, for each
object on the table and the bin, prints the detection nearest its true centre: label,
score, distance. Also prints the detections that are on no object (false positives).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

import numpy as np  # noqa: E402

DEFAULT_PROMPTS = (
    "cube,brown box,red can;blue block,brown box,red can;block,box,can;"
    "blue cube,cardboard box,soda can;wooden block,small box,tin can;"
    "cube,brown box,red can,black bin;cube,brown box,red can,black box"
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", required=True)
    parser.add_argument("--layout", default="")
    parser.add_argument("--prompts", default=DEFAULT_PROMPTS)
    parser.add_argument("--scan-joints", default="")
    parser.add_argument("--tag", default="")
    args = parser.parse_args()

    from dimos.manipulation.pick_and_place_module import PickAndPlaceModule
    from tulip_spike import bench
    from tulip_spike.arms import bench_for
    from tulip_spike.probe import BenchProbe

    layout = bench.parse_layout(args.layout) if args.layout else bench.layout_for(args.arm)
    extra = {"scan_joints": [float(v) for v in args.scan_joints.split(",")]} if args.scan_joints else {}
    with session.running(bench_for(args.arm, layout=layout, **extra)) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        pick = coordinator.get_instance(PickAndPlaceModule)
        session.wait_for(lambda: probe.counts()["color_image"] > 15, 60, "camera frames")
        time.sleep(3.0)
        truth = probe.truth()
        probe.save_frame(str(session.SPIKE_DIR / "images" / f"perception_{args.arm}{args.tag}"))
        centres = {name: np.array(truth[name][:3]) + bench.CATALOG[name]["centre"] for name in layout}
        centres["bin"] = np.array(truth["bin"][:3]) + [0.0, 0.0, 0.03]
        for text in args.prompts.split(";"):
            prompts = [p.strip() for p in text.split(",")]
            result = pick.scan_objects(prompts)
            if not result.metadata.get("objects"):
                time.sleep(1.0)
                result = pick.scan_objects(prompts)
            time.sleep(0.5)
            seen = probe.detections()["objects"]
            rows = [{"name": o["name"], **seen[o["object_id"]]} for o in result.metadata.get("objects", []) if o["object_id"] in seen]
            print(f"\n{args.arm} prompts {prompts}: {len(rows)} detection(s)")
            used = set()
            for name, centre in centres.items():
                near = [(np.linalg.norm(np.array(r["center"]) - centre), i) for i, r in enumerate(rows)]
                near = [(dist, i) for dist, i in near if dist < (0.13 if name == "bin" else 0.04)]
                if not near:
                    print(f"  {name:10s} not detected")
                    continue
                # Several detections on one object: the best-scoring one, and how many.
                _, index = max(near, key=lambda item: rows[item[1]]["score"])
                used.update(i for _, i in near)
                row = rows[index]
                dist = np.linalg.norm(np.array(row["center"]) - centre)
                print(f"  {name:10s} '{row['name']}' score {row['score']:.2f}, {dist * 100:.1f} cm off, size {np.round(row['size'], 3).tolist()}" + (f"  (+{len(near) - 1} more on it)" if len(near) > 1 else ""))
            for i, row in enumerate(rows):
                if i not in used:
                    print(f"  on nothing: '{row['name']}' score {row['score']:.2f} at {np.round(row['center'], 2).tolist()} size {np.round(row['size'], 2).tolist()}")


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
