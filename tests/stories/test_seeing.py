"""P6: the detector is a project setting (a plain field of the New project form, the full choice in Project
settings), and changing it restarts the project with it. A9: asked for a thing that is not on the project's list,
the agent looks for it by the word used. The list itself is edited in the Perception panel (L1).
"""

from __future__ import annotations

import json
import time

import pytest

from conftest import in_simulation, APP, OUT, SCREENS, api, call, open_project, point, story, wait_until, top_menu
from test_slice3 import chat, keyring_key

SHOTS = SCREENS / "seeing"
DETECTORS = "[...document.querySelectorAll('{host} .dtc')].map(b => ({{id: b.dataset.detector, on: b.getAttribute('aria-checked') === 'true', name: b.querySelector('.n').firstChild.textContent, tag: (b.querySelector('.n small') || {{}}).textContent || '', what: b.querySelector('.w').textContent, cost: b.querySelector('.c').textContent}}))"


def scan_twice(dimos, prompts) -> dict:
    """Scans by DimOS's skill: one to load what was not loaded yet, then three timed ones (the quickest counts)."""
    dimos.rpc("manipulationskills", "go_home")
    time.sleep(3.0)
    dimos.rpc("objectsceneregistrationmodule", "scan_objects", prompts)
    timed = [dimos.rpc("objectsceneregistrationmodule", "scan_objects", prompts) for _ in range(3)]
    return {"ms": round(min(t["duration_ms"] for t in timed)), "all_ms": [round(t["duration_ms"]) for t in timed], "names": [o["name"] for o in timed[-1]["metadata"]["objects"]]}


def test_P6_detector_is_a_project_setting(page, dimos):
    SHOTS.mkdir(parents=True, exist_ok=True)
    offered = api("GET", "state")["detectors"]
    assert [d["id"] for d in offered if d.get("default")] == ["owlv2"]
    story("P6")
    # the New project form: the detector is a plain field, in sight, with DimOS's default chosen
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden && !tulip.launching", 120, "the home")
    page.click("#tab-new")
    page.wait_js("document.getElementById('np-det').options.length > 0", 20, "the form's detectors")
    field = page.js("(() => { const s = document.getElementById('np-det'), f = document.querySelector('#setup .hform'), r = s.getBoundingClientRect(), rf = f.getBoundingClientRect(); return {options: [...s.options].map(o => [o.value, o.textContent, o.title]), value: s.value, in_sight: r.top >= rf.top && r.bottom <= rf.bottom, folded: document.querySelectorAll('#pane-new details').length, words: document.querySelectorAll('#pane-new .words').length} })()")
    assert [o[0] for o in field["options"]] == [d["id"] for d in offered] and field["value"] == "owlv2" and field["in_sight"] and field["folded"] == 0, field
    assert "(DimOS default)" in field["options"][0][1] and all("GB" in o[2] for o in field["options"]), field
    assert field["words"] == 0, "the form still holds a list of things to look for (it is the Perception panel's)"
    page.shot(SHOTS / "new-project-detector.png")
    point(page, "#np-det", 3.5, "the detector: DimOS's default, or another")
    page.js("(() => { const s = document.getElementById('np-det'); s.value = 'moondream'; s.dispatchEvent(new Event('change')) })()")
    name = f"Seeing {int(time.time()) % 100000}"
    page.type("#pname", name)
    point(page, "#np-det", 3.0, "Moondream for this project")
    page.click("#launch")
    in_simulation(page)
    page.wait_js("tulip.ready && tulip.world() && tulip.world().shown() && tulip.mods().pick", 400, "the new project with the pick skills")
    project = next(p for p in api("GET", "projects")["projects"] if p["name"] == name)
    assert project["perception"]["detector"] == "moondream", project["perception"]
    # the list is the bench's own, asked of the run: nothing was typed
    words = dimos.rpc("mujocosimmodule", "scene_things")["words"]
    assert page.js("tulip.lookFor()") == words and len(words) >= 4
    running = dimos.rpc("objectsceneregistrationmodule", "tester_status")
    assert running["project"]["detector_backend"] == "moondream" and running["by"].startswith("Perception module · Moondream"), running["by"]
    report: dict = {"project": project["perception"], "words": words}
    slow = scan_twice(dimos, words)
    report["moondream"] = slow
    assert len(set(words) & set(slow["names"])) >= 3, slow
    # Project settings: the three detectors with what each is good for and what it costs; a change restarts the project
    top_menu(page, "pset-btn")
    page.wait_js("!document.getElementById('pset').hidden", 10, "Project settings")
    now = page.js(DETECTORS.format(host="#pset-seeing"))
    assert [d["id"] for d in now] == [d["id"] for d in offered] and [d["id"] for d in now if d["on"]] == ["moondream"], now
    assert [d["tag"] for d in now] == ["DimOS default", "", ""] and all(d["what"] and "GB" in d["cost"] for d in now), now
    assert page.js("document.querySelectorAll('#pset .words').length") == 0
    assert page.js("document.getElementById('pset-yes').disabled"), "Apply is on before anything changed"
    page.shot(SHOTS / "project-settings.png")
    point(page, "#pset .modal", 3.5, "Project settings: the detectors, with what was measured")
    page.click('#pset-seeing .dtc[data-detector="owlv2"]')
    assert page.js("!document.getElementById('pset-yes').disabled && document.getElementById('pset-note').textContent") == "The project restarts to take this."
    point(page, "#pset-yes", 2.5, "Apply and restart")
    run_before = dimos.active().get("runId")
    page.click("#pset-yes")
    wait_until(lambda: dimos.active().get("running") and dimos.active().get("runId") != run_before, 120, "the project to restart")
    page.wait_js("tulip.ready && tulip.world() && tulip.world().shown() && tulip.mods().pick && document.getElementById('setup').hidden", 400, "the project after the restart")
    stored = api("GET", f"projects/{project['id']}")["perception"]
    assert stored["detector"] == "owlv2", stored
    assert dimos.rpc("objectsceneregistrationmodule", "tester_status")["by"].startswith("Perception module · OWLv2")
    quick = scan_twice(dimos, words)
    report["owlv2"] = quick
    (OUT / "P6_seeing.json").write_text(json.dumps(report, indent=1))
    assert len(set(words) & set(quick["names"])) >= 3, quick
    # DimOS's side: the two detectors take measurably different times for the same look (2.1 s and 0.8 s measured)
    assert slow["ms"] > 1.4 * quick["ms"] and slow["ms"] > 1200, report
    story()


