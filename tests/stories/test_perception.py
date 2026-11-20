"""L1 to L3: the Perception panel. The list of things to look for is the project's and changes while it runs; each
thing is a row that is tried in place on the camera's picture; what the camera shows and what the detector finds
stand each under who answered. On the simulated bench: the tries are made by DimOS's scene registration itself, on
the project's own models (nothing here touches the pick skills' memory)."""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import OUT, SCREENS, api, point, story, wait_until
from test_slice3 import chat, keyring_key

SHOTS = SCREENS / "perception"
SCENE = "objectsceneregistrationmodule"


def words(page) -> list[str]:
    return page.js("[...document.querySelectorAll('#perc-list .prw')].map(r => r.dataset.word)")


def stored(project_id: str) -> dict:
    return api("GET", f"projects/{project_id}")["perception"]


def panel(page) -> None:
    """The Perception panel open and in view."""
    page.wait_js("tulip.ready && !!tulip.sceneThings() && !!tulip.mods().tester && !!document.querySelector('#dock .panel[data-id=\"perception\"]')", 60, "the Perception panel with the bench's things")
    page.js("document.querySelector('#dock .panel[data-id=\"perception\"]').scrollIntoView()")


def done(page, seconds: float = 180) -> None:
    page.wait_js("!tulip.perception.busy()", seconds, "the look to finish")
    page.pump(0.4)


def row(page, word: str) -> dict | None:
    return page.js(f"(() => {{ const r = document.querySelector('#perc-list .prw[data-word={json.dumps(word)}]'); return r ? {{state: r.dataset.state, says: r.querySelector('.pres').textContent}} : null }})()")


def field_try(page, word: str) -> dict:
    """A word typed into the one field and tried (Enter): what the loose result row says."""
    page.type("#perc-word", word)
    page.js("document.getElementById('perc-try').requestSubmit()")
    done(page)
    return page.js("({shown: !document.getElementById('perc-loose').hidden, text: document.getElementById('perc-loose').textContent, keep: !!document.getElementById('perc-keep')})")


def restore(page, project: str) -> None:
    page.js("tulip.setLookFor(tulip.sceneThings().words)")
    page.pump(1.0)
    api("PUT", f"projects/{project}", {"perception": {"look_for": {"sim": {"added": [], "removed": [], "order": []}}}})


def test_L1_the_list_is_the_projects_and_changes_while_it_runs(bench, dimos):
    page = bench
    SHOTS.mkdir(parents=True, exist_ok=True)
    story("L1")
    project = page.js("tulip.state().project")
    panel(page)
    scene = dimos.rpc("mujocosimmodule", "scene_things")
    run = dimos.active()["runId"]
    # in simulation the list is what is on the bench (asked of the run), with this project's changes: none yet
    restore(page, project)
    assert words(page) == scene["words"] and len(scene["words"]) >= 4, (words(page), scene["words"])
    assert all(row(page, w)["says"] == "not tried yet" for w in scene["words"])
    page.shot(SHOTS / "list.png")
    point(page, "#perc-list", 3.5, "one row for each thing on the bench")
    try:
        # a new thing: typed into the one field it is tried at once, and kept with Add to list
        loose = field_try(page, "green pen")
        assert loose["shown"] and loose["keep"] and "green pen" in loose["text"], loose
        point(page, "#perc-loose", 3.0, "tried first: it is not on the bench")
        page.click("#perc-keep")
        page.wait_js("tulip.lookFor().includes('green pen')", 10, "the new word")
        assert words(page) == [*scene["words"], "green pen"]
        wait_until(lambda: stored(project)["look_for"]["sim"]["added"] == ["green pen"], 8, "the list to be saved as the project's data")
        assert stored(project)["look_for"]["sim"]["removed"] == []
        told = dimos.rpc("agentchat", "look_for") if page.js("!!tulip.mods().agent") else None
        if told is not None:
            assert told["look_for"] == [*scene["words"], "green pen"] and told["agent_knows"] is False, told
        point(page, '#perc-list .prw[data-word="green pen"]', 2.5, "a thing added: nothing restarts")
        # take one of the bench's own out, and put it back
        gone = scene["words"][2]
        page.click(f'#perc-list .prw[data-word="{gone}"] [data-act="remove"]')
        page.wait_js(f"!tulip.lookFor().includes({json.dumps(gone)})", 10, "the word to go")
        wait_until(lambda: stored(project)["look_for"]["sim"]["removed"] == [gone], 8, "the removal to be saved")
        back = page.js("document.getElementById('perc-back').hidden ? '' : document.getElementById('perc-back').textContent")
        assert gone in back and back.startswith("Put back"), back
        page.click("#perc-back")
        page.wait_js(f"tulip.lookFor().includes({json.dumps(gone)})", 10, "the word back")
        wait_until(lambda: stored(project)["look_for"]["sim"]["removed"] == [], 8, "the return to be saved")
        # reorder with the keyboard: the new word one place earlier
        before = words(page)
        page.js("document.querySelector('#perc-list .prw[data-word=\"green pen\"]').focus()")
        page.key("keyDown", "ArrowUp")
        page.key("keyUp", "ArrowUp")
        page.wait_js(f"JSON.stringify([...document.querySelectorAll('#perc-list .prw')].map(r => r.dataset.word)) !== {json.dumps(json.dumps(before, separators=(',', ':')))}", 10, "the new order")
        after = words(page)
        assert after.index("green pen") == before.index("green pen") - 1 and sorted(after) == sorted(before), (before, after)
        wait_until(lambda: stored(project)["look_for"]["sim"]["order"] == after, 8, "the order to be saved")
        # all of that without a restart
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
        restore(page, project)
    story()


