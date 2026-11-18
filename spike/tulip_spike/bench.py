"""The bench scene and the arms that can stand on it.

`scene/bench.xml` has the table, the objects, the bin and the tag, and no robot. An arm is a
separate MJCF; `compose()` joins the two the way `MujocoSimModule` does when it is given
`scene_xml` and `robot_mjcf` (MjSpec.attach at the world origin), so a standalone check and
the DimOS run load the same model.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parents[1]
# DimOS writes a run log wherever it is imported from (its checkout's logs/ by default), and
# the helpers below import it: keep those logs in the spike, also for the plain MuJoCo scripts.
os.environ.setdefault("DIMOS_RUN_LOG_DIR", str(SPIKE_DIR / "logs" / "dimos"))
SCENE_DIR = SPIKE_DIR / "scene"
BENCH_XML = SCENE_DIR / "bench.xml"
B601_XML = SCENE_DIR / "arms" / "b601.xml"
OPENYAM_XML = SCENE_DIR / "arms" / "openyam.xml"
XARM7_XML = SCENE_DIR / "arms" / "xarm7.xml"

CAMERA_NAME = "wrist_camera"
CAMERA_OPTICAL_FRAME = f"{CAMERA_NAME}_color_optical_frame"
#: Every object bench.xml knows: the detector prompt for it and the centre of its bounding
#: box relative to its body origin (the origin is on the table, under the object).
CATALOG = {
    "duck": {"prompt": "rubber duck", "centre": (0.0, 0.003, 0.0425)},
    # "cube" scores 0.59 and gets the whole block; "blue block" scores 0.17, gets only its top
    # face, and scores higher on the bin and the tag.
    "block": {"prompt": "cube", "centre": (0.0, 0.0, 0.0225)},
    "bottle": {"prompt": "bottle", "centre": (0.0, 0.0, 0.10)},
    "marker": {"prompt": "orange marker", "centre": (0.0, 0.0, 0.016)},
    "can": {"prompt": "red can", "centre": (0.0, 0.0, 0.0397)},
    "block35": {"prompt": "cube", "centre": (0.0, 0.0, 0.0175)},
    "can_small": {"prompt": "red can", "centre": (0.0, 0.0, 0.0305)},
    "can_full": {"prompt": "red can", "centre": (0.0, 0.0, 0.061)},
    "box": {"prompt": "brown box", "centre": (0.0, 0.0, 0.015)},
    "box_tall": {"prompt": "brown box", "centre": (0.0, 0.0, 0.0225)},
    "box_slim": {"prompt": "brown box", "centre": (0.0, 0.0, 0.0225)},
    "can_squat": {"prompt": "red can", "centre": (0.0, 0.0, 0.0256)},
}
#: The objects on the table and where: name -> (x, y) or (x, y, yaw in degrees about z).
#: Bodies in bench.xml that are not named here are left out of the scene.
#: This is the recommended set (README, "The bench"): what DimOS's official pick skills picked
#: and binned. Why the objects are where and how they are:
#: - the block is turned 30 degrees so a camera in front of it sees two of its sides; seen
#:   square on, the detector keeps only its top face;
#: - the box lies with its long side across the camera's view (along y, bench.xml's own
#:   turn): end on or at 45 degrees it is labelled "cube". It is on the left because the B601
#:   does not recognise it on the right.
#: LAYOUT is the B601's (and the xArm7's) layout; the OpenYAM has its own below.
LAYOUT: dict[str, tuple[float, ...]] = {
    "block35": (0.36, 0.0, 30.0),
    "box_tall": (0.30, 0.15),
    "can_small": (0.30, -0.15),
}
#: The same objects 3 cm nearer the centre line for the OpenYAM. The stock grasp closes the
#: jaws across the box, and on the left of the arm that turns the wrist roll toward its limit
#: of 105 degrees: 101 to 105 with the box at (0.30, 0.15) (IK failed in 3 runs of 6), 97 to
#: 98 here (picked in 4 of 4). The B601 cannot use these positions: its jaws land on the box.
LAYOUT_FOR: dict[str, dict[str, tuple[float, ...]]] = {
    "openyam": {
        "block35": (0.38, 0.0, 30.0),
        "box_tall": (0.33, 0.12),
        "can_small": (0.33, -0.12),
    },
}


def layout_for(arm: str) -> dict[str, tuple[float, ...]]:
    """The recommended layout for an arm."""
    return dict(LAYOUT_FOR.get(arm, LAYOUT))


#: Centre of the bin on the table (scene/bench.xml) and the x and y ranges of its inside.
BIN_CENTRE = (0.17, 0.0)
BIN_INNER = ((BIN_CENTRE[0] - 0.078, BIN_CENTRE[0] + 0.078), (BIN_CENTRE[1] - 0.100, BIN_CENTRE[1] + 0.100))


def in_bin(position) -> bool:
    """True if a body origin (x, y, z) is inside the bin, below the top of its walls."""
    (x0, x1), (y0, y1) = BIN_INNER
    return x0 < position[0] < x1 and y0 < position[1] < y1 and position[2] < 0.06


#: The arms' tip bodies in the composed model (MjSpec.attach prefixes robot names with "/"),
#: tracked so a script can compare where the planner thinks the hand is with where it is.
#: Names that an arm does not have are skipped by MujocoSimModule.
TIP_BODIES = ("/arm_tcp", "/link_tcp", "/link6")
#: Finger bodies of the three arms, tracked to measure the real jaw opening.
FINGER_BODIES = (
    ("/hand_right_finger", "/hand_left_finger"),  # OpenYAM
    ("/finger_left_link", "/finger_right_link"),  # B601
    ("/left_finger", "/right_finger"),  # xArm Gripper
)


def tracked(layout: dict[str, tuple[float, ...]] | None = None) -> list[str]:
    """Bodies whose true pose the simulator reports on `body_poses`."""
    return [*(layout or LAYOUT), "bin", *TIP_BODIES, *(name for pair in FINGER_BODIES for name in pair)]


def parse_layout(text: str) -> dict[str, tuple[float, ...]]:
    """ "block@0.36,0 marker@0.30,0.15,90" -> {"block": (0.36, 0.0), "marker": (0.30, 0.15, 90.0)}."""
    layout = {}
    for item in text.split():
        name, _, numbers = item.partition("@")
        layout[name] = tuple(float(v) for v in numbers.split(",")) if numbers else LAYOUT[name]
    return layout


TAG_SIZE_M = 0.06
_TAG_CELLS, _MARGIN_CELLS = 8, 1  # tag36h11 is 8 cells across; one white cell around it


def build_tag() -> Path:
    """Write the AprilTag image the bench shows (36h11 id 0), if it is not there yet."""
    tag_png = SCENE_DIR / "assets" / "apriltag_36h11_0.png"
    if not tag_png.exists():
        import cv2

        cell = 40
        tag = cv2.aruco.generateImageMarker(
            cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11), 0, _TAG_CELLS * cell
        )
        tag = cv2.copyMakeBorder(tag, *([_MARGIN_CELLS * cell] * 4), cv2.BORDER_CONSTANT, value=255)
        cv2.imwrite(str(tag_png), tag)
    return tag_png


def bench_xml(layout: dict[str, tuple[float, ...]] | None = None) -> Path:
    """Write the scene for a layout (default LAYOUT) and return its path.

    The file is written beside bench.xml (its asset paths are relative) as bench.variant.<id>.xml:
    bench.xml with the free objects that are not in the layout removed and the others moved.
    """
    import math
    import xml.etree.ElementTree as ET

    build_tag()
    layout = dict(LAYOUT if layout is None else layout)
    tree = ET.parse(BENCH_XML)
    world = tree.getroot().find("worldbody")
    for body in list(world.findall("body")):
        name = body.get("name")
        if body.find("freejoint") is None:
            continue
        if name not in layout:
            world.remove(body)
            continue
        x, y, *yaw = layout[name]
        body.set("pos", f"{x:g} {y:g} {body.get('pos').split()[2]}")
        if yaw:
            half = math.radians(yaw[0]) / 2
            body.set("quat", f"{math.cos(half):.7f} 0 0 {math.sin(half):.7f}")
    unknown = set(layout) - {body.get("name") for body in world.findall("body")}
    if unknown:
        raise ValueError(f"not in bench.xml: {sorted(unknown)}")
    # One file per layout, so runs started side by side do not overwrite each other's scene.
    digest = hashlib.sha1(repr(sorted(layout.items())).encode()).hexdigest()[:8]
    variant = SCENE_DIR / f"bench.variant.{digest}.xml"
    tree.write(variant)
    return variant


def b601_meshdir() -> Path:
    """The vendor's mesh folder in DimOS's robot asset cache (fetched on first use)."""
    from dimos.robot.manipulators.seeed_b601_dm.config import B601_DM_SOURCE

    return Path(str(B601_DM_SOURCE / "Rebot_Arm_description/DM/meshes"))


def openyam_package() -> Path:
    """The OpenYAM description folder in DimOS's robot asset cache (fetched on first use)."""
    from dimos.robot.manipulators.openyam.config import OPENYAM_PACKAGE

    return Path(str(OPENYAM_PACKAGE))


