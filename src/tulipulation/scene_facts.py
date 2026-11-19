"""Where the scanned objects are, for the agent.

DimOS's scan skill (`scan_objects`) answers with names and ids only, so the stock agent cannot say where anything
is, and cannot tell two detections of the same name apart. The positions exist: the scene registration publishes
every scanned object with its centre and size on `objects` (the stream the planner reads). This module keeps the
latest list and offers one read-only skill that reports it. It moves nothing and detects nothing.
"""

from __future__ import annotations

import threading
from typing import Any

from reactivex.disposable import Disposable

from dimos.agents.annotation import skill
from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.core.stream import In
from dimos.perception.experimental.object import Object as DetObject


class SceneFacts(Module):
    objects: In[list[DetObject]]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._lock = threading.Lock()
        self._latest: list[dict[str, Any]] = []

    @rpc
    def start(self) -> None:
        super().start()
        self.register_disposable(Disposable(self.objects.subscribe(self._on_objects)))

    def _on_objects(self, objects: Any) -> None:
        if not isinstance(objects, list):
            return
        latest = []
        for obj in objects:
            try:
                latest.append({
                    "object_id": str(obj.object_id), "name": str(obj.name), "seen": float(getattr(obj, "last_seen_ts", 0.0) or getattr(obj, "ts", 0.0) or 0.0),
                    "position": [round(float(obj.center.x), 3), round(float(obj.center.y), 3), round(float(obj.center.z), 3)],
                    "size_cm": [round(float(obj.size.x) * 100, 1), round(float(obj.size.y) * 100, 1), round(float(obj.size.z) * 100, 1)],
                })
            except (AttributeError, TypeError, ValueError):
                continue
        # the stream carries every object the scene registration remembers; keep those seen in its newest scan
        newest = max((o["seen"] for o in latest), default=0.0)
        latest = [o for o in latest if newest - o["seen"] < 1.0]
        with self._lock:
            self._latest = latest

    @rpc
    def scene_facts(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._latest)

    @skill
    def object_positions(self) -> str:
        """Where the objects of the latest scan are.

        For each scanned object: its name, its object_id, the position of its centre in metres in the world frame
        (x forward from the arm's base, y to the left, z up, the table top at z = 0) and its size in centimetres.
        Call scan_objects first; this only reports what that scan found. Use it to answer where something is and
        to tell apart several objects of the same name.
        """
        with self._lock:
            latest = list(self._latest)
        if not latest:
            return "No scanned objects. Call scan_objects first."
        lines = [
            f"- {o['name']} (object_id {o['object_id']}): x {o['position'][0]:.2f}, y {o['position'][1]:.2f}, z {o['position'][2]:.2f}; "
            f"size {o['size_cm'][0]:.0f} x {o['size_cm'][1]:.0f} x {o['size_cm'][2]:.0f} cm"
            for o in latest
        ]
        return f"{len(latest)} scanned object(s):\n" + "\n".join(lines)
