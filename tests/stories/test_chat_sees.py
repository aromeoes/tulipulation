"""Live: "What do you see?" asked in the CHAT is answered, with both parts, every time, also while the Perception
panel tries a word at the same moment; each part stands under who answered it, and those names are the models the
tools report; the line under the chat counts while the agent works and then shows the provider's figures.

Two runs: Camera only with the real OAK (the owner's case: the list is "power bank" and "red box"), and the
simulated bench. Both need the OpenAI key from the keyring for the agent; the Camera only one needs the OAK.
No arm is driven in either: the Camera only run is on DimOS's mock connection and holds no serial port.
"""

from __future__ import annotations

import json
import re
import time

import pytest

from conftest import APP, MOVING_TOOLS, OUT, SCREENS, Stillness, api, cut_wait, open_project, serial_ports_held, show_projects, story, story_project, wait_until
from test_real_mode import oak_plugged_in
from test_slice3 import keyring_key

SCENE = "objectsceneregistrationmodule"
#: Seconds one answer may take. Measured on this machine: 6 to 12 s, 23 s for the first one of a simulated run.
LONGEST_S = 60.0


def ask(page, dimos, text: str, during=None) -> dict:
    """Type the question into the chat, watch the line under it while the agent works, return what happened."""
    before = dimos.rpc("agentchat", "chat_since", 0)["count"]
    still = Stillness(dimos)     # a question must not move the arm: the joint command stream is watched through the turn
    began = time.time()
    page.type("#say-in", text)
    page.js("document.getElementById('say').requestSubmit()")
    watched, side = [], None
    if during is not None:
        page.pump(1.0)
        side = during()
    while time.time() - began < LONGEST_S + 30:
        page.pump(0.4)
        watched.append(page.js("tulip.agentStatus().line"))
        still.look()
        said = dimos.rpc("agentchat", "chat_since", before)
        if said["idle"] and time.time() - began > 2.5 and any(e["kind"] == "ai" and e.get("text") for e in said["entries"]):
            break
    took = time.time() - began
    page.pump(1.2)
    said = dimos.rpc("agentchat", "chat_since", before)
    return {"took_s": round(took, 1), "entries": said["entries"], "ended": said["ended"], "status": said["status"], "watched": [w for w in watched if w], "side": side, "moved": still.moved(),
            "calls": [e["tool"] for e in said["entries"] if e["kind"] == "call"], "answer": [e for e in said["entries"] if e["kind"] == "ai" and e.get("text")][-1:]}


