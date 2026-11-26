"""T6: who has the arm. A teleop key pressed while the arm is someone else's turns amber and sends nothing, and a
strip in the 3D view says who has it and what can be done; with the arm free the key is the active colour and the
arm moves.

"Someone else" is taken from DimOS's own state: the control coordinator's active tasks (the trajectory task while a
plan is executed, the twist task while someone jogs), its e-stop latch, and the agent's running tool. Every holder
that can be produced in simulation is produced here: a plan executing, Home running, E-STOP, a replay, a second
page jogging, the agent moving the arm. The headset's hold needs a headset session and is not produced here.
"""

from __future__ import annotations

import json
import time

import pytest

from conftest import APP, OUT, SCREENS, api, cut_wait, open_project, point, story, story_project, wait_until
from test_chat_sees import give_key
from test_slice2 import record
from test_slice3 import arm_joints, door, wait_idle

CONTROL = "controlcoordinator"


def strip(page) -> dict:
    return page.js("(() => { const h = document.getElementById('armhold'), b = document.getElementById('armhold-act'), box = document.getElementById('mainbox').getBoundingClientRect(), r = h.getBoundingClientRect(); return {shown: !h.hidden, who: h.dataset.who, lead: document.getElementById('armhold-who').textContent, why: document.getElementById('armhold-why').textContent, act: b.hidden ? '' : b.textContent, inside: h.hidden || (r.left >= box.left && r.right <= box.right && r.top >= box.top), clear_of_the_middle: h.hidden || r.bottom < box.top + box.height * 0.3, owner: document.getElementById('owner-txt').textContent} })()")


def press_w(page, dimos, key: str = "w") -> dict:
    """Hold a teleop key for half a second: what the key looked like, what was sent, what DimOS's coordinator ran."""
    page.js("document.activeElement && document.activeElement.blur()")
    before = page.js("({jogs: tulip.jogs || 0, refused: tulip.refused || 0})")
    joints = arm_joints(dimos)
    page.key("keyDown", key)
    page.pump(0.5)
    look = page.js(f"(() => {{ const b = document.querySelector('.k[data-k=\"{key}\"]'), cs = getComputedStyle(b); return {{on: b.classList.contains('on'), no: b.classList.contains('no'), colour: cs.backgroundColor, amber: getComputedStyle(document.documentElement).getPropertyValue('--real').trim(), accent: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()}} }})()")
    active = dimos.rpc(CONTROL, "get_active_tasks")
    kinds = page.js("tulip.activeTasks().kinds")
    said = strip(page)
    page.key("keyUp", key)
    page.pump(0.4)
    after = page.js("({jogs: tulip.jogs || 0, refused: tulip.refused || 0})")
    released = page.js(f"(() => {{ const b = document.querySelector('.k[data-k=\"{key}\"]'); return !b.classList.contains('on') && !b.classList.contains('no') }})()")
    moved = max(abs(a - b) for a, b in zip(arm_joints(dimos), joints))
    return {"key": look, "sent": after["jogs"] - before["jogs"], "refused": after["refused"] - before["refused"], "jog_task_ran": any(kinds.get(t) == "jog" for t in active), "active": active, "strip": said, "released": released, "moved_rad": round(moved, 4)}


def refused(got: dict, who: str, lead: str, act: str, jog_by_another: bool = False) -> None:
    key = got["key"]
    assert key["no"] and not key["on"], f"{who}: the key is not amber: {key}"
    assert key["colour"] == "rgb(245, 164, 44)", f"{who}: a refused key is not the brand Amber: {key}"
    assert got["sent"] == 0 and got["refused"] >= 1, f"{who}: this page sent {got['sent']} twists"
    if not jog_by_another:
        assert not got["jog_task_ran"], f"{who}: DimOS's twist task ran: {got['active']}"
    s = got["strip"]
    assert s["shown"] and s["who"] == who and s["lead"] == lead and s["act"] == act and s["why"], f"{who}: the strip says {s}"
    assert s["inside"] and s["clear_of_the_middle"], f"{who}: the strip is not at the top of the 3D view: {s}"
    assert got["released"], f"{who}: the key kept its colour after it was let go"


