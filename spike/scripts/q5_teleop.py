"""Question 5: jog the hand with end-effector twists and open / close the gripper.

    ./run.sh scripts/q5_teleop.py [--linear 0.02] [--angular 0.3]

Publishes what DimOS's KeyboardTeleopModule publishes (TwistStamped on `ee_twist_command`,
Float32 on `gripper_command`) from the probe module, one axis at a time, and prints how the
hand actually moved (ManipulationModule's tip pose) next to what was asked.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

import numpy as np  # noqa: E402

#: The hand 0.25 m above the table, pointing straight down (seeed-arm-web's scan pose):
#: room to move in every direction.
JOG_START = [0.0, -1.61, -1.63, 1.5, 0.0, 0.0]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--linear", type=float, default=0.02, help="m/s")
    parser.add_argument("--angular", type=float, default=0.3, help="rad/s")
    parser.add_argument("--seconds", type=float, default=3.0)
    args = parser.parse_args()

    from scipy.spatial.transform import Rotation

    from dimos.manipulation.manipulation_module import ManipulationModule
    from tulip_spike.blueprint import b601_bench
    from tulip_spike.probe import BenchProbe

    with session.running(b601_bench(scan_joints=JOG_START)) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        manipulation = coordinator.get_instance(ManipulationModule)
        session.wait_for(lambda: len(probe.joints()) >= 7, 60, "joint state")
        time.sleep(2.0)

        def pose():
            state = next(iter(manipulation.get_state().groups.values())).end_effector_pose
            q = state.orientation
            return (
                np.array([state.position.x, state.position.y, state.position.z]),
                Rotation.from_quat([q.x, q.y, q.z, q.w]),
            )

        xyz, rot = pose()
        print(f"start: tcp {np.round(xyz, 4).tolist()} rpy deg {np.round(rot.as_euler('xyz', degrees=True), 1).tolist()}")
        print(f"tool axes in the world: x {np.round(rot.apply([1, 0, 0]), 2).tolist()} y {np.round(rot.apply([0, 1, 0]), 2).tolist()} z {np.round(rot.apply([0, 0, 1]), 2).tolist()}")
        print(f"\ntranslation, {args.linear} m/s for {args.seconds} s each (asked: {args.linear * args.seconds * 100:.1f} cm)")
        for name, axis in (("+x", [1, 0, 0]), ("-x", [-1, 0, 0]), ("+y", [0, 1, 0]), ("-y", [0, -1, 0]), ("+z", [0, 0, 1]), ("-z", [0, 0, -1])):
            before, rot_before = pose()
            sent = probe.jog([args.linear * v for v in axis], [0.0, 0.0, 0.0], args.seconds)
            time.sleep(0.8)
            after, rot_after = pose()
            moved = (after - before) * 100
            turned = np.degrees((rot_after * rot_before.inv()).magnitude())
            print(f"  twist linear {name}: {sent} messages, hand moved ({moved[0]:+.2f}, {moved[1]:+.2f}, {moved[2]:+.2f}) cm in the world, turned {turned:.1f} deg")

        print(f"\nrotation, {args.angular} rad/s for 2 s each (asked: {np.degrees(args.angular * 2):.1f} deg)")
        for name, axis in (("+x", [1, 0, 0]), ("-x", [-1, 0, 0]), ("+y", [0, 1, 0]), ("-y", [0, -1, 0]), ("+z", [0, 0, 1]), ("-z", [0, 0, -1])):
            before, rot_before = pose()
            sent = probe.jog([0.0, 0.0, 0.0], [args.angular * v for v in axis], 2.0)
            time.sleep(0.8)
            after, rot_after = pose()
            rotvec = np.degrees((rot_after * rot_before.inv()).as_rotvec())  # in the world frame
            drift = np.linalg.norm(after - before) * 100
            print(f"  twist angular {name}: {sent} messages, hand turned ({rotvec[0]:+.1f}, {rotvec[1]:+.1f}, {rotvec[2]:+.1f}) deg about world x, y, z; tip drifted {drift:.2f} cm")

        print("\ngripper (gripper_command: 1.0 open, 0.0 closed; finger_left is 0.0285 m open, 0 closed)")
        for opening in (0.0, 1.0, 0.5, 1.0):
            probe.gripper(opening)
            time.sleep(1.5)
            print(f"  gripper_command {opening}: arm/finger_left = {probe.joints()['arm/finger_left']:.4f} m")
        xyz, rot = pose()
        print(f"end: tcp {np.round(xyz, 4).tolist()} rpy deg {np.round(rot.as_euler('xyz', degrees=True), 1).tolist()}")


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
