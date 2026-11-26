"""Grasps taught from the arm's pose, one per thing on the project's list (2026-11-24).

The owner showed, by teleop on the real B601, how he wants the cup taken: the gripper pointing along the line from
the arm's base to the cup, 20 degrees below horizontal, the fingertips at the cup's centre. A taught grasp keeps that
relative to the object, so that it still holds when the thing stands somewhere else:

- the object's frame: origin at its centre (from the latest scan), x horizontal from the arm's base toward it, z up;
- `tilt_deg`: the approach (the tool's z axis) from straight down; `heading_deg`: its direction about the vertical,
  from the object frame's x; `roll_deg`: the fingers' closing axis (the tool's y) about the approach, from the
  horizontal one the provider's side grasps use; `offset_m`: the tool tip from the object's centre, in the object's
  frame.

The grasp provider (standing_grasp.py) puts the taught grasp first; the agent's `teach_grasp` and the Perception
panel's "Teach grasp" store one; `grasp_report` says how the last pick went with it.
"""

from __future__ import annotations

import json
import math
import time
import urllib.request
from typing import Any, Protocol

import numpy as np
from scipy.spatial.transform import Rotation

from dimos.agents.annotation import skill
from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig
from dimos.manipulation.manipulation_spec import ManipulationSpec
from dimos.spec.utils import Spec

#: The tool tip may be at most this far from the object's centre when a grasp is taught, metres.
NEAR_M = 0.06


def object_frame(centre: list[float] | np.ndarray) -> np.ndarray:
    """world <- object rotation: x horizontal from the arm's base (the world's origin) toward the object, z up."""
    c = np.asarray(centre, dtype=float)
    d = c[:2] / np.linalg.norm(c[:2]) if np.linalg.norm(c[:2]) > 1e-6 else np.array([1.0, 0.0])
    x = np.array([d[0], d[1], 0.0])
    z = np.array([0.0, 0.0, 1.0])
    return np.column_stack([x, np.cross(z, x), z])


def _reference_closing(heading: float) -> np.ndarray:
    """The horizontal closing axis the provider's side grasps use for an approach heading (object frame)."""
    return np.array([math.sin(heading), -math.cos(heading), 0.0])


def _about(axis: np.ndarray, v: np.ndarray, angle: float) -> np.ndarray:
    return Rotation.from_rotvec(axis / np.linalg.norm(axis) * angle).apply(v)


def taught_from(tip: list[float], orientation_xyzw: list[float], centre: list[float], size_cm: list[float] | None = None) -> dict[str, Any]:
    """The grasp of a tool tip pose (world frame) on an object centred at `centre`, relative to the object."""
    r_o = object_frame(centre)
    r_t = Rotation.from_quat(orientation_xyzw).as_matrix()
    a = r_o.T @ r_t[:, 2]
    y = r_o.T @ r_t[:, 1]
    tilt = math.acos(float(np.clip(-a[2], -1.0, 1.0)))
    heading = math.atan2(float(a[1]), float(a[0])) if math.sin(tilt) > 1e-3 else 0.0
    y0 = _reference_closing(heading)
    y0 = y0 - a * float(y0 @ a)
    y0 /= np.linalg.norm(y0)
    roll = math.atan2(float(np.cross(y0, y) @ a), float(y0 @ y))
    offset = r_o.T @ (np.asarray(tip, dtype=float) - np.asarray(centre, dtype=float))
    return {
        "tilt_deg": round(math.degrees(tilt), 2), "heading_deg": round(math.degrees(heading), 2), "roll_deg": round(math.degrees(roll), 2),
        "offset_m": [round(float(v), 4) for v in offset], "object_size_cm": size_cm, "from": "arm", "taught_at": time.time(),
    }


def grasp_for(taught: dict[str, Any], centre: list[float]) -> tuple[list[float], list[float]]:
    """The tool tip pose (position, orientation xyzw; world frame) of a taught grasp on an object centred at `centre`."""
    r_o = object_frame(centre)
    tilt, heading, roll = (math.radians(float(taught[k])) for k in ("tilt_deg", "heading_deg", "roll_deg"))
    a = np.array([math.cos(heading) * math.sin(tilt), math.sin(heading) * math.sin(tilt), -math.cos(tilt)])
    y0 = _reference_closing(heading)
    y0 = y0 - a * float(y0 @ a)
    y0 /= np.linalg.norm(y0)
    y = _about(a, y0, roll)
    rotation = r_o @ np.column_stack([np.cross(y, a), y, a])
    position = np.asarray(centre, dtype=float) + r_o @ np.asarray(taught["offset_m"], dtype=float)
    return [float(v) for v in position], [float(v) for v in Rotation.from_matrix(rotation).as_quat()]


def describe(taught: dict[str, Any]) -> str:
    """The short line the Perception panel shows: "taught grasp: 70 degrees, from the arm"."""
    return f"taught grasp: {round(float(taught['tilt_deg']))} degrees, from the {taught.get('from') or 'arm'}"


