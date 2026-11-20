"""L1 to L3: the Perception panel. The list of things to look for is the project's and changes while it runs; a
word can be tried on the camera's picture; "What do you see?" has two answers. On the simulated bench, with the
app's own tester module (DimOS's detectors run by it: nothing here touches the pick skills' memory)."""

from __future__ import annotations

import json
import time

import pytest

from conftest import OUT, SCREENS, api, point, story, wait_until
from test_slice3 import chat, keyring_key

SHOTS = SCREENS / "perception"


def words(page) -> list[str]:
    return page.js("[...document.querySelectorAll('#perc-words .chip')].map(c => c.dataset.word)")


def stored(project_id: str) -> dict:
    return api("GET", f"projects/{project_id}")["perception"]


def panel(page) -> None:
    """The Perception panel open and in view."""
    page.wait_js("tulip.ready && !!tulip.sceneThings() && !!document.querySelector('#dock .panel[data-id=\"perception\"]')", 60, "the Perception panel with the bench's things")
    page.js("document.querySelector('#dock .panel[data-id=\"perception\"]').scrollIntoView()")


def wait_try(page, seconds: float = 180) -> dict:
    page.wait_js("!tulip.perception.busy()", seconds, "the try to finish")
    return page.js("(() => { const r = tulip.perception.shown(); return r && {words: r.words, found: r.found.map(f => ({word: f.word, confidence: f.confidence, position: f.position, outline: !!f.outline})), nothing: r.nothing, detector: r.detector, threshold: r.threshold, segmenter: r.segmenter, total_ms: r.total_ms, frame: r.position_frame, job: r.job} })()")


def try_word(page, word: str, detector: str = "", threshold: str = "", masks: str = "") -> dict:
    page.js(f"(() => {{ document.getElementById('perc-det').value = {json.dumps(detector)}; document.getElementById('perc-det').dispatchEvent(new Event('change')); document.getElementById('perc-thr').value = {json.dumps(threshold)}; document.getElementById('perc-seg').value = {json.dumps(masks)} }})()")
    page.type("#perc-word", word)
    page.click("#perc-go")
    page.pump(0.5)
    return wait_try(page)


def test_L1_the_list_is_the_projects_and_changes_while_it_runs(bench, dimos):
    page = bench
    SHOTS.mkdir(parents=True, exist_ok=True)
    story("L1")
    project = page.js("tulip.state().project")
    panel(page)
    scene = dimos.rpc("mujocosimmodule", "scene_things")
    run = dimos.active()["runId"]
    # in simulation the list is what is on the bench (asked of the run), with this project's changes: none yet
    api("PUT", f"projects/{project}", {"perception": {"look_for": {"sim": {"added": [], "removed": [], "order": []}}}})
    page.js("tulip.setLookFor(tulip.sceneThings().words)")
    page.pump(1.0)
    assert words(page) == scene["words"] and len(scene["words"]) >= 4, (words(page), scene["words"])
    assert "simulated bench" in page.js("document.getElementById('perc-list-say').textContent")
    page.shot(SHOTS / "list.png")
    point(page, "#perc-words", 3.5, "from what is on the bench")
    try:
        # add a thing
        page.type("#perc-add", "green pen")
        page.key("keyDown", "Enter")
        page.key("keyUp", "Enter")
        page.wait_js("[...document.querySelectorAll('#perc-words .chip')].some(c => c.dataset.word === 'green pen')", 10, "the new word")
        assert stored(project)["look_for"]["sim"]["added"] == ["green pen"] and stored(project)["look_for"]["sim"]["removed"] == []
        told = dimos.rpc("agentchat", "look_for") if page.js("!!tulip.mods().agent") else None
        if told is not None:
            assert told["look_for"] == [*scene["words"], "green pen"] and told["agent_knows"] is False, told
        point(page, "#perc-words", 2.5, "a thing added: nothing restarts")
        # take one out, and put it back from the bench
        gone = scene["words"][2]
        page.js(f"[...document.querySelectorAll('#perc-words .chip')].find(c => c.dataset.word === {json.dumps(gone)}).querySelector('button').click()")
        page.wait_js(f"![...document.querySelectorAll('#perc-words .chip')].some(c => c.dataset.word === {json.dumps(gone)})", 10, "the word to go")
        assert stored(project)["look_for"]["sim"]["removed"] == [gone]
        assert page.js("document.getElementById('perc-back').textContent") == f"Put back: {gone}"
        page.click("#perc-back")
        page.wait_js(f"[...document.querySelectorAll('#perc-words .chip')].some(c => c.dataset.word === {json.dumps(gone)})", 10, "the word back")
        assert stored(project)["look_for"]["sim"]["removed"] == []
        # reorder with the keyboard: the new word one place earlier
        before = words(page)
        page.js("[...document.querySelectorAll('#perc-words .chip')].find(c => c.dataset.word === 'green pen').focus()")
        page.key("keyDown", "ArrowLeft")
        page.key("keyUp", "ArrowLeft")
        page.wait_js(f"JSON.stringify([...document.querySelectorAll('#perc-words .chip')].map(c => c.dataset.word)) !== {json.dumps(json.dumps(before))}", 10, "the new order")
        after = words(page)
        assert after.index("green pen") == before.index("green pen") - 1 and sorted(after) == sorted(before), (before, after)
        assert stored(project)["look_for"]["sim"]["order"] == after
        # all of that without a restart, and a reload shows the same list
        assert dimos.active()["runId"] == run, "changing the list restarted the project"
        # the agent learns the list with the next message; the chat shows the message as typed
        said = None
        if told is not None and keyring_key():
            said = chat(page, dimos, "Which things does this project look for? Answer with the list, nothing else.")
            assert "green pen" in said["answer"].lower(), said["answer"]
            typed = [e["text"] for e in said["entries"] if e["kind"] == "human"]
            assert typed and all("list of things to look for is now" not in t for t in typed), typed
            assert dimos.rpc("agentchat", "look_for")["agent_knows"] is True
            point(page, "#chat .msg.ai >>last", 3.0, "the agent knows the new list")
        (OUT / "L1_list.json").write_text(json.dumps({"scene_words": scene["words"], "after": after, "stored": stored(project)["look_for"], "agent": said and said["answer"]}, indent=1))
    finally:
        page.js("tulip.setLookFor(tulip.sceneThings().words)")
        page.pump(1.0)
        api("PUT", f"projects/{project}", {"perception": {"look_for": {"sim": {"added": [], "removed": [], "order": []}}}})
    story()


