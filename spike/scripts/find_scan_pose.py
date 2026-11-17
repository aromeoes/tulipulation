"""Search B601 joint poses (j1 = j5 = 0) for a wrist-camera view of the whole bench.

    MUJOCO_GL=egl python scripts/find_scan_pose.py [j6]

j6 = 0 gives a picture turned a quarter turn (the camera sits beside the gripper);
j6 = 1.5708 gives an upright one (far side of the table at the top).

Scores a pose by the smallest margin (pixels) between any target point and the border of
the 640 x 480 picture; targets are the tops and bases of the objects and the bin's corners.
Poses where the arm is in contact with anything, or the camera is under 12 cm from a
target, are skipped.
"""

from __future__ import annotations

import itertools
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mujoco
import numpy as np

from tulip_spike import bench

J6 = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0
model = bench.compose(bench.B601_XML, bench.b601_meshdir())
data = mujoco.MjData(model)
cam = model.camera(f"/{bench.CAMERA_NAME}").id
W, H = 640, 480
f = H / 2 / np.tan(np.radians(model.cam_fovy[cam]) / 2)
targets = np.array(
    [
        [0.33, 0.15, 0.0], [0.33, 0.195, 0.0], [0.33, 0.105, 0.0], [0.33, 0.165, 0.085],  # duck
        [0.3825, 0.0225, 0.045], [0.3825, -0.0225, 0.0], [0.3375, 0.0225, 0.0],  # block
        [0.33, -0.15, 0.20], [0.33, -0.185, 0.0], [0.365, -0.15, 0.0],  # bottle
        [0.09, -0.104, 0.06], [0.09, 0.104, 0.06], [0.25, -0.104, 0.06], [0.25, 0.104, 0.06],  # bin
        [0.17, -0.2475, 0.0], [0.2075, -0.21, 0.0],  # tag
    ]
)
qadr = [model.joint(f"/joint{i}").qposadr[0] for i in range(1, 7)]
best = []
for j2, j3, j4 in itertools.product(
    np.arange(-2.6, 0.0, 0.1), np.arange(-2.6, 0.0, 0.1), np.arange(-1.8, 1.55, 0.1)
):
    data.qpos[qadr] = [0.0, j2, j3, j4, 0.0, J6]
    mujoco.mj_forward(model, data)
    pos, rot = data.cam_xpos[cam], data.cam_xmat[cam].reshape(3, 3)
    if pos[2] < 0.15 or data.xpos[model.body("/end_link").id][2] < 0.08:
        continue
    local = (targets - pos) @ rot  # camera frame: x right, y up, looks along -z
    depth = -local[:, 2]
    if depth.min() < 0.12:
        continue
    u = W / 2 + f * local[:, 0] / depth
    v = H / 2 - f * local[:, 1] / depth
    margin = min(u.min(), W - u.max(), v.min(), H - v.max())
    if margin > 5:
        best.append((margin, depth.max(), j2, j3, j4, pos.copy()))
best.sort(key=lambda item: -item[0])
for margin, far, j2, j3, j4, pos in best[:12]:
    print(f"margin {margin:5.1f} px  farthest {far:.2f} m  joints [0, {j2:.2f}, {j3:.2f}, {j4:.2f}, 0, {J6}]  camera at {np.round(pos, 3)}")
print(len(best), "poses see everything")
