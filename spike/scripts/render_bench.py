"""Load the bench (optionally with an arm) in plain MuJoCo, settle it, save pictures.

    MUJOCO_GL=egl python scripts/render_bench.py [--arm b601|openyam|xarm7] [--joints j1,...]

Writes images/bench_<camera>.png and prints where the objects come to rest.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

os.environ.setdefault("MUJOCO_GL", "egl")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import mujoco
import numpy as np

from tulip_spike import bench

parser = argparse.ArgumentParser()
parser.add_argument("--arm", choices=["none", "b601", "openyam", "xarm7"], default="none")
parser.add_argument("--joints", default="", help="start pose; the arm's first actuators, in order")
parser.add_argument("--tag", default="")
args = parser.parse_args()

DEFAULT_JOINTS = {
    "b601": "0,-0.5,-1.25,1.5,0.3,1.5708",
    "openyam": "0,0.3,1.35,-1.6,0,0",
    "xarm7": "0,-0.8866,0,1.162,0,2.047,0",
}
model = bench.compose(*bench.arm_files(args.arm), bench.MOUNT_Z[args.arm]) if args.arm != "none" else bench.compose()
data = mujoco.MjData(model)
if args.arm != "none":
    joints = [float(v) for v in (args.joints or DEFAULT_JOINTS[args.arm]).split(",")]
    for i, value in enumerate(joints):
        # Actuator i drives arm joint i (MjSpec.attach names the arm's elements "/joint1", ...).
        data.qpos[model.jnt_qposadr[model.actuator_trnid[i, 0]]] = value
        data.ctrl[i] = value
for _ in range(1000):  # 2 s
    mujoco.mj_step(model, data)
print(f"bodies {model.nbody}  joints {model.njnt}  actuators {model.nu}  cameras {model.ncam}")
for name in (*bench.LAYOUT, "bin"):
    body = data.body(name)
    print(f"{name:7s} pos {np.round(body.xpos, 4)}  speed {np.linalg.norm(body.cvel[3:]):.4f} m/s")

images = bench.SPIKE_DIR / "images"
images.mkdir(exist_ok=True)
if args.arm != "none":
    reached = [float(data.qpos[model.jnt_qposadr[model.actuator_trnid[i, 0]]]) for i in range(len(joints))]
    print("arm joints after 2 s:", np.round(reached, 3).tolist(), " asked:", joints)
cameras = ["overview", "topdown"] + ([f"/{bench.CAMERA_NAME}"] if args.arm != "none" else [])
for camera in cameras:
    width, height = (640, 480) if camera.startswith("/") else (960, 720)
    renderer = mujoco.Renderer(model, height=height, width=width)
    renderer.update_scene(data, camera=camera)
    name = f"bench{'_' + args.arm if args.arm != 'none' else ''}_{camera.lstrip('/')}{args.tag}.png"
    cv2.imwrite(str(images / name), cv2.cvtColor(renderer.render(), cv2.COLOR_RGB2BGR))
    renderer.close()
    print("wrote", images / name)
