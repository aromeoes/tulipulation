"""Offline: which explanation brings the real calibration's views into agreement? (2026-11-24, run D's pictures and
hand poses, kept by real_calibration_run.py with GRAB=1.)

usage: real_calibration_explain.py FOLDER

Each model is fitted to every inner corner of every view (least squares, soft L1), with the camera's pose on its link
and the board's pose in the world free, plus the model's own extra parameters. Reported: the RMS reprojection, how far
apart the views put the board's origin (mm, each view's own pose of the board carried into the world), and the
extra parameters.
"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from tulipulation import arms, hand_eye

folder = Path(sys.argv[1])
out = json.loads((folder / "out.json").read_text())
K0 = np.array([[980.0908, 0, 644.5108], [0, 980.0908, 364.6350], [0, 0, 1.0]])   # the run's camera_info
INNER, SQUARE = (9, 6), 0.024
OBJ = hand_eye.board_points(INNER, SQUARE)
model = arms.spec("b601", real=True).model.model.load()
BY = {j.name: j for j in model.joints}
CHAIN = [BY[f"arm/joint{k}"] for k in range(1, 7)] + [BY["tcp_joint"]]

# ---- the data: corners per view and the joints the hand pose was computed from ----
VIEWS = []
for grab in out["grabs"]:
    picture = cv2.imread(str(folder / f"view{grab['view']:02d}.png"), cv2.IMREAD_GRAYSCALE)
    try:
        corners = hand_eye.find_board(picture, INNER)
    except RuntimeError:
        continue
    own, error = hand_eye.board_pose(corners, OBJ, K0, None)
    VIEWS.append({"view": grab["view"], "q": np.array(grab["joints"]), "tip": grab["tip"], "corners": corners, "own": own, "own_px": error})


def T(xyz, rpy) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = Rotation.from_euler("xyz", rpy).as_matrix()
    m[:3, 3] = xyz
    return m


def rot(axis, angle) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = Rotation.from_rotvec(np.array(axis, dtype=float) * angle).as_matrix()
    return m


def frames(q, offsets=None, lengths=None) -> list[np.ndarray]:
    """world <- link k for k = 1..6 (after each joint's rotation), then world <- tcp."""
    offsets = np.zeros(6) if offsets is None else offsets
    m, out_ = np.eye(4), []
    for k, j in enumerate(CHAIN):
        xyz = np.array(j.origin_xyz) + (lengths[k] if lengths is not None else 0.0)
        m = m @ T(xyz, j.origin_rpy)
        if k < 6:
            m = m @ rot(j.axis, q[k] + offsets[k])
        out_.append(m.copy())
    return out_


assert max(np.linalg.norm(frames(v["q"])[6][:3, 3] - v["tip"]["position"]) for v in VIEWS) < 1e-6


def pack(m):
    return np.concatenate([Rotation.from_matrix(m[:3, :3]).as_rotvec(), m[:3, 3]])


def unpack(v):
    m = np.eye(4)
    m[:3, :3] = Rotation.from_rotvec(v[:3]).as_matrix()
    m[:3, 3] = v[3:6]
    return m


def start_for(link: int):
    """Closed-form hand-eye on the chosen link, as the starting point."""
    samples = [(frames(v["q"])[link], v["own"]) for v in VIEWS]
    x0, _ = hand_eye.solve_hand_eye(samples)
    w0 = samples[0][0] @ x0 @ samples[0][1]
    return x0, w0


def fit(name: str, link: int = 6, extra: int = 0, hand=None, camera=None, bounds_extra=None, prior=None):
    """`hand(v, p_extra)` -> world <- link for a view; `camera(p_extra)` -> (K, dist)."""
    hand = hand or (lambda v, e: frames(v["q"])[link])
    camera = camera or (lambda e: (K0, None))
    x0, w0 = start_for(link)
    p0 = np.concatenate([pack(x0), pack(w0), np.zeros(extra) if prior is None else prior])

    def residuals(p):
        x, w, e = unpack(p[:6]), unpack(p[6:12]), p[12:]
        k, dist = camera(e)
        res = []
        for v in VIEWS:
            c_T_b = np.linalg.inv(hand(v, e) @ x) @ w
            proj, _ = cv2.projectPoints(OBJ, cv2.Rodrigues(c_T_b[:3, :3])[0], c_T_b[:3, 3], k, dist)
            res.append((proj.reshape(-1, 2) - v["corners"]).ravel())
        return np.concatenate(res)

    lo = np.full(p0.size, -np.inf)
    hi = np.full(p0.size, np.inf)
    if bounds_extra is not None:
        lo[12:], hi[12:] = bounds_extra
    solved = least_squares(residuals, p0, loss="soft_l1", f_scale=2.0, max_nfev=3000, bounds=(lo, hi))
    x, e = unpack(solved.x[:6]), solved.x[12:]
    k, dist = camera(e)
    # each view's own board pose (with this model's camera) carried into the world: how far apart they put it
    places = []
    for v in VIEWS:
        own = v["own"]
        if camera is not None and extra and k is not K0:
            own, _ = hand_eye.board_pose(v["corners"], OBJ, k, dist)
        places.append((hand(v, e) @ x @ own)[:3, 3])
    spread = float(np.linalg.norm(np.std(places, axis=0)) * 1000)
    per_view = np.sqrt(np.mean(solved.fun.reshape(len(VIEWS), -1) ** 2, axis=1))
    rms = float(np.sqrt(np.mean(solved.fun ** 2)))
    return {"model": name, "rms_px": round(rms, 2), "spread_mm": round(spread, 1), "extra": [round(float(v), 5) for v in e], "per_view_px": [round(float(v), 1) for v in per_view], "camera_on_link": [round(float(v), 4) for v in x[:3, 3]]}


def gravity_torques(q) -> np.ndarray:
    """Gravity torque (N m) on joints 2, 3, 4 from the URDF's link masses at q."""
    root = ET.fromstring(model.xml)
    masses = {}
    for link in root.iter("link"):
        inertial = link.find("inertial")
        if inertial is None:
            continue
        mass = float(inertial.find("mass").get("value"))
        o = inertial.find("origin")
        masses[link.get("name")] = (mass, np.array([float(v) for v in (o.get("xyz") if o is not None else "0 0 0").split()]))
    f = frames(q)
    centres = {f"link{k + 1}": f[k] for k in range(6)}
    out_ = []
    for joint in (1, 2, 3):   # joints 2, 3, 4 (0-based 1, 2, 3)
        axis = f[joint][:3, :3] @ np.array(CHAIN[joint].axis)
        origin = f[joint][:3, 3]
        torque = 0.0
        for k in range(joint + 1, 7):
            name = f"link{k}" if k <= 6 else None
            if name not in masses or name not in centres:
                continue
            mass, local = masses[name]
            centre = (centres[name] @ np.append(local, 1.0))[:3]
            torque += float(np.dot(np.cross(centre - origin, np.array([0, 0, -9.81 * mass])), axis))
        out_.append(torque)
    return np.array(out_)


results = []
results.append(fit("as built: camera on the tcp (link6)", 6))
# 1. the camera on another link
results.append(fit("1. camera on link5 (before joint 6)", 4))
results.append(fit("1. camera on link4 (before joint 5)", 3))
# 2. time: the hand pose is one taken at rest; the module's own solve (tf at each picture's time) gave the same numbers
# 3. gravity sag: joint 2, 3, 4 offsets proportional to their gravity torque
torques = {v["view"]: gravity_torques(v["q"]) for v in VIEWS}


def sagging(v, e):
    offsets = np.zeros(6)
    offsets[1:4] = e[:3] * torques[v["view"]]
    return frames(v["q"], offsets)[6]


results.append(fit("3. joints 2-4 sag with gravity torque (rad per N m)", hand=sagging, extra=3))
# 4. link lengths free within 5 mm (joints 2..6 and the tcp)


def lengths_free(v, e):
    lengths = np.zeros((7, 3))
    lengths[1:7] = e.reshape(6, 3)
    return frames(v["q"], None, lengths)[6]


results.append(fit("4. link lengths free within 5 mm", hand=lengths_free, extra=18, bounds_extra=(np.full(18, -0.005), np.full(18, 0.005))))
# 5. the colour camera's intrinsics free (fx, fy, cx, cy, k1, k2)


def intrinsics(e):
    k = K0.copy()
    k[0, 0] *= 1 + e[0]
    k[1, 1] *= 1 + e[1]
    k[0, 2] += e[2]
    k[1, 2] += e[3]
    return k, np.array([e[4], e[5], 0.0, 0.0, 0.0])


results.append(fit("5. intrinsics free (fx, fy, cx, cy, k1, k2)", camera=intrinsics, extra=6))
# for comparison: the joint zeros free (the explanation the owner doubts)


def zeros_free(v, e):
    return frames(v["q"], e)[6]


results.append(fit("joint zeros free (all six)", hand=zeros_free, extra=6))
reach = {v["view"]: round(float(np.linalg.norm(frames(v["q"])[6][:2, 3])), 3) for v in VIEWS}
print(json.dumps({"views": [v["view"] for v in VIEWS], "own_px": [round(v["own_px"], 2) for v in VIEWS], "reach_m": reach,
                  "gravity_torque_j2_j3_j4": {k: [round(float(t), 2) for t in v] for k, v in torques.items()}}, indent=None))
for r in results:
    print(json.dumps(r))

# ---- is one view the trouble? each view left out in turn, for the model as built and for the gravity model ----
if "--leave-one-out" in sys.argv:
    every = list(VIEWS)
    for left in every:
        VIEWS[:] = [v for v in every if v is not left]
        a = fit("as built", 6)
        g = fit("gravity", hand=sagging, extra=3)
        print(json.dumps({"left_out": left["view"], "as_built_px": a["rms_px"], "as_built_mm": a["spread_mm"], "gravity_px": g["rms_px"], "gravity_mm": g["spread_mm"], "gravity_k": g["extra"]}))
    VIEWS[:] = every

# ---- combinations: gravity sag with the link lengths, and with backlash-like zero offsets on joints 1, 5, 6 ----
if "--combined" in sys.argv:
    def sag_and_lengths(v, e):
        offsets = np.zeros(6)
        offsets[1:4] = e[:3] * torques[v["view"]]
        lengths = np.zeros((7, 3))
        lengths[1:7] = e[3:].reshape(6, 3)
        return frames(v["q"], offsets, lengths)[6]

    lo = np.concatenate([np.full(3, -np.inf), np.full(18, -0.005)])
    hi = np.concatenate([np.full(3, np.inf), np.full(18, 0.005)])
    print(json.dumps(fit("3+4. gravity sag and link lengths within 5 mm", hand=sag_and_lengths, extra=21, bounds_extra=(lo, hi))))

    def sag_and_zeros(v, e):
        offsets = np.zeros(6)
        offsets[1:4] = e[:3] * torques[v["view"]]
        offsets[[0, 4, 5]] += e[3:6]
        return frames(v["q"], offsets)[6]

    print(json.dumps(fit("3. gravity sag and zero offsets on joints 1, 5, 6", hand=sag_and_zeros, extra=6)))
