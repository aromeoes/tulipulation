"""The real camera's stories (R1 onward): what can be checked today with the OAK on the desk and no arm.

All of them run in Camera only: the project's real camera (the OAK-D S2 plugged into this machine) with DimOS's
mock connection in place of the arm. No arm is driven, the arm's port is never opened (every check asserts that no
process of the run holds a serial device). The things named are the ones on the owner's desk on the day of the
run: a power bank and a red box; "banana" stands for a thing that is not there. On another desk the checks R2 and
R4 fail honestly until their words are changed.

What needs the real ARM (S3 and what it covers) is not here: it waits for the owner at the arm.
"""

from __future__ import annotations

import json
import math
import time

import pytest

import cleanup
from conftest import APP, OUT, SCREENS, api, cut_wait, point, scene_rect, serial_ports_held, show_projects, story, wait_until
from test_chat_sees import ask, both_parts_named_as_the_tools_report
from test_real_mode import oak_plugged_in
from test_slice3 import keyring_key

NAME = "Desk camera"
THERE, NOT_THERE = ["power bank", "red box"], "banana"
SCENE = "objectsceneregistrationmodule"
SHOTS = SCREENS / "real-camera"
RESULTS: dict = {}


def no_arm(dimos) -> None:
    classes = {m["id"]: m["class"] for m in dimos.active_modules()}
    assert classes.get("mockjointconnection") == "MockJointConnection" and "B601DMConnection" not in classes.values(), classes
    assert serial_ports_held() == [], "a process of the camera-only run has a serial port open"


def start_camera_only(page, dimos, project) -> None:
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden && !tulip.launching", 120, "the home")
    show_projects(page)
    page.wait_js(f"!!document.querySelector('[data-project=\"{project['id']}\"]')", 20)
    page.click(f'[data-project="{project["id"]}"]')
    page.wait_js("!document.getElementById('modeask').hidden", 5, "the choice of mode")
    page.click("#mode-cam")
    page.wait_js("tulip.ready && tulip.mods().agent && tulip.mods().tester", 400, "Camera only with the agent")
    page.wait_js("tulip.live.images[0] > 5", 60, "pictures from the real camera")


@pytest.fixture(scope="module")
def desk(page, dimos):
    """A new project on the real camera, in Camera only, with the agent (the key comes from the keyring)."""
    if not oak_plugged_in():
        pytest.skip("no OAK camera is plugged in")
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    SHOTS.mkdir(parents=True, exist_ok=True)
    for old in [p for p in api("GET", "projects")["projects"] if p["name"] == NAME]:
        if api("GET", "active").get("id") == old["id"] and dimos.active().get("running"):
            dimos.stop()
            wait_until(lambda: not dimos.active().get("running"), 60, "the old project to stop")
        cleanup.remove_project(old["id"])
    project = api("POST", "projects", {"name": NAME, "task": "Look at the desk", "arm": "b601", "cameras": [{"type": "oak"}]})
    api("POST", f"projects/{project['id']}/key", {"api_key": key})
    start_camera_only(page, dimos, project)
    no_arm(dimos)
    yield page, project
    story()
    (OUT / "R_real_camera.json").write_text(json.dumps(RESULTS, indent=1))
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the camera-only run to stop")


def busy_done(page, seconds: float = 120) -> None:
    page.wait_js("!tulip.perception.busy()", seconds, "the look to finish")
    page.pump(0.4)


def row(page, word: str) -> dict | None:
    return page.js(f"(() => {{ const r = document.querySelector('#perc-list .prw[data-word={json.dumps(word)}]'); return r ? {{state: r.dataset.state, says: r.querySelector('.pres').textContent}} : null }})()")


