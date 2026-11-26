"""Grasps taught from the arm's pose, offline (2026-11-24, the owner's cup grasp on the real B601).

- The relative frame: a grasp taught on the cup gives the same grasp relative to the cup wherever it stands and
  however it is turned; the owner's numbers give 70 degrees from vertical, along the base-to-cup line.
- Refused: a thing not in the latest scan, the gripper more than 6 cm from its centre.
- The owner's pose on the B601's own model: the joints he read give his tip; the grasp and its pre-grasp 10 cm back
  along the approach are both reachable (a plain inverse kinematics on the URDF with the planner's joint limits).
- The provider puts the taught grasp first when it is reachable, and says so when it is not.
"""
from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

tg = pytest.importorskip("tulipulation.taught_grasp")
from test_side_grasps import fk, reaches  # noqa: E402

OWNER = {"joints": [-0.007, -1.941, -0.581, -1.008, 0.001, 0.010], "tip": [0.464, -0.003, 0.068], "q": [0.8199, -0.0070, 0.5724, -0.0007]}
CUP = {"name": "cup", "position": [0.46, 0.00, 0.07], "size_cm": [10.0, 8.0, 8.0], "seen": 1.0}


def pose(position, q):
    from dimos.msgs.geometry_msgs.Pose import Pose
    from dimos.msgs.geometry_msgs.Quaternion import Quaternion
    from dimos.msgs.geometry_msgs.Vector3 import Vector3

    return Pose(Vector3(*position), Quaternion(*q))


def test_the_owner_s_grasp_relative_to_the_cup():
    made = tg.teach("cup", [CUP], OWNER["tip"], OWNER["q"])
    assert made["ok"], made
    t = made["taught"]
    assert abs(t["tilt_deg"] - 69.8) < 0.5 and abs(t["heading_deg"]) < 1.0, t
    assert np.linalg.norm(np.array(t["offset_m"]) - [0.004, -0.003, -0.002]) < 0.001, t
    assert tg.describe(t) == "taught grasp: 70 degrees, from the arm"
    # back where it was taught: the same pose
    position, q = tg.grasp_for(t, CUP["position"])
    assert np.linalg.norm(np.array(position) - OWNER["tip"]) < 1e-4
    assert Rotation.from_quat(q).inv() * Rotation.from_quat(OWNER["q"]) is not None
    assert math.degrees((Rotation.from_quat(q).inv() * Rotation.from_quat(OWNER["q"])).magnitude()) < 0.1


@pytest.mark.parametrize("centre", [[0.40, 0.15, 0.07], [0.35, -0.20, 0.05], [0.30, 0.0, 0.10]])
def test_the_same_grasp_relative_to_the_cup_wherever_it_stands(centre):
    t = tg.teach("cup", [CUP], OWNER["tip"], OWNER["q"])["taught"]
    position, q = tg.grasp_for(t, centre)
    again = tg.taught_from(position, q, centre)
    for key in ("tilt_deg", "heading_deg", "roll_deg"):
        assert abs(again[key] - t[key]) < 0.05, (key, again, t)
    assert np.allclose(again["offset_m"], t["offset_m"], atol=1e-4)
    # still along the line from the base to the cup, 20 degrees below horizontal
    approach = Rotation.from_quat(q).as_matrix()[:, 2]
    line = np.array(centre[:2]) / np.linalg.norm(centre[:2])
    assert approach[:2] @ line / np.linalg.norm(approach[:2]) > 0.999 and abs(math.degrees(math.asin(-approach[2])) - 20.2) < 0.5


def test_a_turned_cup_keeps_the_grasp_and_rolls_come_back():
    # the cup turned about itself: the frame is the base-to-cup line, so nothing changes; a rolled grasp keeps its roll
    rolled = (Rotation.from_quat(OWNER["q"]) * Rotation.from_euler("z", 30, degrees=True)).as_quat()
    t = tg.taught_from(OWNER["tip"], rolled, CUP["position"])
    base = tg.taught_from(OWNER["tip"], OWNER["q"], CUP["position"])
    assert abs((t["roll_deg"] - base["roll_deg"] + 180) % 360 - 180 - 30) < 0.1, (t, base)
    position, q = tg.grasp_for(t, CUP["position"])
    assert math.degrees((Rotation.from_quat(q).inv() * Rotation.from_quat(rolled)).magnitude()) < 0.1


def test_teaching_is_refused_with_a_reason():
    nothing = tg.teach("cup", [{"name": "red box", "position": [0.3, 0.1, 0.03], "seen": 1.0}], OWNER["tip"], OWNER["q"])
    assert not nothing["ok"] and "not in the latest scan" in nothing["why"] and "red box" in nothing["why"]
    far = tg.teach("cup", [CUP], [0.40, 0.08, 0.10], OWNER["q"])
    assert not far["ok"] and "cm from the cup's centre" in far["why"] and "at most 6 cm" in far["why"], far
    assert not tg.teach("", [CUP], OWNER["tip"], OWNER["q"])["ok"]


def test_the_owner_s_pose_on_the_b601_s_model_and_its_pre_grasp():
    m = fk(OWNER["joints"])
    assert np.linalg.norm(m[:3, 3] - OWNER["tip"]) < 0.005, f"his joints give the tip at {m[:3, 3]}"
    turned = math.degrees((Rotation.from_matrix(m[:3, :3]).inv() * Rotation.from_quat(OWNER["q"])).magnitude())
    assert turned < 2.0, f"his joints give the tool turned {turned:.1f} degrees from what he read"
    grasp = pose(OWNER["tip"], OWNER["q"])
    from tulipulation.standing_grasp import back_off

    assert reaches(grasp), "the owner's own grasp is not reached on the model"
    found = {d: reaches(back_off(grasp, d)) for d in (0.10, 0.08, 0.06, 0.04)}
    print("pre-grasp reachable at", found)
    assert found[0.10], f"the pre-grasp 10 cm back is out of reach: {found}"


class Objects:
    def scene_facts(self):
        return [dict(CUP, position=[0.40, 0.12, 0.07])]


def test_the_provider_puts_the_taught_grasp_first_or_says_it_is_out_of_reach(monkeypatch):
    import io
    import json
    import urllib.request

    from test_side_grasps import ranked
    from tulipulation.standing_grasp import PREGRASP, back_off

    t = tg.teach("cup", [CUP], OWNER["tip"], OWNER["q"])["taught"]
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: io.BytesIO(json.dumps({"taught_grasps": {"cup": t}}).encode()))

    def setup(module):
        module.config.project_api = "http://stand-in/projects/p"
        module._objects = Objects()

    where, q = tg.grasp_for(t, [0.40, 0.12, 0.07])
    back = back_off(pose(where, q), PREGRASP).position
    out, module = ranked(lambda p: True, x=0.40, y=0.12, setup=setup)
    first = out.candidates[0].pose.position
    assert module._standing["taught"] == {"thing": "cup", "reachable": True}, module._standing
    assert np.linalg.norm(np.array([first.x, first.y, first.z]) - where) < 1e-6, "the taught grasp is not first"
    # its pre-grasp out of reach where the cup stands now: not offered, and the note says so for grasp_report
    unreachable = lambda p: np.linalg.norm(np.array(p["position"]) - [back.x, back.y, back.z]) > 1e-6
    out, module = ranked(unreachable, x=0.40, y=0.12, setup=setup)
    assert module._standing["taught"] == {"thing": "cup", "reachable": False} and out.candidates, module._standing
    first = out.candidates[0].pose.position
    assert np.linalg.norm(np.array([first.x, first.y, first.z]) - where) > 1e-3
