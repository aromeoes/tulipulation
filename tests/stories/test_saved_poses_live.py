"""A9b, live in simulation on each arm: the agent knows the project's saved poses. A pose saved from the Poses panel
after the project started is known to the agent; asked in words, it goes there by DimOS's plan (every joint within 1
degree of the saved value); a pose it saves from the chat is in the Poses panel at once; the panel refuses a name
that is taken. Needs the OpenAI key (the agent)."""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import MOVING_TOOLS, OUT, SCREENS, api, cut_wait, open_project, point, story, story_project, wait_until  # noqa: F401
from test_chat_sees import ask, give_key
from test_slice3 import arm_joints, door, wait_idle
from test_slice4 import ensure

NAMES = {"b601": None, "xarm7": "Bench xArm7", "openyam": "Bench OpenYAM"}


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_A11_the_agent_goes_to_a_pose_saved_in_the_panel_and_saves_one_from_the_chat(page, dimos, arm):
    project = story_project() if arm == "b601" else ensure(page, dimos, NAMES[arm], arm, [{"type": "oak"}])
    before = [dict(p) for p in api("GET", f"projects/{project['id']}").get("poses") or []]
    give_key(project)
    open_project(page, dimos, project)
    if not page.js("tulip.mods().agent"):
        page.js("tulip.relaunch()")
        cut_wait(page, "tulip.ready && tulip.mods().agent", 400, "the project with the agent")
    page.wait_js("tulip.live.images[0] > 3 && Object.keys(tulip.live.joints).length > 0", 90)
    story("A11")
    name, mine = f"check pose {arm}", "agent pose " + arm
    try:
        # move the arm somewhere else with the planner (the first joint and the third), then save that from the panel
        here = arm_joints(dimos)
        there = [here[0] + (0.5 if here[0] < 0.5 else -0.5), here[1], here[2] + (0.15 if here[2] < 0 else -0.15), *here[3:]]
        planned = door(dimos, "door_plan_joints", there)
        assert planned["ok"], planned
        door(dimos, "door_execute")
        wait_until(lambda: max(abs(a - b) for a, b in zip(arm_joints(dimos), there)) < 0.01, 60, "the arm at the pose to save")
        wait_idle(dimos)
        page.pump(1.0)
        page.js(f"document.getElementById('pose-name').value = {json.dumps(name)}")
        page.js("document.getElementById('pose-form').requestSubmit()")
        wait_until(lambda: any(p["name"] == name for p in api("GET", f"projects/{project['id']}")["poses"]), 8, "the pose saved by the panel")
        saved = next(p for p in api("GET", f"projects/{project['id']}")["poses"] if p["name"] == name)
        point(page, f'#pose-list .prow2[data-pose="{name}"]', 2.5, "a pose saved in the panel, after the project started")
        # the arm home, then the agent asked in words
        dimos.rpc("manipulationskills", "go_home")
        wait_idle(dimos, 60)
        assert max(abs(a - b) for a, b in zip(arm_joints(dimos), there)) > 0.2, "the arm did not leave the saved pose"
        got = ask(page, dimos, f"Go to my saved pose {name.upper()}.")
        assert "go_to_saved_pose" in got["calls"], got["calls"]
        assert "move_to_joints" not in got["calls"], "the agent made up joint values instead of using the saved pose"
        wait_idle(dimos, 60)
        reached = arm_joints(dimos)
        group = door(dimos, "door_status")["joints"]["name"]
        want = dict(zip(saved["joint_names"], saved["joints"]))
        off = {n: round(math.degrees(abs(reached[i] - want[n])), 2) for i, n in enumerate(group) if n in want}
        assert off and max(off.values()) < 1.0, f"{arm}: degrees off the saved pose: {off}"
        point(page, "#chat .arow >>last", 3.0, "the agent went to the saved pose")
        page.shot(SCREENS / "chat" / f"saved-pose-{arm}.png")
        # a pose saved from the chat is in the panel at once
        got2 = ask(page, dimos, f"Remember this position as {mine}.")
        assert "save_current_pose" in got2["calls"], got2["calls"]
        assert not [t for t in got2["calls"] if t in MOVING_TOOLS], f"saving moved the arm: {got2['calls']}"
        page.wait_js(f"!!document.querySelector('#pose-list .prow2[data-pose=\"{mine}\"]')", 10, "the agent's pose in the Poses panel")
        stored = next(p for p in api("GET", f"projects/{project['id']}")["poses"] if p["name"] == mine)
        assert max(abs(a - b) for a, b in zip([dict(zip(stored["joint_names"], stored["joints"]))[n] for n in group], reached)) < 0.01, stored
        point(page, f'#pose-list .prow2[data-pose="{mine}"]', 2.5, "saved from the chat, in the panel")
        # the panel refuses a name that is taken
        count = len(api("GET", f"projects/{project['id']}")["poses"])
        page.js(f"document.getElementById('pose-name').value = {json.dumps(mine.upper())}")
        page.js("document.getElementById('pose-form').requestSubmit()")
        page.pump(1.0)
        assert len(api("GET", f"projects/{project['id']}")["poses"]) == count, "the panel saved a second pose under a taken name"
        (OUT / f"A11_{arm}.json").write_text(json.dumps({"saved": saved, "degrees_off": off, "calls": got["calls"], "chat_save": got2["calls"]}, indent=1))
    finally:
        # the project's poses as they were before the check
        api("PUT", f"projects/{project['id']}", {"poses": before})
        page.js("tulip.reloadPoses && tulip.reloadPoses()")
    story()
