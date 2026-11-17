"""Load the bench (optionally with the B601) in plain MuJoCo, settle it, save pictures.

    MUJOCO_GL=egl python scripts/render_bench.py [--arm b601] [--joints j1,...,j6]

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
parser.add_argument("--arm", choices=["none", "b601"], default="none")
parser.add_argument("--joints", default="0,-1.61,-1.63,1.5,0,0")
parser.add_argument("--tag", default="")
args = parser.parse_args()

if args.arm == "b601":
    model = bench.compose(bench.B601_XML, bench.b601_meshdir())
else:
    model = bench.compose()
data = mujoco.MjData(model)
if args.arm == "b601":
    joints = [float(v) for v in args.joints.split(",")]
    for i, value in enumerate(joints):
        # MjSpec.attach without a prefix names the arm's elements "/joint1", "/wrist_camera", ...
        data.qpos[model.joint(f"/joint{i + 1}").qposadr[0]] = value
        data.ctrl[i] = value
for _ in range(1000):  # 2 s
    mujoco.mj_step(model, data)
print(f"bodies {model.nbody}  joints {model.njnt}  actuators {model.nu}  cameras {model.ncam}")
for name in bench.OBJECTS:
    body = data.body(name)
    print(f"{name:7s} pos {np.round(body.xpos, 4)}  speed {np.linalg.norm(body.cvel[3:]):.4f} m/s")

images = bench.SPIKE_DIR / "images"
images.mkdir(exist_ok=True)
cameras = ["overview", "topdown"] + ([f"/{bench.CAMERA_NAME}"] if args.arm == "b601" else [])
for camera in cameras:
    width, height = (640, 480) if camera.startswith("/") else (960, 720)
    renderer = mujoco.Renderer(model, height=height, width=width)
    renderer.update_scene(data, camera=camera)
    name = f"bench{'_' + args.arm if args.arm != 'none' else ''}_{camera.lstrip('/')}{args.tag}.png"
    cv2.imwrite(str(images / name), cv2.cvtColor(renderer.render(), cv2.COLOR_RGB2BGR))
    renderer.close()
    print("wrote", images / name)