def test_R1_the_real_cameras_picture_and_where_it_sits(desk, dimos):
    page, project = desk
    story("R1")
    # the camera is drawn on the arm once DimOS has said where its frame is (a moment after the pictures start)
    page.wait_js("!!tulip.world() && !!tulip.world().views[0] && tulip.world().views[0].rig.visible", 40, "the camera drawn on the arm")
    shown = page.js("({only: tulip.cameraOnly, band: document.getElementById('band-what').textContent, say: document.getElementById('band-say').textContent, cam: document.querySelector('#dock .panel[data-id=cam0] .ph').title, rig: !!tulip.world().views[0] && tulip.world().views[0].rig.visible})")
    assert shown["only"] and shown["band"] == "CAMERA ONLY" and "OAK" in shown["cam"] and "(real)" in shown["cam"] and shown["rig"], shown
    size = page.js("(() => { const c = document.getElementById('camcv0'); return [c.width, c.height] })()")
    assert size == [1280, 720], f"the camera panel draws {size}: not the OAK's picture"
    # who has the arm is said without claiming an arm: in this mode there is only the drawn one
    assert page.js("tulip.holder().lead") == "You have the drawn arm" and page.js("document.getElementById('owner-txt').textContent") == "You have the drawn arm"
    # the picture is live: it keeps coming
    n0 = page.js("tulip.live.images[0]")
    page.pump(2.0)
    rate = (page.js("tulip.live.images[0]") - n0) / 2.0
    assert rate > 5, f"{rate:.1f} pictures a second"
    point(page, '#dock .panel[data-id="cam0"]', 3.5, "the real camera's picture")
    page.shot(SHOTS / "R1-picture.png")
    # the frustum sits on the drawn arm and follows a jog of it (no real arm moves: there is none)
    drawn = "(() => { const r = tulip.world().views[0].rig; return {at: r.getWorldPosition(r.position.clone()).toArray(), on_hand: r.quaternion.toArray()} })()"
    p0 = page.js(drawn)
    page.js("document.activeElement && document.activeElement.blur()")
    page.click('[data-tab="kb"]')
    page.click("#mainbox")
    j0 = dimos.joints()
    page.key_hold("q", 1.2)
    page.pump(0.8)
    j1 = dimos.joints()
    assert max(abs(j1[k] - j0[k]) for k in j0) > 0.03, "the keys did not move the drawn arm"
    p1 = page.js(drawn)
    assert math.dist(p0["at"], p1["at"]) > 0.01, "the frustum did not follow the drawn arm"
    point(page, scene_rect(page, "camera0") or "#mainbox", 3.0, "the camera on the drawn arm follows the jog")
    no_arm(dimos)
    # the mount editor turns it: 10 degrees more tilt, the run restarts in the same mode
    page.click('#dock .panel[data-id="cam0"] .mnt')
    tilt = float(page.js("document.querySelector('.menu.pop [data-field=tilt]').value"))
    page.type('.menu.pop [data-field="tilt"]', str(tilt + 10))
    point(page, ".menu.pop", 3.0, "the mount: 10 degrees more tilt")
    page.click('.menu.pop [data-act="apply"]')
    page.wait_js("!tulip.ready", 20)
    cut_wait(page, "tulip.ready && tulip.live.images[0] > 3 && tulip.mods().tester", 400, "the restart after the mount change")
    page.pump(2.0)
    no_arm(dimos)
    assert page.js("tulip.cameraOnly && document.getElementById('band-what').textContent") == "CAMERA ONLY"
    page.wait_js("tulip.world().views[0].rig.visible", 30, "the frustum after the restart")
    page.pump(1.0)
    p2 = page.js(drawn)
    turned = 2 * math.degrees(math.acos(min(1.0, abs(sum(a * b for a, b in zip(p0["on_hand"], p2["on_hand"]))))))
    assert abs(turned - 10) < 0.5, f"the drawn camera turned {turned:.1f} degrees on the hand for 10 degrees more tilt"
    point(page, scene_rect(page, "camera0") or "#mainbox", 3.0, "turned by the mount")
    page.shot(SHOTS / "R1-mount.png")
    RESULTS["R1"] = {"picture": size, "pictures_per_s": round(rate, 1), "mount_turn_deg": round(turned, 2), "not_checked": "that the picture is upright (a person looks at it): the page draws it as the OAK gives it, without turning it"}


