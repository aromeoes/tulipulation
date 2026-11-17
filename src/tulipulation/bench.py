"""The bench scene and the files of the arms that can stand on it.

`scene/bench.xml` has the table, the objects, the bin and the tag, and no robot. An arm is a
separate MJCF; `MujocoSimModule` joins the two when it is given `scene_xml` and `robot_mjcf`
(MjSpec.attach at the world origin). `compose()` does the same join for standalone checks.
"""

from __future__ import annotations

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
SCENE_DIR = PACKAGE_DIR / "scene"
BENCH_XML = SCENE_DIR / "bench.xml"
ARM_XML = {
    "b601": SCENE_DIR / "arms" / "b601.xml",
    "openyam": SCENE_DIR / "arms" / "openyam.xml",
    "xarm7": SCENE_DIR / "arms" / "xarm7.xml",
}

CAMERA_NAME = "wrist_camera"
#: Bodies whose true pose the simulator reports on `body_poses` (drawn by the app's 3D view).
OBJECTS = ("duck", "block", "bottle", "bin")
TAG_SIZE_M = 0.06
TAG_POSITION = (0.27, -0.21, 0.001)
_TAG_CELLS, _MARGIN_CELLS = 8, 1  # tag36h11 is 8 cells across; one white cell around it

#: Height of each arm's origin above the table top, metres (see spike/README.md, section 6).
MOUNT_Z = {"b601": 0.0, "openyam": 0.0764, "xarm7": 0.0}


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


def arm_meshdir(arm: str) -> Path:
    """The arm's mesh folder (DimOS's robot asset cache or data folder, fetched on first use)."""
    if arm == "b601":
        from dimos.robot.manipulators.seeed_b601_dm.config import B601_DM_SOURCE

        return Path(str(B601_DM_SOURCE / "Rebot_Arm_description/DM/meshes"))
    if arm == "openyam":
        from dimos.robot.manipulators.openyam.config import OPENYAM_PACKAGE

        return Path(str(OPENYAM_PACKAGE)) / "meshes"
    if arm == "xarm7":
        from dimos.utils.data import LfsPath

        return Path(str(LfsPath("xarm_grasp_sim/xarm7.xml"))).parent / "assets"
    raise ValueError(f"unknown arm {arm!r}")


def compose(arm: str | None = None, scene_xml: Path | None = None, robot_mjcf: Path | None = None):
    """The bench with an arm at the origin, as MujocoSimModule composes it. Returns MjModel."""
    import mujoco

    build_tag()
    scene = mujoco.MjSpec.from_file(str(scene_xml or BENCH_XML))
    if arm is not None:
        robot = mujoco.MjSpec.from_file(str(robot_mjcf or ARM_XML[arm]))
        robot.meshdir = str(arm_meshdir(arm))
        scene.option.timestep = robot.option.timestep
        scene.attach(robot, prefix=None, frame=scene.worldbody.add_frame(pos=[0.0, 0.0, MOUNT_Z[arm]]))
    return scene.compile()