def test_T6_a_key_pressed_while_someone_else_has_the_arm_is_amber_and_the_view_says_who(page, browser, dimos):
    project = story_project()
    give_key(project)
    open_project(page, dimos, project)
    if not page.js("tulip.mods().agent"):
        page.js("tulip.relaunch()")
        cut_wait(page, "tulip.ready && tulip.mods().agent", 400, "the project with the agent")
    page.wait_js("tulip.live.images[0] > 3 && Object.keys(tulip.activeTasks().kinds).length >= 3", 60, "the coordinator's tasks")
    hold = dimos.hold()
    if hold.get("estopped") or hold.get("on"):
        dimos.clear_estop()
    story("T6")
    SHOTS = SCREENS / "who"
    SHOTS.mkdir(parents=True, exist_ok=True)
    out: dict = {"tasks": page.js("tulip.activeTasks().kinds")}
    page.click('[data-tab="kb"]')
    page.wait_js("tulip.holder().who === 'you'", 20, "the arm free")

    # the arm is free: the key takes the active colour, twists are sent, DimOS's twist task runs, the arm moves
    free = press_w(page, dimos)
    out["free"] = free
    assert free["key"]["on"] and not free["key"]["no"] and free["sent"] > 5 and free["jog_task_ran"] and free["moved_rad"] > 0.002, free
    # a working key is green in every mode (on real hardware the mode colour is a brown that read as "refused")
    assert free["key"]["colour"] == "rgb(34, 144, 58)", free["key"]
    assert not free["strip"]["shown"] and free["strip"]["owner"] == "You have the arm", free["strip"]
    point(page, '.k[data-k="w"]', 2.5, "the arm is yours: the key moves it")

    # a plan is being executed (asked of DimOS's planner from outside this page)
    here = arm_joints(dimos)
    # a long turn of the first joint, to whichever side has room: about 10 s at the simulated B601's 0.2 rad/s, so
    # that Cancel plan comes while it moves also when a recording slows the check down (2026-11-23: a 1.2 rad turn
    # had ended before the press)
    there = [here[0] + (2.0 if here[0] < 0.5 else -2.0), *here[1:]]
    planned = door(dimos, "door_plan_joints", there)
    assert planned["ok"], planned
    door(dimos, "door_execute")
    page.wait_js("tulip.holder().who === 'planner'", 6, "the planner to have the arm")
    got = press_w(page, dimos)
    out["planner"] = got
    refused(got, "planner", "The arm is controlled by the planner", "Cancel plan")
    page.key("keyDown", "w")          # the picture: the key held, amber, under the strip
    page.pump(0.3)
    page.shot(SHOTS / "planner.png")
    page.key("keyUp", "w")
    point(page, "#armhold", 2.0, "amber, and who has the arm: Cancel plan")
    # its one action: Cancel plan stops the arm short of the target (pressed while it is still moving)
    assert door(dimos, "door_status")["state"] == "EXECUTING", "the plan had ended before Cancel plan could be pressed: the check cannot tell"
    page.click("#armhold-act")
    wait_until(lambda: door(dimos, "door_status")["state"] != "EXECUTING", 6, "the plan to be cancelled")
    page.wait_js("tulip.holder().who === 'you' && document.getElementById('armhold').hidden", 6, "the strip to go when the arm is free")
    assert abs(arm_joints(dimos)[0] - there[0]) > 0.15, "Cancel plan did not stop the arm before its target"

    # Home is running (pressed on this page)
    page.click("#home")
    page.wait_js("tulip.holder().who === 'home'", 6, "Home to have the arm")
    got = press_w(page, dimos)
    out["home"] = got
    refused(got, "home", "The arm is controlled by Home", "Cancel")
    point(page, "#armhold", 2.5, "Home is running")
    wait_until(lambda: door(dimos, "door_status")["state"] != "EXECUTING", 60, "Home to finish")
    page.wait_js("tulip.holder().who === 'you'", 8, "the arm free after Home")

    # E-STOP: nobody can move it
    page.click("#stop")
    page.wait_js("tulip.holder().who === 'estop'", 8, "E-STOP")
    got = press_w(page, dimos)
    out["estop"] = got
    refused(got, "estop", "E-STOP is on", "Clear E-STOP")
    page.shot(SHOTS / "estop.png")
    point(page, "#armhold", 3.0, "E-STOP is on: Clear E-STOP")
    page.click("#armhold-act")
    page.wait_js("tulip.holder().who === 'you' && !tulip.state().estop", 10, "E-STOP cleared from the strip")

    # a replay: not the live arm
    page.click("#mainbox")
    episode = record(page, dimos, name="Who has the arm", seconds=2.0)
    try:
        # the list is drawn again after the save: wait for the new row before pressing its replay
        page.wait_js(f"!!document.querySelector('.rrow[data-episode=\\'{episode['id']}\\'] [data-act=replay]')", 20, "the new episode's row")
        page.click(f'.rrow[data-episode="{episode["id"]}"] [data-act="replay"]')
        page.wait_js("tulip.replayState && tulip.replayState.frames > 2 && tulip.holder().who === 'replay'", 40, "the replay")
        got = press_w(page, dimos)
        out["replay"] = got
        refused(got, "replay", "This is a replay", "Back to live")
        point(page, "#armhold", 2.5, "a replay: teleop is off")
        page.click("#armhold-act")
        page.wait_js("!tulip.state().replay && tulip.holder().who === 'you'", 10, "back to live from the strip")
    finally:
        api("DELETE", f"projects/{project['id']}/episodes/{episode['id']}")

    # another browser page is jogging the same project
    other, tab = browser.new_tab(APP)
    try:
        other.wait_js("!!window.tulip && tulip.booted && !document.getElementById('hrun').hidden", 60, "the second page")
        other.click("#hrun-open")
        other.wait_js("tulip.ready && Object.keys(tulip.activeTasks().kinds).length >= 3", 120, "the second page in the project")
        other.call("Page.bringToFront")
        other.js("document.activeElement && document.activeElement.blur()")
        other.key("keyDown", "d")
        other.pump(2.5)
        assert other.js("tulip.jogs > 5"), "the second page is not jogging"
        wait_until(lambda: page.js("tulip.holder().who", 20) == "page", 10, "the first page to see that someone else is jogging")
        got = press_w(page, dimos)
        out["page"] = got
        refused(got, "page", "The arm is controlled by another browser page", "", jog_by_another=True)
        other.key("keyUp", "d")
        other.pump(0.5)
    finally:
        browser.close_tab(tab)
    page.call("Page.bringToFront")
    page.wait_js("tulip.holder().who === 'you'", 10, "the arm free again")

    # the agent is moving the arm (asked to go home from somewhere else)
    now = arm_joints(dimos)
    planned = door(dimos, "door_plan_joints", [now[0] + (0.9 if now[0] < 0.5 else -0.9), *now[1:]])
    assert planned["ok"], planned
    door(dimos, "door_execute")
    wait_until(lambda: door(dimos, "door_status")["state"] != "EXECUTING", 60, "the arm away from home")
    wait_idle(dimos)
    page.wait_js("tulip.holder().who === 'you'", 8)
    dimos.rpc("agentchat", "say", "Go home.")
    page.wait_js("tulip.holder().who === 'agent'", 30, "the agent to have the arm")
    first = press_w(page, dimos)                       # while it thinks or moves: either way the arm is the agent's
    out["agent_turn"] = first
    refused(first, "agent", "The arm is controlled by the agent", first["strip"]["act"])
    page.wait_js("tulip.holder().who === 'agent' && /running go_home|moving the arm/.test(document.getElementById('armhold-why').textContent)", 60, "the agent's tool that moves the arm")
    got = press_w(page, dimos)
    out["agent_moving"] = got
    refused(got, "agent", "The arm is controlled by the agent", "Cancel the movement")
    assert "go_home" in got["strip"]["why"] or "moving the arm" in got["strip"]["why"], got["strip"]
    page.shot(SHOTS / "agent.png")
    point(page, "#armhold", 3.5, "the agent has the arm")
    wait_until(lambda: dimos.rpc("agentchat", "tulip_agent_status")["idle"], 120, "the agent to finish")
    page.wait_js("tulip.holder().who === 'you' && document.getElementById('armhold').hidden", 10, "the arm free after the agent")
    last = press_w(page, dimos)
    out["free_again"] = last
    assert last["key"]["on"] and last["sent"] > 5 and not last["strip"]["shown"], last
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "T6_who_has_the_arm.json").write_text(json.dumps(out, indent=1))
    story()
