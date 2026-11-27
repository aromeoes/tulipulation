"""Camera calibration against the arm from a fixed target: an AprilTag, or a printed chessboard.

The solver and the capture step are seeed-arm-web's (`seeed_arm_web/hand_eye.py`, copied
here: DimOS has the marker detection, `dimos.perception.fiducial`, but no hand-eye solver).
Changes for Tulipulation: the steps are RPCs the app's guided step calls (not agent skills),
the camera to calibrate is chosen per call, a fixed camera is calibrated too (from the tag's
known place on the bench), and the result is returned to the app, which stores it with the
project. The same module and the same steps serve simulation and hardware: in simulation the
tag is the one in the scene and the picture is the simulated camera's.

A chessboard (added 2026-11-24, for the owner's printed board: 10 x 7 squares, 9 x 6 inner corners) is found
with OpenCV's chessboard finder, all of its inner corners or none, and its pose solved against the camera's own
intrinsics (camera_info), as the tag's is. A board with an even and an odd number of squares along its sides has
differently coloured squares at the two ends of a diagonal, so the corners are put in one order for every view:
the board's frame is the same whatever side the camera sees it from (see `board_order`).
"""

from __future__ import annotations

import threading
from typing import Any

import numpy as np
from reactivex.disposable import Disposable

from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig
from dimos.core.stream import In
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image
from dimos.msgs.tf2_msgs.TFMessage import TFMessage
from dimos.perception.fiducial.marker_pose import (
    camera_info_to_cv_matrices,
    create_aruco_detector,
    estimate_marker_pose,
)

MIN_SAMPLES = 6
#: a solved calibration passes when its views agree on the target's place within this (mm) ...
PASS_SPREAD_MM = 5.0
#: ... and the target's corners land within this of where they were seen (RMS, pixels)
PASS_REPROJECTION_PX = 2.0
#: a chessboard view is not used when its own pose leaves the corners further than this from where they were seen
VIEW_REPROJECTION_PX = 3.0
#: A camera whose lens is not known (a USB camera: DimOS's webcam driver guesses a 60 degree field of view) has its
#: lens measured from the same chessboard views first (OpenCV's calibrateCamera): it needs more views, spread over the
#: picture, and passes when the board's corners land this close (RMS, pixels) to where they were seen.
LENS_MIN_SAMPLES = 10
PASS_LENS_PX = 1.0


#: a fisheye fit is taken over the ordinary one when its corners land at most this share as far (RMS)
FISHEYE_BETTER = 0.85


def measure_lens(views: list, size: tuple[int, int], guess: np.ndarray | None = None) -> dict[str, Any]:
    """The camera's lens from chessboard views: each view is (corners seen, camera matrix, distortion, the board's
    corners in its own frame). Two models are fitted and the one the corners fit clearly better is kept:
    - "plumb_bob": OpenCV's calibrateCamera, k1, k2, p1, p2 (k3 fixed at 0: a few flat views cannot tell it apart);
    - "equidistant": OpenCV's fisheye model, k1 to k4, for a lens that sees about half the world (the OpenYAM's own
      wrist camera: barrel-shaped picture, black corners, measured on 2026-11-26).
    Both start from OpenCV's own estimate, not the reported lens (DimOS's 60 degree guess is far off for a fisheye)."""
    import cv2

    del guess
    objects = [np.asarray(view[3], dtype=np.float64).reshape(-1, 3) for view in views]
    corners = [np.asarray(view[0], dtype=np.float64).reshape(-1, 2) for view in views]
    rms, matrix, dist, _, _ = cv2.calibrateCamera([o.astype(np.float32) for o in objects], [c.astype(np.float32).reshape(-1, 1, 2) for c in corners], size, None, None, flags=cv2.CALIB_FIX_K3)
    best = {"model": "plumb_bob", "rms": float(rms), "matrix": np.asarray(matrix, dtype=np.float64), "dist": np.asarray(dist, dtype=np.float64).reshape(-1)[:5]}
    # OpenCV's fisheye fit needs a start: without one its first step fails (`InitExtrinsics`, OpenCV 4.13). A few
    # focal lengths (a half-world lens across the width, across the height, the ordinary fit's) and the best kept.
    width, height = size
    fisheye = None
    for focal in (width / np.pi, height / 2.0, float(best["matrix"][0, 0])):
        start = np.array([[focal, 0.0, width / 2.0], [0.0, focal, height / 2.0], [0.0, 0.0, 1.0]])
        try:
            frms, fmatrix, fdist, _, _ = cv2.fisheye.calibrate(
                [o.reshape(-1, 1, 3) for o in objects], [c.reshape(-1, 1, 2) for c in corners], size, start, np.zeros((4, 1)),
                flags=cv2.fisheye.CALIB_USE_INTRINSIC_GUESS | cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC | cv2.fisheye.CALIB_FIX_SKEW,
                criteria=(cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 100, 1e-7),
            )
        except cv2.error:
            continue
        if np.isfinite(frms) and (fisheye is None or frms < fisheye["rms"]):
            fisheye = {"model": "equidistant", "rms": float(frms), "matrix": np.asarray(fmatrix, dtype=np.float64), "dist": np.asarray(fdist, dtype=np.float64).reshape(-1)[:4]}
    other = None
    if fisheye is not None and fisheye["rms"] <= best["rms"] * FISHEYE_BETTER:
        best, other = fisheye, best
    else:
        other = fisheye
    matrix, dist = best["matrix"], best["dist"]
    return {
        "width": int(size[0]), "height": int(size[1]), "rms_px": round(best["rms"], 3),
        "fx": round(float(matrix[0, 0]), 3), "fy": round(float(matrix[1, 1]), 3), "cx": round(float(matrix[0, 2]), 3), "cy": round(float(matrix[1, 2]), 3),
        "distortion": [round(float(v), 6) for v in dist], "model": best["model"],
        "other_model": None if other is None else {"model": other["model"], "rms_px": round(other["rms"], 3)},
        "matrix": matrix, "dist": dist,
    }


def ideal_corners(corners: np.ndarray, matrix: np.ndarray, dist: np.ndarray | None, model: str) -> np.ndarray:
    """A fisheye lens's corners where an ideal camera with the same focal length and centre would see them (no
    distortion): from then on the board's pose, the hand-eye solve and the checks in pixels work as for any lens.
    Other lenses' corners are returned as they are."""
    import cv2

    points = np.asarray(corners, dtype=np.float64).reshape(-1, 1, 2)
    if model != "equidistant":
        return points.reshape(-1, 2)
    return cv2.fisheye.undistortPoints(points, matrix, np.asarray(dist, dtype=np.float64).reshape(4, 1), P=matrix).reshape(-1, 2)


