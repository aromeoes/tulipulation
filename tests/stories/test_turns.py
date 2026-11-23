"""The chat's status line shows the provider's own figures (src/tulipulation/turns.py): the numbers for a turn equal
what the model's replies reported, nothing is estimated, and what cannot be known is said to be unknown. Checked
with recorded replies of the shape LangChain gives (OpenAI chat completions): it costs nothing."""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tulipulation import turns  # noqa: E402

# Three replies of one turn as an OpenAI model reports them through LangChain: the tool calls, the tool calls again,
# the answer. (Shape recorded from langchain-openai: usage_metadata with input_token_details.)
FIRST = SimpleNamespace(usage_metadata={"input_tokens": 3412, "output_tokens": 58, "total_tokens": 3470, "input_token_details": {"audio": 0, "cache_read": 3200}, "output_token_details": {"reasoning": 0}}, response_metadata={})
SECOND = SimpleNamespace(usage_metadata={"input_tokens": 3688, "output_tokens": 21, "total_tokens": 3709, "input_token_details": {"cache_read": 3328}}, response_metadata={})
ANSWER = SimpleNamespace(usage_metadata={"input_tokens": 3790, "output_tokens": 74, "total_tokens": 3864, "input_token_details": {"cache_read": 3584}}, response_metadata={})
OLDER = SimpleNamespace(usage_metadata=None, response_metadata={"token_usage": {"prompt_tokens": 1200, "completion_tokens": 30, "total_tokens": 1230, "prompt_tokens_details": {"cached_tokens": 1024}}})
SILENT = SimpleNamespace(usage_metadata=None, response_metadata={"model_name": "some-local-model"})


def test_the_figures_of_a_turn_are_what_the_provider_reported():
    t = turns.Turns()
    assert t.state(100.0) == {"working": False, "doing": None, "turn": None, "last": None, "session": {"in": 0, "out": 0, "cached": 0, "model_calls": 0, "unknown_calls": 0, "tools": 0, "tools_in": 0, "tools_out": 0, "turns": 0}}
    t.human(100.0)
    thinking = t.state(102.5)
    assert thinking["working"] and thinking["doing"] == {"what": "thinking", "tool": None, "for_s": 2.5, "more": 0, "tools": []} and thinking["turn"]["seconds"] == 2.5
    # the model asks for two tools in one step
    kept = t.reply(103.0, turns.usage_of(FIRST), [("c1", "detect"), ("c2", "describe_picture")])
    assert kept == {"usage": {"in": 3412, "out": 58, "cached": 3200}, "turn": 1}
    on_tools = t.state(104.0)
    assert on_tools["doing"]["what"] == "tool" and on_tools["doing"]["tool"] == "detect" and on_tools["doing"]["for_s"] == 1.0 and on_tools["doing"]["more"] == 1
    assert on_tools["turn"]["in"] == 3412 and on_tools["turn"]["out"] == 58, "the tokens so far are shown while it works"
    t.tool_result(104.2, "c1", "detect", "Detected 2 object(s)", False)
    assert t.state(104.5)["doing"]["tool"] == "describe_picture" and t.state(104.5)["doing"]["more"] == 0
    t.tool_result(105.0, "c2", "describe_picture", "A desk.", False)
    assert t.state(105.2)["doing"]["what"] == "thinking"
    t.reply(105.6, turns.usage_of(SECOND), [("c3", "seen_things")])
    t.tool_result(105.7, "c3", "seen_things", "In the picture: 1 red box.", False)
    t.reply(106.4, turns.usage_of(ANSWER), [])
    summary = t.idle(106.5, True)
    # exactly the sums of what the three replies reported
    assert summary == {"n": 1, "seconds": 6.5, "in": 3412 + 3688 + 3790, "out": 58 + 21 + 74, "cached": 3200 + 3328 + 3584, "model_calls": 3, "unknown_calls": 0, "tools": 3, "failed_tools": 0, "tools_in": 0, "tools_out": 0}
    after = t.state(200.0)
    assert not after["working"] and after["doing"] is None and after["last"] == summary and after["turn"] is None, "the finished turn stays as a summary"
    assert after["session"]["in"] == summary["in"] and after["session"]["turns"] == 1 and after["session"]["model_calls"] == 3