def test_L2_each_thing_is_tried_in_place_on_the_cameras_picture(bench, dimos):
    page = bench
    SHOTS.mkdir(parents=True, exist_ok=True)
    story("L2")
    project = page.js("tulip.state().project")
    panel(page)
    restore(page, project)
    dimos.rpc("manipulationskills", "go_home")     # from the home pose the camera sees the whole bench
    wait_until(lambda: dimos.rpc("manipulationmodule", "door_status")["state"] not in ("EXECUTING", "PLANNING"), 60, "the arm at home")
    page.pump(2.0)
    scene = dimos.rpc("mujocosimmodule", "scene_things")
    status = dimos.rpc(SCENE, "tester_status")
    try:
        # every row is tried in place with the project's own detector, and says on the row what came of it
        page.click("#perc-all")
        done(page, 240)
        rows = {w: row(page, w) for w in scene["words"]}
        missing = {w: r for w, r in rows.items() if r["state"] != "found"}
        assert not missing, f"from the home pose the project's detector did not find: {missing}"
        shown = page.js("(() => { const r = tulip.perception.shown(); return {by: r.by, detector: r.detector, found: r.found.map(f => ({word: f.word, confidence: f.confidence, position: f.position, outline: !!f.outline})), label: (document.querySelector('#perc-by .byl') || {}).textContent, shared: r.shared} })()")
        assert shown["by"] == status["by"] == shown["label"] and shown["detector"] == status["project"]["detector_backend"], (shown, status["by"])
        assert shown["shared"]["detector"] == "project", "the try loaded a second copy of the project's detector"
        # in simulation the camera's place is known: every found thing has a place on the bench, near where it is
        bodies = dimos.bodies()
        placed = [f for f in shown["found"] if f["position"]]
        assert len(placed) >= len(scene["words"]) - 1, shown["found"]
        nearest = [min(math.dist(f["position"][:2], b[:2]) for b in bodies.values()) for f in placed]
        # (the bin is 30 cm wide and partly out of the picture from the home pose: what is seen of it has its middle
        # further from the bin's own middle than a small thing's can be)
        assert sorted(nearest)[-2] < 0.08 and max(nearest) < 0.22, f"found things are {[round(v, 3) for v in nearest]} m from the nearest thing on the bench"
        point(page, "#perc-list", 3.5, "each thing tried in place: found, with its score")
        point(page, "#perc-cvbox", 3.0, "what the detector took them for, on the camera's picture")
        page.shot(SHOTS / "rows-tried.png")
        # one row alone, and a thing that is not there
        page.click(f'#perc-list .prw[data-word="{scene["words"][0]}"] [data-act="try"]')
        done(page)
        assert row(page, scene["words"][0])["state"] == "found"
        loose = field_try(page, "banana")
        assert loose["shown"] and "banana" in loose["text"] and page.js("tulip.perception.shown().nothing") is True, loose
        point(page, "#perc-loose", 3.0, "a thing that is not there: nothing found")
        assert "banana" not in page.js("tulip.lookFor()"), "a tried word joined the list by itself"
        # another detector for the next tries only (Details): the project's own setting stays
        setting = stored(project).get("detector")
        other = "moondream" if status["project"]["detector_backend"] != "moondream" else "owlv2"
        page.js("document.getElementById('perc-details').open = true")
        page.js(f"(() => {{ const s = document.getElementById('perc-det'); s.value = {json.dumps(other)}; s.dispatchEvent(new Event('change')) }})()")
        page.click(f'#perc-list .prw[data-word="{scene["words"][0]}"] [data-act="try"]')
        done(page, 300)
        once = page.js("(() => { const r = tulip.perception.shown(); return {error: r.error || null, instead: r.instead || null, detector: r.detector, by: r.by, found: (r.found || []).length} })()")
        if once["error"]:
            # an extra model that does not fit beside the project's is said plainly, with the way out
            assert "GPU memory" in once["error"] and once["instead"] == "project" and page.js("!document.getElementById('perc-instead').hidden"), once
        else:
            assert once["detector"] == other and once["by"] != status["by"], once
        assert stored(project).get("detector") == setting and dimos.rpc(SCENE, "tester_status")["project"]["detector_backend"] == status["project"]["detector_backend"]
        point(page, "#perc-details", 3.0, "another detector for one try; the project keeps its own")
        (OUT / "L2_tries.json").write_text(json.dumps({"by": shown["by"], "rows": rows, "found": shown["found"], "nearest_m": nearest, "other_detector": once, "gpu": dimos.rpc(SCENE, "tester_status")["gpu"]}, indent=1))
    finally:
        page.js("(() => { const s = document.getElementById('perc-det'); s.value = ''; s.dispatchEvent(new Event('change')); document.getElementById('perc-details').open = false })()")
        restore(page, project)
    story()


