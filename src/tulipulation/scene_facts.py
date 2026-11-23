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
from dimos.utils.logging_config import setup_logger

logger = setup_logger()


#: A scan also returns what is not a thing on the table: the camera on the wrist sees the arm's own gripper, the
#: detector takes a mark on the table or the table as a whole for one of the words. These are told from the object's
#: own measurements (never from the simulator), and set apart in what the agent is told.
TOO_LARGE_CM = 30.0   # no thing on this bench is wider; the bin is 20 cm
FLAT_CM = 1.0         # a tag or a mark has no height
ARM_HEIGHT_M = 0.15   # the centre of something this high above the table is a part of the arm


def doubt(size_cm: list[float], position: list[float], frame: str = "world") -> str | None:
    """Why a scanned object is not a thing on the table, or None. `frame`: "world" (z up from the table top) or
    "camera" (the camera's own frame, where only sizes and the distance from the camera mean something)."""
    if max(size_cm) > TOO_LARGE_CM:
        return "too large to be one thing: the detector boxed a part of the whole picture"
    # Flat is only told in the world frame, from the height above the table. In the camera's own frame the depth
    # seen is that of the surface facing the camera: a box seen from above is as thin as a tag (2026-11-23, the red
    # box on the owner's desk was left out as a mark while the detector had found it).
    if frame == "world" and min(size_cm) < FLAT_CM and position[2] < 0.02:
        return "flat: a mark or a tag on the table"
    if frame == "world" and position[2] > ARM_HEIGHT_M:
        return "up in the air: a part of the arm, seen by its own camera"
    if frame != "world" and sum(v * v for v in position) ** 0.5 < 0.2:
        return "right in front of the camera: a part of the arm"
    return None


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

        def line(o: dict[str, Any]) -> str:
            return (f"- {o['name']} (object_id {o['object_id']}): x {o['position'][0]:.2f}, y {o['position'][1]:.2f}, z {o['position'][2]:.2f}; "
                    f"size {o['size_cm'][0]:.0f} x {o['size_cm'][1]:.0f} x {o['size_cm'][2]:.0f} cm")

        things = [o for o in latest if doubt(o["size_cm"], o["position"]) is None]
        others = [o for o in latest if doubt(o["size_cm"], o["position"]) is not None]
        text = f"{len(things)} thing(s) on the table:\n" + "\n".join(line(o) for o in things)
        if others:
            text += (f"\nAlso scanned, {len(others)} that are not things on the table (leave them out of answers, never pick them):\n"
                     + "\n".join(f"{line(o)}; {doubt(o['size_cm'], o['position'])}" for o in others))
        return text


class PictureFacts(Module):
    """For a camera whose place on the arm is not known: what the latest look found, by name, without positions.

    DimOS's scene registration then works in the camera's own frame. Its `detect` skill lists every detection;
    this skill counts them by name and leaves out what is not a thing on the table (same rules as above, from the
    sizes and the distance from the camera)."""

    objects: In[list[DetObject]]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._lock = threading.Lock()
        self._latest: list[dict[str, Any]] = []

    @rpc
    def start(self) -> None:
        super().start()
        self.register_disposable(Disposable(self.objects.subscribe(self._on_objects)))

    _on_objects = SceneFacts._on_objects

    @rpc
    def picture_facts(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{**o, "doubt": doubt(o["size_cm"], o["position"], "camera")} for o in self._latest]

    @skill
    def seen_things(self) -> str:
        """What the latest detect call found in the camera picture, counted by name.

        Call detect first. This leaves out what is not a thing on the table (the arm's own gripper in the picture,
        a tag or a mark, the table taken as a whole) and says how many of each name remain. It knows no positions.
        """
        with self._lock:
            latest = list(self._latest)
        if not latest:
            return "Nothing seen yet: the first look after a start can come back empty. Call detect again with the same list, then seen_things again."
        counts: dict[str, int] = {}
        left_out: list[str] = []
        for o in latest:
            why = doubt(o["size_cm"], o["position"], "camera")
            if why is None:
                counts[o["name"]] = counts.get(o["name"], 0) + 1
            else:
                left_out.append(f"{o['name']} ({why.split(':')[0]})")
                logger.info("seen_things leaves out %s: %s (size %s cm, at %s m in the camera frame)", o["name"], why, o["size_cm"], o["position"])
        if not counts:
            return f"No things on the table in the picture. Left out: {', '.join(left_out)}."
        seen = ", ".join(f"{n} {name}" for name, n in counts.items())
        return f"In the picture: {seen}." + (f" Left out, as not a thing on the table: {', '.join(left_out)}." if left_out else "")
