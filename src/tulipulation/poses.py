"""The project's saved poses, for the agent: find one by the name a person says, put its joints in the planning
group's order, make a new one from where the arm is. Plain Python, no DimOS: checked offline (test_saved_poses.py).

A saved pose is what the Poses panel stores in the project (frontend/planner.js): {"name", "joints", "joint_names",
"tip": {x, y, z, roll, pitch, yaw}}; Home is not stored, it is DimOS's own home preset of the planning group.
"""

from __future__ import annotations

import math
import re
from typing import Any

HOME = "Home"


def key(name: Any) -> str:
    """A name as it is compared: case and spacing do not matter, nor quotes or a trailing full stop."""
    text = re.sub(r"[\"'‘’“”]", "", str(name or "")).strip().rstrip(".").lower()
    return re.sub(r"[\s_-]+", " ", text).strip()


def find(name: str, poses: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    """The pose a person means by `name`: an exact name (case and spaces aside), else the one name it begins, else the
    one name it is a whole word of. (pose, "") when found; (None, why) when no pose or more than one fits."""
    wanted = key(name)
    if not wanted:
        return None, "no name was given"
    exact = [p for p in poses if key(p["name"]) == wanted]
    if len(exact) == 1:
        return exact[0], ""
    for kind, test in (("begins with", lambda k: k.startswith(wanted)), ("has the words", lambda k: re.search(rf"\b{re.escape(wanted)}\b", k) is not None)):
        hits = [p for p in poses if test(key(p["name"]))]
        if len(hits) == 1:
            return hits[0], ""
        if len(hits) > 1:
            return None, f"more than one saved pose {kind} {name!r}: " + ", ".join(repr(p["name"]) for p in hits)
    return None, f"no saved pose is called {name!r}"


def in_order(pose: dict[str, Any], group_names: list[str]) -> list[float]:
    """The pose's joint values in the planning group's order. A pose saved with its joint names is reordered by name
    (the page saves them in the order its joint states arrive); one saved without them is taken as it is, if the count
    fits. ValueError when the pose does not fit this arm."""
    values = [float(v) for v in pose.get("joints") or []]
    names = list(pose.get("joint_names") or [])
    if len(values) != len(group_names):
        raise ValueError(f"the pose {pose['name']!r} has {len(values)} joint values; this arm has {len(group_names)} (it was saved on another arm?)")
    if names:
        by_name = dict(zip(names, values))
        short = {n.split("/")[-1]: v for n, v in by_name.items()}
        out = []
        for group_name in group_names:
            if group_name in by_name:
                out.append(by_name[group_name])
            elif group_name.split("/")[-1] in short:
                out.append(short[group_name.split("/")[-1]])
            else:
                raise ValueError(f"the pose {pose['name']!r} has no value for {group_name} (it was saved on another arm?)")
        return out
    if len(values) != len(group_names):
        raise ValueError(f"the pose {pose['name']!r} has {len(values)} joint values; this arm has {len(group_names)}")
    return values


def with_home(saved: list[dict[str, Any]], home: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The poses a person can choose from: Home (DimOS's home preset) first, then the saved ones, as the panel lists them."""
    return ([{"name": HOME, "joints": list(home["position"]), "joint_names": list(home["name"]), "home": True}] if home else []) + list(saved)


def listing(poses: list[dict[str, Any]]) -> str:
    """The saved poses for the agent: names, which is Home, where the gripper is (when the pose was saved with it, in
    the world frame: x forward, y left, z up, metres) and the joint values in radians."""
    if not poses:
        return "No poses are saved in this project."
    lines = []
    for p in poses:
        values = ", ".join(f"{v:.3f}" for v in p.get("joints") or [])
        tip = p.get("tip") or {}
        where = f" the gripper at x {tip['x']:.2f}, y {tip['y']:.2f}, z {tip['z']:.2f} m;" if all(isinstance(tip.get(k), (int, float)) for k in "xyz") else ""
        lines.append(f"- {p['name']}" + (" (Home: DimOS's home pose of the arm)" if p.get("home") else "") + f":{where} joints [{values}] rad")
    return "Saved poses of this project:\n" + "\n".join(lines)


def rpy_degrees(qx: float, qy: float, qz: float, qw: float) -> tuple[float, float, float]:
    """Roll, pitch and yaw (degrees, x-y-z fixed axes) of a unit quaternion, as the page shows a tip's turn."""
    roll = math.atan2(2 * (qw * qx + qy * qz), 1 - 2 * (qx * qx + qy * qy))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (qw * qy - qz * qx))))
    yaw = math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
    return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)


def save(poses: list[dict[str, Any]], name: str, names: list[str], values: list[float], tip: dict[str, float] | None, replace: bool = False) -> tuple[list[dict[str, Any]] | None, str]:
    """The project's poses with this one added, the Poses panel's way: (new list, what was done), or (None, why not).
    A name is used once (case and spacing aside); Home is DimOS's and cannot be saved over."""
    clean = " ".join(str(name or "").split()).strip().strip("\"'")
    if not clean:
        return None, "a pose needs a name"
    if key(clean) == key(HOME):
        return None, "Home is the arm's own home pose and cannot be saved over; choose another name"
    pose = {"name": clean, "joints": [float(v) for v in values], "joint_names": list(names), **({"tip": tip} if tip else {})}
    same = [i for i, p in enumerate(poses) if key(p["name"]) == key(clean)]
    if same and not replace:
        return None, f"a pose called {poses[same[0]]['name']!r} is already saved; say to replace it, or choose another name"
    out = [dict(p) for p in poses]
    if same:
        out[same[0]] = pose
        return out, f"replaced the saved pose {clean!r}"
    out.append(pose)
    return out, f"saved the pose {clean!r}"