def test_L2_a_word_is_tried_on_the_cameras_picture(bench, dimos):
    page = bench
    SHOTS.mkdir(parents=True, exist_ok=True)
    story("L2")
    project = page.js("tulip.state().project")
    panel(page)
    scene = dimos.rpc("mujocosimmodule", "scene_things")
    can = next(t["look_for"][0] for t in scene["things"].values() if t["label"] == "can")
    remembered = len(dimos.rpc("objectsceneregistrationmodule", "get_detected_objects") or []) if page.js("!!tulip.mods().scene") else None
    detector = stored(project)["detector"]
    # a word of the list, with the project's own detector: found, drawn on the picture it looked at
    first = try_word(page, can)
    assert first and not first["nothing"] and first["found"][0]["word"] == can and first["detector"] == detector, first
    drawn = page.js("(() => { const c = document.getElementById('perc-cv'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let lit = 0; for (let i = 0; i < d.length; i += 4000) lit += d[i] + d[i + 1] + d[i + 2] > 30 ? 1 : 0; return {w: c.width, h: c.height, boxes: +c.dataset.boxes, lit} })()")
    assert drawn["w"] == 640 and drawn["h"] == 480 and drawn["boxes"] == len(first["found"]) and drawn["lit"] > 20, drawn
    said = page.js("({say: document.getElementById('perc-say').textContent, used: document.getElementById('perc-used').textContent, rows: [...document.querySelectorAll('#perc-found li')].map(l => l.textContent)})")
    assert said["say"].startswith(f"{len(first['found'])} × {can}") and "at 0.07" in said["used"] and "masks by yolo" in said["used"] and (" ms" in said["used"] or " s" in said["used"]), said
    assert first["found"][0]["outline"] and first["frame"] == "world" and first["found"][0]["position"] is not None, first
    # where it says the thing is, is where the simulator has it
    at = first["found"][0]["position"]
    true = next(pose for name, pose in dimos.bodies().items() if scene["things"].get(name, {}).get("label") == "can")
    assert abs(at[0] - true[0]) < 0.03 and abs(at[1] - true[1]) < 0.03, (at, true[:3])
    assert "at x " in said["rows"][0] and "confidence" in said["rows"][0]
    page.shot(SHOTS / "try-found.png")
    point(page, "#perc-cvbox", 4.0, "found, on the picture it looked at")
    point(page, "#perc-used", 3.0, "detector, threshold, masks, time")
    # a thing that is not there: said plainly
    nothing = try_word(page, "screwdriver", threshold="0.3")
    assert nothing["nothing"] and page.js("document.getElementById('perc-say').textContent") == 'Nothing found for "screwdriver".', nothing
    page.shot(SHOTS / "try-nothing.png")
    point(page, "#perc-say", 3.0, "nothing found, said plainly")
    # the same word with a higher threshold: fewer or as many; the project's setting is as it was
    strict = try_word(page, can, detector="owlv2", threshold="0.4", masks="none")
    assert strict["threshold"] == 0.4 and strict["segmenter"] == "none" and len(strict["found"]) <= len(first["found"]) and not any(f["outline"] for f in strict["found"]), strict
    # another detector DimOS ships, for this try only
    other = try_word(page, can, detector="yoloe")
    assert other["detector"] == "yoloe" and "YOLO" in page.js("document.getElementById('perc-used').textContent").upper(), other
    assert stored(project)["detector"] == detector, "a try changed the project's detector"
    # the last tries stay, newest first; an earlier one can be shown again
    tries = page.js("[...document.querySelectorAll('#perc-tries .ptry')].map(b => b.textContent)")
    assert len(tries) == 4 and "screwdriver" in tries[2] and "nothing" in tries[2], tries
    page.js("document.querySelectorAll('#perc-tries .ptry')[3].click()")
    page.pump(0.6)
    assert page.js("tulip.perception.shown().job") == first["job"] and page.js("document.getElementById('perc-say').textContent") == said["say"]
    page.shot(SHOTS / "tries.png")
    point(page, "#perc-tries", 3.5, "the last tries, to compare")
    # nothing of this reached the pick skills' memory
    if remembered is not None:
        assert len(dimos.rpc("objectsceneregistrationmodule", "get_detected_objects") or []) == remembered, "a try left objects in scene registration"
    (OUT / "L2_tries.json").write_text(json.dumps({"first": first, "nothing": nothing, "strict": strict, "other": other, "status": dimos.rpc("perceptiontester", "tester_status")}, indent=1))
    story()


