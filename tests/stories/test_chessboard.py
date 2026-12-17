"""The chessboard target for calibrating a camera on the gripper, offline: synthetic pictures of the owner's board
(10 x 7 squares, 9 x 6 inner corners, 24 mm squares) rendered at known poses through a 1280 x 720 camera like the
OAK-D-S2's colour camera. The app's own finder, ordering, pose and hand-eye solver are used on them.

- The solver recovers a known hand <- camera transform within 2 mm and 0.5 degrees.
- The board's frame is the same in every view, also when the camera has turned half a turn about its axis (the
  grid looks the same then; the squares' colours tell the ends apart).
- A board of which a part is hidden, or outside the picture, is not used.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

cv2 = pytest.importorskip("cv2")

from tulipulation import hand_eye  # noqa: E402

INNER = (9, 6)
SQUARE = 0.024
SIZE = (1280, 720)
K = np.array([[1030.0, 0.0, 641.0], [0.0, 1030.0, 362.0], [0.0, 0.0, 1.0]])   # about the OAK-D-S2 colour camera at 720p
PPM = 4000.0          # texture pixels per metre
MARGIN = 0.03         # white paper around the squares


def matrix(rotation, translation) -> np.ndarray:
    out = np.eye(4)
    out[:3, :3] = rotation if isinstance(rotation, np.ndarray) else rotation.as_matrix()
    out[:3, 3] = translation
    return out


def texture() -> tuple[np.ndarray, np.ndarray]:
    """The printed board (grey levels) and the map from the board's frame (x, y in metres) to its pixels."""
    columns, rows = INNER[0] + 1, INNER[1] + 1
    offset = SQUARE + MARGIN
    width, height = int((columns * SQUARE + 2 * MARGIN) * PPM), int((rows * SQUARE + 2 * MARGIN) * PPM)
    image = np.full((height, width), 235, np.uint8)
    for c in range(columns):
        for r in range(rows):
            if (c + r) % 2 == 0:   # the square at the origin's corner is black
                x0, y0 = int((MARGIN + c * SQUARE) * PPM), int((MARGIN + r * SQUARE) * PPM)
                image[y0:y0 + int(SQUARE * PPM), x0:x0 + int(SQUARE * PPM)] = 25
    to_texture = np.array([[PPM, 0.0, offset * PPM], [0.0, PPM, offset * PPM], [0.0, 0.0, 1.0]])
    return image, to_texture


BOARD, TO_TEXTURE = texture()


def render(camera_T_board: np.ndarray, hide: tuple[float, float, float, float] | None = None, seed: int = 0) -> np.ndarray:
    """What the camera sees of the board lying on a grey table; `hide` covers a part of the picture (x0, y0, x1, y1
    as fractions)."""
    r, t = camera_T_board[:3, :3], camera_T_board[:3, 3]
    homography = K @ np.column_stack([r[:, 0], r[:, 1], t]) @ np.linalg.inv(TO_TEXTURE)
    picture = cv2.warpPerspective(BOARD, homography, SIZE, flags=cv2.INTER_LINEAR, borderValue=140)
    picture = cv2.GaussianBlur(picture, (3, 3), 0.7)
    noise = np.random.default_rng(seed).normal(0.0, 2.0, picture.shape)
    picture = np.clip(picture.astype(np.float64) + noise, 0, 255).astype(np.uint8)
    if hide:
        x0, y0, x1, y1 = (int(v * s) for v, s in zip(hide, (SIZE[0], SIZE[1], SIZE[0], SIZE[1])))
        picture[y0:y1, x0:x1] = 140
    return picture


#: the board on the table in front of the arm, its z into the table (it is seen from above), turned 20 degrees
WORLD_T_BOARD = matrix(Rotation.from_euler("z", 20, degrees=True) * Rotation.from_euler("x", 180, degrees=True), [0.33, -0.04, 0.0])
CENTRE = WORLD_T_BOARD @ np.array([INNER[0] / 2 * SQUARE - SQUARE / 2, INNER[1] / 2 * SQUARE - SQUARE / 2, 0.0, 1.0])
#: the camera on the hand (hand <- camera optical): a few cm off the tip, tilted, as a wrist camera is
HAND_T_CAMERA = matrix(Rotation.from_euler("xyz", [8.0, -14.0, 92.0], degrees=True), [0.032, -0.061, 0.018])