def on_the_table(world_T_camera: np.ndarray, camera_T_target: np.ndarray, centre: np.ndarray, table_z: float) -> float | None:
    """How much nearer the board really is than a guessed lens puts it, from the board lying flat on the table: where
    the camera's line of sight to the board's centre meets the table, as a scale of the guessed distance. One picture
    cannot tell a near board through a wide lens from a far one through a narrow lens; the table can. None when the
    line of sight does not come down to the table in front of the camera."""
    camera = world_T_camera[:3, 3]
    seen = (world_T_camera @ camera_T_target @ np.append(centre, 1.0))[:3]
    ray = seen - camera
    if ray[2] > -1e-6:
        return None
    scale = float((table_z - camera[2]) / ray[2])
    return scale if 0.1 < scale < 4.0 else None


def lens_matrix(lens: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    return np.array([[lens["fx"], 0.0, lens["cx"]], [0.0, lens["fy"], lens["cy"]], [0.0, 0.0, 1.0]]), np.asarray(lens["distortion"], dtype=np.float64)


def solve_with_lens(samples: list[tuple[np.ndarray, np.ndarray]], views: list, size: tuple[int, int], arm: str, hand_frame: str) -> dict[str, Any]:
    """Lens first, then the camera on the hand: the lens from all the views, each view's board pose again with that
    lens, then the same hand-eye solve as for a camera whose lens is known. The result carries `lens`, and fails when
    the lens does not fit its own views."""
    if len(samples) < LENS_MIN_SAMPLES:
        return {"ok": False, "pass": False, "message": f"Need at least {LENS_MIN_SAMPLES} views to measure the lens, have {len(samples)}",
                "why": f"Only {len(samples)} views were usable; measuring this camera's lens needs at least {LENS_MIN_SAMPLES}."}
    lens = measure_lens(views, size, views[0][1])
    matrix, dist = lens.pop("matrix"), lens.pop("dist")
    # a fisheye's corners as an ideal camera sees them (no distortion after that), any other lens's as they are
    seen = [ideal_corners(view[0], matrix, dist, lens["model"]) for view in views]
    plain = None if lens["model"] == "equidistant" else dist
    again = [(hand, board_pose(corners, np.asarray(view[3], dtype=np.float64), matrix, plain)[0]) for (hand, _), corners, view in zip(samples, seen, views)]
    result = solve(again, [(corners, matrix, plain, view[3]) for corners, view in zip(seen, views)], arm, hand_frame)
    result["lens"] = lens
    if lens["rms_px"] > PASS_LENS_PX:
        result["pass"], result["why"] = False, f"The measured lens leaves the board's corners {lens['rms_px']:.1f} px from where they were seen (more than {PASS_LENS_PX:.0f}): the board moved, is not flat, or the picture was blurred."
    else:
        result["why"] = f"Lens measured ({lens['rms_px']:.2f} px). " + str(result.get("why") or "")
    return result


# ───────── the lens step: the arm still, the board moved by hand under the camera ─────────
#: shots the page asks for (at least LENS_MIN_SAMPLES), and the most kept
LENS_SHOTS_WANTED = 15
LENS_SHOTS_MAX = 30
#: the board counts as held still when its corners moved less than this (mean, full-size pixels) since the last look
LENS_STILL_PX = 2.0
#: and a still board is a new shot when it is this different from every shot already taken (`shot_gap`). Through the
#: OpenYAM's fisheye (about 180 degrees across) a board half a metre away moves about a tenth of the picture for a
#: 0.35 rad turn of the wrist: 0.12 turned most of the arm's moves down as "seen before" (2026-11-26)
LENS_NEW_SPOT = 0.07
#: cells across and down the picture for the coverage the page shows
LENS_GRID = (6, 4)


def shot_shape(corners: np.ndarray, size: tuple[int, int], inner: tuple[int, int]) -> np.ndarray:
    """Where the board is in the picture and how: its centre (0 to 1 across and down), its size (square root of
    the share of the picture its corners span) and how it is tilted (the difference of opposite sides, -1 to 1)."""
    import cv2

    points = np.asarray(corners, dtype=np.float32).reshape(int(inner[1]), int(inner[0]), 2)
    width, height = size
    centre = points.reshape(-1, 2).mean(axis=0)
    area = cv2.contourArea(cv2.convexHull(points.reshape(-1, 2))) / float(width * height)

    def length(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.linalg.norm(a - b))

    top, bottom = length(points[0, 0], points[0, -1]), length(points[-1, 0], points[-1, -1])
    left, right = length(points[0, 0], points[-1, 0]), length(points[0, -1], points[-1, -1])
    return np.array([centre[0] / width, centre[1] / height, np.sqrt(max(area, 0.0)), (top - bottom) / (top + bottom), (left - right) / (left + right)])


def shot_gap(shape: np.ndarray, taken: list[np.ndarray]) -> float:
    """How different a board is from the nearest shot already taken: the centre's move plus the change of size and
    of tilt (infinite with no shot yet)."""
    if not taken:
        return float("inf")
    gaps = [float(np.hypot(*(shape[:2] - other[:2])) + abs(shape[2] - other[2]) + abs(shape[3] - other[3]) + abs(shape[4] - other[4])) for other in taken]
    return min(gaps)


def covered_cells(shots: list[np.ndarray], size: tuple[int, int], grid: tuple[int, int] = LENS_GRID) -> set[tuple[int, int]]:
    """The cells of the picture some shot's board corners fall in."""
    width, height = size
    cells: set[tuple[int, int]] = set()
    for corners in shots:
        for x, y in np.asarray(corners, dtype=np.float64).reshape(-1, 2):
            if 0 <= x < width and 0 <= y < height:
                cells.add((min(grid[0] - 1, int(x / width * grid[0])), min(grid[1] - 1, int(y / height * grid[1]))))
    return cells


def lens_picture(bgr: np.ndarray, corners: np.ndarray | None, inner: tuple[int, int], cells: set[tuple[int, int]], state: str, width: int = 640) -> str:
    """The picture the lens step shows: the parts already covered by shots tinted, the board's corners drawn when the
    whole board is seen (green when held still, amber while it moves), as a small JPEG data URL."""
    import base64

    import cv2

    scale = width / float(bgr.shape[1])
    small = cv2.resize(bgr, (width, int(round(bgr.shape[0] * scale))), interpolation=cv2.INTER_AREA)
    tint = small.copy()
    gx, gy = LENS_GRID
    cw, ch = small.shape[1] / gx, small.shape[0] / gy
    for cx, cy in cells:
        cv2.rectangle(tint, (int(cx * cw), int(cy * ch)), (int((cx + 1) * cw), int((cy + 1) * ch)), (90, 200, 90), -1)
    small = cv2.addWeighted(tint, 0.22, small, 0.78, 0)
    for i in range(1, gx):
        cv2.line(small, (int(i * cw), 0), (int(i * cw), small.shape[0]), (255, 255, 255), 1)
    for j in range(1, gy):
        cv2.line(small, (0, int(j * ch)), (small.shape[1], int(j * ch)), (255, 255, 255), 1)
    if corners is not None:
        drawn = (np.asarray(corners, dtype=np.float32).reshape(-1, 1, 2) * scale).astype(np.float32)
        cv2.drawChessboardCorners(small, (int(inner[0]), int(inner[1])), drawn, True)
        colour = (60, 190, 60) if state in ("shot", "seen before") else (0, 170, 240)
        cv2.rectangle(small, (1, 1), (small.shape[1] - 2, small.shape[0] - 2), colour, 3)
    ok, jpeg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 75])
    return "data:image/jpeg;base64," + base64.b64encode(jpeg.tobytes()).decode() if ok else ""


