"""The list of things to look for is never written in the code: it is made from scene data and project data.

No app is needed: the scene data is read (and replaced by another scene's), the generated notes are looked at,
and the source files are searched for the scene's words."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "server"))

bench = pytest.importorskip("tulipulation.bench")
from tulipulation import arms, prompts, seeing  # noqa: E402


def scene_words() -> list[str]:
    return [word for entry in json.loads(bench.THINGS_JSON.read_text())["things"].values() for word in entry.get("look_for", [])]


def test_no_word_of_the_scene_is_written_in_the_code():
    words = scene_words()
    assert len(words) >= 4
    sources = [*(REPO / "src" / "tulipulation").glob("*.py"), *(REPO / "server").glob("*.py"), *(REPO / "frontend").glob("*.js"), REPO / "frontend" / "index.html"]
    found = [(path.name, word) for path in sources for word in words if word.lower() in path.read_text().lower()]
    assert not found, f"the scene's words are written in code: {found}"
    assert not hasattr(seeing, "DEFAULT_PROMPTS") and "DEFAULT_PROMPTS" not in (REPO / "server" / "api.py").read_text()


def test_the_simulated_list_follows_the_scene(tmp_path, monkeypatch):
    layout = bench.layout_for("b601")
    assert seeing.look_for({}, bench.words(layout)) == scene_words()
    # another scene: other things on the table, another container
    other = {"things": {"mug": {"label": "mug", "look_for": ["white mug"], "about": "a mug"}, "tray": {"label": "tray", "look_for": ["grey tray"], "fixed": True, "about": "a tray fixed to the table"}},
             "placed": {"default": {"mug": [0.3, 0.0]}}}
    (tmp_path / "things.json").write_text(json.dumps(other))
    monkeypatch.setattr(bench, "THINGS_JSON", tmp_path / "things.json")
    assert bench.words(bench.layout_for("b601")) == ["white mug", "grey tray"]
    assert bench.labels(bench.layout_for("b601")) == {"mug": "mug"} and bench.tracked(bench.layout_for("b601")) == ["mug", "tray"]
    # the user's changes are kept across the change of scene: what they added stays, what they took out stays out
    edits = {"look_for": {"sim": {"added": ["green pen"], "removed": ["grey tray", "red can"]}}}
    assert seeing.look_for(edits, bench.words(bench.layout_for("b601"))) == ["white mug", "green pen"]
    # and the agent's notes speak of this scene, with nothing of the other one
    text = prompts.system_prompt(arms.spec("b601"), sees=True, cameras=1, look_for=seeing.look_for(edits, bench.words()), things=bench.on_the_bench())
    assert '"white mug, green pen"' in text and 'The mug is a mug: the detector knows it as "white mug".' in text and "The tray is a tray fixed to the table." in text
    assert not any(word in text for word in ("cube", "black box", "brown box"))


def test_the_user_adds_and_removes_words_and_an_old_project_is_read_as_changes():
    scene = ["blue thing", "red thing", "dark box"]
    assert seeing.look_for(None, scene) == scene
    assert seeing.look_for({"look_for": {"sim": {"added": ["Pen", "pen", "  "], "removed": ["RED thing"]}}}, scene) == ["blue thing", "dark box", "Pen"]
    assert seeing.changes(["pen", "blue thing"], scene) == {"added": ["pen"], "removed": ["red thing", "dark box"], "order": ["pen", "blue thing"]}
    assert seeing.look_for({"look_for": {"sim": seeing.changes(["pen", "blue thing"], scene)}}, scene) == ["pen", "blue thing"], "the user's order is kept"
    assert seeing.look_for({"look_for": {"sim": {"added": [], "removed": [], "order": ["dark box"]}}}, scene) == ["dark box", "blue thing", "red thing"]
    assert seeing.look_for({"look_for": {"sim": seeing.changes(["blue thing", "pen"], scene)}}, scene) == ["blue thing", "pen"]
    # a project from before the change stored one whole list
    assert seeing.look_for({"prompts": ["red thing", "screwdriver"]}, scene) == ["red thing", "screwdriver"]
    assert len(seeing.look_for({"look_for": {"sim": {"added": [f"w{i}" for i in range(40)]}}}, scene)) == seeing.MOST_WORDS


def test_on_real_hardware_the_list_starts_empty_and_never_takes_the_simulated_words():
    project = {"prompts": ["red thing"], "look_for": {"sim": {"added": ["pen"], "removed": []}}}
    assert seeing.look_for(project, None) == []
    assert seeing.look_for({"look_for": {"real": ["mug", "Mug", "tape"]}}, None) == ["mug", "tape"]
    assert seeing.changes(["mug"], None) == ["mug"]
    for stand_in in (False, True):   # the real arm, and Camera only
        text = prompts.system_prompt(arms.spec("b601", real=True), sees=False, cameras=1, picture=True, look_for=[], real=True, stand_in=stand_in)
        notes = text[text.index("# This bench"):]
        assert "no list of things to look for yet" in notes and "ask them what is on the bench" in notes
        assert not any(word.lower() in notes.lower() for word in scene_words()), "a real bench is told the simulated bench's words"
    text = prompts.system_prompt(arms.spec("b601", real=True), sees=False, cameras=1, picture=True, look_for=["mug", "tape"], real=True)
    assert 'call detect once with this whole list: "mug, tape".' in text


def test_the_agent_is_told_a_changed_list_in_words_made_from_the_list():
    assert prompts.list_note(["mug", "tape"]) == "(The project's list of things to look for is now: mug, tape. Use this list from now on, in place of any earlier one.)"
    assert "now empty" in prompts.list_note([])
    source = (REPO / "src" / "tulipulation" / "agent_chat.py").read_text()
    # the chat sends the note with the person's next message, and shows the message as it was typed
    assert "list_note(self._told)" in source and 'text.startswith("(The project\'s list of things to look for is now")' in source


def test_the_server_stores_the_users_changes_and_has_no_list_of_its_own():
    import api

    assert api.perception({})["look_for"] == {"real": []} and "prompts" not in api.perception({})
    kept = api.perception({"perception": {"detector": "owlv2", "prompts": ["a", "A", "b"]}})
    assert kept["prompts"] == ["a", "b"] and kept["look_for"] == {"real": []}, "an old project's list stays until the user changes it"
    new = api.perception({}, {"prompts": ["a"], "look_for": {"sim": {"added": [" pen "], "removed": ["x", "x"]}, "real": ["mug"]}})
    assert new["look_for"] == {"real": ["mug"], "sim": {"added": ["pen"], "removed": ["x"], "order": []}} and "prompts" not in new
    assert api.perception({})["describe_with"] == "auto"
    with pytest.raises(api.ApiError):
        api.perception({}, {"describe_with": "magic"})
