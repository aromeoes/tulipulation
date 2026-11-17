"""Where can an arm hold its hand straight down? DimOS's own IK, from the scan pose.

    ./run.sh scripts/reach_probe.py --arm b601|xarm7|openyam

Starts the bench with that arm and asks ManipulationModule.plan_to_poses (what pick_object calls
for the pre-grasp pose: IK, then a path from the scan pose) for top-down poses of the planning tip on a grid:
distance from the base x, height z, and the jaws' yaw. Nothing moves.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

XS = [0.12, 0.15, 0.18, 0.21, 0.24, 0.27, 0.30, 0.33, 0.36, 0.39, 0.42, 0.45, 0.48]
ZS = [0.01, 0.05, 0.10, 0.13, 0.16, 0.20, 0.25]
YAWS = [0.0, 45.0, 90.0]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", required=True)
    parser.add_argument("--y", type=float, default=0.0)
    args = parser.parse_args()

    from dimos.manipulation.manipulation_module import ManipulationModule
    from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
    from dimos.msgs.geometry_msgs.Quaternion import Quaternion
    from dimos.msgs.geometry_msgs.Vector3 import Vector3
    from tulip_spike.arms import bench_for
    from tulip_spike.probe import BenchProbe

    with session.running(bench_for(args.arm)) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        manipulation = coordinator.get_instance(ManipulationModule)
        session.wait_for(lambda: len(probe.joints()) >= 7, 60, "joint state")
        time.sleep(2.0)
        group = manipulation.list_planning_groups()[0].id
        print(f"arm {args.arm}, group {group}, y = {args.y}; 1 = plan found, . = IK failed, p = IK found but no path")
        for yaw in YAWS:
            print(f"\njaw yaw {yaw:.0f} deg      z: " + "  ".join(f"{z:.2f}" for z in ZS))
            for x in XS:
                row = []
                for z in ZS:
                    pose = PoseStamped(
                        frame_id="world",
                        position=Vector3(x, args.y, z),
                        orientation=Quaternion.from_euler(Vector3(-math.pi, 0.0, math.radians(yaw))),
                    )
                    result = manipulation.plan_to_poses({group: pose})
                    row.append("  1 " if result.succeeded else ("  . " if "IK failed" in result.message else "  p "))
                print(f"  x {x:.2f}             " + "  ".join(row), flush=True)


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
