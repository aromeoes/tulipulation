"""Which way does the gripper go? Commanded opening against the simulator's finger bodies.

    ./run.sh scripts/gripper_truth.py --arm b601|xarm7|openyam

Commands the gripper open, closed and open again through ManipulationSkills (the same calls
pick_object makes) and prints, each time, the gripper joint the coordinator reports and the
true distance between the two finger bodies in the simulator.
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
    args = parser.parse_args()

    from dimos.manipulation.manipulation_skills import ManipulationSkills
    from tulip_spike import bench
    from tulip_spike.arms import bench_for
    from tulip_spike.probe import BenchProbe

    with session.running(bench_for(args.arm, layout={})) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        skills = coordinator.get_instance(ManipulationSkills)
        session.wait_for(lambda: len(probe.joints()) >= 7, 60, "joint state")
        time.sleep(2.0)

        def report(label: str) -> None:
            truth = probe.truth()
            joint_name, value = list(probe.joints().items())[-1]
            for left, right in bench.FINGER_BODIES:
                if left in truth and right in truth:
                    gap = np.linalg.norm(np.array(truth[left][:3]) - truth[right][:3])
                    print(f"{label}: {joint_name} reported {value:.4f}; finger bodies {gap * 100:.2f} cm apart")

        report("at start")
        for label, call in (("open_gripper", skills.open_gripper), ("close_gripper", skills.close_gripper), ("open_gripper", skills.open_gripper)):
            message = call().message
            time.sleep(2.5)
            report(f"{label} ({message})")


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
