"""A7: in a project whose camera is not calibrated yet (and that may not use the mount pose), the agent says what is
in the picture and that picking and placing need the calibration, and the app takes me there. A8: a brand-new
simulated project sees at once, from the mount pose."""

from __future__ import annotations

import json
import time

import pytest

from conftest import OUT, SCREENS, api, calibrate_through_page, call, open_project, point, rescan_skills, story
from test_slice3 import chat, keyring_key

SEEING = ["What do you see?", "Pick up the blue cube", "Put it in the bin"]
#: of those, what needs to know where things are
PLACED = SEEING[1:]
ACTING = {"pick_object", "place_at", "scan_objects", "object_positions", "move_to_pose", "move_to_joints", "close_gripper"}


def chips(page) -> dict[str, dict]:
    return page.js("Object.fromEntries([...document.querySelectorAll('#sugg .chip')].map(c => [c.textContent, {disabled: c.disabled, title: c.title}]))")


def test_A7_uncalibrated_project_sees_the_picture_only(page, dimos):
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    # a fresh project, as a new user makes it: a wrist camera that was never calibrated
    project = api("POST", "projects", {"name": f"Fresh bench {int(time.time()) % 100000}", "arm": "b601", "cameras": [{"type": "oak"}]})
    assert not (api("GET", f"projects/{project['id']}")["cameras"][0].get("calibration") or {}).get("ok")
    # a simulated project sees from its mount pose by default; this is the case where it must not (the setting
    # switched off, as on real hardware): where the camera is on the arm is not known until it is calibrated
    api("PUT", f"projects/{project['id']}", {"trust_mount": False})
    api("POST", f"projects/{project['id']}/key", {"api_key": key})
    story("A7")
    open_project(page, dimos, project)
    page.wait_js("tulip.mods().agent && !document.getElementById('chat').hidden", 90, "the agent")
    skills = {s["name"] for s in rescan_skills("seen_things")}
    # DimOS's scene registration is in the run with its own detect skill; the skills that need a place are not
    assert {"detect", "seen_things"} <= skills and not {"scan_objects", "pick_object", "place_at", "object_positions"} & skills, sorted(skills)
    assert not page.js("tulip.mods().pick")
    # the notice, with the one action
    notice = page.js("!document.getElementById('calib-need').hidden && document.getElementById('calib-need-txt').textContent")
    assert notice == "The agent sees what is in the picture, but not where: calibrate the wrist camera to pick and place.", notice
    assert page.js("!document.getElementById('calib-need-go').hidden && document.getElementById('calib-need-go').textContent") == "Calibrate"
    assert page.js("document.getElementById('calb0').textContent") == "Not calibrated"
    page.shot(SCREENS / "agent-sees-picture-only.png")
    point(page, "#calib-need", 3.5, "it sees the picture, not where things are")
    point(page, "#calb0", 2.5, "Not calibrated")
    # asking what it sees is on; what needs a place is off, with the reason
    shown = chips(page)
    assert set(shown) >= set(SEEING), shown
    assert not shown[SEEING[0]]["disabled"], shown[SEEING[0]]
    for text in PLACED:
        assert shown[text]["disabled"] and "Calibrate the camera first" in shown[text]["title"], shown[text]
    point(page, "#sugg", 3.0, "what needs a place is off")
    # "What do you see?": names from the detector, through DimOS's detect skill
    reply = chat(page, dimos, "What do you see?", seconds=240)
    assert "detect" in reply["calls"] and "seen_things" in reply["calls"] and not ACTING & set(reply["calls"]), reply["calls"]
    answer = reply["answer"].lower()
    named = [word for word in ("cube", "box", "can") if word in answer]
    assert len(named) >= 2, reply["answer"]
    assert "object_id" not in answer and "id=" not in answer, reply["answer"]
    import re

    assert not re.search(r"\b(2|two|3|three|4|four|5|five)\b[^.\n]{0,14}\b(blue cubes?|cubes|black box(es)?)", answer), f"things counted that are not on the table: {reply['answer']}"
    point(page, "#chat .msg.ai >>last", 3.5, "it names what is in the picture")
    # picking and positions: one sentence that says to calibrate, and the arm does not go for anything
    before = dimos.bodies()["block35"]
    pick = chat(page, dimos, "Pick up the blue cube.", seconds=180)
    assert not ACTING & set(pick["calls"]), f"the agent tried to act: {pick['calls']}"
    assert "calibrat" in pick["answer"].lower(), pick["answer"]
    where = chat(page, dimos, "Where is the red can?", seconds=180)
    assert not ACTING & set(where["calls"]), where["calls"]
    assert "calibrat" in where["answer"].lower(), where["answer"]
    after = dimos.bodies()["block35"]
    assert max(abs(a - b) for a, b in zip(before[:3], after[:3])) < 0.003, "the block moved"
    point(page, "#chat .msg.ai >>last", 3.5, "where things are needs the calibration")
    (OUT / "A7_picture_only.json").write_text(json.dumps({"skills": sorted(skills), "see": reply, "pick": pick, "where": where}, indent=1))
    # it still moves the arm when asked
    moved = chat(page, dimos, "Open the gripper.", seconds=120)
    assert "open_gripper" in moved["calls"] and not {"agent_send", "list_modules", "server_status"} & set(moved["calls"]), moved["calls"]
    # the notice's button starts the calibration; after it, the panel is back to normal without a reload
    marker = page.js("window.__noReload = 1")
    result = calibrate_through_page(page, 0, opener="#calib-need-go")
    page.wait_js("tulip.ready && tulip.mods().agent && tulip.mods().pick", 120, "the run with the seeing skills")
    assert page.js("window.__noReload") == 1, "the page was reloaded"
    page.wait_js("document.getElementById('calib-need').hidden", 10)
    assert page.js("document.getElementById('calb0').textContent") == "Calibrated"
    after = chips(page)
    assert all(not after[text]["disabled"] for text in SEEING) and set(after) == set(SEEING), after
    assert "scan_objects" in {s["name"] for s in rescan_skills("scan_objects")}
    page.shot(SCREENS / "agent-can-see.png")
    point(page, "#sugg", 3.0, "calibrated: back to normal")
    sees = chat(page, dimos, "What do you see?", seconds=240)
    (OUT / "A7_after.json").write_text(json.dumps({"calibration": result, "answer": sees}, indent=1))
    assert "scan_objects" in sees["calls"], sees["calls"]
    point(page, "#chat .msg.ai >>last", 3.0, "now it knows where things are")
    story()


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_A8_a_new_simulated_project_sees_at_once(page, dimos, arm):
    """A project just made, never calibrated: the camera's pose comes from its mount, the agent answers
    "What do you see?" from a scan, and calibrating is still offered."""
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    project = api("POST", "projects", {"name": f"New {arm} {int(time.time()) % 100000}", "arm": arm, "cameras": [{"type": "oak"}]})
    stored = api("GET", f"projects/{project['id']}")
    assert stored["trust_mount"] is True and not stored["cameras"][0].get("calibration")
    api("POST", f"projects/{project['id']}/key", {"api_key": key})
    story("A8")
    open_project(page, dimos, project)
    page.wait_js("tulip.mods().agent && tulip.mods().pick && !document.getElementById('chat').hidden", 90, "the agent with the seeing skills")
    # the badge says where the pose comes from; no notice; nothing is switched off
    assert page.js("document.getElementById('calb0').textContent") == "Pose from mount (simulation)"
    assert page.js("document.getElementById('calib-need').hidden")
    shown = chips(page)
    assert set(shown) == set(SEEING) and not any(c["disabled"] for c in shown.values()), shown
    point(page, "#calb0", 3.0, "the camera's pose comes from its mount")
    # the camera pose in use is the mount's, not a calibration
    used = dimos.rpc("cameraposes", "camera_poses")[0]
    assert used["parent"] != "world" and not api("GET", f"projects/{project['id']}")["cameras"][0].get("calibration")   # on the hand (its tip frame), from the mount
    reply = chat(page, dimos, "What do you see?", seconds=240)
    (OUT / f"A8_{arm}.json").write_text(json.dumps(reply, indent=1))
    assert "scan_objects" in reply["calls"], reply["calls"]
    answer = reply["answer"].lower()
    assert "calibrat" not in answer and sum(word in answer for word in ("cube", "block", "box", "can")) >= 2, reply["answer"]
    point(page, "#chat .msg.ai >>last", 3.0, "it sees at once")
    # calibrating is still offered: the badge opens the guided step
    page.click("#calb0")
    page.wait_js("!document.getElementById('calib').hidden", 10, "the calibration dialog")
    point(page, "#calib .modal", 2.5, "calibration is still there")
    page.click("#calib-no")
    story()
