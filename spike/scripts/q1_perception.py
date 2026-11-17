"""Question 1: does scan_objects find the duck, the block, the bottle and the bin?

    ./run.sh scripts/q1_perception.py [--view overview|upright|...] [--confidence 0.07]

Starts the simulated bench with the arm at a scan pose, saves the wrist camera picture,
calls PickAndPlaceModule.scan_objects (the skill an agent calls) with several prompt lists
and compares what the scene registration reports with the simulator's true object poses.
Writes images/q1_<view>_<n>.png (the picture with the detector's boxes) and prints a table.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

import numpy as np  # noqa: E402

#: Arm poses to look from. "overview": the whole bench, picture rotated a quarter turn
#: (the camera sits beside the gripper). "upright": the same with the wrist turned so the
#: far side of the table is at the top of the picture.
VIEWS = {
    "overview": [0.0, -0.70, -1.80, 1.50, 0.0, 0.0],
    "upright": [0.0, -0.50, -1.25, 1.50, 0.3, 1.5708],
    # The first try at an upright view: the bin is out of the picture.
    "upright_high": [0.0, -0.70, -1.80, 1.50, 0.0, 1.5708],
}
PROMPT_LISTS = [
    ["rubber duck", "block", "bottle", "bin"],
    ["yellow rubber duck", "blue block", "green bottle", "black box"],
    ["duck", "cube", "bottle", "tray"],
    ["toy", "blue cube", "plastic bottle", "container"],
    ["rubber duck", "wooden block", "bottle", "black box"],
]
#: Which labels count as which object, and the centre of each object's bounding box
#: relative to its body origin (the body origin is on the table, under the object).
TARGETS = {
    "duck": (("duck", "toy"), [0.0, 0.003, 0.0425]),
    "block": (("block", "cube"), [0.0, 0.0, 0.0225]),
    "bottle": (("bottle",), [0.0, 0.0, 0.10]),
    "bin": (("bin", "black box", "tray", "container"), [0.0, 0.0, 0.03]),
}


def annotate(image_path: Path, boxes: list[dict], prompts: list[str], out: Path) -> None:
    """Draw the detector's 2D boxes (the 2D message carries no usable label or score)."""
    import cv2

    image = cv2.imread(str(image_path))
    for box in boxes:
        x, y, w, h = box["box_xywh"]
        p1, p2 = (int(x - w / 2), int(y - h / 2)), (int(x + w / 2), int(y + h / 2))
        cv2.rectangle(image, p1, p2, (0, 255, 0), 1)
    cv2.imwrite(str(out), image)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--view", default="overview")
    parser.add_argument("--joints", default="", help="six joint angles, instead of a named view")
    parser.add_argument("--confidence", type=float, default=0.07)
    args = parser.parse_args()
    joints = [float(v) for v in args.joints.split(",")] if args.joints else VIEWS[args.view]

    from dimos.manipulation.pick_and_place_module import PickAndPlaceModule
    from tulip_spike.blueprint import b601_bench
    from tulip_spike.probe import BenchProbe

    images = session.SPIKE_DIR / "images"
    blueprint = b601_bench(scan_joints=joints, detector_confidence=args.confidence)
    with session.running(blueprint) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        pick = coordinator.get_instance(PickAndPlaceModule)
        session.wait_for(lambda: probe.counts()["color_image"] > 15, 60, "camera frames")
        time.sleep(2.0)  # let the objects settle and tf fill
        truth = probe.truth()
        raw = images / f"q1_{args.view}_camera"
        print("frame", probe.save_frame(str(raw)))
        print(f"view {args.view} joints {joints} confidence {args.confidence}")
        for index, prompts in enumerate(PROMPT_LISTS):
            started = time.time()
            result = pick.scan_objects(prompts)
            if not result.metadata.get("objects"):  # the first scan can miss the camera transform
                time.sleep(1.0)
                result = pick.scan_objects(prompts)
            elapsed = time.time() - started
            time.sleep(0.5)
            seen = probe.detections()
            scanned = {obj["object_id"]: obj["name"] for obj in result.metadata.get("objects", [])}
            print(f"\nprompts {prompts}: {result.message} in {elapsed:.1f} s")
            annotate(raw.with_suffix(".png"), seen["boxes"], prompts, images / f"q1_{args.view}_{index}.png")
            rows = [
                {"id": object_id, **seen["objects"].get(object_id, {"name": name})}
                for object_id, name in scanned.items()
            ]
            for row in rows:
                print("  detected", json.dumps({k: (np.round(v, 3).tolist() if isinstance(v, list) else v) for k, v in row.items()}))
            for target, (words, offset) in TARGETS.items():
                true_centre = np.array(truth[target][:3]) + offset
                matches = [
                    row for row in rows
                    if "center" in row and any(word in row["name"].lower() for word in words)
                ]
                if not matches:
                    print(f"  {target:7s} NOT DETECTED")
                    continue
                # With several boxes under one label, report the one nearest the truth and say so.
                best = min(matches, key=lambda row: np.linalg.norm(np.array(row["center"]) - true_centre))
                error = np.array(best["center"]) - true_centre
                print(
                    f"  {target:7s} label '{best['name']}' score {best['score']:.2f}  "
                    f"estimated {np.round(best['center'], 3).tolist()}  true {np.round(true_centre, 3).tolist()}  "
                    f"error xy {np.linalg.norm(error[:2]) * 100:.1f} cm, 3D {np.linalg.norm(error) * 100:.1f} cm  "
                    f"size {np.round(best['size'], 3).tolist()}  ({len(matches)} match(es))"
                )


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
