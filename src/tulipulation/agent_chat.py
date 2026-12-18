"""The agent's conversation for a web page.

DimOS's agent speaks on three streams, the ones `dimos humancli` uses: `human_input` (text
in), `agent` (LangChain messages out: the agent's replies, its tool calls, the tool results)
and `agent_idle`. LangChain messages cannot be decoded in a browser, so this module listens
like humancli does and keeps the conversation as plain JSON: the page polls `chat_since`
and sends text with `say`. It adds nothing to the agent: no prompt, no skill, no filtering.

One thing it does add to the conversation, for the person reading it and not for the agent: after a pick or a place
that DimOS's skill reports as complete, it looks at where the simulator has the objects and says what really
happened ("check" entries). The stock pick can report "Pick complete" with nothing in the hand.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from reactivex.disposable import Disposable

from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.core.module import ModuleConfig
from dimos.core.stream import In, Out
from dimos.msgs.tf2_msgs.TFMessage import TFMessage


class AgentChatConfig(ModuleConfig):
    #: simulated objects by body name -> the word for them ("block35": "block")
    objects: dict[str, str] = {}
    #: the bin's inside, [[x0, x1], [y0, y1]], and the height of its walls
    bin_inner: list[list[float]] = []
    bin_height: float = 0.06
    #: the project's list of things to look for when the run started (what the agent's instructions say)
    look_for: list[str] = []


class AgentChat(Module):
    config: AgentChatConfig

    agent: In[BaseMessage]
    agent_idle: In[bool]
    human_input: Out[str]
    #: the simulator's object poses (BenchSim); not connected on real hardware
    body_poses: In[TFMessage]
    #: who answered the scene registration's last look (its own words, read from the models that ran)
    answered_by: In[str]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._lock = threading.Lock()
        self._entries: list[dict[str, Any]] = []
        self._idle = True
        self._seen_idle = False
        self._bodies: dict[str, tuple[float, float, float]] = {}
        self._before_pick: dict[str, tuple[float, float, float]] = {}
        self._held: str | None = None
        # the list can change while the project runs (the Perception panel): the agent is told with the next message
        self._look_for: list[str] = list(self.config.look_for)
        # what the agent is doing, for how long, and the provider's token counts of each turn (turns.py)
        from tulipulation.turns import Turns

        self._turns = Turns()
        self._ended: list[dict[str, Any]] = []
        # who answered in this turn, as the tools' results said it (answered.py): the model that described the picture
        # and the perception module with its models. The agent's two parts are labelled from this, not by the agent.
        self._by: dict[str, str | None] = {"description": None, "detection": None}
        self._told: list[str] = list(self.config.look_for)

    @rpc
    def start(self) -> None:
        super().start()
        self.register_disposable(Disposable(self.agent.subscribe(self._on_message)))
        self.register_disposable(Disposable(self.agent_idle.subscribe(self._on_idle)))
        if self.body_poses.transport is not None:
            self.register_disposable(Disposable(self.body_poses.subscribe(self._on_bodies)))
        if self.answered_by.transport is not None:
            self.register_disposable(Disposable(self.answered_by.subscribe(self._on_answered_by)))

    #: DimOS's own tools that look with the camera and whose results this app does not write.
    LOOKS = ("scan_objects", "localize")

    def _on_answered_by(self, label: str) -> None:
        with self._lock:
            self._looked_by = (str(label), time.time())

    def _on_bodies(self, message: TFMessage) -> None:
        bodies = {}
        for transform in message.transforms:
            t = transform.translation
            bodies[str(transform.child_frame_id)] = (float(t.x), float(t.y), float(t.z))
        with self._lock:
            self._bodies.update(bodies)

    def _word(self, body: str) -> str:
        return self.config.objects.get(body, body)

    def _check_pick(self) -> None:
        """What rose from where it stood, a moment after "Pick complete"."""
        time.sleep(1.0)
        with self._lock:
            before, now = dict(self._before_pick), dict(self._bodies)
        if not before or not now:
            return
        lifted = [(now[name][2] - z, name) for name, (_, _, z) in before.items() if name in now and name in self.config.objects and now[name][2] - z > 0.03]
        if lifted:
            rise, name = max(lifted)
            self._held = name
            self._add("check", f"Checked in the simulator: the {self._word(name)} is in the hand, {rise * 100:.0f} cm above where it stood.", ok=True, tool="pick_object")
        else:
            self._held = None
            self._add("check", "Checked in the simulator: nothing was lifted. The pick did not take anything, whatever the skill reported.", ok=False, tool="pick_object")

    def _check_place(self) -> None:
        """Where the object that was held came to rest, a moment after "Place complete"."""
        time.sleep(1.5)
        with self._lock:
            now, name = dict(self._bodies), self._held
        if name is None or name not in now:
            return
        x, y, z = now[name]
        inside = bool(self.config.bin_inner) and self.config.bin_inner[0][0] < x < self.config.bin_inner[0][1] and self.config.bin_inner[1][0] < y < self.config.bin_inner[1][1] and z < self.config.bin_height
        where = "in the bin" if inside else "on the table, not in the bin" if z < 0.08 else "still in the air"
        self._add("check", f"Checked in the simulator: the {self._word(name)} is {where} (x {x:.2f}, y {y:.2f}, z {z:.2f}).", ok=z < 0.08, tool="place_at", in_bin=inside)
        if z < 0.08:
            self._held = None

    def _add(self, kind: str, text: str, **extra: Any) -> None:
        with self._lock:
            self._entries.append({"n": len(self._entries), "ts": time.time(), "kind": kind, "text": text, **extra})

    def _on_idle(self, idle: bool) -> None:
        with self._lock:
            self._idle = bool(idle)
            self._seen_idle = True
            summary = self._turns.idle(time.time(), bool(idle))
            if summary is not None:
                self._ended = [*self._ended[-11:], summary]

    def _on_message(self, message: BaseMessage) -> None:
        text = str(message.text if hasattr(message, "text") else message.content)
        if isinstance(message, SystemMessage):
            self._add("system", text[:1000])
        elif isinstance(message, AIMessage):
            from tulipulation.turns import usage_of

            calls = getattr(message, "tool_calls", None) or message.additional_kwargs.get("tool_calls", [])
            named = [(call.get("id"), call.get("name") or call.get("function", {}).get("name", "")) for call in calls]
            with self._lock:
                kept = self._turns.reply(time.time(), usage_of(message), named)   # the provider's own counts for this reply
                if self._idle and self._seen_idle and not named:
                    # the agent's "idle" came before this last reply (two streams): the turn ends here, with it counted
                    late = self._turns.idle(time.time(), True)
                    if late is not None:
                        self._ended = [*[e for e in self._ended if e["n"] != late["n"]][-11:], late]
            if text:
                from tulipulation import answered

                with self._lock:
                    parts = answered.parts_of(text, dict(self._by))
                self._add("ai", text, usage=kept["usage"], turn=kept["turn"], **({"parts": parts} if parts else {}))
            for call in calls:
                name = call.get("name") or call.get("function", {}).get("name", "")
                args = call.get("args")
                if args is None:
                    args = call.get("function", {}).get("arguments", {})
                self._add("call", name, tool=name, args=args, call_id=call.get("id"))
                if name == "pick_object":
                    with self._lock:
                        self._before_pick = dict(self._bodies)
        elif isinstance(message, ToolMessage):
            tool = getattr(message, "name", None) or ""
            from tulipulation import answered

            failed = text.startswith("Error running tool")
            by, text = answered.unsigned(text)      # who gave this answer, if the tool says so
            extra: dict[str, Any] = {}
            with self._lock:
                # a look made through DimOS's pick skills: the scene registration said who answered it, in this turn
                seen = getattr(self, "_looked_by", None)
                started = self._turns.turn["started"] if self._turns.turn else None
                if by is None and tool in self.LOOKS and not failed and seen and started is not None and seen[1] >= started:
                    by = seen[0]
                self._turns.tool_result(time.time(), getattr(message, "tool_call_id", None), tool, text, failed)
                if by and tool == "describe_picture":
                    self._by["description"] = by
                elif by:
                    self._by["detection"] = by
            from tulipulation.turns import TOOL_TOKENS

            text = TOOL_TOKENS.sub("", text).rstrip()      # counted above; not words for the person
            if by:
                extra["by"] = by
                extra["kind_of"] = "description" if tool == "describe_picture" else "detection"
                counted = answered.counted(text)
                if counted:
                    extra["counted"] = counted
            self._add("result", text[:4000], tool=tool, call_id=getattr(message, "tool_call_id", None), failed=failed, **extra)
            if self.body_poses.transport is not None and self.config.objects:
                if tool == "pick_object" and "Pick complete" in text:
                    threading.Thread(target=self._check_pick, daemon=True).start()
                elif tool == "place_at" and "Place complete" in text:
                    threading.Thread(target=self._check_place, daemon=True).start()
        elif isinstance(message, HumanMessage):
            # the note about a changed list is for the agent: the chat shows what the person typed
            if text.startswith("(The project's list of things to look for is now") and "\n\n" in text:
                text = text.split("\n\n", 1)[1]
            with self._lock:
                if self._turns.turn is None:      # typed somewhere else than this chat (humancli)
                    self._turns.human(time.time())
                    self._by = {"description": None, "detection": None}
            self._add("human", text)

    @rpc
    def say(self, text: str) -> int:
        """Send one message to the agent, as typing it into humancli does. Returns the conversation length."""
        text = str(text).strip()
        if text:
            with self._lock:
                self._idle = False
                self._turns.human(time.time())
                self._by = {"description": None, "detection": None}     # a new turn: nobody has answered yet
                changed = self._look_for != self._told
                self._told = list(self._look_for)
            if changed:
                from tulipulation.prompts import list_note

                text = list_note(self._told) + "\n\n" + text
            self.human_input.publish(text)
        with self._lock:
            return len(self._entries)

    @rpc
    def set_look_for(self, words: list[str]) -> dict[str, Any]:
        """The project's list changed (the Perception panel saved it): the agent learns it with the next message."""
        from tulipulation import seeing

        with self._lock:
            self._look_for = seeing.clean(words)
            return {"look_for": list(self._look_for), "agent_knows": self._look_for == self._told}

    @rpc
    def look_for(self) -> dict[str, Any]:
        with self._lock:
            return {"look_for": list(self._look_for), "agent_knows": self._look_for == self._told}

    @rpc
    def chat_since(self, n: int = 0) -> dict[str, Any]:
        """The conversation from entry `n` on, whether the agent is idle, and the status line's figures: what it is
        doing and for how long, this turn's tokens so far, the turns that ended (turns.py says what they include)."""
        with self._lock:
            return {"entries": self._entries[int(n):], "idle": self._idle, "count": len(self._entries),
                    "status": self._turns.state(), "ended": list(self._ended)}

    @rpc
    def tulip_agent_status(self) -> dict[str, Any]:
        with self._lock:
            return {"idle": self._idle, "heard_agent": self._seen_idle or bool(self._entries), "count": len(self._entries)}
