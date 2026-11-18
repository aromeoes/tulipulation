"""Is the hand where the planner thinks it is? Planner tip pose against the simulator's.

    ./run.sh scripts/tcp_truth.py --arm openyam [--poses "0.30,0,0.10 0.30,0.15,0.03,90"]  (x,y,z[,jaw yaw in degrees])

Moves the planning tip straight down to each position with move_to_pose and prints the
planner's tip position next to the simulator's true position of the arm's tip body, and
the joint values. Also saves the wrist picture at each pose (images/tcp_<arm>_<n>.png).
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

import numpy as np  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arm", required=True)
    parser.add_argument("--poses", default="0.30,0,0.12 0.30,0,0.04 0.30,0.15,0.04 0.20,0,0.12")
    parser.add_argument("--down", type=float, default=0.0, help="then a straight line down this far")
    parser.add_argument("--layout", default="")
    parser.add_argument("--keep-orientation", action="store_true", help="do not turn the hand down")
    args = parser.parse_args()

    from dimos.manipulation.manipulation_module import ManipulationModule
    from dimos.manipulation.manipulation_skills import ManipulationSkills
    from tulip_spike import bench
    from tulip_spike.arms import bench_for
    from tulip_spike.probe import BenchProbe

    with session.running(bench_for(args.arm, layout=bench.parse_layout(args.layout) if args.layout else None)) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        skills = coordinator.get_instance(ManipulationSkills)
        manipulation = coordinator.get_instance(ManipulationModule)
        session.wait_for(lambda: len(probe.joints()) >= 7, 60, "joint state")
        time.sleep(2.0)

        def report(label: str, index: int) -> None:
            time.sleep(1.5)
            xyz, rpy = session.tcp_pose(manipulation)
            truth = probe.truth()
            tips = {name: np.round(truth[name][:3], 4).tolist() for name in bench.TIP_BODIES if name in truth}
            print(f"{label}: planner tip {np.round(xyz, 4).tolist()} rpy {np.round(rpy, 1).tolist()}; simulator {tips}")
            print(f"   joints {[round(v, 4) for v in probe.joints().values()]}")
            probe.save_frame(str(session.SPIKE_DIR / "images" / f"tcp_{args.arm}_{index}"))

        report("scan pose", 0)
        for index, text in enumerate(args.poses.split(), start=1):
            x, y, z, *yaw = (float(v) for v in text.split(","))
            # Optional 5th number: tilt of the hand from straight down toward +x, degrees.
            tilt = -math.radians(yaw[1]) if len(yaw) > 1 else 0.0
            orientation = () if args.keep_orientation else (-math.pi, tilt, math.radians(yaw[0] if yaw else 0.0))
            for _ in range(3):
                result = skills.move_to_pose(x, y, z, *orientation)
                if "IK failed" not in str(getattr(result, "message", result)):
                    break
            print(f"move_to_pose({text}): {str(getattr(result, 'message', result))[:120]}")
            report(f"at ({text})", index)
            if args.down:
                # The last leg of a pick: a straight line down, collision checking off.
                result = manipulation.move_linear(dz=-args.down, check_collision=False)
                print(f"move_linear(dz=-{args.down}): plan {result.plan.succeeded} {result.plan.message}; execution {result.execution}")
                report(f"after the line down from ({text})", 100 + index)


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