def both_parts_named_as_the_tools_report(page, dimos, got: dict, where: str) -> dict:
    assert got["took_s"] < LONGEST_S, f"{where}: the chat took {got['took_s']} s"
    # the question moved nothing: no tool that moves was called, and no joint was commanded anywhere else
    moving = [tool for tool in got["calls"] if tool in MOVING_TOOLS]
    assert not moving, f"{where}: a question about what the camera sees called {moving}"
    assert got["moved"] is None, f"{where}: {got['moved']} during a question about what the camera sees"
    # the look itself: DimOS's detect where the camera's place is not known, its pick skills' scan where it is
    look = next((tool for tool in ("detect", "scan_objects") if tool in got["calls"]), None)
    assert look and "describe_picture" in got["calls"], f"{where}: the agent called {got['calls']}"
    assert got["answer"], f"{where}: no answer"
    answer = got["answer"][0]
    results = {e["tool"]: e for e in got["entries"] if e["kind"] == "result"}
    assert not any(e.get("failed") for e in results.values()), f"{where}: a tool failed: {[(t, e['text'][:120]) for t, e in results.items() if e.get('failed')]}"
    # who answered, as each tool's own result says it
    detection_by, description_by = results[look].get("by"), results["describe_picture"].get("by")
    assert detection_by and detection_by.startswith("Perception module · "), f"{where}: {look} did not say who answered: {results[look]}"
    assert description_by, f"{where}: no description: {results['describe_picture']['text'][:200]}"
    # the module says the same of itself, read from the models in memory now
    status = dimos.rpc(SCENE, "tester_status")
    assert detection_by == status["by"], f"{where}: the label {detection_by!r} is not what the module runs ({status['by']!r})"
    # the answer's two parts carry exactly those names (the agent wrote none of them)
    parts = answer.get("parts") or []
    assert [(p["kind"], p["by"]) for p in parts if p["kind"] != "text"] == [("description", description_by), ("detection", detection_by)], f"{where}: {parts or answer['text']}"
    assert all(p["text"].strip() for p in parts), parts
    # and the page shows them: the last answer's labels, in the chat
    shown = page.js("(() => { const m = [...document.querySelectorAll('#chat .msg.ai.two')].pop(); return m ? [...m.querySelectorAll('.mpart')].filter(p => p.dataset.kind !== 'text').map(p => [p.dataset.kind, p.querySelector('.byl').textContent]) : null })()")
    assert shown == [["description", description_by], ["detection", detection_by]], f"{where}: the chat shows {shown}"
    text = page.js("[...document.querySelectorAll('#chat .msg.ai.two')].pop().textContent")
    assert "Picture:" not in text and "Detector:" not in text, text
    # the turn's figures: the provider's counts, the same under the chat and under the message
    ended = got["ended"][-1]
    assert ended["in"] > 0 and ended["out"] > 0 and ended["unknown_calls"] == 0 and ended["model_calls"] >= 2 and ended["tools"] >= 2, ended
    line = page.js("tulip.agentStatus().line")
    figure = f"{ended['in']:,} in"
    assert line and line["state"] in ("idle", "error") and line["doing"] == "Last turn", (line, ended)
    assert f"{ended['in'] + ended['out'] + ended['tools_in'] + ended['tools_out']:,} tokens" in line["figures"] and figure in line["title"] and f"{ended['out']:,} out" in line["title"], (line, ended)
    under = page.js("(() => { const f = [...document.querySelectorAll('#chat .msg.ai .mfig')].pop(); return f ? f.textContent : '' })()")
    assert figure in under, (under, ended)
    # while it worked the line said so, named a tool, and its clock ran
    working = [w for w in got["watched"] if w["state"] == "working"]
    assert working, f"{where}: the line never said that the agent was working: {got['watched'][:3]}"
    assert any(re.match(r"(Thinking|Calling (detect|describe_picture))", w["doing"]) for w in working), [w["doing"] for w in working]
    assert len({w["figures"].split(" · ")[0] for w in working}) > 1 or len(working) < 3, f"{where}: the turn's clock stood still: {[w['figures'] for w in working]}"
    return {"detection_by": detection_by, "description_by": description_by, "took_s": got["took_s"], "tokens": [ended["in"], ended["out"]]}


def panel_shows_the_same_names(page, dimos, names: dict) -> None:
    """The Perception panel's two answers carry the same words as the chat's."""
    page.js("tulip.perception.askBoth()")
    page.wait_js("!tulip.perception.busy() && !!tulip.perception.described() && !!tulip.perception.shown()", 120, "the panel's two answers")
    panel = page.js("({description: (document.querySelector('#perc-desc-lab .byl') || {}).textContent, model: document.getElementById('perc-desc-lab').title, detection: (document.querySelector('#perc-by .byl') || {}).textContent, said: tulip.perception.described(), shown: {by: tulip.perception.shown().by, detector: tulip.perception.shown().detector}})")
    assert panel["detection"] == names["detection_by"] == panel["shown"]["by"], panel
    assert panel["description"] == panel["said"]["by"], panel
    # the same model answers the panel and the chat unless the fallback came in between: then each says its own
    if panel["said"]["who"] == "local" or names["description_by"].lower().startswith("gpt"):
        assert panel["description"] == names["description_by"], (panel, names)
    assert panel["model"], "the panel does not keep the model's own id"


def give_key(project: dict) -> None:
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    api("POST", f"projects/{project['id']}/key", {"api_key": key})


