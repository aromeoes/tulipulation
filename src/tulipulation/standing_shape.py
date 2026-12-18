"""A standing thing's shape from the flat points a camera without depth gives it (2026-12-17).

The OpenYAM's wrist camera has no depth: table_depth.py gives every pixel the distance to one plane, a typical
object's mid-height above the table, so a scanned thing's points are its outline cast from the camera onto that plane.
A thing much taller than that lands behind where it stands and spreads wider than it is: on the real arm a mate cup
9.9 cm tall, 7.5 cm across at its rim, standing 45.2 cm from the base, came out at 48.7 cm and 16.5 x 10 cm, so the
grasp provider found it too wide for the 10 cm opening at every angle but straight down, and straight down a 2 cm
thing that far out was out of reach.

Cast from one point onto a plane, a horizontal circle stays a circle. So a round thing standing on the table (a cup,
a can, a bottle, a jar) casts the outline of two circles, its foot and its rim, both centred on one line from under
the camera; where the foot's circle lies gives the place, the rim's gives the height. `fit` finds the round thing
whose cast outline covers the flat points best, and `points` gives its surface, standing on the table, in place of
them. A thing that is not round and upright (a pen lying down, a charger) does not fit, and keeps its flat points.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

#: The grid the outlines are compared on, metres.
CELL = 0.002
#: The least overlap (intersection over union) of the cast outline with the flat points for the shape to be used.
GOOD = 0.85
#: Lower than this, a thing is as flat as the plane assumes: its flat points stand.
TALLER_THAN = 0.035
#: The fewest flat points worth fitting.
FEWEST = 40


def _hull(points: np.ndarray) -> np.ndarray:
    import cv2

    return cv2.convexHull(points.astype(np.float32)).reshape(-1, 2)


def _disc(centre: np.ndarray, radius: float, n: int = 48) -> np.ndarray:
    a = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    return np.column_stack([centre[0] + radius * np.cos(a), centre[1] + radius * np.sin(a)])


def cast(foot_xy: np.ndarray, foot_r: float, rim_r: float, height: float, camera: np.ndarray, table_z: float, plane_z: float) -> np.ndarray | None:
    """The outline on the plane `plane_z` of a round thing standing on the table, cast from the camera (world x, y, z):
    the hull of its foot's and its rim's circles. None when its rim is not below the camera."""
    above_table, above_plane = camera[2] - table_z, camera[2] - plane_z
    if above_table - height < 0.02:
        return None
    s_foot, s_rim = above_plane / above_table, above_plane / (above_table - height)
    c = camera[:2]
    foot = _disc(c + (foot_xy - c) * s_foot, foot_r * s_foot)
    rim = _disc(c + (foot_xy - c) * s_rim, rim_r * s_rim)
    return _hull(np.vstack([foot, rim]))


#: The directions the outlines are compared along.
DIRECTIONS = np.linspace(0.0, 2.0 * math.pi, 96, endpoint=False)


def overlap(a: np.ndarray, b: np.ndarray) -> float:
    """Intersection over union of two outlines (polygons, world x, y), on a CELL grid."""
    import cv2

    low = np.minimum(a.min(axis=0), b.min(axis=0)) - 0.01
    size = np.ceil((np.maximum(a.max(axis=0), b.max(axis=0)) + 0.01 - low) / CELL).astype(int) + 1

    def raster(poly: np.ndarray) -> np.ndarray:
        grid = np.zeros((int(size[1]), int(size[0])), np.uint8)
        cv2.fillPoly(grid, [np.round((poly - low) / CELL).astype(np.int32)], 1)
        return grid

    ra, rb = raster(a), raster(b)
    union = np.logical_or(ra, rb).sum()
    return float(np.logical_and(ra, rb).sum()) / float(union) if union else 0.0


def fit(flat_xy: np.ndarray, camera: np.ndarray, table_z: float, plane_z: float) -> dict[str, Any] | None:
    """The round standing thing whose cast outline covers these flat points (world x, y on the plane `plane_z`) best,
    seen from `camera` (world x, y, z): {"foot_xy", "foot_r", "rim_r", "height", "overlap"}. None when it cannot be told.

    Two outlines match when they reach as far in every direction (their support functions): the cast of the foot's
    and the rim's circles reaches max(centre . n + radius) along n, smooth in the shape, so least squares finds it
    (an overlap on a grid is a step function: a search on it stopped 1.5 cm off, 2026-12-17). The overlap is then
    only the check."""
    from scipy.optimize import least_squares

    flat_xy = np.asarray(flat_xy, dtype=float)[:, :2]
    camera = np.asarray(camera, dtype=float)
    above_table, above_plane = float(camera[2] - table_z), float(camera[2] - plane_z)
    if len(flat_xy) < FEWEST or above_plane < 0.05 or above_table <= above_plane:
        return None
    seen = _hull(flat_xy)
    normals = np.column_stack([np.cos(DIRECTIONS), np.sin(DIRECTIONS)])
    reach = (seen @ normals.T).max(axis=0)
    c = camera[:2]
    s_foot = above_plane / above_table

    def residuals(p: np.ndarray) -> np.ndarray:
        x, y, foot_r, rim_r, height = p
        s_rim = above_plane / (above_table - height)
        foot_c, rim_c = c + (np.array([x, y]) - c) * s_foot, c + (np.array([x, y]) - c) * s_rim
        model = np.maximum(normals @ foot_c + foot_r * s_foot, normals @ rim_c + rim_r * s_rim)
        return model - reach

    # starts: the near edge of the flat points is the foot's near edge (a foot is never cast behind its own rim)
    toward = flat_xy.mean(axis=0) - c
    toward /= np.linalg.norm(toward)
    across = np.array([-toward[1], toward[0]])
    near = float(((flat_xy - c) @ toward).min())
    wide = float(np.ptp((flat_xy - c) @ across))
    middle = float(((flat_xy - c) @ across).mean())
    top = above_table - 0.03
    best = None
    for height in (0.02, 0.06, 0.12):
        r = max(0.004, 0.35 * wide / s_foot)
        foot = c + toward * (near / s_foot + r) + across * (middle / s_foot)
        start = [foot[0], foot[1], r, r, min(height, top - 0.01)]
        got = least_squares(residuals, start, bounds=([-np.inf, -np.inf, 0.003, 0.003, 0.0], [np.inf, np.inf, 0.3, 0.3, top]), x_scale=[0.01, 0.01, 0.01, 0.01, 0.01])
        if best is None or got.cost < best.cost:
            best = got
    x, y, foot_r, rim_r, height = (float(v) for v in best.x)
    outline = cast(np.array([x, y]), foot_r, rim_r, height, camera, table_z, plane_z)
    return {"foot_xy": [x, y], "foot_r": foot_r, "rim_r": rim_r, "height": height, "overlap": overlap(outline, seen) if outline is not None else 0.0}


def outline_points(mask: Any, depth_m: np.ndarray, K: list[float], to_world: np.ndarray, most: int = 8000) -> np.ndarray | None:
    """Every pixel of a detector's mask on the plane the table depth gives it (world x, y, z), none dropped.

    Not the points DimOS's localize keeps: its statistical filter (40 neighbours, 0.5 sigma) takes the thinly spread
    far part of a cast outline for noise, and with it the top of a tall thing (the mate cup: its top third, the fit
    then 6 cm tall instead of 10)."""
    inside = np.asarray(mask) > 0
    if inside.shape[:2] != depth_m.shape[:2]:
        return None
    rows, cols = np.nonzero(inside)
    z = depth_m[rows, cols]
    ok = np.isfinite(z) & (z > 0.02)
    rows, cols, z = rows[ok], cols[ok], z[ok]
    if len(z) < FEWEST:
        return None
    step = max(1, len(z) // most)
    rows, cols, z = rows[::step], cols[::step], z[::step]
    fx, fy, cx, cy = K[0], K[4], K[2], K[5]
    camera = np.column_stack([(cols - cx) / fx * z, (rows - cy) / fy * z, z, np.ones_like(z)])
    return (np.asarray(to_world) @ camera.T).T[:, :3]


def standing(flat: np.ndarray, camera: np.ndarray, table_z: float) -> dict[str, Any] | None:
    """The fitted shape of one outline cast on the plane (`outline_points`), with the outline's hull to match it by."""
    plane_z = float(np.median(flat[:, 2]))
    shape = fit(flat[:, :2], camera, table_z, plane_z)
    if shape is not None:
        shape["plane_z"] = plane_z
        shape["hull"] = _hull(flat[:, :2])
    return shape


