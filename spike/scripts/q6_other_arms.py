"""Question 6: the same bench with a UFACTORY xArm7 or an OpenYAM instead of the B601.

    ./run.sh scripts/q6_other_arms.py --arm xarm7|openyam [--pick duck --prompt "rubber duck"]

Starts the bench with that arm through DimOS, saves the wrist picture, scans, moves the arm
with the planner (joint 1 out and back), jogs it with twists, works the gripper, and with
--pick tries pick_object and place_at into the bin.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

import numpy as np  # noqa: E402

PROMPTS = ["rubber duck", "blue block", "bottle", "black box"]
CENTRES = {"rubber duck": ("duck", [0.0, 0.003, 0.0425]), "blue block": ("block", [0.0, 0.0, 0.0225]),
           "bottle": ("bottle", [0.0, 0.0, 0.10]), "black box": ("bin", [0.0, 0.0, 0.03])}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", required=True)
    parser.add_argument("--pick", default="", help="object to pick and put in the bin")
    parser.add_argument("--prompt", default="rubber duck")
    parser.add_argument("--at", default="", help="move the picked object to x,y first")
    parser.add_argument("--pregrasp", type=float, default=0.10)
    parser.add_argument("--place", default="0.17,0.0,0.14")
    parser.add_argument("--grasp", default="stock", help="stock or top")
    parser.add_argument("--joints", default="", help="start pose instead of the arm's scan pose")
    parser.add_argument("--tag", default="")
    parser.add_argument("--gripper-first", type=float, default=-1.0,
                        help="command this gripper opening (0..1) before the planner moves")
    parser.add_argument("--depth-search", type=float, default=0.0,
                        help="PickAndPlaceModule.grasp_depth_search, metres (stock: 0)")
    parser.add_argument("--unfixed", action="store_true",
                        help="OpenYAM only: DimOS's planning model without the spike's fix")
    args = parser.parse_args()

    from dimos.manipulation.manipulation_module import ManipulationModule
    from dimos.manipulation.manipulation_skills import ManipulationSkills
    from dimos.manipulation.pick_and_place_module import PickAndPlaceModule
    from tulip_spike import bench
    from tulip_spike.arms import BENCHES
    from tulip_spike.probe import BenchProbe

    layout = {**bench.LAYOUT, args.pick: tuple(float(v) for v in args.at.split(","))} if args.at else None
    images = session.SPIKE_DIR / "images"
    extra = {"fixed": False} if args.unfixed else {}
    blueprint = BENCHES[args.arm](
        layout=layout, pregrasp_offset=args.pregrasp, grasp_depth_search=args.depth_search,
        grasp=args.grasp,
        scan_joints=[float(v) for v in args.joints.split(",")] if args.joints else None,
        **extra,
    )
    with session.running(blueprint) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        pick = coordinator.get_instance(PickAndPlaceModule)
        skills = coordinator.get_instance(ManipulationSkills)
        manipulation = coordinator.get_instance(ManipulationModule)
        session.wait_for(lambda: probe.counts()["color_image"] > 15, 60, "camera frames")
        session.wait_for(lambda: len(probe.joints()) >= 7, 30, "joint state")
        time.sleep(2.0)
        truth = probe.truth()
        joints = probe.joints()
        names = list(joints)
        print("joints:", {k: round(v, 4) for k, v in joints.items()})
        print("truth:", {k: [round(x, 3) for x in v[:3]] for k, v in truth.items()})
        print("frame:", probe.save_frame(str(images / f"q6_{args.arm}{args.tag}_wrist")))
        xyz, rpy = session.tcp_pose(manipulation)
        print(f"tcp {np.round(xyz, 3).tolist()} rpy {np.round(rpy, 1).tolist()}")

        # Motion first: a scan registers what it finds as planner obstacles.
        if not args.pick:
            arm_names = names[:-1]
            if args.gripper_first >= 0.0:
                probe.gripper(args.gripper_first)
                time.sleep(2.0)
                print(f"gripper_command {args.gripper_first} first: {names[-1]} = {probe.joints()[names[-1]]:.4f}")
            start = [joints[n] for n in arm_names]
            target = list(start)
            target[0] += 0.4
            value = skills.move_to_joints(",".join(f"{v:.5f}" for v in target))
            print(f"move_to_joints(joint1 +0.4): {getattr(value, 'message', value)}; joint1 now {probe.joints()[arm_names[0]]:+.4f}")
            value = skills.move_to_joints(",".join(f"{v:.5f}" for v in start))
            print(f"move_to_joints(back): {getattr(value, 'message', value)}; joint1 now {probe.joints()[arm_names[0]]:+.4f}")
            # A pose goal (IK + joint-space plan) and a straight Cartesian line, then back.
            xyz, rpy = session.tcp_pose(manipulation)
            goal = [xyz[0] + 0.05, xyz[1] + 0.05, xyz[2] - 0.03]
            value = skills.move_to_pose(*goal)
            reached, _ = session.tcp_pose(manipulation)
            print(f"move_to_pose({np.round(goal, 3).tolist()}): {getattr(value, 'message', value)}; tcp now {np.round(reached, 3).tolist()}, error {np.linalg.norm(np.array(reached) - goal) * 1000:.1f} mm")
            value = manipulation.move_linear(dz=0.05, check_collision=True)
            after, _ = session.tcp_pose(manipulation)
            print(f"move_linear(dz=+0.05): {value}; tcp moved {np.round((np.array(after) - reached) * 100, 2).tolist()} cm")
            value = skills.move_to_joints(",".join(f"{v:.5f}" for v in start))
            print(f"move_to_joints(back): {getattr(value, 'message', value)}")
            for label, linear, angular in (("linear +z 3 cm/s", [0, 0, 0.03], [0, 0, 0]), ("linear +y 3 cm/s", [0, 0.03, 0], [0, 0, 0]), ("angular +z 0.3 rad/s", [0, 0, 0], [0, 0, 0.3])):
                before, rpy_before = session.tcp_pose(manipulation)
                probe.jog([float(v) for v in linear], [float(v) for v in angular], 2.0)
                time.sleep(0.8)
                after, rpy_after = session.tcp_pose(manipulation)
                print(f"jog {label} for 2 s: moved {np.round((np.array(after) - before) * 100, 2).tolist()} cm, rpy {np.round(rpy_before, 1).tolist()} -> {np.round(rpy_after, 1).tolist()}")
            for opening in (0.0, 1.0):
                probe.gripper(opening)
                time.sleep(2.0)
                print(f"gripper_command {opening}: {names[-1]} = {probe.joints()[names[-1]]:.4f}")
            probe.save_frame(str(images / f"q6_{args.arm}{args.tag}_wrist_after"))
            value = skills.move_to_joints(",".join(f"{v:.5f}" for v in start))
            print(f"move_to_joints(back to the scan pose): {getattr(value, 'message', value)}")
            time.sleep(1.0)


        result = pick.scan_objects(PROMPTS)
        if not result.metadata.get("objects"):
            time.sleep(1.0)
            result = pick.scan_objects(PROMPTS)
        time.sleep(0.5)
        seen = probe.detections()["objects"]
        print("scan:", result.message)
        scanned = result.metadata.get("objects", [])
        for obj in scanned:
            info = seen.get(obj["object_id"], {})
            line = f"  {obj['name']:12s} score {info.get('score', 0):.2f} centre {np.round(info.get('center', [0, 0, 0]), 3).tolist()}"
            if obj["name"] in CENTRES and "center" in info:
                body, offset = CENTRES[obj["name"]]
                error = np.array(info["center"]) - (np.array(truth[body][:3]) + offset)
                line += f"  error xy {np.linalg.norm(error[:2]) * 100:.1f} cm, 3D {np.linalg.norm(error) * 100:.1f} cm"
            print(line)

        if not args.pick:
            return
        candidates = [(seen.get(o["object_id"], {}).get("score", 0.0), o["object_id"]) for o in scanned if o["name"] == args.prompt]
        if not candidates:
            print("RESULT: failed at scan, nothing detected")
            return
        score, object_id = max(candidates)
        start = truth[args.pick]
        started = time.time()
        result = pick.pick_object(object_id)
        print(f"pick_object ({time.time() - started:.1f} s): {result.message} {result.metadata}")
        for candidate in pick.get_grasp_candidates().candidates[:1]:
            p = candidate.pose.position
            print(f"  grasp candidate: tcp at ({p.x:.3f}, {p.y:.3f}, {p.z:.3f})")
        time.sleep(1.0)
        held = probe.truth()[args.pick]
        print(f"{args.pick} after pick at {np.round(held[:3], 3).tolist()}: lifted {(held[2] - start[2]) * 100:.1f} cm; gripper {probe.joints()[names[-1]]:.4f}")
        probe.save_frame(str(images / f"q6_{args.arm}_after_pick"))
        if held[2] - start[2] < 0.02:
            print("RESULT: pick FAILED, the object did not leave the table")
            return
        place = [float(v) for v in args.place.split(",")]
        result = pick.place_at(*place)
        print(f"place_at{tuple(place)}: {result.message}")
        time.sleep(2.0)
        end = probe.truth()[args.pick]
        inside = bench.in_bin(end)
        print(f"{args.pick} ends at {np.round(end[:3], 3).tolist()}: {'INSIDE the bin' if inside else 'NOT in the bin'}")
        probe.save_frame(str(images / f"q6_{args.arm}_after_place"))
        print(f"RESULT: pick ok, place {'ok' if inside else 'FAILED'}")


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