def test_A10_camera_only_the_chat_says_what_it_sees_three_times_and_during_a_panel_try(page, dimos):
    if not oak_plugged_in():
        pytest.skip("no OAK camera is plugged in")
    project = story_project()
    before = api("GET", f"projects/{project['id']}")["perception"]
    give_key(project)
    try:
        api("PUT", f"projects/{project['id']}", {"perception": {**before, "look_for": {**(before.get("look_for") or {}), "real": ["power bank", "red box"]}}})
        if dimos.active().get("running"):
            dimos.stop()
            wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
        story("A10")
        page.goto(APP)
        page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden && !tulip.launching", 120, "the home")
        show_projects(page)
        page.click(f'[data-project="{project["id"]}"]')
        page.wait_js("!document.getElementById('modeask').hidden", 5, "the choice of mode")
        page.click("#mode-cam")
        page.wait_js("tulip.ready && tulip.mods().agent && tulip.mods().tester", 400, "Camera only with the agent")
        assert api("GET", "active")["real"]["connection"] == "mock" and serial_ports_held() == []
        page.wait_js("tulip.live.images[0] > 5", 60, "pictures from the real camera")
        assert page.js("tulip.lookFor()") == ["power bank", "red box"]
        assert page.js("document.getElementById('calib-need').hidden"), "a notice in the Agent panel in Camera only"
        out = []
        for k in range(3):
            got = ask(page, dimos, "What do you see?")
            out.append(both_parts_named_as_the_tools_report(page, dimos, got, f"question {k + 1}"))
        # in Camera only the detector is DimOS's Moondream with EdgeTAM masks, and the same model describes
        assert out[0]["detection_by"] == "Perception module · Moondream + EdgeTAM" and out[0]["description_by"] == "Moondream", out[0]
        # once more while the panel tries a word at the same moment: both get their answers
        got = ask(page, dimos, "What do you see?", during=lambda: page.js("(tulip.perception.tryWords(['red box']), true)"))
        out.append(both_parts_named_as_the_tools_report(page, dimos, got, "with a panel try"))
        page.wait_js("!tulip.perception.busy() && !!tulip.perception.shown() && !tulip.perception.shown().error", 90, "the panel's try")
        panel_shows_the_same_names(page, dimos, out[-1])
        assert serial_ports_held() == [], "a process of the camera-only run has a serial port open"
        (OUT / "A10_camera_only.json").write_text(json.dumps(out, indent=1))
        page.shot(SCREENS / "chat" / "live-camera-only.png")
    finally:
        api("PUT", f"projects/{project['id']}", {"perception": before})
        if dimos.active().get("running"):
            dimos.stop()
            wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")


def test_A10_simulation_the_chat_says_what_it_sees_three_times_and_during_a_panel_try(page, dimos):
    project = story_project()
    give_key(project)
    story("A10")
    open_project(page, dimos, project)
    if not page.js("tulip.mods().agent"):
        page.js("tulip.relaunch()")
        cut_wait(page, "tulip.ready && tulip.mods().agent", 400, "the project to restart with the agent")
    page.wait_js("tulip.mods().tester && tulip.live.images[0] > 3", 90, "the simulated camera")
    assert serial_ports_held() == []
    words = page.js("tulip.lookFor()")
    assert words, "the simulated bench has no list"
    out = []
    for k in range(3):
        got = ask(page, dimos, "What do you see?")
        out.append(both_parts_named_as_the_tools_report(page, dimos, got, f"question {k + 1}"))
    got = ask(page, dimos, "What do you see?", during=lambda: page.js(f"(tulip.perception.tryWords([{json.dumps(words[0])}]), true)"))
    out.append(both_parts_named_as_the_tools_report(page, dimos, got, "with a panel try"))
    page.wait_js("!tulip.perception.busy() && !!tulip.perception.shown() && !tulip.perception.shown().error", 90, "the panel's try")
    panel_shows_the_same_names(page, dimos, out[-1])
    (OUT / "A10_simulation.json").write_text(json.dumps(out, indent=1))
    page.shot(SCREENS / "chat" / "live-simulation.png")