def board_points(inner: tuple[int, int], square_m: float) -> np.ndarray:
    """A chessboard's inner corners in its own frame (N x 3): x along the rows of `inner[0]` corners, y across them,
    z = x cross y (into the board when it is seen from the front); the origin is the inner corner next to a black
    corner square."""
    columns, rows = int(inner[0]), int(inner[1])
    return np.array([[i * square_m, j * square_m, 0.0] for j in range(rows) for i in range(columns)], dtype=np.float64)


def board_outline(inner: tuple[int, int], square_m: float) -> np.ndarray:
    """The printed squares' outer corners in the board's frame (4 x 3): one square beyond the inner corners."""
    columns, rows = int(inner[0]), int(inner[1])
    x0, y0, x1, y1 = -square_m, -square_m, columns * square_m, rows * square_m
    return np.array([[x0, y0, 0.0], [x1, y0, 0.0], [x1, y1, 0.0], [x0, y1, 0.0]])


def board_order(gray: np.ndarray, corners: np.ndarray, inner: tuple[int, int]) -> np.ndarray:
    """The found inner corners (N x 2, OpenCV's order) in the board's own order (see `board_points`).

    OpenCV may start at any of the four ends of the grid. Two of those orders are mirror images of the other two
    in the picture: the rows are put so that, as seen, y turns from x the way the picture's own axes do. The two
    left are a half turn apart, and the colour of the corner squares tells them apart: the origin is the end whose
    outer corner square is the darker one. With an even number of squares along one side and an odd number along
    the other (10 x 7 here), the corner squares at the two ends of a diagonal differ in colour.
    """
    import cv2

    columns, rows = int(inner[0]), int(inner[1])
    grid = np.asarray(corners, dtype=np.float64).reshape(rows, columns, 2)
    a, b = grid[0, 1] - grid[0, 0], grid[1, 0] - grid[0, 0]
    if a[0] * b[1] - a[1] * b[0] < 0:
        grid = grid[::-1].copy()
    # squares' centres through the board's homography (square units -> picture), sampled on a small patch
    units = np.array([[i, j] for j in range(rows) for i in range(columns)], dtype=np.float64)
    homography, _ = cv2.findHomography(units, grid.reshape(-1, 2))

    def shade(centre: tuple[float, float]) -> float:
        offsets = np.linspace(-0.3, 0.3, 5)
        points = np.array([[centre[0] + dx, centre[1] + dy] for dx in offsets for dy in offsets], dtype=np.float64)
        seen = cv2.perspectiveTransform(points.reshape(-1, 1, 2), homography).reshape(-1, 2)
        height, width = gray.shape[:2]
        values = [float(gray[int(round(y)), int(round(x))]) for x, y in seen if 0 <= round(x) < width and 0 <= round(y) < height]
        return float(np.mean(values)) if values else 128.0

    if shade((-0.5, -0.5)) > shade((columns - 0.5, rows - 0.5)):
        grid = grid[::-1, ::-1].copy()
    return grid.reshape(-1, 2)


def find_board(gray: np.ndarray, inner: tuple[int, int]) -> np.ndarray:
    """All of a chessboard's inner corners in the picture, in the board's order, or RuntimeError: a board of which
    some corners are hidden or outside the picture is not used."""
    import cv2

    size = (int(inner[0]), int(inner[1]))
    found, corners = cv2.findChessboardCornersSB(gray, size, flags=cv2.CALIB_CB_NORMALIZE_IMAGE | cv2.CALIB_CB_EXHAUSTIVE | cv2.CALIB_CB_ACCURACY)
    if not found:
        found, corners = cv2.findChessboardCorners(gray, size, flags=cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE)
        if found:
            corners = cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1), (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.01))
    if not found or corners is None or len(corners) != size[0] * size[1]:
        raise RuntimeError(f"The whole chessboard is not in view: not all of its {size[0]} x {size[1]} inner corners were found")
    return board_order(gray, corners.reshape(-1, 2), size)


def board_pose(image_points: np.ndarray, object_points: np.ndarray, camera_matrix: np.ndarray, dist: np.ndarray | None) -> tuple[np.ndarray, float]:
    """camera <- board (4x4) from its corners, and the RMS distance (px) between them and the pose's projection."""
    import cv2

    dist = np.zeros(5) if dist is None else dist
    ok, rvec, tvec = cv2.solvePnP(object_points, image_points, camera_matrix, dist, flags=cv2.SOLVEPNP_IPPE)
    if not ok:
        raise RuntimeError("The chessboard's pose could not be solved")
    ok, rvec, tvec = cv2.solvePnP(object_points, image_points, camera_matrix, dist, rvec, tvec, useExtrinsicGuess=True, flags=cv2.SOLVEPNP_ITERATIVE)
    projected, _ = cv2.projectPoints(object_points, rvec, tvec, camera_matrix, dist)
    error = float(np.sqrt(np.mean(np.sum((projected.reshape(-1, 2) - image_points) ** 2, axis=1))))
    return _matrix(cv2.Rodrigues(rvec)[0], tvec), error


