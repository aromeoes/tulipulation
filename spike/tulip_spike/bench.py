"""The bench scene and the arms that can stand on it.

`scene/bench.xml` has the table, the objects, the bin and the tag, and no robot. An arm is a
separate MJCF; `compose()` joins the two the way `MujocoSimModule` does when it is given
`scene_xml` and `robot_mjcf` (MjSpec.attach at the world origin), so a standalone check and
the DimOS run load the same model.
"""

from __future__ import annotations

from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parents[1]
SCENE_DIR = SPIKE_DIR / "scene"
BENCH_XML = SCENE_DIR / "bench.xml"
B601_XML = SCENE_DIR / "arms" / "b601.xml"

CAMERA_NAME = "wrist_camera"
CAMERA_OPTICAL_FRAME = f"{CAMERA_NAME}_color_optical_frame"
#: Bodies whose true pose the simulator reports on `body_poses`.
OBJECTS = ("duck", "mug", "bottle", "bin")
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


def bench_xml(positions: dict[str, tuple[float, float]] | None = None) -> Path:
    """The bench file, or a copy with some objects moved: {"duck": (x, y)}.

    The copy is written beside bench.xml (its asset paths are relative) as bench.variant.xml.
    """
    build_tag()
    if not positions:
        return BENCH_XML
    import xml.etree.ElementTree as ET

    tree = ET.parse(BENCH_XML)
    for body in tree.getroot().iter("body"):
        if body.get("name") in positions:
            x, y = positions[body.get("name")]
            body.set("pos", f"{x:g} {y:g} {body.get('pos').split()[2]}")
    variant = SCENE_DIR / "bench.variant.xml"
    tree.write(variant)
    return variant


def b601_meshdir() -> Path:
    """The vendor's mesh folder in DimOS's robot asset cache (fetched on first use)."""
    from dimos.robot.manipulators.seeed_b601_dm.config import B601_DM_SOURCE

    return Path(str(B601_DM_SOURCE / "Rebot_Arm_description/DM/meshes"))


def compose(robot_mjcf: Path | None = None, robot_meshdir: Path | None = None):
    """The bench with an arm at the origin, as MujocoSimModule composes it. Returns MjModel."""
    import mujoco

    build_tag()
    scene = mujoco.MjSpec.from_file(str(BENCH_XML))
    if robot_mjcf is not None:
        robot = mujoco.MjSpec.from_file(str(robot_mjcf))
        if robot_meshdir is not None:
            robot.meshdir = str(robot_meshdir)
        scene.option.timestep = robot.option.timestep
        scene.attach(robot, prefix=None, frame=scene.worldbody.add_frame(pos=[0.0, 0.0, 0.0]))
    return scene.compile()
