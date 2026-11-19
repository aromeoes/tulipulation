"""A7: in a project whose camera is not calibrated yet (and that may not use the mount pose), the app says the agent
cannot see and takes me to calibration. A8: a brand-new simulated project sees at once, from the mount pose."""

from __future__ import annotations

import json
import time

import pytest

from conftest import OUT, SCREENS, api, calibrate_through_page, call, open_project, point, story
from test_slice3 import chat, keyring_key

SEEING = ["What do you see?", "Pick up the block", "Put it in the bin"]


def chips(page) -> dict[str, dict]:
    return page.js("Object.fromEntries([...document.querySelectorAll('#sugg .chip')].map(c => [c.textContent, {disabled: c.disabled, title: c.title}]))")


def test_A7_uncalibrated_project_says_the_agent_cannot_see(page, dimos):
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    # a fresh project, as a new user makes it: a wrist camera that was never calibrated
    project = api("POST", "projects", {"name": f"Fresh bench {int(time.time()) % 100000}", "arm": "b601", "cameras": [{"type": "oak"}]})
    assert not (api("GET", f"projects/{project['id']}")["cameras"][0].get("calibration") or {}).get("ok")
    # a simulated project sees from its mount pose by default; this is the case where it must not (the setting
    # switched off, as on real hardware): nothing is seen until the camera is calibrated
    api("PUT", f"projects/{project['id']}", {"trust_mount": False})
    api("POST", f"projects/{project['id']}/key", {"api_key": key})
    story("A7")
    open_project(page, dimos, project)
    page.wait_js("tulip.mods().agent && !document.getElementById('chat').hidden", 60, "the agent")
    skills = {s["name"] for s in call("GET", "gateways/dimos/active/skills")["skills"]}
    assert not page.js("tulip.mods().pick") and "scan_objects" not in skills and "pick_object" not in skills
    # the notice, with the one action
    notice = page.js("!document.getElementById('calib-need').hidden && document.getElementById('calib-need-txt').textContent")
    assert notice == "The agent cannot see yet: calibrate the wrist camera first.", notice
    assert page.js("!document.getElementById('calib-need-go').hidden && document.getElementById('calib-need-go').textContent") == "Calibrate"
    assert page.js("document.getElementById('calb0').textContent") == "Not calibrated"
    page.shot(SCREENS / "agent-cannot-see.png")
    point(page, "#calib-need", 3.5, "the agent cannot see yet")
    point(page, "#calb0", 2.5, "Not calibrated")
    # the suggestions that need sight are off, with the reason; the others work
    shown = chips(page)
    for text in SEEING:
        assert shown[text]["disabled"] and "Calibrate the camera first" in shown[text]["title"], shown[text]
    assert any(not c["disabled"] for t, c in shown.items() if t not in SEEING)
    point(page, "#sugg", 3.0, "what needs sight is off")
    # asked anyway, the agent says so in one sentence and calls nothing
    reply = chat(page, dimos, "What do you see?", seconds=120)
    (OUT / "A7_blind_answer.json").write_text(json.dumps(reply, indent=1))
    assert reply["calls"] == [], f"the agent tried tools: {reply['calls']}"
    answer = reply["answer"].strip()
    assert "calibrat" in answer.lower() and "Calibrate" in answer, answer
    assert len(answer) < 260 and answer.count(". ") == 0, f"not one sentence: {answer}"
    point(page, "#chat .msg.ai >>last", 3.5, "one sentence, no tools")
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
    assert "scan_objects" in {s["name"] for s in call("GET", "gateways/dimos/active/skills")["skills"]}
    page.shot(SCREENS / "agent-can-see.png")
    point(page, "#sugg", 3.0, "calibrated: back to normal")
    sees = chat(page, dimos, "What do you see?", seconds=240)
    (OUT / "A7_after.json").write_text(json.dumps({"calibration": result, "answer": sees}, indent=1))
    assert "scan_objects" in sees["calls"], sees["calls"]
    point(page, "#chat .msg.ai >>last", 3.0, "now it sees")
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