def looked_for(said: dict) -> list[list[str]]:
    return [e["args"]["prompts"] for e in said["entries"] if e["kind"] == "call" and e["tool"] in ("scan_objects", "detect") and (e.get("args") or {}).get("prompts")]


def test_A9_the_agent_looks_for_a_thing_that_is_not_on_the_list(page, dimos):
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    # a project that does not look for the can: the bench's own list with that one taken out
    project = api("POST", "projects", {"name": f"Looking {int(time.time()) % 100000}", "arm": "b601", "cameras": [{"type": "oak"}], "perception": {"look_for": {"sim": {"removed": ["red can"]}}}})
    assert project["perception"]["detector"] == "owlv2" and project["perception"]["look_for"]["sim"]["removed"] == ["red can"], project["perception"]
    api("POST", f"projects/{project['id']}/key", {"api_key": key})
    story("A9")
    open_project(page, dimos, project)
    page.wait_js("tulip.mods().agent && tulip.mods().pick && !document.getElementById('chat').hidden", 120, "the agent with the seeing skills")
    words = page.js("tulip.lookFor()")
    assert "red can" not in words and len(words) >= 3 and words == [w for w in dimos.rpc("mujocosimmodule", "scene_things")["words"] if w != "red can"], words
    # the suggestions come from the project's list
    chips = page.js("[...document.querySelectorAll('#sugg .chip')].map(c => c.textContent)")
    assert chips[0] == "What do you see?" and chips[1] == f"Pick up the {words[0]}" and "can" not in " ".join(chips), chips
    # asked what it sees: the look is asked for the project's list, without the can
    first = chat(page, dimos, "What do you see?")
    asked = looked_for(first)
    assert asked and all("red can" not in listed and set(words) <= set(listed) for listed in asked), asked
    point(page, "#chat .msg.ai >>last", 3.0, "the project's list has no can")
    # asked for the can by name: the look gets that word, and the can is found
    second = chat(page, dimos, "Is there a red can on the table?")
    asked_now = looked_for(second)
    (OUT / "A9_named_thing.json").write_text(json.dumps({"first": first, "second": second}, indent=1))
    assert asked_now, f"no look: {second['calls']}"
    assert any(any("can" in word.lower() for word in listed) for listed in asked_now), asked_now
    answer = second["answer"].lower()
    assert "can" in answer and not any(no in answer for no in ("no red can", "not see", "did not find", "was not found", "isn't", "is not")), second["answer"]
    point(page, "#chat .msg.ai >>last", 3.5, "asked by name, it looks for the can too")
    # the project's own list is as it was: the word was added for that look only
    assert page.js("tulip.lookFor()") == words and api("GET", f"projects/{project['id']}")["perception"]["look_for"]["sim"]["removed"] == ["red can"]
    story()