def test_R2_the_list_of_a_real_bench_starts_empty_and_each_thing_is_tried_in_place(desk, dimos):
    page, project = desk
    story("R2")
    # it starts empty, and says so: nothing of the simulated bench's words
    assert page.js("tulip.lookFor()") == [] and api("GET", f"projects/{project['id']}")["perception"].get("look_for", {}).get("real", []) == []
    empty = page.js("({rows: document.querySelectorAll('#perc-list .prw').length, note: document.getElementById('perc-empty').hidden ? '' : document.getElementById('perc-empty').textContent})")
    assert empty["rows"] == 0 and empty["note"], empty
    point(page, "#perc-empty", 3.5, "the list starts empty and asks what is on the bench")
    page.shot(SHOTS / "R2-empty.png")
    # a word is typed into the one field: it is tried at once, and kept with Add to list
    tried = {}
    for word in [*THERE, NOT_THERE]:
        page.type("#perc-word", word)
        page.js("document.getElementById('perc-try').requestSubmit()")
        busy_done(page)
        loose = page.js("({shown: !document.getElementById('perc-loose').hidden, text: document.getElementById('perc-loose').textContent, keep: !!document.getElementById('perc-keep')})")
        assert loose["shown"] and loose["keep"] and word in loose["text"], loose
        tried[word] = loose["text"]
        if word == THERE[0]:
            point(page, "#perc-loose", 3.0, "tried before it is kept")
        page.click("#perc-keep")
        page.wait_js(f"tulip.lookFor().includes({json.dumps(word)})", 10, "the word in the list")
    assert page.js("tulip.lookFor()") == [*THERE, NOT_THERE]
    wait_until(lambda: api("GET", f"projects/{project['id']}")["perception"]["look_for"]["real"] == [*THERE, NOT_THERE], 8, "the list to be saved as the project's data")
    # each row is tried in place, and says on the row what came of it
    rows = {}
    for word in [*THERE, NOT_THERE]:
        page.click(f'#perc-list .prw[data-word="{word}"] [data-act="try"]')
        busy_done(page)
        rows[word] = row(page, word)
    for word in THERE:
        assert rows[word]["state"] == "found" and rows[word]["says"].startswith("found") or " found" in rows[word]["says"], f"{word}: {rows[word]}"
    assert rows[NOT_THERE]["state"] == "none" and rows[NOT_THERE]["says"].startswith("not found"), rows[NOT_THERE]
    point(page, f'#perc-list .prw[data-word="{THERE[0]}"]', 3.0, "found, said on the row")
    point(page, f'#perc-list .prw[data-word="{NOT_THERE}"]', 3.0, "not found, said on the row")
    # the picture shows what the last found thing was taken for
    page.click(f'#perc-list .prw[data-word="{THERE[1]}"]')
    page.pump(0.6)
    assert page.js("!document.getElementById('perc-res').hidden && tulip.perception.shown().found.length >= 1")
    point(page, "#perc-cvbox", 3.0, "where it was found in the picture")
    page.shot(SHOTS / "R2-rows.png")
    # the thing that is not there leaves the list again
    page.click(f'#perc-list .prw[data-word="{NOT_THERE}"] [data-act="remove"]')
    page.wait_js(f"!tulip.lookFor().includes({json.dumps(NOT_THERE)})", 10)
    no_arm(dimos)
    RESULTS["R2"] = {"tried_before_kept": tried, "rows": rows, "by": page.js("tulip.perception.shown().by"), "desk": "the owner's desk on the day of the run; another desk was not tried"}


def test_R3_the_free_description_offers_words_for_the_list(desk, dimos):
    page, project = desk
    story("R3")
    before = page.js("tulip.lookFor()")
    page.click("#perc-describe")
    page.wait_js("!tulip.perception.busy() && !!tulip.perception.described()", 180, "the description")
    said = page.js("({r: tulip.perception.described(), label: (document.querySelector('#perc-desc-lab .byl') || {}).textContent, text: document.getElementById('perc-desc-txt').textContent, offers: [...document.querySelectorAll('#perc-offers .chip')].map(c => c.textContent)})")
    assert not said["r"].get("error"), said["r"]
    assert said["label"] == said["r"]["by"] and said["r"]["model"] and len(said["text"]) > 20, said
    assert said["offers"], "the description named nothing to offer"
    point(page, "#perc-desc", 4.0, "what the camera shows, in free words, and who says so")
    page.shot(SHOTS / "R3-description.png")
    # an offered word goes on the list with one press, and off again
    offered = said["offers"][0].lstrip("+ ").strip()
    point(page, "#perc-offers .chip", 2.5, "a thing it named: one press adds it")
    page.click("#perc-offers .chip")
    page.wait_js(f"tulip.lookFor().includes({json.dumps(offered)})", 10, "the offered word in the list")
    page.pump(0.6)
    page.click(f'#perc-list .prw[data-word="{offered}"] [data-act="remove"]')
    page.wait_js(f"JSON.stringify(tulip.lookFor()) === {json.dumps(json.dumps(before, separators=(',', ':')))}", 10, "the list as before")
    no_arm(dimos)
    RESULTS["R3"] = {"by": said["r"]["by"], "model": said["r"]["model"], "how": said["r"].get("how"), "seconds": round(said["r"]["describe_ms"] / 1000, 1), "text": said["text"], "offers": said["offers"]}


