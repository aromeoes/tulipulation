"""A page that was starved or asleep can jog again without a reload.

Desktop's zenoh gateway fires a publisher's deadman when the page misses heartbeats: it publishes the stop value and
that publisher is "tripped" for good. The page used to keep it, and every key press after that did nothing.
"""

from __future__ import annotations

import json
import math
import time

from conftest import OUT, open_project, story_project, wait_until


def tip(dimos) -> list[float]:
    return dimos.rpc("manipulationmodule", "door_status")["tip"]["position"]


def test_jog_works_again_after_the_deadman_fired(page, dimos):
    project = story_project()
    open_project(page, dimos, project)
    dimos.rpc("manipulationskills", "go_init")
    time.sleep(2.0)
    # a first jog makes the publisher and arms its deadman
    start = tip(dimos)
    page.key("keyDown", "a")
    page.pump(0.8)
    assert page.js("!!tulip.pubs().twist && tulip.pubs().twist._raw().deadmanArmed"), "the jog publisher's deadman is not armed while a key is held"
    # the page sleeps with the key down: no heartbeats, the gateway fires the deadman and the arm stops
    # (the page's heartbeats are paused, as when its timers are starved; its jog timer keeps sending, the gateway drops it)
    page.js("tulipBus.app.zenoh.client.pauseHeartbeat()")
    time.sleep(4.0)
    stopped_at = tip(dimos)
    time.sleep(1.0)
    assert math.dist(tip(dimos), stopped_at) < 0.002, "the arm kept moving after the heartbeats stopped"
    page.js("tulipBus.app.zenoh.client.resumeHeartbeat()")
    page.key("keyUp", "a")
    page.pump(1.0)
    first = page.js("(() => { const p = tulip.pubs().twist; return {status: p.status, fired: tulip.deadmanFired || 0, held: document.querySelectorAll('#kpad .k.on, #kpad .k[aria-pressed=true]').length} })()")
    assert math.dist(stopped_at, start) > 0.003, "the arm did not move before the heartbeats stopped"
    assert first["status"]["tripped"] >= 1 and first["fired"] >= 1, f"the deadman did not fire: {first}"
    # the next key press works: a new publisher, armed again, and the stop value on release
    before = tip(dimos)
    page.key("keyDown", "d")
    page.pump(1.2)
    armed = page.js("tulip.pubs().twist._raw().deadmanArmed && tulip.pubs().twist._raw().state")
    page.key("keyUp", "d")
    page.pump(0.8)
    after = tip(dimos)
    time.sleep(0.8)
    rest = tip(dimos)
    state = page.js("({status: tulip.pubs().twist.status, error: tulip.jogError || null, line: document.getElementById('jog-err').hidden ? null : document.getElementById('jog-err').textContent})")
    (OUT / "link_deadman.json").write_text(json.dumps({"after_sleep": first, "after_jog": state, "moved_m": round(math.dist(before, after), 4)}, indent=1))
    assert math.dist(before, after) > 0.004, f"the jog after the deadman did nothing: {state}"
    assert armed == "open", f"the new publisher's deadman is not armed: {armed}"
    assert math.dist(after, rest) < 0.002, "the arm did not stop when the key was released"
    assert state["status"]["recreated"] >= 1 and state["error"] is None and state["line"] is None, state
    # the gripper's publisher recovers the same way
    wait_until(lambda: True, 1, "")
    page.key_hold("]", 0.1)
    wait_until(lambda: dimos.joints()["arm/finger_left"] < 0.003, 6, "the gripper to close")
    page.key_hold("[", 0.1)
