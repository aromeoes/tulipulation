"""What the agent is doing, for how long, and what it cost in tokens: the chat's status line.

A turn is everything between one message of the person and the agent going idle again. The figures are the
provider's own: every reply of the model that DimOS's Agent publishes is a LangChain AIMessage, and the provider's
count of that one call rides on it (`usage_metadata`: input_tokens, output_tokens, and how many input tokens were
read from its cache; or, on older replies, `response_metadata["token_usage"]`). Nothing is estimated: a reply
without those numbers is counted as a model call whose tokens are not known, and said so.

What the numbers include: every call the Agent itself made in the turn, with its whole prompt each time (the
system notes, the conversation so far, the tool results fed back) and what the model wrote (text and tool calls).
What they do not include: models that a tool calls by itself. The one such tool of this app, describe_picture
answered through the OpenAI key, reports its own count in its answer (`[tokens in=… out=…]`) and is added as
"inside tools"; the local Moondream and the detectors use no tokens; DimOS's watch memory (TemporalMemory) is not
seen from here and not counted.

Plain Python: no DimOS and no LangChain import, so it is checked with recorded replies.
"""

from __future__ import annotations

import re
import time
from typing import Any

#: Tools that move the arm: while one runs the agent is waiting for the arm, not for a model.
MOVES = ("go_home", "go_init", "move_to_joints", "move_to_pose", "go_to_saved_pose", "pick_object", "place_at", "place_into", "open_gripper", "close_gripper", "set_gripper")
#: What a tool that called a model itself says about that call, at the end of its answer.
TOOL_TOKENS = re.compile(r"\[tokens in=(\d+) out=(\d+)\]")
#: DimOS's Agent says "idle" on one stream and its replies on another: the word can overtake the last reply. A reply
#: that comes this soon (s) after a turn ended, with no message of the person in between, is that turn's.
LATE_S = 5.0


def usage_of(message: Any) -> dict[str, int] | None:
    """The provider's token counts on one reply of the model, or None when the reply carries none.

    {"in": prompt tokens, "out": completion tokens, "cached": prompt tokens the provider read from its cache}."""
    usage = getattr(message, "usage_metadata", None)
    if isinstance(usage, dict) and ("input_tokens" in usage or "output_tokens" in usage):
        details = usage.get("input_token_details") or {}
        return {"in": int(usage.get("input_tokens") or 0), "out": int(usage.get("output_tokens") or 0), "cached": int(details.get("cache_read") or 0)}
    meta = getattr(message, "response_metadata", None) or {}
    usage = meta.get("token_usage") or meta.get("usage") if isinstance(meta, dict) else None
    if isinstance(usage, dict) and ("prompt_tokens" in usage or "completion_tokens" in usage):
        details = usage.get("prompt_tokens_details") or {}
        return {"in": int(usage.get("prompt_tokens") or 0), "out": int(usage.get("completion_tokens") or 0), "cached": int((details or {}).get("cached_tokens") or 0)}
    return None


def _empty(number: int, started: float) -> dict[str, Any]:
    return {"n": number, "started": started, "ended": None, "in": 0, "out": 0, "cached": 0, "model_calls": 0, "unknown_calls": 0,
            "tools": 0, "failed_tools": 0, "tools_in": 0, "tools_out": 0, "running": {}}