def match(flat_xy: np.ndarray, shapes: list[dict[str, Any]], least: float = 0.8) -> dict[str, Any] | None:
    """The usable shape whose outline holds most of a scanned thing's flat points (at least `least` of them)."""
    import cv2

    best, most = None, least
    for shape in shapes:
        if not usable(shape):
            continue
        hull = shape["hull"].astype(np.float32)
        inside = sum(cv2.pointPolygonTest(hull, (float(x), float(y)), False) >= 0 for x, y in flat_xy[:, :2])
        share = inside / max(1, len(flat_xy))
        if share >= most:
            best, most = shape, share
    return best


def told(shape: dict[str, Any]) -> dict[str, Any]:
    """A fitted shape as plain numbers, for the scan's answer."""
    return {"foot_xy": [round(float(v), 4) for v in shape["foot_xy"]], "foot_width_m": round(2 * shape["foot_r"], 4),
            "rim_width_m": round(2 * shape["rim_r"], 4), "height_m": round(shape["height"], 4), "overlap": round(shape["overlap"], 3)}


def usable(shape: dict[str, Any] | None) -> bool:
    """Whether a fitted shape is believed: a good overlap, and taller than the plane assumes."""
    return bool(shape) and shape["overlap"] >= GOOD and shape["height"] >= TALLER_THAN


def points(shape: dict[str, Any], table_z: float, spacing: float = 0.004) -> np.ndarray:
    """The surface of a fitted round thing standing on the table (world x, y, z): its side, its rim and its foot."""
    x, y = shape["foot_xy"]
    foot_r, rim_r, height = shape["foot_r"], shape["rim_r"], shape["height"]
    rows = max(2, int(math.ceil(height / spacing)) + 1)
    out = []
    for z in np.linspace(0.0, height, rows):
        r = foot_r + (rim_r - foot_r) * z / height
        n = max(12, int(math.ceil(2.0 * math.pi * r / spacing)))
        a = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        out.append(np.column_stack([x + r * np.cos(a), y + r * np.sin(a), np.full(n, table_z + z)]))
    # the foot and the top, filled: the grasp provider reads the 5 % and 95 % heights of the points, and the palm
    # keeps clear of the 95 % one (DimOS's heuristic_grasp): with the side alone that is 5 % under the rim
    for z, top_r in ((0.0, foot_r), (height, rim_r)):
        for r in np.arange(spacing, top_r, spacing):
            n = max(8, int(math.ceil(2.0 * math.pi * r / spacing)))
            a = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
            out.append(np.column_stack([x + r * np.cos(a), y + r * np.sin(a), np.full(n, table_z + z)]))
    return np.vstack(out).astype(np.float32)
