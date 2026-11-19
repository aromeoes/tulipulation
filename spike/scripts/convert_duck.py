"""Convert the Khronos sample duck (glTF, y-up, arbitrary units) into a MuJoCo asset.

    python scripts/convert_duck.py /path/to/Duck.glb

Writes scene/assets/duck.obj (z-up, metres, 8.5 cm tall, base on z = 0, body centred on
the origin, head toward +x) and scene/assets/duck.png (its texture).
"""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import trimesh

HEIGHT_M = 0.085
OUT = Path(__file__).resolve().parents[1] / "scene" / "assets"

scene = trimesh.load(sys.argv[1])
mesh = scene.to_geometry() if hasattr(scene, "to_geometry") else scene.dump(concatenate=True)
vertices = np.asarray(mesh.vertices, dtype=np.float64)
vertices = vertices[:, [0, 2, 1]] * [1.0, -1.0, 1.0]  # y-up to z-up: (x, y, z) -> (x, -z, y)
vertices *= HEIGHT_M / np.ptp(vertices[:, 2])
vertices[:, 2] -= vertices[:, 2].min()
body = vertices[vertices[:, 2] < 0.03]  # the body, without the head
vertices[:, :2] -= (body[:, :2].min(axis=0) + body[:, :2].max(axis=0)) / 2
uv = np.asarray(mesh.visual.uv, dtype=np.float64)
faces = np.asarray(mesh.faces)

lines = ["# Khronos glTF sample model 'Duck' (Sony, SCEA Shared Source License 1.0), rescaled"]
lines += [f"v {x:.5f} {y:.5f} {z:.5f}" for x, y, z in vertices]
lines += [f"vt {u:.5f} {v:.5f}" for u, v in uv]
lines += [f"f {a}/{a} {b}/{b} {c}/{c}" for a, b, c in faces + 1]
(OUT / "duck.obj").write_text("\n".join(lines) + "\n")
mesh.visual.material.baseColorTexture.convert("RGB").save(OUT / "duck.png")
low, high = vertices.min(axis=0), vertices.max(axis=0)
print("duck.obj bounds (m):", np.round(low, 4), np.round(high, 4))
for z0 in np.arange(0.0, HEIGHT_M, 0.01):
    part = vertices[(vertices[:, 2] >= z0) & (vertices[:, 2] < z0 + 0.01)]
    if len(part):
        lo, hi = part.min(axis=0), part.max(axis=0)
        print(f"  z {z0 * 100:.0f} cm: x {lo[0] * 100:+.1f}..{hi[0] * 100:+.1f}  y {lo[1] * 100:+.1f}..{hi[1] * 100:+.1f}")
