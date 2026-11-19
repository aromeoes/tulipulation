"""Story H5: each camera is calibrated against the arm before skills use it, in simulation as on hardware:
a tag on the bench, the arm visits several poses, the app shows the camera pose and its error; until then
picking is blocked."""

from __future__ import annotations

import json
import math

from conftest import OUT, SCREENS, api, calibrate_through_page, call, cut_wait, open_project, point, rotation_between, story_project, wait_until


def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz]


def rotate(q, v):
    x, y, z, w = quat_mul(quat_mul(q, [*v, 0.0]), [-q[0], -q[1], -q[2], q[3]])
    return [x, y, z]


def test_H5_camera_is_calibrated_with_the_bench_tag(page, dimos):
    project = story_project()
    # start uncalibrated: forget an earlier calibration
    stored = api("GET", f"projects/{project['id']}")
    if any(camera.get("calibration") for camera in stored["cameras"]):
        if dimos.active().get("running"):
            dimos.stop()
            wait_until(lambda: not dimos.active().get("running"), 60, "the blueprint to stop")
        api("PUT", f"projects/{project['id']}", {"cameras": [{"type": c["type"], "mount": c["mount"], "calibration": None} for c in stored["cameras"]]})
    open_project(page, dimos, project)
    page.pump(2.0)
    # a simulated project that was never calibrated uses the pose its mount gives, and says so
    assert api("GET", f"projects/{project['id']}")["trust_mount"] is True
    assert page.js("document.getElementById('calb0').textContent") == "Pose from mount (simulation)"
    before = dimos.rpc("cameraposes", "camera_poses")[0]
    page.shot(SCREENS / "calibration-needed.png")
    point(page, "#calb0", 3.0, "pose from the mount: calibrate to replace it")
    # the guided step: the arm visits poses that see the bench's tag
    start = dimos.joints()
    result = calibrate_through_page(page, 0)
    (OUT / "H5_calibration.json").write_text(json.dumps(result, indent=1))
    assert result["samples"] >= 6 and result["error_mm"] < 5.0, result
    assert result["mount"] and result["parent"] == "tcp"
    # the app shows it as calibrated, and the project keeps the result
    page.wait_js("document.getElementById('calb0').textContent === 'Calibrated'", 10)
    stored = api("GET", f"projects/{project['id']}")["cameras"][0]["calibration"]
    assert stored["ok"] and stored["error_mm"] == result["error_mm"] and stored["date"] > 0
    # the calibrated pose is the one in use: tf carries hand <- camera with exactly these numbers
    used = dimos.rpc("cameraposes", "camera_poses")[0]
    assert used["parent"] == "tcp" and used["translation_xyz"] == result["translation_xyz"] and used["rotation_xyzw"] == result["rotation_xyzw"]
    assert used["translation_xyz"] != before["translation_xyz"], "the calibration did not replace the mount pose"
    # and it is right: hand pose x calibrated camera pose lands on the simulator's own camera pose (never read by the app)
    tip = dimos.rpc("manipulationmodule", "door_status")["tip"]
    believed_position = [tip["position"][i] + rotate(tip["orientation"], result["translation_xyz"])[i] for i in range(3)]
    believed_rotation = quat_mul(tip["orientation"], result["rotation_xyzw"])
    true_position, true_rotation = dimos.camera_pose("wrist_camera_truth_optical_frame")
    off = math.dist(believed_position, true_position)
    _, angle = rotation_between(believed_rotation, true_rotation)
    (OUT / "H5_against_truth.json").write_text(json.dumps({"position_error_mm": round(off * 1000, 2), "angle_error_deg": round(angle, 2), "mount": result["mount"]}, indent=1))
    assert off < 0.008 and angle < 1.5, f"calibrated pose is {off * 1000:.1f} mm and {angle:.2f} degrees from the simulator's"
    # picking is no longer blocked
    skills = {s["name"] for s in call("GET", "gateways/dimos/active/skills")["skills"]}
    assert {"pick_object", "place_at", "scan_objects"} <= skills
    page.shot(SCREENS / "calibrated.png")
    point(page, "#calb0", 2.8, "calibrated")
    point(page, '#dock .panel[data-id="cam0"]', 2.5, "the calibrated pose is the one in use now")
    page.pump(2.0)
