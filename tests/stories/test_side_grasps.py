"""Grasps beside the top-down one, offline (2026-11-24: on the real B601 a cup at 0.51 m was out of reach from above).

- around() offers angled and horizontal grasps approaching from the arm's side, with the tool's axes as the
  gripper needs them (z the approach, y the fingers' closing, horizontal), the pads at the cup's body, the
  fingertips clear of the table, and only where the object fits between the open fingers.
- On the B601's own model (its URDF, the planner's joint limits), solved here with a plain least-squares inverse
  kinematics: from above the cup at 0.518 m is out of reach and a side grasp (and its pre-grasp) is not.
- The provider ranks by the planner's reach: reachable first, top-down first among them; none reachable, none offered.
"""
from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

sg = pytest.importorskip("tulipulation.standing_grasp")
from tulipulation import arms  # noqa: E402

AIM = arms.spec("b601", real=True).grasp_aim


def cup(x=0.51, y=-0.03, w=0.10, d=0.08, h=0.08, n=2000, seed=0) -> np.ndarray:
    """Points on a box-shaped cup standing on the table (z 0), as the camera's cloud with its shadow would be."""
    rng = np.random.default_rng(seed)
    p = rng.uniform([-d / 2, -w / 2, 0.0], [d / 2, w / 2, h], (n, 3))
    return p + [x, y, 0.0]


def axes(pose):
    o = pose.orientation
    return Rotation.from_quat([o.x, o.y, o.z, o.w]).as_matrix()


def test_angled_and_side_grasps_have_the_gripper_s_axes_and_clear_the_table():
    points = cup(w=0.05, d=0.05)
    offered = sg.around(points, 0.0, 0.08, AIM, 0.10)
    kinds = [k for k, _ in offered]
    assert kinds == [f"{k} {t}" for k in ("angled", "low", "side") for t in ("+0", "+25", "-25")], kinds
    centre = points[:, :2].mean(axis=0)
    for kind, pose in offered:
        m = axes(pose)
        approach, closing = m[:, 2], m[:, 1]
        assert abs(closing[2]) < 1e-6, f"{kind}: the fingers do not close horizontally"
        away = np.array([pose.position.x, pose.position.y]) @ approach[:2]
        assert approach[:2] @ centre > 0, f"{kind}: approaches from the far side"
        tilt = math.degrees(math.acos(-approach[2]))
        assert abs(tilt - {"angled": 45, "low": 70, "side": 90}[kind.split()[0]]) < 1e-6, (kind, tilt)
        pad = np.array([pose.position.x, pose.position.y, pose.position.z]) - approach * AIM["pad_behind_tcp"]
        assert 0.0 < pad[2] < 0.08, f"{kind}: the pads are not at the cup's body ({pad[2]:.3f} m)"
        assert pose.position.z + approach[2] * AIM["fingertip_reach"] > 0.0, f"{kind}: the fingertips go into the table"
    # the owner's teleop grasp of the cup (gripper forward) is the side grasp from the base's direction
    owner = Rotation.from_quat([0.714, -0.053, 0.698, 0.0]).as_matrix()
    side = axes(dict(offered)["side +0"])
    assert math.degrees(math.acos(np.clip(owner[:, 2] @ side[:, 2], -1, 1))) < 10 and abs(owner[:, 1] @ side[:, 1]) > 0.98


def test_an_object_wider_than_the_open_fingers_gets_no_side_grasp_across_it():
    assert sg.around(cup(w=0.12, d=0.12), 0.0, 0.08, AIM, 0.10) == []
    # the owner's cup: 10 cm across one way, 8 the other; from the front the fingers close across its 10 cm side
    kinds = [k for k, _ in sg.around(cup(w=0.10, d=0.08), 0.0, 0.08, AIM, 0.10)]
    assert kinds == [], f"a 10 cm side in a 10 cm opening with margins: {kinds}"
    kinds = [k for k, _ in sg.around(cup(w=0.08, d=0.10), 0.0, 0.08, AIM, 0.10)]
    assert "side +0" in kinds, kinds


# ---- the B601's own model: reach, by a plain inverse kinematics on its URDF ----
MODEL = arms.spec("b601", real=True).model.model.load()
BY = {j.name: j for j in MODEL.joints}
CHAIN = [BY[f"arm/joint{k}"] for k in range(1, 7)] + [BY["tcp_joint"]]
LIMITS = np.array([[BY[f"arm/joint{k}"].lower, BY[f"arm/joint{k}"].upper] for k in range(1, 7)])


def fk(q) -> np.ndarray:
    m = np.eye(4)
    for k, j in enumerate(CHAIN):
        t = np.eye(4)
        t[:3, :3] = Rotation.from_euler("xyz", j.origin_rpy).as_matrix()
        t[:3, 3] = j.origin_xyz
        m = m @ t
        if k < 6:
            r = np.eye(4)
            r[:3, :3] = Rotation.from_rotvec(np.array(j.axis) * q[k]).as_matrix()
            m = m @ r
    return m