def target_of(given: dict[str, Any] | None, config: Any) -> dict[str, Any]:
    """The target a call names, completed from the module's settings: {"type": "apriltag", "size_m"} or
    {"type": "chessboard", "inner": [columns, rows], "square_m"}."""
    given = dict(given or {})
    if given.get("type") == "chessboard":
        inner = [int(v) for v in (given.get("inner") or config.board_inner)]
        square = float(given.get("square_m") or config.board_square_m)
        if len(inner) != 2 or min(inner) < 2 or inner[0] == inner[1]:
            raise RuntimeError("A chessboard needs two different numbers of inner corners, such as 9 x 6")
        if not 0.005 <= square <= 0.2:
            raise RuntimeError(f"A square edge of {square * 1000:.1f} mm is not a printed board's")
        return {"type": "chessboard", "inner": inner, "square_m": square}
    return {"type": "apriltag", "size_m": float(given.get("size_m") or config.marker_length_m)}


def target_height(samples: list[tuple[np.ndarray, np.ndarray]], views: list, hand_T_camera: np.ndarray) -> float:
    """The target's height in the world: its points' mean height in each view (its origin when the views do not
    carry them), the median over the views. The board lies flat on the table, so this is where the table top is in
    the arm's own coordinates: on the real OpenYAM on 2026-11-27 the board measured 2.5 to 3 cm above the model's
    table (z 0), and the fingertips met the table 2.2 cm lower than the model said."""
    heights = []
    for i, (hand, tag) in enumerate(samples):
        points = views[i][3] if len(views) == len(samples) and views[i] is not None and len(views[i]) > 3 else None
        points = np.zeros((1, 3)) if points is None else np.asarray(points, dtype=np.float64).reshape(-1, 3)
        world = hand @ hand_T_camera @ tag @ np.c_[points, np.ones(len(points))].T
        heights.append(float(world[2].mean()))
    return float(np.median(heights))


def verdict(samples: int, spread_mm: float, pixels: float | None) -> tuple[bool, str]:
    """Whether a solved calibration is good enough to use, and why (a sentence for the person)."""
    if samples < MIN_SAMPLES:
        return False, f"Only {samples} views were usable; at least {MIN_SAMPLES} are needed."
    if spread_mm > PASS_SPREAD_MM:
        return False, f"The views disagree on where the target is by {spread_mm:.1f} mm (more than {PASS_SPREAD_MM:.0f}): check the measured square size, that the board lies flat and did not move."
    if pixels is not None and pixels > PASS_REPROJECTION_PX:
        return False, f"The target's corners land {pixels:.1f} px from where they were seen (more than {PASS_REPROJECTION_PX:.0f}): the camera's own calibration or the square size is off."
    return True, f"The views agree within {spread_mm:.1f} mm" + (f" and the corners land within {pixels:.1f} px." if pixels is not None else ".")


def _matrix(rotation: np.ndarray, translation: np.ndarray) -> np.ndarray:
    out = np.eye(4)
    out[:3, :3] = rotation
    out[:3, 3] = np.asarray(translation).reshape(3)
    return out


def solve_hand_eye(samples: list[tuple[np.ndarray, np.ndarray]]) -> tuple[np.ndarray, float]:
    """Camera pose on the hand from (world <- hand, camera <- tag) pairs of a fixed tag.

    Returns the 4x4 hand <- camera transform and, in millimetres, how far apart the
    samples place the tag in the world with it.
    """
    import cv2

    rotation, translation = cv2.calibrateHandEye(
        [hand[:3, :3] for hand, _ in samples],
        [hand[:3, 3] for hand, _ in samples],
        [tag[:3, :3] for _, tag in samples],
        [tag[:3, 3] for _, tag in samples],
    )
    hand_T_camera = _matrix(rotation, translation)
    tag_positions = np.array([(hand @ hand_T_camera @ tag)[:3, 3] for hand, tag in samples])
    return hand_T_camera, float(np.linalg.norm(tag_positions.std(axis=0)) * 1000.0)


def refine(samples, views, hand_T_camera: np.ndarray, marker_length: float | None = None) -> tuple[np.ndarray, float]:
    """Refine hand <- camera on the pictures themselves.

    OpenCV's closed-form hand-eye works on one tag pose per view, and a small flat tag's pose is noisy in depth.
    Here the camera's pose on the hand and the tag's pose in the world are adjusted together so that the tag's
    four corners, projected into every view, land on the corners that were detected (least squares, robust to a
    bad view). Returns the refined transform and the RMS reprojection error in pixels.

    Each view is (corners seen, camera matrix, distortion) for a tag of `marker_length`, or (corners seen, camera
    matrix, distortion, the target's corners in its own frame) for any target (a chessboard's inner corners).
    """
    import cv2
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation

    def target_corners(view) -> np.ndarray:
        if len(view) > 3:
            return np.asarray(view[3], dtype=np.float64)
        half = float(marker_length) / 2.0
        return np.array([[-half, half, 0.0], [half, half, 0.0], [half, -half, 0.0], [-half, -half, 0.0]])  # OpenCV's ArUco order
    world_T_tag = np.mean([hand @ hand_T_camera @ tag for hand, tag in samples], axis=0)
    world_T_tag[:3, :3] = (samples[0][0] @ hand_T_camera @ samples[0][1])[:3, :3]

    def pack(matrix: np.ndarray) -> np.ndarray:
        return np.concatenate([Rotation.from_matrix(matrix[:3, :3]).as_rotvec(), matrix[:3, 3]])

    def unpack(values: np.ndarray) -> np.ndarray:
        return _matrix(Rotation.from_rotvec(values[:3]).as_matrix(), values[3:6])

    def residuals(params: np.ndarray) -> np.ndarray:
        x, w = unpack(params[:6]), unpack(params[6:])
        out = []
        for (hand, _), view in zip(samples, views, strict=True):
            corners, camera_matrix, dist = view[0], view[1], view[2]
            points = target_corners(view)
            camera_T_tag = np.linalg.inv(hand @ x) @ w
            projected, _ = cv2.projectPoints(points, cv2.Rodrigues(camera_T_tag[:3, :3])[0], camera_T_tag[:3, 3], camera_matrix, dist)
            out.append((projected.reshape(-1, 2) - corners).ravel())
        return np.concatenate(out)

    start = np.concatenate([pack(hand_T_camera), pack(world_T_tag)])
    solved = least_squares(residuals, start, loss="soft_l1", f_scale=2.0, max_nfev=200)
    if not solved.success and solved.status <= 0:
        raise RuntimeError("refinement did not converge")
    before, after = float(np.sqrt(np.mean(residuals(start) ** 2))), float(np.sqrt(np.mean(solved.fun ** 2)))
    if after > before:
        raise RuntimeError("refinement made it worse")
    return unpack(solved.x[:6]), float(np.sqrt(np.mean(residuals(solved.x) ** 2)))