def test_R4_what_do_you_see_in_the_chat_on_the_real_camera(desk, dimos):
    page, project = desk
    story("R4")
    assert page.js("tulip.lookFor()") == THERE
    assert page.js("document.getElementById('calib-need').hidden"), "a notice in the Agent panel in Camera only"
    got = ask(page, dimos, "What do you see?")
    names = both_parts_named_as_the_tools_report(page, dimos, got, "the chat on the real camera")
    answer = got["answer"][0]
    detection = next(p["text"] for p in answer["parts"] if p["kind"] == "detection").lower()
    # what the detector itself found in this turn (its tool's result), and that the answer says the same
    looked = [e for e in got["entries"] if e["kind"] == "result" and e.get("kind_of") == "detection"]
    counted = " ".join(e.get("counted") or e["text"] for e in looked).lower()
    found = [word for word in THERE if word in counted]
    RESULTS.setdefault("R4", {})["detector_found"] = counted
    assert found, f"the detector found none of {THERE} on the desk in this turn: {counted}"
    assert all(word in detection for word in found), f"the answer leaves out what the detector found: found {found}, said {detection}"
    # on the owner's desk on 2026-11-20 and 2026-11-22 it found both; the lighting of the moment can hide one
    under = page.js("[...document.querySelectorAll('#chat .msg.ai .mfig')].pop().textContent")
    assert under.split(" s")[0].replace(".", "").isdigit(), f"the answer does not say how long it took: {under}"
    point(page, "#chat .msg.ai.two >>last", 5.0, "two answers, each under who gave it")
    point(page, "#chat .msg.ai .mfig >>last", 3.0, "how long it took and what it cost in tokens")
    page.shot(SHOTS / "R4-chat.png")
    no_arm(dimos)
    RESULTS["R4"] = {**names, "answer": answer["parts"], "under_the_answer": under}


def test_R5_a_try_with_another_detector_leaves_the_projects_setting_alone(desk, dimos):
    page, project = desk
    story("R5")
    setting = api("GET", f"projects/{project['id']}")["perception"].get("detector")
    runs = dimos.rpc(SCENE, "tester_status")["project"]["detector_backend"]
    page.js("document.getElementById('perc-details').open = true")
    page.js("(() => { const s = document.getElementById('perc-det'); s.value = 'owlv2'; s.dispatchEvent(new Event('change')) })()")
    point(page, "#perc-det", 3.0, "another detector, for the next tries only")
    page.click(f'#perc-list .prw[data-word="{THERE[1]}"] [data-act="try"]')
    busy_done(page, 240)
    shown = page.js("(() => { const r = tulip.perception.shown(); return {error: r.error || null, detector: r.detector, by: r.by, label: (document.querySelector('#perc-by .byl') || {}).textContent, found: (r.found || []).map(f => [f.word, f.confidence]), fixed: r.fixed_confidence, used: document.getElementById('perc-used').textContent, list: document.getElementById('perc-found').textContent} })()")
    assert not shown["error"], shown["error"]
    assert shown["detector"] == "owlv2" and shown["by"].startswith("Perception module · OWLv2") and shown["label"] == shown["by"], shown
    # this detector gives a score, and the score is shown
    assert shown["found"] and not shown["fixed"] and all(0 < score < 1 for _, score in shown["found"]), shown
    assert f"{shown['found'][0][1]:.2f}" in shown["list"] or f"{shown['found'][0][1]:.2f}" in row(page, THERE[1])["says"], shown
    point(page, "#perc-by", 3.0, "who answered this try")
    point(page, "#perc-found", 3.0, "its scores")
    page.shot(SHOTS / "R5-other-detector.png")
    # the project still runs and keeps its own detector
    assert api("GET", f"projects/{project['id']}")["perception"].get("detector") == setting
    assert dimos.rpc(SCENE, "tester_status")["project"]["detector_backend"] == runs
    page.js("(() => { const s = document.getElementById('perc-det'); s.value = ''; s.dispatchEvent(new Event('change')); document.getElementById('perc-details').open = false })()")
    page.click(f'#perc-list .prw[data-word="{THERE[1]}"] [data-act="try"]')
    busy_done(page)
    back = page.js("tulip.perception.shown().detector")
    assert back == runs, f"after the one try the tries use {back}, the project runs {runs}"
    no_arm(dimos)
    RESULTS["R5"] = {"project_runs": runs, "one_try_with": shown["by"], "scores": shown["found"], "used": shown["used"]}