def xarm7_source() -> Path:
    """DimOS's own simulated xArm7 with gripper and wrist camera (data/xarm_grasp_sim)."""
    from dimos.utils.data import LfsPath

    return Path(str(LfsPath("xarm_grasp_sim/xarm7.xml")))


def arm_files(arm: str) -> tuple[Path, Path]:
    """(robot MJCF, mesh folder) for an arm."""
    if arm == "b601":
        return B601_XML, b601_meshdir()
    if arm == "openyam":
        return OPENYAM_XML, openyam_package() / "meshes"
    if arm == "xarm7":
        return XARM7_XML, xarm7_source().parent / "assets"
    raise ValueError(f"unknown arm {arm!r}")


#: Height of each arm's origin above the table top, metres. The B601's origin is the underside
#: of its base. The OpenYAM's is 7.6 cm up inside its base, so it is raised by that much. The
#: xArm7 stays at 0 as in DimOS's own grasp scene (its base mesh reaches 4 cm below).
MOUNT_Z = {"b601": 0.0, "openyam": 0.0764, "xarm7": 0.0}


def compose(
    robot_mjcf: Path | None = None, robot_meshdir: Path | None = None, mount_z: float = 0.0
):
    """The bench with an arm at the origin, as MujocoSimModule composes it. Returns MjModel."""
    import mujoco

    build_tag()
    scene = mujoco.MjSpec.from_file(str(bench_xml()))
    if robot_mjcf is not None:
        robot = mujoco.MjSpec.from_file(str(robot_mjcf))
        if robot_meshdir is not None:
            robot.meshdir = str(robot_meshdir)
        scene.option.timestep = robot.option.timestep
        scene.attach(robot, prefix=None, frame=scene.worldbody.add_frame(pos=[0.0, 0.0, mount_z]))
    return scene.compile()
