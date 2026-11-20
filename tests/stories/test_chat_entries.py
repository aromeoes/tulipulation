"""The chat module's own bookkeeping, fed with real LangChain messages as DimOS's Agent publishes them (no run, no
model, no cost): a turn's figures are the provider's, and the two answers to "What do you see?" are labelled with
who answered in that turn, taken from the tools' results and not from the agent's words."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

agent_chat = pytest.importorskip("tulipulation.agent_chat")
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402

from tulipulation import answered, turns  # noqa: E402


def chat():
    """AgentChat as it is after its start, without a DimOS run around it."""
    c = object.__new__(agent_chat.AgentChat)
    c._lock, c._entries, c._idle, c._seen_idle = threading.Lock(), [], True, False
    c._bodies, c._before_pick, c._held = {}, {}, None
    c._look_for, c._told = ["power bank", "red box"], ["power bank", "red box"]
    c._turns, c._ended, c._by = turns.Turns(), [], {"description": None, "detection": None}
    sent: list[str] = []
    object.__setattr__(c, "human_input", SimpleNamespace(publish=sent.append))
    object.__setattr__(c, "body_poses", SimpleNamespace(transport=None))
    object.__setattr__(c, "answered_by", SimpleNamespace(transport=None))
    object.__setattr__(c, "config", SimpleNamespace(objects=[], look_for=["power bank", "red box"]))
    return c, sent


def usage(n_in: int, n_out: int, cached: int = 0) -> dict:
    return {"input_tokens": n_in, "output_tokens": n_out, "total_tokens": n_in + n_out, "input_token_details": {"cache_read": cached}}


def ask_what_it_sees(c, described_by: str | None, description: str, tail: str = "") -> None:
    agent_chat.AgentChat.say(c, "What do you see?")
    c._on_message(HumanMessage(content="What do you see?"))
    c._on_message(AIMessage(content="", tool_calls=[{"id": "c1", "name": "detect", "args": {"prompts": ["power bank", "red box"]}}, {"id": "c2", "name": "describe_picture", "args": {}}], usage_metadata=usage(3412, 58, 3200)))
    c._on_message(ToolMessage(content=answered.signed("Perception module · Moondream + EdgeTAM", "Detected 2 object(s):\n  - power bank (object_id='a637')\n  - red box (object_id='ca7b')"), name="detect", tool_call_id="c1"))
    c._on_message(ToolMessage(content=answered.signed(described_by, description) + tail, name="describe_picture", tool_call_id="c2"))
    c._on_message(AIMessage(content="Picture: a power adapter and a red case on a desk.\n\nDetector: it found 1 power bank and 1 red box.", usage_metadata=usage(3790, 74, 3584)))
    c._on_idle(True)


def test_the_two_parts_carry_who_answered_and_the_turn_carries_the_providers_figures():
    c, sent = chat()
    ask_what_it_sees(c, "Moondream", "A black power adapter and a red rectangular case on a white desk.")
    assert sent == ["What do you see?"]
    said = agent_chat.AgentChat.chat_since(c, 0)
    by_kind = {(e["kind"], e.get("tool")): e for e in said["entries"]}
    detect, describe = by_kind[("result", "detect")], by_kind[("result", "describe_picture")]
    assert detect["by"] == "Perception module · Moondream + EdgeTAM" and detect["counted"] == "1 power bank, 1 red box" and detect["text"].startswith("Detected 2 object(s)")
    assert describe["by"] == "Moondream" and describe["text"] == "A black power adapter and a red rectangular case on a white desk."
    answer = [e for e in said["entries"] if e["kind"] == "ai"][-1]
    assert answer["parts"] == [
        {"kind": "description", "by": "Moondream", "text": "a power adapter and a red case on a desk."},
        {"kind": "detection", "by": "Perception module · Moondream + EdgeTAM", "text": "it found 1 power bank and 1 red box."},
    ], answer
    # the figures of the turn: the sums of what the two replies of the model reported
    assert answer["usage"] == {"in": 3790, "out": 74, "cached": 3584} and answer["turn"] == 1
    ended = said["ended"][-1]
    assert (ended["in"], ended["out"], ended["cached"], ended["model_calls"], ended["tools"]) == (3412 + 3790, 58 + 74, 3200 + 3584, 2, 2), ended
    assert said["status"]["working"] is False and said["status"]["last"] == ended and said["idle"] is True


def test_idle_before_the_last_reply_still_gives_one_whole_turn():
    c, _ = chat()
    agent_chat.AgentChat.say(c, "What do you see?")
    c._on_message(HumanMessage(content="What do you see?"))
    c._on_message(AIMessage(content="", tool_calls=[{"id": "c1", "name": "detect", "args": {"prompts": ["red box"]}}], usage_metadata=usage(3412, 58, 3200)))
    c._on_message(ToolMessage(content=answered.signed("Perception module · Moondream + EdgeTAM", "Detected 1 object(s):\n  - red box (object_id='ca7b')"), name="detect", tool_call_id="c1"))
    c._on_idle(True)      # the word overtakes the answer
    c._on_message(AIMessage(content="Detector: it found 1 red box.", usage_metadata=usage(3790, 74, 3584)))
    said = agent_chat.AgentChat.chat_since(c, 0)
    assert said["status"]["working"] is False and said["status"]["doing"] is None, said["status"]
    assert [e["n"] for e in said["ended"]] == [1] and said["ended"][0]["in"] == 3412 + 3790 and said["ended"][0]["model_calls"] == 2, said["ended"]
    assert [e for e in said["entries"] if e["kind"] == "ai"][-1]["turn"] == 1


def test_when_the_fallback_answers_the_label_is_the_fallbacks_and_its_tokens_are_counted_apart():
    c, _ = chat()
    ask_what_it_sees(c, "Moondream", "A desk.")
    ask_what_it_sees(c, "gpt-4o", "A white desk with a red case.", tail=" [tokens in=812 out=64]")
    said = agent_chat.AgentChat.chat_since(c, 0)
    answers = [e for e in said["entries"] if e["kind"] == "ai"]
    assert [a["parts"][0]["by"] for a in answers] == ["Moondream", "gpt-4o"], "the label did not follow the model that answered"
    second = [e for e in said["entries"] if e["kind"] == "result" and e["tool"] == "describe_picture"][-1]
    assert second["by"] == "gpt-4o" and second["text"] == "A white desk with a red case.", second
    assert said["ended"][-1]["tools_in"] == 812 and said["ended"][-1]["tools_out"] == 64 and said["ended"][0]["tools_in"] == 0
    assert said["status"]["session"]["turns"] == 2


def test_a_look_through_dimos_own_pick_skills_is_labelled_by_what_the_scene_registration_said():
    """In simulation the agent looks with scan_objects (DimOS's pick skills): its result is not this app's to sign.
    The scene registration says who answered each look on a stream; the chat takes it for that turn only."""
    c, _ = chat()
    c._on_answered_by("Perception module · Moondream + EdgeTAM")      # an earlier look, before this turn: not this turn's
    import time as clock

    clock.sleep(0.02)
    agent_chat.AgentChat.say(c, "What do you see?")
    c._on_message(HumanMessage(content="What do you see?"))
    c._on_message(AIMessage(content="", tool_calls=[{"id": "c1", "name": "scan_objects", "args": {"prompts": ["red can"]}}, {"id": "c2", "name": "describe_picture", "args": {}}], usage_metadata=usage(100, 10)))
    c._on_message(ToolMessage(content=answered.signed("gpt-4o", "A bench."), name="describe_picture", tool_call_id="c2"))
    early = [e for e in agent_chat.AgentChat.chat_since(c, 0)["entries"] if e["kind"] == "result"]
    assert c._by["detection"] is None and len(early) == 1
    c._on_answered_by("Perception module · OWLv2 + YOLOE")            # the scan ran
    c._on_message(ToolMessage(content="Detected 1 object(s): red can", name="scan_objects", tool_call_id="c1"))
    c._on_message(AIMessage(content="Picture: a bench.\nDetector: 1 red can.", usage_metadata=usage(120, 12)))
    c._on_idle(True)
    said = agent_chat.AgentChat.chat_since(c, 0)["entries"]
    scan = next(e for e in said if e["kind"] == "result" and e["tool"] == "scan_objects")
    assert scan["by"] == "Perception module · OWLv2 + YOLOE" and scan["kind_of"] == "detection", scan
    assert [(p["kind"], p["by"]) for p in said[-1]["parts"]] == [("description", "gpt-4o"), ("detection", "Perception module · OWLv2 + YOLOE")], said[-1]
    # a failed scan is not labelled
    agent_chat.AgentChat.say(c, "Again?")
    c._on_message(ToolMessage(content="Error running tool 'scan_objects': timeout", name="scan_objects", tool_call_id="c9"))
    assert "by" not in agent_chat.AgentChat.chat_since(c, 0)["entries"][-1]


def test_no_description_in_the_turn_leaves_that_part_without_a_name():
    c, _ = chat()
    ask_what_it_sees(c, "Moondream", "A desk.")
    # the next turn: describe_picture has no answer; the name of the turn before is not carried over
    ask_what_it_sees(c, None, "No description: Neither can answer: the local model cannot run here and this project has no API key.")
    answer = [e for e in agent_chat.AgentChat.chat_since(c, 0)["entries"] if e["kind"] == "ai"][-1]
    assert answer["parts"][0]["by"] is None and answer["parts"][1]["by"] == "Perception module · Moondream + EdgeTAM", answer["parts"]


def test_the_prompt_tells_the_agent_to_mark_the_parts_and_name_no_model():
    from tulipulation import prompts

    assert '"Picture:"' in prompts.TWO_ANSWERS and '"Detector:"' in prompts.TWO_ANSWERS and "Never write the name of a model yourself" in " ".join(prompts.TWO_ANSWERS.split())
    for name in ("Moondream", "OWL", "YOLO", "EdgeTAM", "gpt-"):
        assert name not in prompts.TWO_ANSWERS, f"the prompt names a model: {name}"