def test_L3_what_do_you_see_has_two_answers(bench, dimos):
    page = bench
    SHOTS.mkdir(parents=True, exist_ok=True)
    story("L3")
    project = page.js("tulip.state().project")
    panel(page)
    listed = words(page)
    page.click("#perc-ask")
    page.pump(1.0)
    page.wait_js("!tulip.perception.busy() && document.getElementById('perc-b-by').textContent.startsWith('by ')", 240, "both answers")
    two = page.js("({a: document.getElementById('perc-a-txt').textContent, aBy: document.getElementById('perc-a-by').textContent, b: document.getElementById('perc-b-txt').textContent, bBy: document.getElementById('perc-b-by').textContent, titles: [...document.querySelectorAll('#perc-two h4')].map(h => h.textContent), offers: [...document.querySelectorAll('#perc-offers .chip')].map(c => c.textContent), who: tulip.perception.lastAsk().described && tulip.perception.lastAsk().described.who})")
    assert two["titles"] == ["The picture, described", "The list, detected"], two
    assert len(two["a"]) > 30 and two["aBy"].startswith("by ") and two["who"] in ("local", "openai"), two
    assert ("moondream" in two["aBy"]) == (two["who"] == "local") and ("OpenAI" in two["aBy"]) == (two["who"] == "openai"), two["aBy"]
    assert " × " in two["b"] and two["bBy"].startswith("by ") and "drawn on the picture" in two["b"], two
    page.shot(SHOTS / "two-answers.png")
    point(page, "#perc-a", 4.5, "what the picture shows, in free words")
    point(page, "#perc-b", 4.0, "what the detector finds of the list")
    # the description offers words for the list: one click adds one
    try:
        if two["offers"]:
            word = two["offers"][0][2:]
            page.js("document.querySelector('#perc-offers .chip').click()")
            page.wait_js(f"[...document.querySelectorAll('#perc-words .chip')].some(c => c.dataset.word === {json.dumps(word)})", 10, "the offered word in the list")
            assert word in stored(project)["look_for"]["sim"]["added"]
            point(page, "#perc-words", 3.0, "a word taken from the description")
        # the agent's answer to the same question uses both
        answer = None
        if page.js("!!tulip.mods().agent && !document.getElementById('chat').hidden") and keyring_key():
            answer = chat(page, dimos, "What do you see?")
            assert "describe_picture" in answer["calls"] and "scan_objects" in answer["calls"], answer["calls"]
            assert len(answer["answer"]) > 40, answer["answer"]
            point(page, "#chat .msg.ai >>last", 4.5, "the agent answers both ways")
        (OUT / "L3_two_answers.json").write_text(json.dumps({"two": two, "listed": listed, "agent": answer and {"calls": answer["calls"], "answer": answer["answer"]}}, indent=1))
    finally:
        page.js("tulip.setLookFor(tulip.sceneThings().words)")
        page.pump(1.0)
        api("PUT", f"projects/{project}", {"perception": {"look_for": {"sim": {"added": [], "removed": [], "order": []}}}})
    story()