def camera_looking(at: np.ndarray, distance: float, tilt_deg: float, around_deg: float, roll_deg: float) -> np.ndarray:
    """world <- camera optical: `distance` from `at`, `tilt_deg` from straight down, from the side `around_deg`,
    turned `roll_deg` about its own axis."""
    a, b = math.radians(tilt_deg), math.radians(around_deg)
    position = at[:3] + distance * np.array([math.sin(a) * math.cos(b), math.sin(a) * math.sin(b), math.cos(a)])
    z = (at[:3] - position) / np.linalg.norm(at[:3] - position)
    x = np.cross(z, [0.0, 0.0, 1.0]) if abs(z[2]) < 0.99 else np.array([1.0, 0.0, 0.0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    rotation = np.column_stack([x, y, z]) @ Rotation.from_euler("z", roll_deg, degrees=True).as_matrix()
    return matrix(rotation, position)


def seen_board(world_T_camera: np.ndarray, **render_kw) -> tuple[np.ndarray, tuple]:
    picture = render(np.linalg.inv(world_T_camera) @ WORLD_T_BOARD, **render_kw)
    corners = hand_eye.find_board(picture, INNER)
    points = hand_eye.board_points(INNER, SQUARE)
    pose, error = hand_eye.board_pose(corners, points, K, None)
    assert error < 1.0, f"{error:.2f} px for one flat board"
    return pose, (corners, K, None, points)


VIEWS = [  # (distance, tilt, around, roll): tilted and rolled against each other, as the page's view choice does
    (0.34, 5, 0, 0), (0.38, 22, 30, 15), (0.40, 25, 150, -20), (0.36, 20, 260, 40), (0.45, 28, 90, -35),
    (0.32, 15, 200, 60), (0.42, 24, 320, -60), (0.37, 18, 45, 175), (0.44, 26, 230, 120),
]


def test_the_solver_recovers_a_known_hand_to_camera_transform_from_chessboard_pictures():
    samples, views = [], []
    for k, (distance, tilt, around, roll) in enumerate(VIEWS):
        world_T_camera = camera_looking(CENTRE, distance, tilt, around, roll)
        world_T_hand = world_T_camera @ np.linalg.inv(HAND_T_CAMERA)
        pose, view = seen_board(world_T_camera, seed=k)
        samples.append((world_T_hand, pose))
        views.append(view)
    result = hand_eye.solve(samples, views, "b601", "tcp")
    off_mm = np.linalg.norm(np.array(result["translation_xyz"]) - HAND_T_CAMERA[:3, 3]) * 1000
    turned = Rotation.from_quat(result["rotation_xyzw"]) * Rotation.from_matrix(HAND_T_CAMERA[:3, :3]).inv()
    off_deg = math.degrees(turned.magnitude())
    assert off_mm < 2.0 and off_deg < 0.5, f"{off_mm:.2f} mm, {off_deg:.3f} degrees off: {result}"
    assert result["pass"] and result["reprojection_px"] < 1.0 and result["error_mm"] < 2.0, result
    board_world = np.array(result["tag_world"])
    assert np.linalg.norm(board_world - WORLD_T_BOARD[:3, 3]) < 0.002, f"the board's origin is put at {board_world}"


@pytest.mark.parametrize("roll", [0, 90, 180, 270])
def test_the_board_has_the_same_frame_whatever_way_the_camera_is_turned(roll):
    """The 9 x 6 grid is the same after a half turn; OpenCV may start it at any end. The board's frame must not."""
    for around in (0, 120, 240):
        world_T_camera = camera_looking(CENTRE, 0.38, 18, around, roll + around)
        pose, _ = seen_board(world_T_camera)
        world_T_board = world_T_camera @ pose
        off_mm = np.linalg.norm(world_T_board[:3, 3] - WORLD_T_BOARD[:3, 3]) * 1000
        off_deg = math.degrees(Rotation.from_matrix(world_T_board[:3, :3] @ WORLD_T_BOARD[:3, :3].T).magnitude())
        assert off_mm < 2.0 and off_deg < 0.5, f"turned {roll} degrees, seen from {around}: the board is put {off_mm:.1f} mm and {off_deg:.1f} degrees away"


def test_the_picture_turned_upside_down_gives_the_same_board():
    world_T_camera = camera_looking(CENTRE, 0.36, 10, 0, 0)
    picture = render(np.linalg.inv(world_T_camera) @ WORLD_T_BOARD)
    upright = hand_eye.find_board(picture, INNER)
    turned = hand_eye.find_board(np.ascontiguousarray(picture[::-1, ::-1]), INNER)
    back = np.array([SIZE[0] - 1, SIZE[1] - 1]) - turned        # the turned picture's corners, put back
    assert np.abs(back - upright).max() < 0.5, "the corners come in another order when the picture is turned"


@pytest.mark.parametrize("hide", [(0.45, 0.35, 0.60, 0.55), (0.0, 0.0, 0.40, 1.0)], ids=["a hand over the middle", "the left part out of view"])
def test_a_board_partly_hidden_or_out_of_the_picture_is_not_used(hide):
    world_T_camera = camera_looking(CENTRE, 0.36, 10, 0, 0)
    picture = render(np.linalg.inv(world_T_camera) @ WORLD_T_BOARD, hide=hide)
    with pytest.raises(RuntimeError, match="whole chessboard is not in view"):
        hand_eye.find_board(picture, INNER)
    # and when the camera is so close that the board runs past the picture's edges
    with pytest.raises(RuntimeError, match="whole chessboard is not in view"):
        hand_eye.find_board(render(np.linalg.inv(camera_looking(CENTRE, 0.14, 0, 0, 0)) @ WORLD_T_BOARD), INNER)


def test_the_verdict_says_why():
    assert hand_eye.verdict(9, 1.2, 0.4)[0]
    ok, why = hand_eye.verdict(4, 1.0, 0.4)
    assert not ok and "at least 6" in why
    ok, why = hand_eye.verdict(9, 8.0, 0.4)
    assert not ok and "square size" in why
    ok, why = hand_eye.verdict(9, 1.0, 3.5)
    assert not ok and "px" in why


def test_a_target_is_completed_from_the_settings_and_a_wrong_one_is_refused():
    class Config:
        marker_length_m, board_inner, board_square_m = 0.06, (9, 6), 0.024

    assert hand_eye.target_of({"type": "chessboard"}, Config) == {"type": "chessboard", "inner": [9, 6], "square_m": 0.024}
    assert hand_eye.target_of({"type": "chessboard", "square_m": 0.025}, Config)["square_m"] == 0.025
    assert hand_eye.target_of(None, Config) == {"type": "apriltag", "size_m": 0.06}
    with pytest.raises(RuntimeError, match="two different"):
        hand_eye.target_of({"type": "chessboard", "inner": [6, 6]}, Config)
    with pytest.raises(RuntimeError, match="not a printed board"):
        hand_eye.target_of({"type": "chessboard", "square_m": 2.4}, Config)


def test_the_real_build_takes_the_real_calibration_and_only_then_the_pick_skills():
    """On the real arm: the calibration module is there whenever the wrist OAK is; a calibration made on the real arm
    (and passed) places the camera and brings the scan, pick and place skills; one made in simulation does not; and
    Camera only never picks (the camera is not on the arm)."""
    generator = pytest.importorskip("tulipulation.generator")
    from tulipulation import mounts

    mount = mounts.default_mount("b601", 0)
    real = {"ok": True, "pass": True, "parent": "tcp", "translation_xyz": [0.032, -0.061, 0.018], "rotation_xyzw": [0.0, 0.0, 0.0, 1.0], "error_mm": 1.4}

    def built(camera: dict, asked: dict | None = None) -> tuple[set[str], list]:
        blueprint = generator.build_real({"arm": "b601", "cameras": [camera], "features": {"agent": False}}, asked or {"connection": "mock", "camera": "oak"})
        # the real run's pick is DimOS's PickAndPlaceModule held to the arm's measured reach (reach_limit.LimitedPick)
        names = {"PickAndPlaceModule" if entry.module.__name__ == "LimitedPick" else entry.module.__name__ for entry in blueprint.blueprints}
        poses = next(entry.kwargs for entry in blueprint.blueprints if entry.module.__name__ == "CameraPoses")["cameras"]
        return names, poses

    names, poses = built({"type": "oak", "mount": mount})
    assert "HandEyeCalibration" in names and "PickAndPlaceModule" not in names and "PictureFacts" in names, names
    assert poses[0]["translation_xyz"] != real["translation_xyz"]
    names, _ = built({"type": "oak", "mount": mount, "calibration": real})   # made in simulation: not this camera's place
    assert "PickAndPlaceModule" not in names, names
    names, poses = built({"type": "oak", "mount": mount, "calibration_real": real})
    assert {"HandEyeCalibration", "PickAndPlaceModule", "SceneFacts", "StandingGrasp"} <= names and "PictureFacts" not in names, names
    assert poses[0]["translation_xyz"] == real["translation_xyz"] and poses[0]["parent"] == "tcp", poses[0]
    names, _ = built({"type": "oak", "mount": mount, "calibration_real": {**real, "pass": False}})
    assert "PickAndPlaceModule" not in names, "a calibration that failed brought the pick skills"
    names, _ = built({"type": "oak", "mount": mount, "calibration_real": {**real, "pass": False, "rough": True}})
    assert "PickAndPlaceModule" in names, "a rough calibration the person chose to use did not bring the pick skills"
    names, _ = built({"type": "oak", "mount": mount, "calibration_real": real}, {"connection": "mock", "camera": "oak", "camera_only": True})
    assert "PickAndPlaceModule" not in names, "Camera only has the pick skills"


def test_the_agent_on_a_calibrated_real_arm_keeps_the_real_arm_s_rules():
    from tulipulation import arms, prompts

    text = " ".join(prompts.system_prompt(arms.spec("b601", real=True), sees=True, real=True, look_for=["power bank"]).split())
    assert "This is the real arm on the person's desk" in text and "do not go_home before a pick unless asked" in text, text[-900:]
    assert "do not go_home before a pick" not in " ".join(prompts.system_prompt(arms.spec("b601"), sees=True, look_for=["red can"]).split())
