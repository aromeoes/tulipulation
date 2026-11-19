"""Pick objects and put them in the bin with DimOS's official skills, one arm, several objects.

    ./run.sh scripts/pick_trial.py --arm b601|xarm7|openyam [--layout "block@0.36,0 can@0.30,-0.15"]
                                   [--objects block,can] [--grasp stock] [--retries 3]

Official means: PickAndPlaceModule.scan_objects / pick_object / place_at with their default
settings (pre-grasp 10 cm, no grasp depth search) and DimOS's HeuristicGraspModule, aimed
with each gripper's measurements. For each object in turn: go to the scan pose, scan with
the catalog prompts of the objects on the table, pick the best-scoring detection carrying
the object's prompt, check against the simulator's true pose that it left the table, place
it in the bin (each object at its own spot), check that it ended inside. Prints one RESULT line per object.

pick_object is called again (up to --retries times in all) only when it reports that the
planner found no path: DimOS's IK starts from random seeds and fails now and then at poses
it reaches at other times. Every retry is counted in the result.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

import numpy as np  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", required=True)
    parser.add_argument("--layout", default="", help='e.g. "block@0.36,0 marker@0.30,0.15,90"')
    parser.add_argument("--objects", default="", help="which to pick, in order; default all")
    parser.add_argument("--grasp", default="stock", help="stock, or the spike's own: top, centered (B601)")
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--place-above", type=float, default=0.03,
                        help="release with the tool tip this far above its grasp height, metres")
    parser.add_argument("--scan-joints", default="", help="scan (and home) pose instead of the arm's own")
    parser.add_argument("--tag", default="")
    parser.add_argument("--trace", action="store_true", help="print the tip, object and gripper at 10 Hz during each pick")
    args = parser.parse_args()

    from dimos.manipulation.manipulation_skills import ManipulationSkills
    from dimos.manipulation.pick_and_place_module import PickAndPlaceModule
    from tulip_spike import bench
    from tulip_spike.arms import bench_for
    from tulip_spike.probe import BenchProbe

    layout = bench.parse_layout(args.layout) if args.layout else bench.layout_for(args.arm)
    targets = args.objects.split(",") if args.objects else list(layout)
    prompts = list(dict.fromkeys(bench.CATALOG[name]["prompt"] for name in layout))
    images = session.SPIKE_DIR / "images"
    print(f"arm {args.arm} grasp {args.grasp} layout {layout} prompts {prompts}")
    extra = {"scan_joints": [float(v) for v in args.scan_joints.split(",")]} if args.scan_joints else {}
    with session.running(bench_for(args.arm, layout=layout, grasp=args.grasp, **extra)) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        pick = coordinator.get_instance(PickAndPlaceModule)
        skills = coordinator.get_instance(ManipulationSkills)
        session.wait_for(lambda: probe.counts()["color_image"] > 15, 60, "camera frames")
        session.wait_for(lambda: len(probe.joints()) >= 7, 30, "joint state")
        time.sleep(2.0)
        probe.save_frame(str(images / f"pick_{args.arm}{args.tag}_scan"))
        gripper_joint = list(probe.joints())[-1]

        for name in targets:
            prompt = bench.CATALOG[name]["prompt"]
            line = f"RESULT {args.arm} {name}:"
            truth = probe.truth()
            start = truth[name]
            true_centre = np.array(start[:3]) + bench.CATALOG[name]["centre"]

            result = pick.scan_objects(prompts)
            if not result.metadata.get("objects"):
                time.sleep(1.0)
                result = pick.scan_objects(prompts)
            time.sleep(0.5)
            seen = probe.detections()["objects"]
            scanned = result.metadata.get("objects", [])
            for obj in scanned:
                info = seen.get(obj["object_id"], {})
                print(f"  scan: {obj['name']:14s} score {info.get('score', 0):.2f} centre {np.round(info.get('center', [0, 0, 0]), 3).tolist()} size {np.round(info.get('size', [0, 0, 0]), 3).tolist()}")
            matches = [(seen.get(o["object_id"], {}).get("score", 0.0), o["object_id"]) for o in scanned if o["name"] == prompt]
            if not matches:
                print(f"{line} detected NO (prompt '{prompt}'); picked -; placed -")
                continue
            score, object_id = max(matches)
            centre = np.array(seen[object_id]["center"])
            error = np.linalg.norm(centre - true_centre) * 100
            line += f" detected yes ('{prompt}' score {score:.2f}, error {error:.1f} cm, {len(matches)} with this label)"
            if error > 5.0:
                line += " [best-scoring detection is NOT the object]"

            probe.lowest()
            probe.history()
            message, tries = "", 0
            for tries in range(1, args.retries + 1):
                started = time.time()
                result = pick.pick_object(object_id)
                message = result.message
                print(f"  pick_object try {tries} ({time.time() - started:.1f} s): {message} {result.metadata}")
                if "found no path" not in message:
                    break
            for candidate in pick.get_grasp_candidates().candidates[:1]:
                p = candidate.pose.position
                grasp_z = p.z
                yaw = np.degrees(candidate.pose.orientation.to_euler().z)
                print(f"  grasp: tcp at ({p.x:.3f}, {p.y:.3f}, {p.z:.3f}), jaw yaw {yaw:.0f} deg; true centre {np.round(true_centre, 3).tolist()}")
            time.sleep(1.0)
            low = probe.lowest()
            print("  lowest point of the arm's tip body during the pick:", {k: np.round(v, 3).tolist() for k, v in low.items() if k in bench.TIP_BODIES})
            if args.trace:
                t0 = None
                for stamp, bodies, joint_values in probe.history():
                    t0 = t0 or stamp
                    tip = next((bodies[k] for k in bench.TIP_BODIES if k in bodies), [0, 0, 0])
                    print(f"    t {stamp - t0:5.1f}  tip {np.round(tip, 3).tolist()}  {name} {np.round(bodies.get(name, [0, 0, 0]), 3).tolist()}  gripper {joint_values.get(gripper_joint, 0):.4f}")
            held = probe.truth()[name]
            lifted = held[2] - start[2]
            print(f"  after pick: {name} at {np.round(held[:3], 3).tolist()}, lifted {lifted * 100:.1f} cm, gripper {probe.joints()[gripper_joint]:.4f}")
            probe.save_frame(str(images / f"pick_{args.arm}{args.tag}_{name}_after_pick"))
            said_complete = message.startswith("Pick complete")
            if lifted < 0.02:
                false_claim = " FALSE 'Pick complete'" if said_complete else ""
                print(f"{line}; picked NO after {tries} tr{'y' if tries == 1 else 'ies'} ({message[:150]}){false_claim}; placed -")
                # Leave the scene usable for the next object: let go, back to the scan pose.
                if said_complete:
                    print("  place_at to release:", pick.place_at(bench.BIN_CENTRE[0], bench.BIN_CENTRE[1], grasp_z + args.place_above).message)
                print("  open_gripper:", skills.open_gripper().message, "| go_home:", skills.go_home().message)
                time.sleep(1.0)
                continue
            line += f"; picked yes (try {tries}, lifted {lifted * 100:.1f} cm)"

            # Each object gets its own spot in the bin (6 cm apart along y): released on top of
            # one already there, the jaws cannot open fully and place_at stops.
            spot = bench.BIN_CENTRE[1] + 0.06 * (targets.index(name) % 3 - 1)
            place = (bench.BIN_CENTRE[0], spot, grasp_z + args.place_above)
            result = pick.place_at(*place)
            print(f"  place_at{tuple(round(v, 3) for v in place)}: {result.message}")
            if result.message != "Place complete":
                # PickAndPlaceModule still counts the object as held: a second place_at clears it.
                again = pick.place_at(place[0], place[1], place[2] + 0.02)
                print(f"  place_at again, 2 cm higher: {again.message}")
            time.sleep(2.0)
            end = probe.truth()[name]
            inside = bench.in_bin(end)
            probe.save_frame(str(images / f"pick_{args.arm}{args.tag}_{name}_after_place"))
            print(f"{line}; placed {'yes' if inside else 'NO'} (ends at {np.round(end[:3], 3).tolist()}; {result.message[:120]})")
            print("  go_home:", skills.go_home().message)
            time.sleep(1.0)


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