def test_L3_what_the_camera_shows_and_what_the_detector_finds_each_under_who_answered(bench, dimos):
    page = bench
    SHOTS.mkdir(parents=True, exist_ok=True)
    story("L3")
    project = page.js("tulip.state().project")
    panel(page)
    restore(page, project)
    status = dimos.rpc(SCENE, "tester_status")
    try:
        # the description: free words about the picture, under the model that wrote them, and words offered for the list
        page.click("#perc-describe")
        page.wait_js("!tulip.perception.busy() && !!tulip.perception.described()", 240, "the description")
        said = page.js("({r: tulip.perception.described(), label: (document.querySelector('#perc-desc-lab .byl') || {}).textContent, text: document.getElementById('perc-desc-txt').textContent, offers: [...document.querySelectorAll('#perc-offers .chip')].map(c => c.textContent), by_line: document.getElementById('perc-desc-by').textContent})")
        if said["r"].get("error"):
            # neither the local model nor a key: said plainly (a project without a key on a full GPU)
            assert said["r"]["who"] is None and ("no API key" in said["r"]["error"] or "cannot run" in said["r"]["error"]), said["r"]
        else:
            assert said["label"] == said["r"]["by"] and said["r"]["model"] and len(said["text"]) > 20, said
            assert said["r"]["who"] in ("local", "openai") and said["r"]["how"] in said["by_line"], said
            point(page, "#perc-desc", 4.0, "what the camera shows, in free words, under the model that wrote them")
        # the detection: the list tried, under the perception module and its models
        page.click("#perc-all")
        done(page, 240)
        shown = page.js("(() => { const r = tulip.perception.shown(); return {by: r.by, label: (document.querySelector('#perc-by .byl') || {}).textContent, found: r.found.map(f => f.word), say: document.getElementById('perc-say').textContent} })()")
        assert shown["label"] == shown["by"] == status["by"] and shown["by"].startswith("Perception module · "), (shown, status["by"])
        assert shown["found"], shown
        if not said["r"].get("error"):
            assert said["label"] != shown["label"], "the two answers carry the same name"
        point(page, "#perc-by", 3.5, "what the detector found, under the perception module and its models")
        page.shot(SHOTS / "two-answers.png")
        (OUT / "L3_two_answers.json").write_text(json.dumps({"description": {k: said["r"].get(k) for k in ("by", "model", "how", "who", "why", "answer", "error", "describe_ms")}, "offers": said["offers"], "detection": shown, "gpu": dimos.rpc(SCENE, "tester_status")["gpu"]}, indent=1))
    finally:
        restore(page, project)
    story()
