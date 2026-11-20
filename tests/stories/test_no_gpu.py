"""S6: on a server without a GPU the simulation still keeps time, the app says pictures are slower, and jogging and
the 3D view work at 2 to 5 camera pictures a second.

This machine has a GPU, so the run is given the same mode by a project setting (`software_sim`): 5 pictures a
second, no shadows, the engine that makes up the time each picture takes, and every picture made to take 120 ms as
software drawing does. That exercises the logic, not the speed of a real server (docs/docker.md has those numbers).
"""

from __future__ import annotations

import json
import time

from conftest import OUT, SCREENS, api, open_project, point, story, story_project, wait_until

LINE = "MuJoCo · No GPU on this server: camera pictures are slower"


def test_S6_without_a_gpu_the_bench_keeps_time(page, dimos):
    from test_slice1 import test_T1_keyboard_moves_all_six_axes, test_V2_3d_view_follows_the_arm

    project = story_project()
    api("PUT", f"projects/{project['id']}", {"software_sim": {"camera_hz": 5, "shadows": False, "pretend_draw_ms": 120}})
    report: dict = {}
    try:
        if dimos.active().get("running"):
            dimos.stop()
            wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
        story("S6")
        open_project(page, dimos, project)
        page.wait_js("tulip.ready && tulip.world() && tulip.world().shown()", 120, "the bench")
        start = dimos.rpc("mujocosimmodule", "sim_status")
        assert start["mode"] == "software" and start["settings"] == {"camera_hz": 5, "shadows": False, "keeps_time": True}, start
        # the camera picture arrives 2 to 5 times a second
        first = page.js("tulip.live.images[0]")
        page.pump(6.0)
        rate = (page.js("tulip.live.images[0]") - first) / 6.0
        report["pictures_a_second"] = round(rate, 2)
        assert 2.0 <= rate <= 6.0, f"{rate:.1f} pictures a second"
        # simulated time follows the clock although every picture stops the physics loop for 120 ms
        a = dimos.rpc("mujocosimmodule", "sim_clock")
        time.sleep(8.0)
        b = dimos.rpc("mujocosimmodule", "sim_clock")
        factor = (b[0] - a[0]) / (b[1] - a[1])
        status = dimos.rpc("mujocosimmodule", "sim_status")
        report.update(real_time_factor=round(factor, 3), status=status)
        assert 0.95 <= factor <= 1.05, f"the simulation runs at {factor:.2f} of real time"
        assert status["made_up_steps"] > 0.3 * status["steps"] and status["hook_errors"] == 0 and status["skipped_s"] < 1.0, status
        # what the page says when the server reports no GPU (state.sim.gpu: false; this machine's server has one)
        assert page.js("document.getElementById('band-say').textContent") == "MuJoCo"
        page.js("tulip.sim.gpu = false; tulip.band()")
        said = page.js("document.getElementById('band-say').textContent")
        report["band"] = said
        assert said == LINE, said
        page.shot(SCREENS / "no-gpu-band.png")
        point(page, "#band", 3.5, "the app says the pictures are slower")
        # the 3D view and the keyboard jog at this picture rate
        test_V2_3d_view_follows_the_arm(page, dimos)
        test_T1_keyboard_moves_all_six_axes(page, dimos)
        report["after_jog"] = dimos.rpc("mujocosimmodule", "sim_status")
        assert report["after_jog"]["real_time_factor"] > 0.95, report["after_jog"]
        page.js("tulip.sim.gpu = true; tulip.band()")
        story()
    finally:
        (OUT / "S6_no_gpu.json").write_text(json.dumps(report, indent=1))
        api("PUT", f"projects/{project['id']}", {"software_sim": None})
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
