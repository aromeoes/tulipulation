"""Offline: the real views' pictures and hand poses, solved with the app's own functions, and with a free board scale.

usage: analyse.py FOLDER
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

sys.path.insert(0, "/home/tule/dimos/dim-playground/tulipulation-app/src")
from tulipulation import hand_eye  # noqa: E402

folder = Path(sys.argv[1])
out = json.loads((folder / "out.json").read_text())
K = np.array([[980.0908, 0, 644.5108], [0, 980.0908, 364.6350], [0, 0, 1.0]])
INNER, SQUARE = (9, 6), 0.024
points = hand_eye.board_points(INNER, SQUARE)

samples, views, per_view = [], [], []
for grab in out["grabs"]:
    picture = cv2.imread(str(folder / f"view{grab['view']:02d}.png"), cv2.IMREAD_GRAYSCALE)
    try:
        corners = hand_eye.find_board(picture, INNER)
    except RuntimeError as error:
        print("view", grab["view"], error)
        continue
    pose, error = hand_eye.board_pose(corners, points, K, None)
    tip = grab["tip"]
    hand = np.eye(4)
    hand[:3, :3] = Rotation.from_quat(tip["orientation"]).as_matrix()
    hand[:3, 3] = tip["position"]
    samples.append((hand, pose))
    views.append((corners, K, None, points))
    per_view.append((grab["view"], round(error, 2), round(float(np.linalg.norm(pose[:3, 3])), 3)))
print("views", len(samples), "own fit px / distance m:", per_view)
result = hand_eye.solve(samples, views, "b601", "tcp")
print("app solve:", {k: result[k] for k in ("pass", "reprojection_px", "error_mm", "translation_xyz", "tag_world")})


def fit(free_scale: bool, free_focal: bool):
    x0, _ = hand_eye.solve_hand_eye(samples)
    world_T_board = np.mean([h @ x0 @ t for h, t in samples], axis=0)
    world_T_board[:3, :3] = (samples[0][0] @ x0 @ samples[0][1])[:3, :3]

    def pack(m):
        return np.concatenate([Rotation.from_matrix(m[:3, :3]).as_rotvec(), m[:3, 3]])

    def unpack(v):
        m = np.eye(4)
        m[:3, :3] = Rotation.from_rotvec(v[:3]).as_matrix()
        m[:3, 3] = v[3:6]
        return m

    def residuals(p):
        x, w = unpack(p[:6]), unpack(p[6:12])
        scale = p[12] if free_scale else 1.0
        focal = p[13] if free_focal else 1.0
        k = K.copy()
        k[0, 0] *= focal
        k[1, 1] *= focal
        res = []
        for (hand, _), (corners, _, _, obj) in zip(samples, views):
            c_T_b = np.linalg.inv(hand @ x) @ w
            proj, _ = cv2.projectPoints(obj * scale, cv2.Rodrigues(c_T_b[:3, :3])[0], c_T_b[:3, 3], k, None)
            res.append((proj.reshape(-1, 2) - corners).ravel())
        return np.concatenate(res)

    start = np.concatenate([pack(x0), pack(world_T_board), [1.0, 1.0]])
    solved = least_squares(residuals, start, loss="soft_l1", f_scale=2.0, max_nfev=400)
    rms = float(np.sqrt(np.mean(solved.fun ** 2)))
    x = unpack(solved.x[:6])
    return rms, solved.x[12], solved.x[13], x[:3, 3], unpack(solved.x[6:12])[:3, 3]


for free_scale, free_focal in ((False, False), (True, False), (False, True)):
    rms, scale, focal, t, board = fit(free_scale, free_focal)
    print(f"scale free {free_scale}, focal free {free_focal}: rms {rms:.2f} px, square {SQUARE * scale * 1000:.2f} mm, focal x{focal:.4f}, camera {np.round(t, 4)}, board origin {np.round(board, 4)}")


# ---- the arm's own model: does a zero offset on the joints explain the views? ----
from tulipulation import arms  # noqa: E402

model = arms.spec("b601", real=True).model.model.load()
by = {j.name: j for j in model.joints}
CHAIN = [by[f"arm/joint{k}"] for k in range(1, 7)] + [by["tcp_joint"]]


def origin(j):
    m = np.eye(4)
    m[:3, :3] = Rotation.from_euler("xyz", j.origin_rpy).as_matrix()
    m[:3, 3] = j.origin_xyz
    return m


def fk(q, offsets=np.zeros(6)):
    m = np.eye(4)
    for k, j in enumerate(CHAIN):
        m = m @ origin(j)
        if k < 6:
            r = np.eye(4)
            r[:3, :3] = Rotation.from_rotvec(np.array(j.axis) * (q[k] + offsets[k])).as_matrix()
            m = m @ r
    return m


grabs = [g for g in out["grabs"] if any(v == g["view"] for v, _, _ in per_view)]
check = max(np.linalg.norm(fk(g["joints"])[:3, 3] - np.array(g["tip"]["position"])) for g in grabs)
print(f"FK against the planner's tip: {check * 1000:.2f} mm at most")


def fit_offsets(which):
    x0, _ = hand_eye.solve_hand_eye(samples)
    world_T_board = np.mean([h @ x0 @ t for h, t in samples], axis=0)
    world_T_board[:3, :3] = (samples[0][0] @ x0 @ samples[0][1])[:3, :3]

    def pack(m):
        return np.concatenate([Rotation.from_matrix(m[:3, :3]).as_rotvec(), m[:3, 3]])

    def unpack(v):
        m = np.eye(4)
        m[:3, :3] = Rotation.from_rotvec(v[:3]).as_matrix()
        m[:3, 3] = v[3:6]
        return m

    def residuals(p):
        x, w = unpack(p[:6]), unpack(p[6:12])
        offsets = np.zeros(6)
        offsets[which] = p[12:12 + len(which)]
        res = []
        for g, (corners, _, _, obj) in zip(grabs, views):
            c_T_b = np.linalg.inv(fk(g["joints"], offsets) @ x) @ w
            proj, _ = cv2.projectPoints(obj, cv2.Rodrigues(c_T_b[:3, :3])[0], c_T_b[:3, 3], K, None)
            res.append((proj.reshape(-1, 2) - corners).ravel())
        return np.concatenate(res)

    start = np.concatenate([pack(x0), pack(world_T_board), np.zeros(len(which))])
    solved = least_squares(residuals, start, loss="soft_l1", f_scale=2.0, max_nfev=600)
    return float(np.sqrt(np.mean(solved.fun ** 2))), np.degrees(solved.x[12:]), unpack(solved.x[:6])[:3, 3]


for which in ([], [1], [2], [3], [1, 2, 3], [0, 1, 2, 3, 4, 5]):
    rms, offsets, t = fit_offsets(which)
    print(f"free joints {[w + 1 for w in which]}: rms {rms:.2f} px, offsets (deg) {np.round(offsets, 2)}, camera {np.round(t, 4)}")