def test_the_idle_word_overtaking_the_last_reply_does_not_start_a_turn_of_its_own():
    """DimOS's Agent says "idle" on one stream and its replies on another. Seen live (2026-11-20): idle came first, the
    last reply after it, and the line under the chat said "Thinking" for ever with a turn nobody had asked for."""
    t = turns.Turns()
    t.human(100.0)
    t.reply(101.0, turns.usage_of(FIRST), [("c1", "detect")])
    t.tool_result(102.0, "c1", "detect", "Detected 1 object(s)", False)
    early = t.idle(102.4, True)                       # the word, before the answer
    assert early is not None and early["model_calls"] == 1 and t.state(102.5)["working"] is False
    kept = t.reply(102.6, turns.usage_of(ANSWER), [])   # the answer, a moment later
    assert kept["turn"] == 1 and t.count == 1, "the late reply opened a turn of its own"
    whole = t.idle(102.6, True)
    assert whole == {"n": 1, "seconds": 2.6, "in": 3412 + 3790, "out": 58 + 74, "cached": 3200 + 3584, "model_calls": 2, "unknown_calls": 0, "tools": 1, "failed_tools": 0, "tools_in": 0, "tools_out": 0}
    after = t.state(110.0)
    assert after["working"] is False and after["last"] == whole and after["session"]["turns"] == 1 and after["session"]["in"] == 3412 + 3790, after
    # a reply long after a turn, unasked, is a turn of its own as before
    t.reply(200.0, turns.usage_of(SECOND), [])
    assert t.turn["n"] == 2


def test_older_replies_and_replies_without_counts():
    assert turns.usage_of(OLDER) == {"in": 1200, "out": 30, "cached": 1024}
    assert turns.usage_of(SILENT) is None and turns.usage_of(SimpleNamespace()) is None
    t = turns.Turns()
    t.human(10.0)
    t.reply(11.0, turns.usage_of(OLDER), [])
    t.reply(12.0, turns.usage_of(SILENT), [])     # a reply that says nothing about tokens: not guessed
    summary = t.idle(12.5, True)
    assert summary["in"] == 1200 and summary["out"] == 30 and summary["model_calls"] == 2 and summary["unknown_calls"] == 1, summary


def test_a_model_called_inside_a_tool_is_counted_only_when_the_tool_reports_it():
    t = turns.Turns()
    t.human(0.0)
    t.reply(1.0, turns.usage_of(FIRST), [("c1", "describe_picture")])
    t.tool_result(4.0, "c1", "describe_picture", "A desk with a red box. [tokens in=812 out=64]", False)
    t.reply(5.0, turns.usage_of(ANSWER), [])
    summary = t.idle(5.1, True)
    assert summary["tools_in"] == 812 and summary["tools_out"] == 64 and summary["in"] == 3412 + 3790, summary
    assert t.state(9.0)["session"]["tools_in"] == 812


def test_the_arm_a_failed_tool_a_second_message_and_a_restart():
    t = turns.Turns()
    t.human(0.0)
    t.reply(1.0, turns.usage_of(FIRST), [("c1", "pick_object")])
    assert t.state(3.0)["doing"] == {"what": "arm", "tool": "pick_object", "for_s": 2.0, "more": 0, "tools": ["pick_object"]}
    t.tool_result(9.0, "c1", "pick_object", "Error running tool 'pick_object': aborted", True)      # E-STOP during the turn
    t.reply(10.0, turns.usage_of(ANSWER), [])
    first = t.idle(10.2, True)
    assert first["failed_tools"] == 1 and first["tools"] == 1
    # a tool that never answers, and the person writes again: the stuck turn is closed where it was
    t.human(20.0)
    t.reply(21.0, turns.usage_of(FIRST), [("c2", "detect")])
    assert t.state(80.0)["doing"]["for_s"] == 59.0
    t.human(81.0)
    assert t.last["n"] == 2 and t.last["ended"] == 81.0 and t.turn["n"] == 3 and t.state(81.5)["doing"]["what"] == "thinking"
    assert t.session["turns"] == 2
    # idle reported before anything happened (the start of a run) ends nothing
    fresh = turns.Turns()
    assert fresh.idle(1.0, True) is None and fresh.state(2.0)["working"] is False
    # a result that names its tool but not its call
    t.reply(82.0, None, [(None, "go_home")])
    t.tool_result(83.0, None, "go_home", "done", False)
    assert t.state(83.5)["doing"]["what"] == "thinking"


def test_a_box_seen_from_above_is_not_a_mark_in_the_camera_frame():
    """The camera's own frame knows no table: the depth of a box's top seen from above is that of a tag. Only size and
    nearness leave a detection out there; flat is told in the world frame, above the table."""
    from tulipulation.scene_facts import doubt

    assert doubt([6.0, 9.0, 0.4], [0.05, 0.02, 0.45], "camera") is None                 # the red box, from above
    assert doubt([40.0, 30.0, 2.0], [0.0, 0.0, 0.5], "camera").startswith("too large")
    assert doubt([5.0, 5.0, 3.0], [0.0, 0.0, 0.1], "camera").startswith("right in front")
    assert doubt([4.0, 4.0, 0.2], [0.4, 0.0, 0.005], "world").startswith("flat")         # a tag on the table
    assert doubt([6.0, 9.0, 5.0], [0.4, 0.0, 0.025], "world") is None
