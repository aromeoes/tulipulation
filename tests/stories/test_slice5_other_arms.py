"""What the same-bench check (S5) leaves out for the xArm7 and the OpenYAM: calibration, the agent's pick and place,
replay, LeRobot export and a mount change. Not stories of their own: the results are noted under S5 and H5."""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import OUT, api, call, calibrate_through_page, cut_wait, open_project, story, wait_until
from test_slice2 import episodes, record
from test_slice3 import chat, keyring_key, reset_bench
from test_slice4 import ensure


@pytest.mark.parametrize("arm", ["xarm7", "openyam"])
def test_other_arm_calibration_agent_replay_export_mount(page, dimos, arm):
    story()   # no video of its own
    name = {"xarm7": "Bench xArm7", "openyam": "Bench OpenYAM"}[arm]
    project = ensure(page, dimos, name, arm, [{"type": "oak"}])
    done: dict[str, object] = {"arm": arm}
    failures = []

    def step(label, function):
        try:
            done[label] = function()
        except Exception as error:   # keep going: each part is reported on its own
            done[label] = f"FAILED: {str(error)[:300]}"
            failures.append(label)

    def calibration():
        stored = api("GET", f"projects/{project['id']}")["cameras"][0]
        if not (stored.get("calibration") or {}).get("ok"):
            result = calibrate_through_page(page, 0)
        else:
            result = stored["calibration"]
        assert result["error_mm"] < 8.0, result
        return {"error_mm": result["error_mm"], "samples": result["samples"], "mount": result.get("mount")}

    def agent():
        if not page.js("tulip.mods().agent"):
            api("POST", f"projects/{project['id']}/key", {"api_key": keyring_key()})
            page.js("tulip.relaunch()")
            cut_wait(page, "tulip.ready && tulip.mods().agent", 400, "the project with the agent")
        reset_bench(page, dimos)
        start = dimos.bodies()["block35"]
        picked = chat(page, dimos, "Pick up the block.", seconds=300)
        lifted = dimos.bodies()["block35"][2] - start[2]
        placed = chat(page, dimos, "Put it in the bin.", seconds=300)
        time.sleep(2.0)
        final = dimos.bodies()["block35"]
        (x0, x1), (y0, y1) = api("GET", "scene")["bin_inner"]
        in_bin = x0 < final[0] < x1 and y0 < final[1] < y1 and final[2] < 0.06
        out = {"lifted_cm": round(lifted * 100, 1), "in_bin": in_bin, "calls": picked["calls"] + placed["calls"], "said": placed["answer"][:200]}
        assert in_bin, out
        return out

    def replay():
        episode = record(page, dimos, name="Replay check", seconds=3)
        page.js("tulip.loadEpisodes()")
        page.wait_js(f"!!document.querySelector('.rrow[data-episode=\"{episode['id']}\"]')", 10)
        page.click(f'.rrow[data-episode="{episode["id"]}"] [data-act="replay"]')
        page.wait_js("tulip.replayState && tulip.replayState.frames > 2", 30)
        assert page.js("document.getElementById('band-what').textContent") == "REPLAY"
        page.click("#rp-exit")
        page.wait_js("!tulip.state().replay", 5)
        return {"episode_s": round(episode["duration"], 1), "streams": len(episode["streams"])}

    def export():
        record(page, dimos, seconds=3)
        dataset = f"other-arm-{arm}-{int(time.time())}"
        page.click("#lr-btn")
        page.wait_js("document.getElementById('lr-n').textContent !== '…'", 10)
        page.type("#lr-name", dataset)
        page.click("#lr-yes")
        state = cut_wait(page, "tulip.exportJob && tulip.exportJob.state !== 'running' && tulip.exportJob.state", 1500, "the export")
        job = page.js("tulip.exportJob")
        page.click("#lr-no")
        assert state == "done" and job["exported"] >= 1, job.get("error") or job.get("skipped")
        return {"exported": job["exported"], "skipped": job["skipped"]}

    def mount():
        dimos.rpc("manipulationskills", "go_init")   # the pose the arm also starts in after the restart
        time.sleep(1.5)
        before, _ = dimos.camera_pose("wrist_camera_truth_optical_frame")
        tip0 = dimos.rpc("manipulationmodule", "door_status")["tip"]["position"]
        page.click('#dock .panel[data-id="cam0"] .mnt')
        up = float(page.js("document.querySelector('.menu.pop [data-field=up]').value"))
        page.type('.menu.pop [data-field="up"]', str(up + 3))
        page.click('.menu.pop [data-act="apply"]')
        page.wait_js("!tulip.ready", 20)
        cut_wait(page, "tulip.ready && tulip.live.images[0] > 3", 400, "the restart after the mount change")
        after, _ = dimos.camera_pose("wrist_camera_truth_optical_frame")
        tip1 = dimos.rpc("manipulationmodule", "door_status")["tip"]["position"]
        moved = math.dist(before, after)
        assert math.dist(tip0, tip1) < 0.01 and abs(moved - 0.03) < 0.005, f"camera moved {moved * 100:.1f} cm"
        stored = api("GET", f"projects/{project['id']}")["cameras"]
        stored[0]["mount"]["up"] = up
        api("PUT", f"projects/{project['id']}", {"cameras": stored})
        return {"camera_moved_cm": round(moved * 100, 1)}

    for label, function in (("calibration", calibration), ("agent_pick_place", agent), ("replay", replay), ("export", export), ("mount", mount)):
        step(label, function)
    (OUT / f"other_arm_{arm}.json").write_text(json.dumps(done, indent=1))
    assert not failures, f"{arm}: failed {failures}: {json.dumps({k: done[k] for k in failures})[:600]}"