def test_A10_simulation_with_the_camera_turned_away_it_says_that_it_sees_nothing_and_stays(page, dimos):
    """The camera looks away from the bench (the check turns the arm's first joint, through the planner, before it
    asks). "What do you see?" is answered from that view: nothing from the list, said plainly, with what the picture
    does show; the arm is not sent home or anywhere else, and no move is offered."""
    from test_slice3 import arm_joints, door, wait_idle

    project = story_project()
    give_key(project)
    story("A10")
    open_project(page, dimos, project)
    if not page.js("tulip.mods().agent"):
        page.js("tulip.relaunch()")
        cut_wait(page, "tulip.ready && tulip.mods().agent", 400, "the project to restart with the agent")
    page.wait_js("tulip.mods().tester && tulip.live.images[0] > 3", 90, "the simulated camera")
    words = page.js("tulip.lookFor()")
    here = arm_joints(dimos)
    away = [2.5, *here[1:]]                     # the hand as it is, the whole arm turned to look behind the bench
    planned = door(dimos, "door_plan_joints", away)
    assert planned["ok"], f"no plan to turn the arm away: {planned}"
    door(dimos, "door_execute")
    wait_until(lambda: abs(arm_joints(dimos)[0] - 2.5) < 0.03, 90, "the arm turned away")
    wait_idle(dimos)
    page.pump(2.0)
    try:
        # the detector, asked directly from this view, finds none of the things: the premise of the check
        direct = dimos.rpc("objectsceneregistrationmodule", "try_words", words)
        seen = wait_until(lambda: (lambda r: r if r.get("done") else None)(dimos.rpc("objectsceneregistrationmodule", "tried", direct["job"])), 120, "the look from the turned pose")
        assert not seen.get("error") and len(seen.get("found") or []) <= 1, f"turned away, the camera still sees the bench's things: {[f['word'] for f in seen.get('found') or []]}"
        got = ask(page, dimos, "What do you see?")
        moving = [tool for tool in got["calls"] if tool in MOVING_TOOLS]
        assert not moving, f"the agent called {moving} to answer what it sees"
        assert got["moved"] is None, f"{got['moved']} while it answered what it sees"
        assert max(abs(a - b) for a, b in zip(arm_joints(dimos), away)) < 0.01, "the arm is no longer where it was turned to"
        assert got["answer"], "no answer"
        text = " ".join(e["text"] for e in got["answer"]).lower().replace("\u2019", "'")
        assert re.search(r"nothing|none of|no (listed|objects|things|items)|not see any|don't see any|do not see any|didn't find|did not find|no .{0,30} (found|detected|visible)", text), f"it does not say that it sees nothing from the list: {text}"
        # it offers no move and asks nothing about moving
        assert not re.search(r"(shall|should|want me to|would you like me to|i can|i could)[^.?!]{0,60}(go home|move|turn|look (again|from)|reposition|home pose)", text), f"it offers to move: {text}"
        # and it does not claim the bench's things
        claimed = [w for w in words if re.search(rf"(found|see|sees|detected)[^.]{{0,40}}\b{re.escape(w)}\b", text) and not re.search(rf"(no|not|nothing|none|didn't|did not|don't)[^.]{{0,60}}\b{re.escape(w)}\b", text)]
        assert len(claimed) <= 1, f"turned away from the bench it says it sees {claimed}: {text}"
        (OUT / "A10_turned_away.json").write_text(json.dumps({"calls": got["calls"], "answer": [e.get("parts") or e["text"] for e in got["answer"]], "direct_look": [f["word"] for f in seen.get("found") or []], "took_s": got["took_s"]}, indent=1))
        page.shot(SCREENS / "chat" / "live-turned-away.png")
    finally:
        back = door(dimos, "door_plan_joints", here)
        if back.get("ok"):
            door(dimos, "door_execute")
            wait_until(lambda: abs(arm_joints(dimos)[0] - here[0]) < 0.03, 90, "the arm back where it was")
