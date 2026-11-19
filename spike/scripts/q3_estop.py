"""Question 3: e-stop and operator hold on the control coordinator, called during motion.

    ./run.sh scripts/q3_estop.py

A: twist jog, e-stop in the middle, try to acknowledge while latched, clear, acknowledge.
B: planned trajectory (move_to_joints), e-stop in the middle, clear, check nothing resumes.
C: operator hold (route "manual") during a jog, then acknowledge.
Prints the hand position over time so the stop is visible.
"""

from __future__ import annotations

from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

HOLD = "operator_hold"


def main() -> None:
    from dimos.manipulation.manipulation_module import ManipulationModule
    from dimos.manipulation.manipulation_skills import ManipulationSkills
    from tulip_spike.blueprint import SCAN_JOINTS, b601_bench
    from tulip_spike.probe import BenchProbe

    with session.running(b601_bench()) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        control = coordinator.get_instance("ControlCoordinator")
        manipulation = coordinator.get_instance(ManipulationModule)
        skills = coordinator.get_instance(ManipulationSkills)
        session.wait_for(lambda: len(probe.joints()) >= 7, 60, "joint state")
        time.sleep(2.0)
        t0 = time.time()

        def now() -> str:
            return f"t={time.time() - t0:6.2f}s"

        def where() -> str:
            xyz, _ = session.tcp_pose(manipulation)
            joints = probe.joints()
            return f"tcp ({xyz[0]:.4f}, {xyz[1]:.4f}, {xyz[2]:.4f})  joint1 {joints['arm/joint1']:+.4f}"

        def watch(seconds: float, label: str, step: float = 0.5) -> None:
            end = time.time() + seconds
            while time.time() < end:
                print(f"  {now()} [{label}] {where()}")
                time.sleep(step)

        def hold_status() -> str:
            status = control.task_invoke(HOLD, "get_status")
            return f"hold on={status.on} route={status.route!r} reason={status.reason!r} estopped={status.estopped} unheld={status.unheld}"

        def jog(seconds: float) -> float:
            """Jog +y at 3 cm/s; returns how far the hand moved in y (m)."""
            before, _ = session.tcp_pose(manipulation)
            probe.jog([0.0, 0.03, 0.0], [0.0, 0.0, 0.0], seconds)
            time.sleep(0.6)
            after, _ = session.tcp_pose(manipulation)
            return after[1] - before[1]

        print("tasks:", control.list_tasks())
        print("operator_hold card:", control.describe_task(HOLD))
        print("start:", where(), "|", hold_status())

        print("\n== A: e-stop during a twist jog (+y at 3 cm/s for 6 s, e-stop after 2 s)")
        thread = threading.Thread(target=probe.jog, args=([0.0, 0.03, 0.0], [0.0, 0.0, 0.0], 6.0))
        thread.start()
        watch(2.0, "jogging")
        print(f"  {now()} set_estop(True) ->", control.set_estop(True))
        watch(3.0, "e-stopped, twists still arriving")
        print("  ", hold_status())
        status = control.task_invoke(HOLD, "acknowledge")
        print(f"  acknowledge while latched -> on={status.on} estopped={status.estopped} (refused if still on)")
        thread.join()
        print(f"  {now()} jog thread finished; active tasks {control.get_active_tasks()}")
        print(f"  {now()} set_estop(False) ->", control.set_estop(False))
        time.sleep(0.5)
        print("  ", hold_status())
        print(f"  jog 2 s with the e-stop cleared but the hold not acknowledged: moved {jog(2.0) * 100:+.2f} cm")
        status = control.task_invoke(HOLD, "acknowledge")
        print(f"  acknowledge -> on={status.on}")
        print(f"  jog 2 s after acknowledge: moved {jog(2.0) * 100:+.2f} cm")

        print("\n== B: e-stop during a planned trajectory (joint1 to +0.6 rad)")
        target = list(SCAN_JOINTS)
        target[0] = 0.6
        result: dict = {}

        def move() -> None:
            try:
                result["value"] = skills.move_to_joints(",".join(str(v) for v in target))
            except Exception as error:  # the RPC may raise when the motion is cut
                result["value"] = f"raised {type(error).__name__}: {error}"

        thread = threading.Thread(target=move)
        thread.start()
        time.sleep(1.0)  # planning
        watch(1.5, "trajectory")
        print(f"  {now()} set_estop(True) ->", control.set_estop(True))
        watch(2.5, "e-stopped")
        thread.join(timeout=60)
        value = result.get("value")
        print(f"  move_to_joints returned: {getattr(value, 'message', value)}")
        print(f"  {now()} set_estop(False) ->", control.set_estop(False))
        watch(2.0, "cleared, hold on")
        print("  ", hold_status())
        status = control.task_invoke(HOLD, "acknowledge")
        print(f"  acknowledge -> on={status.on}")
        watch(2.0, "acknowledged (does the old trajectory resume?)")
        value = skills.move_to_joints(",".join(str(v) for v in SCAN_JOINTS))
        print(f"  new move_to_joints back to the scan pose: {value.message}")
        print("  ", where())

        print("\n== C: operator hold (manual) during a jog, no e-stop")
        thread = threading.Thread(target=probe.jog, args=([0.0, 0.03, 0.0], [0.0, 0.0, 0.0], 5.0))
        thread.start()
        watch(1.5, "jogging")
        status = control.task_invoke(HOLD, "request", {"route": "manual", "reason": "spike test"})
        print(f"  {now()} request(manual) -> on={status.on} route={status.route!r} reason={status.reason!r}")
        watch(3.0, "held, twists still arriving")
        thread.join()
        print("  ", hold_status(), "| active tasks", control.get_active_tasks())
        status = control.task_invoke(HOLD, "acknowledge")
        print(f"  acknowledge -> on={status.on}")
        print(f"  jog 2 s after acknowledge: moved {jog(2.0) * 100:+.2f} cm")


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
