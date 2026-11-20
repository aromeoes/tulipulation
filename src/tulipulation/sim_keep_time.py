"""The simulation keeps time on a machine without a GPU.

DimOS's MuJoCo engine draws the camera pictures inside its physics loop: every due picture is drawn before the
next physics step, and the loop never makes up the time a picture took. With a GPU a picture takes a few
milliseconds. Drawn in software it takes 100 ms and more, so simulated time falls behind the clock: the arm moves
in slow motion and wall-clock time limits in DimOS run out before a movement ends.

`keeping_time(engine_class)` returns a subclass of the stock engine that, after the pictures of a step were
drawn, runs the physics steps that came due meanwhile, with the same hooks and controls as a stock step. Simulated
time then follows the clock; what is lost is smoothness inside the time of one picture, not speed. Nothing else of
the engine is changed, and it is only used in the no-GPU mode (bench_sim.py): with a GPU the stock engine runs.
"""

from __future__ import annotations

import time
from typing import Any

#: Never try to make up more than this much simulated time: after a long stall the clock moves on instead.
MAX_BEHIND_S = 0.5
#: Physics steps made up after one stock step, at most (keeps one pass through the loop short).
MAX_STEPS_PER_PASS = 400


def keeping_time(stock_engine: Any, make_up: bool = True, pretend_draw_s: float = 0.0) -> Any:
    """`make_up=False` and `pretend_draw_s` are for checks on a machine with a GPU: the first leaves the lost time
    lost (as the stock engine does), the second makes every picture take that long, as software drawing does."""
    import mujoco

    class KeepsTime(stock_engine):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._kt_clock: float | None = None   # wall time that step 0 stands for
            self._kt_steps = 0                     # physics steps since then
            self.kept = {"steps": 0, "made_up": 0, "skipped_s": 0.0, "hook_errors": 0, "since": time.time()}

        def _render_cameras(self, now: float, cam_renderers: dict[str, Any]) -> None:
            before = [state.last_render_time for state in cam_renderers.values()] if pretend_draw_s else None
            super()._render_cameras(now, cam_renderers)
            if before is not None:
                drawn = sum(1 for was, state in zip(before, cam_renderers.values()) if state.last_render_time != was)
                if drawn:
                    time.sleep(pretend_draw_s * drawn)
            self._keep_time()

        def _keep_time(self) -> None:
            # the stock loop steps at its control frequency, one physics step each time
            dt = 1.0 / float(self._control_frequency)
            wall = time.time()
            self._kt_steps += 1
            self.kept["steps"] += 1
            if self._kt_clock is None:
                self._kt_clock, self._kt_steps = wall, 0
                return
            if not make_up:
                return
            behind = int((wall - self._kt_clock) / dt) - self._kt_steps
            limit = int(MAX_BEHIND_S / dt)
            if behind > limit:   # too far behind to make up (the machine was busy elsewhere): the clock moves on
                self._kt_clock += (behind - limit) * dt
                self.kept["skipped_s"] += (behind - limit) * dt
                behind = limit
            for _ in range(max(0, min(behind, MAX_STEPS_PER_PASS))):
                # the step the stock loop makes, without its pictures and its sleep
                try:
                    if self._on_before_step is not None:
                        self._on_before_step(self)
                    self._apply_control()
                    mujoco.mj_step(self._model, self._data)
                    self._update_joint_state()
                    if self._on_after_step is not None:
                        self._on_after_step(self)
                except Exception:   # as in the stock loop: a failing hook must not end the simulation
                    self.kept["hook_errors"] += 1
                self._kt_steps += 1
                self.kept["steps"] += 1
                self.kept["made_up"] += 1

    return KeepsTime