def solve(samples: list[tuple[np.ndarray, np.ndarray]], views: list, arm: str, hand_frame: str) -> dict[str, Any]:
    """hand <- camera from (world <- hand, camera <- target) samples and their views (see `refine`)."""
    from scipy.spatial.transform import Rotation

    hand_T_camera, spread_mm = solve_hand_eye(samples)
    pixels = None
    if len(views) == len(samples):
        try:
            hand_T_camera, pixels = refine(samples, views, hand_T_camera)
            places = np.array([(hand @ hand_T_camera @ tag)[:3, 3] for hand, tag in samples])
            spread_mm = float(np.linalg.norm(places.std(axis=0)) * 1000.0)
        except Exception:  # keep the closed-form answer
            pixels = None
    # A flat tag seen at a slant can be solved "flipped": such a view puts the tag somewhere else than the
    # others do. Drop the view that disagrees most, as long as that helps and enough views remain.
    dropped = 0
    while pixels is None and len(samples) > MIN_SAMPLES and spread_mm > 3.0:
        places = np.array([(hand @ hand_T_camera @ tag)[:3, 3] for hand, tag in samples])
        worst = int(np.argmax(np.linalg.norm(places - np.median(places, axis=0), axis=1)))
        trial = samples[:worst] + samples[worst + 1 :]
        trial_T, trial_spread = solve_hand_eye(trial)
        if trial_spread > spread_mm * 0.85:
            break
        samples, hand_T_camera, spread_mm, dropped = trial, trial_T, trial_spread, dropped + 1
    tag_world = np.mean([(hand @ hand_T_camera @ tag)[:3, 3] for hand, tag in samples], axis=0)
    mount = None
    try:
        from tulipulation import mounts

        mount = mounts.mount_of_hand(arm, hand_T_camera[:3, 3], Rotation.from_matrix(hand_T_camera[:3, :3]).as_quat())
    except Exception:  # the pose itself is the result; the mount wording is a convenience
        mount = None
    passed, why = verdict(len(samples), spread_mm, pixels)
    return {
        "ok": True,
        "pass": passed,
        "why": why,
        "mount": mount,
        "parent": hand_frame,
        "samples": len(samples),
        "dropped": dropped,
        "reprojection_px": None if pixels is None else round(pixels, 2),
        "error_mm": round(spread_mm, 2),
        "translation_xyz": [round(float(v), 5) for v in hand_T_camera[:3, 3]],
        "rotation_xyzw": [round(float(v), 6) for v in Rotation.from_matrix(hand_T_camera[:3, :3]).as_quat()],
        "tag_world": [round(float(v), 4) for v in tag_world],
        # the board lies on the table: the table top's height as the arm meets it (the table depth and the grasps use it)
        "table_z": round(target_height(samples, views, hand_T_camera), 4),
    }


class HandEyeCalibrationConfig(ModuleConfig):
    marker_length_m: float = 0.06  # the tag's black square edge
    #: a chessboard's inner corners (along its long side, along its short side) and square edge, when a call names one
    board_inner: tuple[int, int] = (9, 6)
    board_square_m: float = 0.024
    aruco_dictionary: str = "DICT_APRILTAG_36h11"
    world_frame: str = "world"
    hand_frame: str = "tcp"
    #: where the tag's centre is on the bench (world frame), flat on the table, for fixed cameras
    tag_position: tuple[float, float, float] = (0.17, -0.21, 0.001)
    #: the arm, to say the result in mount terms as well
    arm: str = "b601"
    #: the camera's lens is not known (a USB camera): the views are kept whatever the reported lens makes of them, and
    #: the solve measures the lens from them first (`solve_with_lens`). A printed chessboard only.
    estimate_lens: bool = False
    #: the table top's height in the world frame (each arm's origin stands bench.MOUNT_Z above it, so 0): with a lens
    #: still to be measured, the first look takes the board as lying flat on it (`on_the_table`)
    table_z: float = 0.0


