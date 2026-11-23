"""The agent around the edges: pasting a key (A6), a wrong key, a second request while it works, E-STOP while it
moves the arm, and after a restart of the project."""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import OUT, SCREENS, api, call, open_project, point, story, story_project, wait_until
from test_slice3 import chat, keyring_key


def entries(dimos, since: int = 0) -> list[dict]:
    return dimos.rpc("agentchat", "chat_since", since)["entries"]


def test_A6_pasting_a_key_starts_the_agent(page, dimos):
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    # a project made without a key; its camera carries the calibration of the same simulated bench and mount
    source = api("GET", f"projects/{story_project()['id']}")
    calibration = source["cameras"][0].get("calibration")
    if not (calibration or {}).get("ok"):
        pytest.skip("the story project is not calibrated yet (run the calibration check first)")
    project = api("POST", "projects", {"name": f"Key bench {int(time.time()) % 100000}", "arm": "b601", "cameras": [{"type": "oak"}]})
    stored = api("GET", f"projects/{project['id']}")
    api("PUT", f"projects/{project['id']}", {"cameras": [{"type": c["type"], "mount": source["cameras"][0]["mount"], "calibration": calibration} for c in stored["cameras"]]})
    story("A6")
    open_project(page, dimos, api("GET", f"projects/{project['id']}"))
    assert page.js("!document.getElementById('keyask').hidden && document.getElementById('chat').hidden"), "the key form is not shown"
    assert not page.js("tulip.mods().agent")
    page.shot(SCREENS / "agent-key-form.png")
    point(page, "#keyask", 3.0, "no key yet")
    run = dimos.active()["runId"]
    # a key OpenAI does not accept: said at once, nothing restarts, nothing is saved
    page.type("#key-in", "sk-this-is-not-a-real-key-0000000000")
    page.js("document.getElementById('keyask').requestSubmit()")
    page.wait_js("!document.getElementById('key-err').hidden", 20, "the answer about the wrong key")
    assert "OpenAI did not accept this key" in page.js("document.getElementById('key-err').textContent")
    assert dimos.active()["runId"] == run and not api("GET", f"projects/{project['id']}").get("has_key")
    point(page, "#key-err", 3.0, "a wrong key is refused at once")
    # the real key: the project restarts by itself and the chat is there, with nothing else to do
    page.js("window.__noReload = 1")
    t0 = time.time()
    page.type("#key-in", key)
    page.js("document.getElementById('keyask').requestSubmit()")
    page.wait_js("tulip.ready && tulip.mods().agent && !document.getElementById('chat').hidden && document.getElementById('keyask').hidden", 400, "the agent after the key")
    took = time.time() - t0
    assert page.js("window.__noReload") == 1 and dimos.active()["runId"] != run
    assert page.js("document.getElementById('key-in').value") == "", "the key is still in the field"
    assert "sk-" not in json.dumps(api("GET", f"projects/{project['id']}")), "the key came back from the server"
    point(page, "#chat", 2.5, "the agent is there")
    # "What do you see?" from its chip gets a real answer
    before = len(entries(dimos))
    page.click('#sugg .chip[data-sight="1"]')
    wait_until(lambda: len(entries(dimos)) > before, 30, "the agent to hear the chip")
    wait_until(lambda: dimos.rpc("agentchat", "chat_since", before)["idle"] and any(e["kind"] == "ai" for e in entries(dimos, before)), 240, "the answer")
    said = entries(dimos, before)
    calls = [e["tool"] for e in said if e["kind"] == "call"]
    answer = " ".join(e["text"] for e in said if e["kind"] == "ai")
    (OUT / "A6_key.json").write_text(json.dumps({"seconds_from_key_to_agent": round(took), "calls": calls, "answer": answer}, indent=1))
    assert "scan_objects" in calls and any(word in answer.lower() for word in ("cube", "block", "can", "box")), (calls, answer)
    page.shot(SCREENS / "agent-key-answer.png")
    point(page, "#chat .msg.ai >>last", 3.0, "a real answer")
    story()