class Turns:
    """The turns of one run. Fed with what the chat module hears; read by the page."""

    def __init__(self) -> None:
        self.turn: dict[str, Any] | None = None    # the one in progress
        self.last: dict[str, Any] | None = None    # the one that ended last
        self._before: dict[str, Any] | None = None  # and the one before it
        self.count = 0
        self.session = {"in": 0, "out": 0, "cached": 0, "model_calls": 0, "unknown_calls": 0, "tools": 0, "tools_in": 0, "tools_out": 0, "turns": 0}

    def human(self, ts: float) -> None:
        """The person's message: a turn begins (one that never ended is closed where it was)."""
        if self.turn is not None:
            self._end(ts)
        self.count += 1
        self.turn = _empty(self.count, ts)

    def reply(self, ts: float, usage: dict[str, int] | None, tool_calls: list[tuple[str | None, str]]) -> dict[str, Any]:
        """One reply of the model. Returns what to keep with the message in the chat ({"usage": ..., "turn": n})."""
        if self.turn is None and self.last is not None and 0 <= ts - self.last["ended"] <= LATE_S:
            self._reopen()              # "idle" overtook this reply: it belongs to the turn that just ended
        if self.turn is None:           # the agent spoke without being asked (a tool stream, a start message)
            self.count += 1
            self.turn = _empty(self.count, ts)
        turn = self.turn
        turn["model_calls"] += 1
        if usage is None:
            turn["unknown_calls"] += 1
        else:
            for key in ("in", "out", "cached"):
                turn[key] += usage[key]
        for ident, name in tool_calls:
            turn["tools"] += 1
            turn["running"][ident or f"{name}#{turn['tools']}"] = (name, ts)
        return {"usage": usage, "turn": turn["n"]}

    def tool_result(self, ts: float, ident: str | None, name: str, text: str, failed: bool) -> None:
        turn = self.turn
        if turn is None:
            return
        key = ident if ident in turn["running"] else next((k for k, (n, _) in turn["running"].items() if n == name), None)
        if key is not None:
            del turn["running"][key]
        if failed:
            turn["failed_tools"] += 1
        inside = TOOL_TOKENS.search(text or "")
        if inside:
            turn["tools_in"] += int(inside.group(1))
            turn["tools_out"] += int(inside.group(2))

    def idle(self, ts: float, idle: bool) -> dict[str, Any] | None:
        """The agent went idle: the turn ends. Returns its summary (to keep with its last message), or None."""
        if idle and self.turn is not None and (self.turn["model_calls"] or ts - self.turn["started"] > 1.0):
            return self._end(ts)
        return None

    def _reopen(self) -> None:
        """The turn that ended last is in progress again (its figures leave the session's sums until it ends again)."""
        turn = self.last
        assert turn is not None
        for key in ("in", "out", "cached", "model_calls", "unknown_calls", "tools", "tools_in", "tools_out"):
            self.session[key] -= turn[key]
        self.session["turns"] -= 1
        turn["ended"] = None
        self.turn, self.last = turn, self._before

    def _end(self, ts: float) -> dict[str, Any]:
        turn = self.turn
        assert turn is not None
        turn["ended"] = ts
        turn["running"] = {}
        self._before = self.last
        self.turn, self.last = None, turn
        for key in ("in", "out", "cached", "model_calls", "unknown_calls", "tools", "tools_in", "tools_out"):
            self.session[key] += turn[key]
        self.session["turns"] += 1
        return self.summary(turn)

    @staticmethod
    def summary(turn: dict[str, Any], now: float | None = None) -> dict[str, Any]:
        end = turn["ended"] if turn["ended"] is not None else (now if now is not None else time.time())
        return {"n": turn["n"], "seconds": round(max(0.0, end - turn["started"]), 1), "in": turn["in"], "out": turn["out"], "cached": turn["cached"],
                "model_calls": turn["model_calls"], "unknown_calls": turn["unknown_calls"], "tools": turn["tools"], "failed_tools": turn["failed_tools"],
                "tools_in": turn["tools_in"], "tools_out": turn["tools_out"]}

    def state(self, now: float | None = None) -> dict[str, Any]:
        """For the status line: is it working, on what and for how long; this turn so far; the last turn; the session."""
        now = time.time() if now is None else now
        turn = self.turn
        doing = None
        if turn is not None:
            if turn["running"]:
                name, since = sorted(turn["running"].values(), key=lambda v: v[1])[0]
                others = len(turn["running"]) - 1
                doing = {"what": "arm" if name in MOVES else "tool", "tool": name, "for_s": round(now - since, 1), "more": others,
                         "tools": sorted({n for n, _ in turn["running"].values()})}
            else:
                doing = {"what": "thinking", "tool": None, "for_s": round(now - turn["started"], 1), "more": 0, "tools": []}
        return {"working": turn is not None, "doing": doing, "turn": self.summary(turn, now) if turn is not None else None,
                "last": self.summary(self.last) if self.last is not None else None, "session": dict(self.session)}