def reaches(pose, tries=40) -> bool:
    target = np.eye(4)
    target[:3, :3] = axes(pose)
    target[:3, 3] = [pose.position.x, pose.position.y, pose.position.z]
    rng = np.random.default_rng(1)
    for _ in range(tries):
        q0 = rng.uniform(LIMITS[:, 0], LIMITS[:, 1])

        def err(q):
            m = fk(q)
            return np.concatenate([(m[:3, 3] - target[:3, 3]) * 10, Rotation.from_matrix(m[:3, :3] @ target[:3, :3].T).as_rotvec()])

        r = least_squares(err, q0, bounds=(LIMITS[:, 0], LIMITS[:, 1]))
        if np.linalg.norm(r.fun[:3]) / 10 < 0.003 and np.linalg.norm(r.fun[3:]) < 0.03:
            return True
    return False


def test_on_the_b601_s_model_the_far_cup_is_out_of_reach_from_above_and_in_reach_from_the_side():
    from dimos.msgs.geometry_msgs.Pose import Pose
    from dimos.msgs.geometry_msgs.Quaternion import Quaternion
    from dimos.msgs.geometry_msgs.Vector3 import Vector3

    top = Pose(Vector3(0.518, -0.031, 0.052), Quaternion(-0.754, 0.657, 0.0, 0.0))
    assert not reaches(top), "the top-down grasp the real arm could not reach is reached on the model"
    near_top = Pose(Vector3(0.45, -0.031, 0.052), Quaternion(-0.754, 0.657, 0.0, 0.0))
    assert reaches(near_top), "top-down at 0.45 m should be reachable (the planner reaches it up to 0.48 m)"
    offered = sg.around(cup(x=0.51, w=0.08, d=0.10), 0.0, 0.08, AIM, 0.10)
    both = {kind: reaches(pose) and reaches(sg.back_off(pose, sg.PREGRASP)) for kind, pose in offered}
    assert both["angled +0"] and both["low +0"], f"the far cup cannot be taken from the side at all: {both}"
    # a horizontal grasp this low is reached, its pre-grasp 10 cm back is not: the ranking must put it after
    assert reaches(dict(offered)["side +0"]) and not both["side +0"], both


class FakeReach:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def door_reach(self, poses):
        self.asked.append(poses)
        return [self.answer(p) for p in poses]


def ranked(answer, x=0.51, y=-0.03, setup=None):
    from dimos.msgs.geometry_msgs.Pose import Pose
    from dimos.msgs.geometry_msgs.Quaternion import Quaternion
    from dimos.msgs.geometry_msgs.Vector3 import Vector3
    from dimos.msgs.manipulation_msgs.GraspCandidate import GraspCandidate
    from dimos.msgs.manipulation_msgs.GraspCandidateArray import GraspCandidateArray
    from dimos.msgs.std_msgs.Header import Header
    from dimos.msgs.sensor_msgs.PointCloud2 import PointCloud2
    import open3d as o3d

    module = object.__new__(sg.StandingGrasp)
    module.config = sg.StandingGraspConfig(**AIM)
    module._reach = FakeReach(answer)
    module._standing = {}
    module._objects = None
    if setup:
        setup(module)
    stock = GraspCandidateArray(Header(1.0, "world"), [GraspCandidate(Pose(Vector3(0.518, -0.031, 0.052), Quaternion(-0.754, 0.657, 0.0, 0.0)), score=1.0)])
    cloud = o3d.geometry.PointCloud()
    cloud.points = o3d.utility.Vector3dVector(cup(x=x, y=y, w=0.08, d=0.10))
    out = module._ranked(stock, PointCloud2(cloud, frame_id="world", ts=1.0))
    return out, module


def test_the_provider_ranks_by_the_planner_s_reach_and_offers_nothing_out_of_reach():
    far = lambda p: p["position"][0] < 0.48 or abs(p["orientation"][3]) > 0.1 or abs(p["orientation"][2]) > 0.3   # top-down out of reach
    out, module = ranked(lambda p: not (abs(p["orientation"][0]) > 0.6 and abs(p["orientation"][1]) > 0.6))
    first = axes(out.candidates[0].pose)[:, 2]
    assert first[2] > -0.9, "an unreachable top-down grasp was offered first"
    assert all(o["kind"] != "top-down" or not o["reachable"] for o in module._standing["offered"])
    out, module = ranked(lambda p: True)
    assert axes(out.candidates[0].pose)[:, 2][2] < -0.99 and len(out.candidates) > 1, "reachable top-down is not first"
    out, module = ranked(lambda p: False)
    assert out.candidates == [] and module._standing["unreachable"], "candidates offered that the arm cannot reach"
