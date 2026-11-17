"""Make an upright mug from DimOS's cup mesh.

    python scripts/convert_mug.py <dimos>/data/xarm_grasp_sim/assets/manip/cup.obj

That mesh is a mug lying on its handle (axis along y, opening toward -y) and squashed
(11 cm wide, 7 cm high). This stands it up, makes the body round (8.2 cm across the rim,
9.5 cm tall), puts the body's axis on the origin with the underside on z = 0 and the
handle toward -y, and writes scene/assets/mug.obj.
"""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import trimesh

DIAMETER_M, HEIGHT_M = 0.082, 0.095
OUT = Path(__file__).resolve().parents[1] / "scene" / "assets" / "mug.obj"

mesh = trimesh.load(sys.argv[1], force="mesh")
v = np.asarray(mesh.vertices, dtype=np.float64)
v = np.column_stack([v[:, 0], v[:, 2], -v[:, 1]])  # rotate -90 deg about x: opening up, handle to -y
# The body is everything except the handle, which hangs off toward -y. The body is symmetric
# in x, so its radius along y is measured on the side away from the handle.
x_radius = np.ptp(v[:, 0]) / 2
y_far = v[:, 1].max()
x_mid = (v[:, 0].min() + v[:, 0].max()) / 2
# In the source the body's cross-section is an ellipse; its y radius is unknown until the
# axis is found, so take the axis from the rim (top 5 mm), which the handle does not reach.
rim = v[v[:, 2] > v[:, 2].max() - 0.005]
y_mid = (rim[:, 1].min() + rim[:, 1].max()) / 2
y_radius = y_far - y_mid
v[:, 0] = (v[:, 0] - x_mid) * (DIAMETER_M / 2) / x_radius
v[:, 1] = (v[:, 1] - y_mid) * (DIAMETER_M / 2) / y_radius
v[:, 2] = (v[:, 2] - v[:, 2].min()) * HEIGHT_M / np.ptp(v[:, 2])
out = trimesh.Trimesh(vertices=v, faces=mesh.faces, process=False)
out.export(OUT)
print("mug.obj bounds (m):", np.round(out.bounds, 4).tolist())
