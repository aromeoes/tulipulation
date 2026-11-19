"""P6: the detector and the list of things to look for are project settings (in the New project form's Advanced
section and in Project settings), and changing them restarts the project with them. A9: asked for a thing that is
not on the project's list, the agent looks for it by the word used.
"""

from __future__ import annotations

import json
import time

import pytest

from conftest import in_simulation, APP, OUT, SCREENS, api, call, open_project, point, story, wait_until
from test_slice3 import chat, keyring_key

SHOTS = SCREENS / "seeing"
DETECTORS = "[...document.querySelectorAll('{host} .dtc')].map(b => ({{id: b.dataset.detector, on: b.getAttribute('aria-checked') === 'true', name: b.querySelector('.n').firstChild.textContent, tag: (b.querySelector('.n small') || {{}}).textContent || '', what: b.querySelector('.w').textContent, cost: b.querySelector('.c').textContent}}))"
WORDS = "[...document.querySelectorAll('{host} .words .chip')].map(c => c.firstChild.textContent)"


def add_word(page, host: str, word: str) -> None:
    page.click(f"{host} .words input")
    page.type(f"{host} .words input", word)
    page.key("keyDown", "Enter")
    page.key("keyUp", "Enter")
    page.pump(0.3)


def remove_word(page, host: str, word: str) -> None:
    page.click(f'{host} .words .chip button[aria-label="Remove {word}"]')
    page.pump(0.3)


def scan_twice(dimos, prompts) -> dict:
    """Scans by DimOS's skill: one to load what was not loaded yet, then three timed ones (the quickest counts)."""
    dimos.rpc("manipulationskills", "go_home")
    time.sleep(3.0)
    dimos.rpc("pickandplacemodule", "scan_objects", prompts)
    timed = [dimos.rpc("pickandplacemodule", "scan_objects", prompts) for _ in range(3)]
    return {"ms": round(min(t["duration_ms"] for t in timed)), "all_ms": [round(t["duration_ms"]) for t in timed], "names": [o["name"] for o in timed[-1]["metadata"]["objects"]]}


def test_P6_detector_and_things_to_look_for_are_project_settings(page, dimos):
    SHOTS.mkdir(parents=True, exist_ok=True)
    offered = api("GET", "state")["detectors"]
    assert [d["id"] for d in offered if d.get("default")] == ["owlv2"]
    story("P6")
    # the New project form: collapsed "Advanced", with DimOS's detectors and the list of things to look for
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden && !tulip.launching", 120, "the project dialog")
    page.click("#tab-new")
    page.wait_js("document.querySelectorAll('#np-seeing .dtc').length > 0", 20, "the form's detectors")
    assert page.js("!document.getElementById('np-adv').open"), "Advanced is open before it was asked for"
    page.click("#np-adv > summary")
    page.pump(0.4)
    shown = page.js(DETECTORS.format(host="#np-seeing"))
    assert [d["id"] for d in shown] == [d["id"] for d in offered] and [d["id"] for d in shown if d["on"]] == ["owlv2"], shown
    assert [d["tag"] for d in shown] == ["DimOS default", "", ""] and all(d["what"] and "GB" in d["cost"] for d in shown), shown
    assert "does not fit together with Watch" in next(d["cost"] for d in shown if d["id"] == "moondream")
    assert page.js(WORDS.format(host="#np-seeing")) == ["blue cube", "brown box", "red can", "black box"]
    page.shot(SHOTS / "new-project-advanced.png")
    point(page, "#np-adv", 3.5, "Advanced: the detector and what it looks for")
    page.click('#np-seeing .dtc[data-detector="moondream"]')
    remove_word(page, "#np-seeing", "black box")
    add_word(page, "#np-seeing", "pen")
    assert page.js(WORDS.format(host="#np-seeing")) == ["blue cube", "brown box", "red can", "pen"]
    name = f"Seeing {int(time.time()) % 100000}"
    page.type("#pname", name)
    point(page, "#np-seeing", 3.0, "Moondream, and a pen on the list")
    page.click("#launch")
    in_simulation(page)
    page.wait_js("tulip.ready && tulip.world() && tulip.world().shown() && tulip.mods().pick", 400, "the new project with the pick skills")
    project = next(p for p in api("GET", "projects")["projects"] if p["name"] == name)
    assert project["perception"]["detector"] == "moondream" and project["perception"]["prompts"] == ["blue cube", "brown box", "red can", "pen"], project["perception"]
    report: dict = {"project": project["perception"]}
    slow = scan_twice(dimos, project["perception"]["prompts"])
    report["moondream"] = slow
    assert {"blue cube", "brown box", "red can"} <= set(slow["names"]) and "pen" not in slow["names"], slow
    # Project settings: what the project has, and a change restarts it like a mount change
    page.click("#pset-btn")
    page.wait_js("!document.getElementById('pset').hidden", 10, "Project settings")
    now = page.js(DETECTORS.format(host="#pset-seeing"))
    assert [d["id"] for d in now if d["on"]] == ["moondream"] and page.js(WORDS.format(host="#pset-seeing")) == project["perception"]["prompts"]
    assert page.js("document.getElementById('pset-yes').disabled"), "Apply is on before anything changed"
    page.shot(SHOTS / "project-settings.png")
    point(page, "#pset .modal", 3.5, "Project settings: the same two things")
    page.click('#pset-seeing .dtc[data-detector="owlv2"]')
    remove_word(page, "#pset-seeing", "pen")
    add_word(page, "#pset-seeing", "black box")
    assert page.js("!document.getElementById('pset-yes').disabled && document.getElementById('pset-note').textContent") == "The project restarts to take this."
    point(page, "#pset-yes", 2.5, "Apply and restart")
    run_before = dimos.active().get("runId")
    page.click("#pset-yes")
    wait_until(lambda: dimos.active().get("running") and dimos.active().get("runId") != run_before, 120, "the project to restart")
    page.wait_js("tulip.ready && tulip.world() && tulip.world().shown() && tulip.mods().pick && document.getElementById('setup').hidden", 400, "the project after the restart")
    stored = api("GET", f"projects/{project['id']}")["perception"]
    assert stored["detector"] == "owlv2" and stored["prompts"] == ["blue cube", "brown box", "red can", "black box"], stored
    quick = scan_twice(dimos, stored["prompts"])
    report["owlv2"] = quick
    (OUT / "P6_seeing.json").write_text(json.dumps(report, indent=1))
    assert {"blue cube", "brown box", "red can", "black box"} <= set(quick["names"]), quick
    # DimOS's side: the two detectors take measurably different times for the same look (2.1 s and 0.8 s measured)
    assert slow["ms"] > 1.4 * quick["ms"] and slow["ms"] > 1200, report
    story()


