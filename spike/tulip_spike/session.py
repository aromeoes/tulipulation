"""Start the spike's blueprint from a script, isolated from every other DimOS on the machine.

Import this before anything from `dimos`: it sets the environment DimOS's global config
reads at import time.

- SIMULATION=mujoco: nothing here ever addresses hardware (the coordinator's only hardware
  is the `sim_mujoco` adapter).
- ZENOH_DOMAIN: this run's streams and RPC live under their own zenoh prefix, so a DimOS
  Desktop or another run on this machine cannot hear its commands or feed it data.
- DIMOS_RUN_LOG_DIR: DimOS's per-process run logs go to spike/logs/dimos (ignored by git).
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sys
import time

SPIKE_DIR = Path(__file__).resolve().parents[1]
os.environ["SIMULATION"] = "mujoco"
os.environ.setdefault("ZENOH_DOMAIN", f"tulipspike-{os.getpid()}")
os.environ.setdefault("MUJOCO_GL", "egl")
os.environ["VIEWER"] = "none"
# DimOS's own JSONL run logs: here, not in the DimOS checkout's logs/ folder.
os.environ.setdefault("DIMOS_RUN_LOG_DIR", str(SPIKE_DIR / "logs" / "dimos"))
# Worker processes import tulip_spike (and seeed_arm_web's grasp module) by name.
_paths = [str(SPIKE_DIR), "/home/tule/dimos/seeed-arm-web"]
os.environ["PYTHONPATH"] = os.pathsep.join(
    [*_paths, *filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))]
)
for _path in _paths:
    if _path not in sys.path:
        sys.path.insert(0, _path)


@contextmanager
def running(blueprint):
    """Build the blueprint, yield its coordinator, stop every module on the way out."""
    from dimos.core.coordination.module_coordinator import ModuleCoordinator
    from dimos.protocol.service.system_configurator import base as configurator

    # DimOS offers host changes at start (zenoh's locked-memory limit: `sudo prlimit` and a
    # file under /etc) and, with no terminal to ask, applies them. Report only.
    _configure = configurator.configure_system
    configurator.configure_system = lambda checks, check_only=False: _configure(checks, check_only=True)

    started = time.time()
    coordinator = ModuleCoordinator.build(blueprint)
    print(f"[session] blueprint up in {time.time() - started:.1f} s, pid {os.getpid()}", flush=True)
    try:
        yield coordinator
    finally:
        print("[session] stopping", flush=True)
        coordinator.stop()
        print("[session] stopped", flush=True)


def wait_for(predicate, timeout: float, what: str, interval: float = 0.2):
    """Poll `predicate` until it returns something truthy; raise after `timeout` seconds."""
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise TimeoutError(f"timed out after {timeout} s waiting for {what}")


def tcp_pose(manipulation) -> tuple[list[float], list[float]]:
    """The planning tip's pose from ManipulationModule: ([x, y, z], [roll, pitch, yaw] in degrees)."""
    from scipy.spatial.transform import Rotation

    state = next(iter(manipulation.get_state().groups.values()))
    pose = state.end_effector_pose
    q = pose.orientation
    euler = Rotation.from_quat([q.x, q.y, q.z, q.w]).as_euler("xyz", degrees=True)
    return [pose.position.x, pose.position.y, pose.position.z], [float(v) for v in euler]