class HandEyeCalibration(Module):
    config: HandEyeCalibrationConfig

    color_image: In[Image]
    camera_info: In[CameraInfo]
    cam1_color_image: In[Image]
    cam1_camera_info: In[CameraInfo]
    cam2_color_image: In[Image]
    cam2_camera_info: In[CameraInfo]
    cam3_color_image: In[Image]
    cam3_camera_info: In[CameraInfo]
    tf: In[TFMessage]

    @rpc
    def start(self) -> None:
        super().start()
        self._lock = threading.Lock()
        self._images: dict[int, Image] = {}
        self._infos: dict[int, CameraInfo] = {}
        # per camera: (world <- hand, camera optical <- tag), 4x4 each
        self._samples: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
        # per camera, per sample: the tag's four corners in the picture, the camera matrix, the distortion
        self._views: dict[int, list[tuple[np.ndarray, np.ndarray, np.ndarray | None]]] = {}
        self._last_view: tuple[np.ndarray, np.ndarray, np.ndarray | None, np.ndarray] | None = None
        self._last_size: tuple[int, int] = (0, 0)
        self._last_matrix: np.ndarray = np.eye(3)
        # with a lens to measure: the first look's correction from the table (true / guessed focal length, the same for
        # every view), so each view's distance is said as it is
        self._lens_scale: float | None = None
        # the lens step, per camera: its shots (corners, board points, where the board was), the last look (corners,
        # time) for stillness, when the last shot was taken, the picture size, and the lens measured from the shots
        # ({"public", "matrix", "dist"}): from then on every look in this run uses it
        self._lens_shots: dict[int, list[tuple[np.ndarray, np.ndarray, np.ndarray]]] = {}
        self._lens_prev: dict[int, tuple[np.ndarray, float]] = {}
        self._lens_last_shot: dict[int, float] = {}
        self._lens_size: dict[int, tuple[int, int]] = {}
        self._lens: dict[int, dict[str, Any]] = {}
        self.tfbuffer  # start buffering transforms now, not at the first capture
        for index, prefix in enumerate(("", "cam1_", "cam2_", "cam3_")):
            image_port: In[Image] = getattr(self, f"{prefix}color_image")
            info_port: In[CameraInfo] = getattr(self, f"{prefix}camera_info")
            self.register_disposable(Disposable(image_port.subscribe(lambda image, i=index: self._images.__setitem__(i, image))))
            self.register_disposable(Disposable(info_port.subscribe(lambda info, i=index: self._infos.__setitem__(i, info))))

    def _tag(self, camera: int, target: dict[str, Any] | None = None) -> tuple[np.ndarray, Image, Any]:
        """camera optical <- target (4x4) in the camera's latest picture: the one tag, or the whole chessboard."""
        import cv2

        image, info = self._images.get(camera), self._infos.get(camera)
        if image is None or info is None:
            raise RuntimeError("No camera image or camera info yet")
        target = target_of(target, self.config)
        if self.config.estimate_lens and target["type"] != "chessboard":
            raise RuntimeError("This camera's lens has to be measured, which needs the printed chessboard (a tag has too few corners)")
        camera_matrix, dist_coeffs = camera_info_to_cv_matrices(info)
        matrix = np.asarray(camera_matrix, dtype=np.float64)
        dist = None if dist_coeffs is None else np.asarray(dist_coeffs, dtype=np.float64)
        measured = self._lens.get(camera)
        # the lens the camera reports (a measured one saved with the project): its own model, a fisheye's included
        model = "equidistant" if (info.distortion_model or "").lower() in ("equidistant", "fisheye", "kannala_brandt") else "plumb_bob"
        if measured is not None:   # the lens step measured it in this run: every look uses that, not the reported one
            matrix, dist, model = measured["matrix"], measured["dist"], measured.get("model", "plumb_bob")
        gray = image.to_grayscale().as_numpy()
        self._last_size = (int(gray.shape[1]), int(gray.shape[0]))
        self._last_matrix = matrix
        if target["type"] == "chessboard":
            seen = find_board(gray, tuple(target["inner"]))
            points = board_points(tuple(target["inner"]), target["square_m"])
            if model == "equidistant":   # a fisheye: the corners as an ideal camera sees them, and no distortion after that
                seen, dist = ideal_corners(seen, matrix, dist, model), None
            pose, error = board_pose(seen, points, matrix, dist)
            # with a lens still to be measured the reported one cannot judge a view: the lens's own fit decides later
            if error > VIEW_REPROJECTION_PX and not (self.config.estimate_lens and measured is None):
                raise RuntimeError(f"The chessboard's corners do not fit one flat board ({error:.1f} px): is it bent, or moving?")
            self._last_view = (seen, matrix, dist, points)
            return pose, image, f"{target['inner'][0]} x {target['inner'][1]}"
        detector = create_aruco_detector(self.config.aruco_dictionary)
        corners, ids, _ = detector.detectMarkers(gray)
        if ids is None or len(ids) != 1:
            raise RuntimeError(f"Need exactly one tag in view, saw {0 if ids is None else len(ids)}")
        pose = estimate_marker_pose(corners[0], target["size_m"], camera_matrix, dist_coeffs, distortion_model=info.distortion_model)
        if pose is None:
            raise RuntimeError("Tag pose could not be solved")
        rvec, tvec = pose
        half = target["size_m"] / 2.0
        self._last_view = (np.asarray(corners[0], dtype=np.float64).reshape(4, 2), matrix, dist, np.array([[-half, half, 0.0], [half, half, 0.0], [half, -half, 0.0], [-half, -half, 0.0]]))
        return _matrix(cv2.Rodrigues(rvec)[0], tvec), image, int(ids[0][0])

    def _hand(self, image: Image) -> np.ndarray | None:
        hand = self.tfbuffer.get(self.config.world_frame, self.config.hand_frame, image.ts, 0.2, forward_tolerance=0.2)
        return None if hand is None else hand.to_matrix()

    @rpc
    def calibration_look(self, camera: int = 0, target: dict[str, Any] | None = None) -> dict[str, Any]:
        """One look from where the arm is now, moving nothing: is the whole target in view, where is it from the
        camera, where is the hand, and the picture's intrinsics, for choosing the views around it."""
        try:
            seen, image, ident = self._tag(int(camera), target)
        except RuntimeError as error:
            return {"ok": False, "message": str(error)}
        hand = self._hand(image)
        if hand is None:
            return {"ok": False, "message": f"No {self.config.world_frame} -> {self.config.hand_frame} transform at the picture's time"}
        target = target_of(target, self.config)
        outline = board_outline(tuple(target["inner"]), target["square_m"]) if target["type"] == "chessboard" else None
        width, height = self._last_size
        m = self._last_matrix.copy()
        scale = None
        measured = int(camera) in self._lens   # the lens step measured it: the look's distance is right as it is
        if self.config.estimate_lens and outline is not None and not measured:
            # the guessed lens puts the board at the wrong distance (85 cm for about 45 on 2026-11-26): correct the
            # distance from the table, and the lens the page plans its views with by the same factor
            optical = self.tfbuffer.get(self.config.world_frame, image.frame_id, image.ts, 0.2, forward_tolerance=0.2) if image.frame_id else None
            if optical is not None:
                scale = on_the_table(optical.to_matrix(), seen, np.asarray(outline, dtype=np.float64).mean(axis=0), self.config.table_z)
            self._lens_scale = scale
            if scale is not None:
                seen = seen.copy()
                seen[:3, 3] *= scale
                m[0, 0] *= scale
                m[1, 1] *= scale
        return {
            "ok": True,
            "target": target,
            "seen": ident,
            "distance_m": round(float(np.linalg.norm(seen[:3, 3])), 4),
            "camera_T_target": [[round(float(v), 6) for v in row] for row in seen],
            "world_T_hand": [[round(float(v), 6) for v in row] for row in hand],
            "outline": None if outline is None else [[round(float(v), 4) for v in row] for row in outline],
            "intrinsics": {"fx": float(m[0, 0]), "fy": float(m[1, 1]), "cx": float(m[0, 2]), "cy": float(m[1, 2]), "width": width, "height": height},
            # the page plans more views, spread over the picture, when the lens is measured from them too
            "measures_lens": bool(self.config.estimate_lens and not measured),
            # the lens step measured the lens in this run: the page plans its round in two stages (small moves first)
            "lens_measured": bool(measured),
            # with it, how the page predicts where the board's corners land (a fisheye bends them), and the parts of the
            # picture the whole board was seen in during the lens step (not those the gripper hides): views keep to them
            "lens_model": self._lens[int(camera)].get("model", "plumb_bob") if measured else None,
            "lens_distortion": [float(v) for v in self._lens[int(camera)]["dist"]] if measured else None,
            "usable_cells": sorted([list(cell) for cell in covered_cells([shot[0] for shot in self._lens_shots.get(int(camera), [])], self._lens_size.get(int(camera)) or (width, height))]) if measured else None,
            "grid": list(LENS_GRID),
            # with a lens to measure: how much nearer the table put the board than the guessed lens did (None: not
            # corrected, the camera's place in the world was not known at the picture's time)
            "lens_scale": None if scale is None else round(float(scale), 4),
            "min_views": LENS_MIN_SAMPLES if (self.config.estimate_lens and not measured) else MIN_SAMPLES,
        }

    @rpc
    def calibration_capture(self, camera: int = 0, target: dict[str, Any] | None = None) -> dict[str, Any]:
        """One sample for a camera on the gripper: the hand's pose and the target as the camera sees it. Hold still first."""
        try:
            tag, image, ident = self._tag(int(camera), target)
        except RuntimeError as error:
            return {"ok": False, "message": str(error), "samples": len(self._samples.get(int(camera), []))}
        hand = self._hand(image)
        if hand is None:
            return {"ok": False, "message": f"No {self.config.world_frame} -> {self.config.hand_frame} transform at the picture's time", "samples": len(self._samples.get(int(camera), []))}
        with self._lock:
            samples = self._samples.setdefault(int(camera), [])
            samples.append((hand, tag))
            self._views.setdefault(int(camera), []).append(self._last_view)
            count = len(samples)
        guessed = self.config.estimate_lens and int(camera) not in self._lens   # the lens is still the reported guess
        least = LENS_MIN_SAMPLES if guessed else MIN_SAMPLES
        distance = float(np.linalg.norm(tag[:3, 3])) * (self._lens_scale or 1.0 if guessed else 1.0)
        return {"ok": True, "samples": count, "needed": max(0, least - count), "tag": ident, "distance_m": distance}

    @rpc
    def calibration_reset(self, camera: int = 0) -> dict[str, Any]:
        with self._lock:
            self._samples.pop(int(camera), None)
            self._views.pop(int(camera), None)
        return {"ok": True, "samples": 0}

    @rpc
    def calibration_solve(self, camera: int = 0) -> dict[str, Any]:
        """The gripper camera's pose on the hand from the captured samples: hand <- camera optical, the target's
        spread in mm, and whether it passes (with the reason)."""
        with self._lock:
            samples = list(self._samples.get(int(camera), []))
            views = list(self._views.get(int(camera), []))
        measured = self._lens.get(int(camera))
        if self.config.estimate_lens and measured is None:
            return solve_with_lens(samples, views, self._last_size, self.config.arm, self.config.hand_frame)
        if len(samples) < MIN_SAMPLES:
            return {"ok": False, "pass": False, "message": f"Need at least {MIN_SAMPLES} samples, have {len(samples)}", "why": f"Only {len(samples)} views were usable; at least {MIN_SAMPLES} are needed."}
        result = solve(samples, views, self.config.arm, self.config.hand_frame)
        if measured is not None:   # the lens the views were measured with goes with the result, and is saved with it
            result["lens"] = dict(measured["public"])
        return result

    @rpc
    def calibration_estimate(self, camera: int = 0) -> dict[str, Any]:
        """A first, rough place of the camera on the hand from the views taken so far (the closed-form solve, no
        verdict): the page plans the rest of the round with it instead of the project's mount estimate."""
        from scipy.spatial.transform import Rotation

        with self._lock:
            samples = list(self._samples.get(int(camera), []))
        if len(samples) < 3:
            return {"ok": False, "message": f"Need at least 3 views for a first estimate, have {len(samples)}"}
        hand_T_camera, spread_mm = solve_hand_eye(samples)
        return {"ok": True, "samples": len(samples), "spread_mm": round(spread_mm, 1),
                "translation_xyz": [round(float(v), 5) for v in hand_T_camera[:3, 3]],
                "rotation_xyzw": [round(float(v), 6) for v in Rotation.from_matrix(hand_T_camera[:3, :3]).as_quat()]}

    # ───────── the lens step (a camera whose lens is not known): the arm still, the board moved by hand ─────────
    @rpc
    def lens_status(self, camera: int = 0) -> dict[str, Any]:
        """Whether this camera's lens is to be measured, whether it was in this run, and the shots so far."""
        camera = int(camera)
        measured = self._lens.get(camera)
        return {"needed": bool(self.config.estimate_lens), "measured": None if measured is None else dict(measured["public"]),
                "shots": len(self._lens_shots.get(camera, [])), "wanted": LENS_SHOTS_WANTED, "least": LENS_MIN_SAMPLES}

    @rpc
    def lens_view(self, camera: int = 0, target: dict[str, Any] | None = None) -> dict[str, Any]:
        """One look at the camera's latest picture for the lens step (nothing moves). When the whole board is seen,
        held still, and in a spot or at a slant not taken yet, it is kept as a shot. The answer has the picture with
        the board's corners and the parts of the picture already covered drawn on it."""
        import time

        import cv2

        camera = int(camera)
        image = self._images.get(camera)
        if image is None:
            return {"ok": False, "message": "No picture from the camera yet"}
        target = target_of(target, self.config)
        if target["type"] != "chessboard":
            return {"ok": False, "message": "The lens is measured with the printed chessboard"}
        inner = (int(target["inner"][0]), int(target["inner"][1]))
        bgr = image.to_bgr().to_opencv()
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        size = (int(gray.shape[1]), int(gray.shape[0]))
        self._lens_size[camera] = size
        seen = None
        # a quick look at half size first: most pictures while the board is being moved have no whole board
        half = cv2.resize(gray, (size[0] // 2, size[1] // 2), interpolation=cv2.INTER_AREA)
        quick, _ = cv2.findChessboardCornersSB(half, inner, flags=cv2.CALIB_CB_NORMALIZE_IMAGE)
        if quick:
            try:
                seen = find_board(gray, inner)
            except RuntimeError:
                seen = None
        now = time.time()
        with self._lock:
            shots = self._lens_shots.setdefault(camera, [])
            state, took = "none", False
            if seen is not None:
                before = self._lens_prev.get(camera)
                still = before is not None and now - before[1] < 1.5 and float(np.mean(np.linalg.norm(before[0] - seen, axis=-1))) < LENS_STILL_PX
                self._lens_prev[camera] = (seen, now)
                shape = shot_shape(seen, size, inner)
                new = shot_gap(shape, [shot[2] for shot in shots]) > LENS_NEW_SPOT
                state = "moving" if not still else ("shot" if new else "seen before")
                if still and new and now - self._lens_last_shot.get(camera, 0.0) > 0.8 and len(shots) < LENS_SHOTS_MAX:
                    shots.append((seen.copy(), board_points(inner, target["square_m"]), shape))
                    self._lens_last_shot[camera] = now
                    took = True
            else:
                self._lens_prev.pop(camera, None)
            cells = covered_cells([shot[0] for shot in shots], size)
            count = len(shots)
        gx, gy = LENS_GRID
        return {"ok": True, "found": seen is not None, "state": state, "took": took, "shots": count, "wanted": LENS_SHOTS_WANTED,
                "least": LENS_MIN_SAMPLES, "coverage": round(len(cells) / float(gx * gy), 2), "picture": lens_picture(bgr, seen, inner, cells, state)}

    @rpc
    def lens_solve(self, camera: int = 0) -> dict[str, Any]:
        """The lens from the shots of the lens step; when it fits them (PASS_LENS_PX) every look of this run uses it."""
        camera = int(camera)
        with self._lock:
            shots = list(self._lens_shots.get(camera, []))
        if len(shots) < LENS_MIN_SAMPLES:
            return {"ok": False, "pass": False, "why": f"{len(shots)} shots so far: measuring the lens needs at least {LENS_MIN_SAMPLES}."}
        size = self._lens_size.get(camera) or self._last_size
        lens = measure_lens([(shot[0], None, None, shot[1]) for shot in shots], size, None)
        matrix, dist = lens.pop("matrix"), lens.pop("dist")
        lens["shots"] = len(shots)
        cells = covered_cells([shot[0] for shot in shots], size)
        coverage = round(len(cells) / float(LENS_GRID[0] * LENS_GRID[1]), 2)
        if lens["rms_px"] > PASS_LENS_PX:
            return {"ok": True, "pass": False, "lens": lens, "coverage": coverage,
                    "why": f"The lens leaves the board's corners {lens['rms_px']:.1f} px from where they were seen (more than {PASS_LENS_PX:.0f}): a shot was blurred or the board bent. Start over, and hold the board flat and still."}
        with self._lock:
            self._lens[camera] = {"public": lens, "matrix": matrix, "dist": dist, "model": lens["model"]}
        kind = "a fisheye lens" if lens["model"] == "equidistant" else "an ordinary lens"
        return {"ok": True, "pass": True, "lens": lens, "coverage": coverage, "why": f"Lens measured from {len(shots)} shots ({kind}): the corners land within {lens['rms_px']:.2f} px."}

    @rpc
    def lens_reset(self, camera: int = 0) -> dict[str, Any]:
        """Start the lens step over: no shots, and the measured lens (if any) is no longer used."""
        camera = int(camera)
        with self._lock:
            for kept in (self._lens_shots, self._lens_prev, self._lens_last_shot, self._lens):
                kept.pop(camera, None)
        return {"ok": True, "shots": 0}

    @rpc
    def lens_use_reported(self, camera: int = 0) -> dict[str, Any]:
        """Use the lens the camera reports (a lens measured earlier and saved with the project) instead of measuring."""
        camera = int(camera)
        info = self._infos.get(camera)
        if info is None:
            return {"ok": False, "why": "No camera info yet"}
        camera_matrix, dist_coeffs = camera_info_to_cv_matrices(info)
        matrix = np.asarray(camera_matrix, dtype=np.float64)
        model = "equidistant" if str(info.distortion_model or "").lower() in ("equidistant", "fisheye", "kannala_brandt") else "plumb_bob"
        dist = np.zeros(5) if dist_coeffs is None else np.asarray(dist_coeffs, dtype=np.float64).reshape(-1)
        dist = dist[:4] if model == "equidistant" else dist[:5]
        lens = {"width": int(info.width), "height": int(info.height), "rms_px": None, "fx": round(float(matrix[0, 0]), 3), "fy": round(float(matrix[1, 1]), 3),
                "cx": round(float(matrix[0, 2]), 3), "cy": round(float(matrix[1, 2]), 3), "distortion": [round(float(v), 6) for v in dist], "model": model, "saved": True}
        with self._lock:
            self._lens[camera] = {"public": lens, "matrix": matrix, "dist": dist, "model": model}
        return {"ok": True, "pass": True, "lens": lens, "why": "Using the lens saved with the project."}

    @rpc
    def calibration_fixed(self, camera: int) -> dict[str, Any]:
        """A fixed camera's pose in the world from one look at the tag, whose place on the bench is known."""
        from scipy.spatial.transform import Rotation

        views = []
        for _ in range(5):
            try:
                tag, _, _ = self._tag(int(camera))
            except RuntimeError as error:
                return {"ok": False, "message": str(error)}
            views.append(tag)
        world_T_tag = _matrix(np.eye(3), np.array(self.config.tag_position))
        poses = [world_T_tag @ np.linalg.inv(tag) for tag in views]
        position = np.mean([p[:3, 3] for p in poses], axis=0)
        spread = float(np.linalg.norm(np.std([p[:3, 3] for p in poses], axis=0)) * 1000.0)
        from tulipulation import mounts

        rotation_xyzw = Rotation.from_matrix(poses[-1][:3, :3]).as_quat()
        return {
            "ok": True,
            "mount": mounts.mount_of_world(position, rotation_xyzw),
            "parent": self.config.world_frame,
            "samples": len(views),
            "error_mm": round(spread, 2),
            "translation_xyz": [round(float(v), 5) for v in position],
            "rotation_xyzw": [round(float(v), 6) for v in Rotation.from_matrix(poses[-1][:3, :3]).as_quat()],
        }