def test_agent_one_request_at_a_time_and_estop(page, dimos):
    """A second request while the agent works is not sent; E-STOP while it moves the arm stops the arm, the chat
    says what happened, and after clearing the agent works again; so it does after the project is restarted."""
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    project = story_project()
    open_project(page, dimos, project)
    if not page.js("tulip.mods().agent && tulip.mods().pick"):
        pytest.skip("the story project runs without the agent or the pick skills (run the agent checks first)")
    dimos.rpc("mujocosimmodule", "reset")
    hold = dimos.hold()
    if hold.get("estopped") or hold.get("on"):
        dimos.clear_estop()
    before = len(entries(dimos))
    page.type("#say-in", "Go home, then pick up the block.")
    page.js("document.getElementById('say').requestSubmit()")
    wait_until(lambda: any(e["kind"] == "call" for e in entries(dimos, before)), 60, "the agent's first tool call")
    # a second request now is answered by the page and not sent
    page.type("#say-in", "What can you do?")
    page.js("document.getElementById('say').requestSubmit()")
    page.wait_js("!!document.querySelector('#chat .msg.ai[data-local=busy]')", 5, "the line about the request in progress")
    assert not any(e["kind"] == "human" and "What can you do" in e["text"] for e in entries(dimos, before))
    assert "working" in page.js("document.getElementById('say-in').placeholder").lower()
    # the keys do not move the arm while the agent has it
    joints = dimos.joints()
    assert page.js("document.getElementById('owner-txt').textContent").startswith("The arm is controlled by the agent")
    # E-STOP while it moves
    wait_until(lambda: any(e["kind"] == "call" and e["tool"] == "pick_object" for e in entries(dimos, before)) or dimos.rpc("agentchat", "chat_since", before)["idle"], 120, "the pick to start")
    time.sleep(2.0)
    page.click("#stop")
    wait_until(lambda: dimos.hold()["estopped"], 5, "the e-stop")
    time.sleep(1.0)
    still = dimos.joints()
    time.sleep(1.5)
    assert max(abs(dimos.joints()[n] - still[n]) for n in still if "joint" in n) < 0.004, "the arm moved under E-STOP"
    # the agent's turn ends and the chat says what happened
    wait_until(lambda: dimos.rpc("agentchat", "chat_since", before)["idle"], 240, "the agent to end its turn after the E-STOP")
    said = entries(dimos, before)
    (OUT / "agent_estop.json").write_text(json.dumps([{k: e.get(k) for k in ("kind", "tool", "text", "failed", "ok")} for e in said], indent=1))
    told = " ".join(e["text"] for e in said if e["kind"] in ("ai", "result", "check")).lower()
    assert any(word in told for word in ("stop", "e-stop", "estop", "halt", "cancel", "abort", "fail", "did not", "could not", "error")), f"nothing in the chat says the action was stopped: {told[-600:]}"
    assert page.js("!!document.querySelector('#chat [data-local=estop]')"), "the chat does not say that E-STOP was pressed"
    page.shot(SCREENS / "agent-estop.png")
    # asked while E-STOP is on: the page says so
    page.type("#say-in", "Open the gripper.")
    page.js("document.getElementById('say').requestSubmit()")
    page.wait_js("[...document.querySelectorAll('#chat .msg.ai')].pop().textContent.indexOf('E-STOP is on') === 0", 5)
    # cleared: it works again
    page.click("#stop")
    wait_until(lambda: not dimos.hold()["estopped"], 5, "the e-stop to clear")
    page.wait_js("!tulip.state().estop", 5, "the page to see the e-stop cleared")
    reply = chat(page, dimos, "Open the gripper.", seconds=120)
    assert "open_gripper" in reply["calls"], (reply["calls"], reply["answer"])
    # and after the project is restarted
    page.js("tulip.relaunch()")
    page.pump(3.0)
    page.wait_js("tulip.ready && tulip.mods().agent", 400, "the restart")
    assert page.js("document.getElementById('chat').children.length") == 0, "the old conversation is still shown after the restart"
    reply = chat(page, dimos, "Where is the gripper now? One sentence.", seconds=120)
    assert reply["answer"].strip() and "get_robot_state" in reply["calls"], reply
