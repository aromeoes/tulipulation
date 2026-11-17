"""The agent's conversation for a web page.

DimOS's agent speaks on three streams, the ones `dimos humancli` uses: `human_input` (text
in), `agent` (LangChain messages out: the agent's replies, its tool calls, the tool results)
and `agent_idle`. LangChain messages cannot be decoded in a browser, so this module listens
like humancli does and keeps the conversation as plain JSON: the page polls `chat_since`
and sends text with `say`. It adds nothing to the agent: no prompt, no skill, no filtering.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from reactivex.disposable import Disposable

from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.core.stream import In, Out


class AgentChat(Module):
    agent: In[BaseMessage]
    agent_idle: In[bool]
    human_input: Out[str]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._lock = threading.Lock()
        self._entries: list[dict[str, Any]] = []
        self._idle = True
        self._seen_idle = False

    @rpc
    def start(self) -> None:
        super().start()
        self.register_disposable(Disposable(self.agent.subscribe(self._on_message)))
        self.register_disposable(Disposable(self.agent_idle.subscribe(self._on_idle)))

    def _add(self, kind: str, text: str, **extra: Any) -> None:
        with self._lock:
            self._entries.append({"n": len(self._entries), "ts": time.time(), "kind": kind, "text": text, **extra})

    def _on_idle(self, idle: bool) -> None:
        with self._lock:
            self._idle = bool(idle)
            self._seen_idle = True

    def _on_message(self, message: BaseMessage) -> None:
        text = str(message.text if hasattr(message, "text") else message.content)
        if isinstance(message, SystemMessage):
            self._add("system", text[:1000])
        elif isinstance(message, AIMessage):
            if text:
                self._add("ai", text)
            calls = getattr(message, "tool_calls", None) or message.additional_kwargs.get("tool_calls", [])
            for call in calls:
                name = call.get("name") or call.get("function", {}).get("name", "")
                args = call.get("args")
                if args is None:
                    args = call.get("function", {}).get("arguments", {})
                self._add("call", name, tool=name, args=args, call_id=call.get("id"))
        elif isinstance(message, ToolMessage):
            self._add("result", text[:4000], tool=getattr(message, "name", None) or "", call_id=getattr(message, "tool_call_id", None))
        elif isinstance(message, HumanMessage):
            self._add("human", text)

    @rpc
    def say(self, text: str) -> int:
        """Send one message to the agent, as typing it into humancli does. Returns the conversation length."""
        text = str(text).strip()
        if text:
            with self._lock:
                self._idle = False
            self.human_input.publish(text)
        with self._lock:
            return len(self._entries)

    @rpc
    def chat_since(self, n: int = 0) -> dict[str, Any]:
        """The conversation from entry `n` on, and whether the agent is idle."""
        with self._lock:
            return {"entries": self._entries[int(n):], "idle": self._idle, "count": len(self._entries)}

    @rpc
    def tulip_agent_status(self) -> dict[str, Any]:
        with self._lock:
            return {"idle": self._idle, "heard_agent": self._seen_idle or bool(self._entries), "count": len(self._entries)}