def find(objects: list[dict[str, Any]], thing: str) -> dict[str, Any] | None:
    """The newest-seen object of that name in the latest scan."""
    same = [o for o in objects if str(o.get("name", "")).strip().lower() == thing.strip().lower()]
    return max(same, key=lambda o: float(o.get("seen") or 0.0)) if same else None


def teach(thing: str, objects: list[dict[str, Any]], tip: list[float] | None, orientation: list[float] | None) -> dict[str, Any]:
    """A taught grasp for `thing` from the tool tip's pose now, or {"ok": False, "why"}."""
    thing = thing.strip()
    if not thing:
        return {"ok": False, "why": "Say which thing the grasp is for."}
    seen = find(objects, thing)
    if seen is None:
        names = sorted({str(o.get("name")) for o in objects}) or ["nothing"]
        return {"ok": False, "why": f"The {thing} is not in the latest scan (it has: {', '.join(names)}). Scan with the gripper away from it first, then put the gripper where it should take it."}
    if tip is None or orientation is None:
        return {"ok": False, "why": "The arm's tool pose is not known yet."}
    distance = float(np.linalg.norm(np.asarray(tip) - np.asarray(seen["position"])))
    if distance > NEAR_M:
        return {"ok": False, "why": f"The gripper's tip is {distance * 100:.0f} cm from the {thing}'s centre (at most {NEAR_M * 100:.0f} cm): put the fingers around it first."}
    return {"ok": True, "thing": thing.lower(), "taught": taught_from(tip, orientation, seen["position"], seen.get("size_cm"))}


class SceneObjectsSpec(Spec, Protocol):
    def scene_facts(self) -> list[dict[str, Any]]: ...


class GraspNoteSpec(Spec, Protocol):
    def standing(self) -> dict[str, Any]: ...


class TaughtGraspsConfig(ModuleConfig):
    #: the project, as the app's server serves it (GET to read, PUT to save its taught grasps)
    project_api: str = ""


class TaughtGrasps(Module):
    """The agent's tools to teach a grasp from the arm's pose and to hear how the last pick used it."""

    config: TaughtGraspsConfig
    manipulation: ManipulationSpec
    _objects: SceneObjectsSpec
    _grasps: GraspNoteSpec | None = None

    def _project(self) -> dict[str, Any]:
        with urllib.request.urlopen(self.config.project_api, timeout=10) as answer:
            return json.loads(answer.read())

    def _store(self, taught: dict[str, Any]) -> None:
        request = urllib.request.Request(self.config.project_api, method="PUT", data=json.dumps({"taught_grasps": taught}).encode(), headers={"content-type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as answer:
            answer.read()

    def _tip(self) -> tuple[list[float] | None, list[float] | None]:
        group = self.manipulation.list_planning_groups()[0]
        pose = self.manipulation.get_state().groups[group.id].end_effector_pose
        if pose is None:
            return None, None
        o = pose.orientation
        return [float(pose.position.x), float(pose.position.y), float(pose.position.z)], [float(o.x), float(o.y), float(o.z), float(o.w)]

    @rpc
    def teach_now(self, thing: str) -> dict[str, Any]:
        """Store the gripper's pose now as the taught grasp for `thing` (relative to it, from the latest scan)."""
        tip, orientation = self._tip()
        made = teach(thing, list(self._objects.scene_facts()), tip, orientation)
        if not made["ok"]:
            return made
        stored = dict(self._project().get("taught_grasps") or {})
        stored[made["thing"]] = made["taught"]
        self._store(stored)
        return {**made, "says": describe(made["taught"])}

    @skill
    def teach_grasp(self, thing: str) -> str:
        """Remember how the gripper holds `thing` now as the way to grasp it: from now on pick_object tries this
        grasp first, wherever the thing stands. Use it when the person says to remember this as how to grasp it.
        The thing must be in the latest scan and the fingers around it.

        Args:
            thing: the thing's name as it is on the list, e.g. "cup".
        """
        made = self.teach_now(thing)
        if not made["ok"]:
            return made["why"]
        t = made["taught"]
        return (f"Taught: the {made['thing']} is grasped {t['tilt_deg']:.0f} degrees from vertical, approaching "
                f"{abs(t['heading_deg']):.0f} degrees {'left' if t['heading_deg'] > 0 else 'right'} of the line from the arm's base. "
                "pick_object tries it first from now on.")

    @skill
    def grasp_report(self) -> str:
        """How the last pick_object used the taught grasp: whether there was one for that thing, whether the arm
        could reach it where the thing stands now, and which grasp was used instead. Call it after pick_object for a
        thing that has a taught grasp, and say what it says."""
        note = self._grasps.standing() if self._grasps is not None else {}
        taught = note.get("taught")
        if not taught:
            return "The last pick had no taught grasp for that thing."
        if taught.get("reachable"):
            return f"The taught grasp for the {taught['thing']} was tried first."
        return (f"The taught grasp for the {taught['thing']} cannot be reached where it stands now; "
                "the pick fell back to another grasp. Moving it closer to where it was taught helps.")