def test_A9_the_agent_looks_for_a_thing_that_is_not_on_the_list(page, dimos):
    key = keyring_key()
    if not key:
        pytest.skip("no OpenAI key in the keyring (it may be locked)")
    # a project that does not look for the can
    project = api("POST", "projects", {"name": f"Looking {int(time.time()) % 100000}", "arm": "b601", "cameras": [{"type": "oak"}], "perception": {"prompts": ["blue cube", "brown box", "black box"]}})
    assert project["perception"] == {"detector": "owlv2", "prompts": ["blue cube", "brown box", "black box"]}
    api("POST", f"projects/{project['id']}/key", {"api_key": key})
    story("A9")
    open_project(page, dimos, project)
    page.wait_js("tulip.mods().agent && tulip.mods().pick && !document.getElementById('chat').hidden", 120, "the agent with the seeing skills")
    # the suggestions come from the project's list
    chips = page.js("[...document.querySelectorAll('#sugg .chip')].map(c => c.textContent)")
    assert chips == ["What do you see?", "Pick up the blue cube", "Put it in the bin"], chips
    # asked what it sees: the scan is asked for the project's list, without the can
    first = chat(page, dimos, "What do you see?")
    asked = [e["args"]["prompts"] for e in first["entries"] if e["kind"] == "call" and e["tool"] == "scan_objects"]
    assert asked and all("red can" not in words and {"blue cube", "brown box", "black box"} <= set(words) for words in asked), asked
    point(page, "#chat .msg.ai >>last", 3.0, "the project's list has no can")
    # asked for the can by name: the scan gets the list plus that word, and the can is found
    second = chat(page, dimos, "Is there a red can on the table?")
    asked_now = [e["args"]["prompts"] for e in second["entries"] if e["kind"] == "call" and e["tool"] == "scan_objects"]
    (OUT / "A9_named_thing.json").write_text(json.dumps({"first": first, "second": second}, indent=1))
    assert asked_now, f"no scan: {second['calls']}"
    assert any(any("can" in word.lower() for word in words) and {"blue cube", "brown box", "black box"} <= set(words) for words in asked_now), asked_now
    answer = second["answer"].lower()
    assert "can" in answer and not any(no in answer for no in ("no red can", "not see", "did not find", "was not found", "isn't", "is not")), second["answer"]
    point(page, "#chat .msg.ai >>last", 3.5, "asked by name, it looks for the can too")
    # the project's own list is as it was: the word was added for that look only
    assert api("GET", f"projects/{project['id']}")["perception"]["prompts"] == ["blue cube", "brown box", "black box"]
    story()
