"""Why does the planner refuse the OpenYAM's start state? No simulator, no modules.

    ./run.sh scripts/diag_openyam_planner.py [--gripper 0.0594] [--joints j1,...,j6] [--vendor]

Builds the planning world the way ManipulationModule does (create_world +
create_planning_specs + load_model + finalize), puts the arm at the given joints and
asks RoboPlan directly: is the configuration within the position limits, is it in
collision, and which link pairs touch.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402,F401  (sets the environment before dimos loads)

import numpy as np  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--joints", default="0,0.3,1.35,-1.6,0,0")
    parser.add_argument("--gripper", type=float, default=0.0594)
    parser.add_argument("--vendor", action="store_true", help="DimOS's unmodified OpenYAM model")
    parser.add_argument("--fixed", default="", help="the spike's model: yes, limits or exclusions")
    args = parser.parse_args()
    arm = [float(v) for v in args.joints.split(",")]

    from dimos.manipulation.manipulation_module import ManipulationModuleConfig
    from dimos.manipulation.planning.factory import create_planning_specs, create_world
    from dimos.msgs.sensor_msgs.JointState import JointState
    from dimos.robot.manipulators.openyam.config import make_openyam_model_config

    if args.vendor:
        model = make_openyam_model_config(robot="arm")
    else:
        from tulip_spike import arms

        model = arms.openyam_model(arm, fixed={"": False, "yes": True}.get(args.fixed, args.fixed))
    defaults = ManipulationModuleConfig(model=model, visualization={"backend": "none"})
    world = create_world(backend=defaults.world_backend, visualization=defaults.visualization)
    specs = create_planning_specs(
        world=world,
        world_backend=defaults.world_backend,
        planner=defaults.planner,
        kinematics=defaults.kinematics,
        trajectory_parametrization=defaults.trajectory_parametrization,
    )
    monitor = specs.world_monitor
    monitor.load_model(model)
    monitor.finalize(None)
    print("world backend", defaults.world_backend, "planner", type(specs.planner).__name__)
    print("model joint names", list(model.joint_names))

    scene = world._require_scene()
    names = list(scene.getJointNames())
    full_names = list(scene.getJointNamesWithMimics())
    print("scene joints", names)
    print("scene joints with mimics", full_names)
    low, high = (np.asarray(v) for v in scene.getPositionLimitVectors())
    print("position limits low ", np.round(low, 4).tolist())
    print("position limits high", np.round(high, 4).tolist())

    # The world takes the model config's joints only: the finger joint (arm/joint7) is refused.
    state = JointState(name=list(model.joint_names), position=arm)
    world.sync_from_joint_state(state)
    ctx = world.get_live_context()
    print("live context q", np.round(ctx.q, 4).tolist(), "for", list(world._get_model_data().config.joint_names))
    q = world._full_scene_q(ctx)
    print("full scene q", np.round(q, 4).tolist())
    native = world._query_context(ctx)
    print("hasCollisions", bool(native.hasCollisions(q)))
    scene.setJointPositions(q)
    print("isValidConfiguration", bool(scene.isValidConfiguration(q)))
    outside = [(n, float(v), float(a), float(b)) for n, v, a, b in zip(names, q, low, high) if not a - 1e-9 <= v <= b + 1e-9]
    print("outside position limits:", outside or "none")

    # The finger joint is not part of the world's state: what if it had another value?
    finger = names.index("arm/joint7") if "arm/joint7" in names else None
    if finger is not None:
        for value in (0.0, 0.01081, 0.011, 0.035, 0.0594, 0.0594641):
            trial = q.copy()
            trial[finger] = value
            print(f"finger {value}: isValidConfiguration {bool(scene.isValidConfiguration(trial))}  "
                  f"hasCollisions {bool(native.hasCollisions(trial, True))}", flush=True)

    try:
        result = specs.planner.plan_joint_path(
            world, JointState(name=list(model.joint_names), position=arm),
            JointState(name=list(model.joint_names), position=[arm[0] + 0.4, *arm[1:]]), timeout=5.0,
        )
        print("plan joint1 +0.4:", result.status, result.message, "waypoints", len(result.path or []))
    except RuntimeError as error:  # ManipulationModule reports this as "Planning failed: ..."
        print("plan joint1 +0.4: RuntimeError:", error)


if __name__ == "__main__":
    main()