def test_R6_an_episode_with_the_real_camera_is_recorded_tagged_and_replayed(desk, dimos):
    page, project = desk
    story("R6")
    page.click('[data-tab="kb"]')
    page.click("#rec")
    page.pump(1.0)
    point(page, "#rec-finish", 2.5, "recording, with the real camera")
    page.click("#mainbox")
    page.key_hold("e", 1.0)
    page.pump(1.5)
    page.click("#rec-finish")
    page.wait_js("!document.getElementById('save').hidden && !document.getElementById('save-yes').disabled", 30, "the save dialog")
    streams = {r[0]: int(r[3].replace(",", "")) for r in page.js("[...document.querySelectorAll('#sv-streams tr')].map(r => [...r.children].map(c => c.textContent))") if r and len(r) > 3 and r[3].replace(",", "").isdigit()}
    assert streams.get("color_image", 0) > 20 and streams.get("depth_image", 0) > 5 and streams.get("coordinator_joint_state", 0) > 50, streams
    page.js("document.getElementById('save-name').value = 'Desk, real camera'")
    point(page, "#save", 3.0, "the pictures of the real camera are in it")
    page.click("#save-yes")
    page.wait_js("document.getElementById('save').hidden", 60, "the save")
    page.pump(1.5)
    last = api("GET", f"projects/{project['id']}/episodes")["episodes"][-1]
    assert last["name"].startswith("Desk, real camera") and last["mode"] == "mock", last
    tag = page.js(f"document.querySelector('.rrow[data-episode=\"{last['id']}\"] .meta').textContent")
    assert tag.startswith("mock · "), f"the episode is not tagged as recorded without an arm: {tag}"
    point(page, f'.rrow[data-episode="{last["id"]}"]', 3.0, "tagged: no arm was connected")
    # replay: the recorded pictures of the real camera play back, and it is obviously a replay
    page.click(f'.rrow[data-episode="{last["id"]}"] [data-act="replay"]')
    page.wait_js("tulip.replayState && tulip.replayState.frames > 2", 30, "the replay to play")
    assert page.js("document.getElementById('app').dataset.replay") == "1"
    replayed = page.js("({frames: tulip.replayState.frames, size: (c => [c.width, c.height])(document.getElementById('camcv0'))})")
    assert replayed["size"] == [1280, 720], replayed
    point(page, '#dock .panel[data-id="cam0"]', 3.5, "the recorded pictures, replayed")
    page.shot(SHOTS / "R6-replay.png")
    page.click("#rp-exit")
    page.wait_js("!tulip.state().replay", 10)
    no_arm(dimos)
    RESULTS["R6"] = {"streams": streams, "episode": {k: last.get(k) for k in ("name", "mode", "seconds", "bytes")}, "tag": tag, "replayed_frames": replayed["frames"]}


def test_R7_the_line_under_the_chat_says_what_the_agent_does_how_long_and_the_tokens(desk, dimos):
    page, project = desk
    story("R7")
    got = ask(page, dimos, "Look again: what do you see now?")
    working = [w for w in got["watched"] if w["state"] == "working"]
    assert working, got["watched"][:3]
    tools = sorted({w["doing"].split(" · ")[0] for w in working})
    assert any(t.startswith("Calling ") for t in tools), f"the line never named a tool: {tools}"
    clocks = [w["figures"].split(" · ")[0] for w in working]
    assert len(set(clocks)) > 1, f"the turn's clock stood still: {clocks}"
    ended = got["ended"][-1]
    line = page.js("tulip.agentStatus().line")
    assert line["doing"] == "Last turn" and f"{ended['seconds']:.1f} s" in line["figures"] and f"{ended['in'] + ended['out']:,} tokens" in line["figures"], (line, ended)
    assert f"{ended['in']:,} in" in line["title"] and f"{ended['out']:,} out" in line["title"], (line, ended)
    assert ended["in"] > 0 and ended["out"] > 0 and ended["unknown_calls"] == 0, ended
    assert "$" not in line["figures"] and "$" not in line["title"]
    point(page, "#agent-line", 5.0, "what it did, how long, and the provider's token counts")
    page.shot(SHOTS / "R7-status-line.png")
    no_arm(dimos)
    RESULTS["R7"] = {"while_working": tools, "clock": [clocks[0], clocks[-1]], "turn": ended, "line": line["figures"], "session": line["title"]}
