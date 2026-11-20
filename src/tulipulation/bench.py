"""The bench scene and the files of the arms that can stand on it.

`scene/bench.xml` has the table, every object the bench knows, the bin and the tag, and no
robot (the scene the spike settled on: spike/README.md). `write_scene()` writes the scene a
project uses (the objects of its layout, its fixed cameras) and `write_arm()` the arm's MJCF
with the project's wrist cameras; `MujocoSimModule` joins the two (MjSpec.attach).
"""

from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

from tulipulation import mounts
from tulipulation.project import state_dir

PACKAGE_DIR = Path(__file__).resolve().parent
SCENE_DIR = PACKAGE_DIR / "scene"
BENCH_XML = SCENE_DIR / "bench.xml"
ARM_XML = {
    "b601": SCENE_DIR / "arms" / "b601.xml",
    "openyam": SCENE_DIR / "arms" / "openyam.xml",
    "xarm7": SCENE_DIR / "arms" / "xarm7.xml",
}

#: The first camera keeps DimOS's stock stream names (color_image, ...); the others are cam1, cam2, cam3.
CAMERA_NAMES = ("wrist_camera", "cam1", "cam2", "cam3")
#: What stands on the bench is scene data, not code: scene/things.json names each body's label, the words a
#: detector knows it by and what the agent is told about it, and where the bodies stand (one placement table per
#: arm where it differs: no single placement worked for both the B601 and the OpenYAM, which needs them 3 cm
#: nearer the centre line). The set is the one DimOS's official pick skills take (spike/README.md).
THINGS_JSON = SCENE_DIR / "things.json"


def _scene_data() -> dict:
    import json

    return json.loads(THINGS_JSON.read_text())


def things() -> dict[str, dict]:
    """Every body the scene data describes: name -> {label, look_for, about, note, fixed}."""
    return {name: dict(entry) for name, entry in _scene_data()["things"].items()}


def layout_for(arm: str) -> dict[str, tuple[float, ...]]:
    """Where the movable things stand for this arm: body -> (x, y) or (x, y, yaw in degrees)."""
    placed = _scene_data()["placed"]
    return {name: tuple(float(v) for v in at) for name, at in placed.get(arm, placed["default"]).items()}


def on_the_bench(layout: dict[str, tuple[float, ...]] | None = None) -> dict[str, dict]:
    """The things a project's bench really holds: the bodies of its layout and what is fixed to the table,
    each with its scene data (a body the data does not describe is called by its own name and has no words)."""
    known = things()
    layout = layout_for("default") if layout is None else layout
    out = {name: known.get(name, {"label": name, "look_for": []}) for name in layout}
    out.update({name: entry for name, entry in known.items() if entry.get("fixed")})
    return out


def words(layout: dict[str, tuple[float, ...]] | None = None) -> list[str]:
    """What a simulated project looks for before the user changes anything: the words of the things on its bench."""
    out: list[str] = []
    for entry in on_the_bench(layout).values():
        for word in entry.get("look_for") or []:
            if word.lower() not in [w.lower() for w in out]:
                out.append(word)
    return out


def labels(layout: dict[str, tuple[float, ...]] | None = None) -> dict[str, str]:
    """Body name -> what the app calls it, for the movable things of a layout."""
    known = things()
    layout = layout_for("default") if layout is None else layout
    return {name: known.get(name, {}).get("label", name) for name in layout}


BIN_CENTRE = (0.17, 0.0)
BIN_INNER = ((BIN_CENTRE[0] - 0.078, BIN_CENTRE[0] + 0.078), (BIN_CENTRE[1] - 0.100, BIN_CENTRE[1] + 0.100))
TAG_SIZE_M = 0.06
TAG_POSITION = (0.17, -0.21, 0.001)
_TAG_CELLS, _MARGIN_CELLS = 8, 1  # tag36h11 is 8 cells across; one white cell around it

#: Height of each arm's origin above the table top, metres (spike/README.md, section 6).
MOUNT_Z = {"b601": 0.0, "openyam": 0.0764, "xarm7": 0.0}


def tracked(layout: dict[str, tuple[float, ...]] | None = None) -> list[str]:
    """Bodies whose true pose the simulator reports on `body_poses` (drawn by the app's 3D view)."""
    return [*(layout_for("default") if layout is None else layout), *(name for name, entry in things().items() if entry.get("fixed"))]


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


def generated_dir() -> Path:
    path = state_dir() / "generated"
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_scene(cameras: list[dict], layout: dict[str, tuple[float, ...]] | None = None, arm: str = "b601") -> Path:
    """The project's scene: bench.xml with the layout's objects and one camera per fixed (table) mount."""
    import math

    build_tag()
    layout = dict(layout_for(arm) if layout is None else layout)
    tree = ET.parse(BENCH_XML)
    root = tree.getroot()
    compiler = root.find("compiler")
    compiler.set("meshdir", str(SCENE_DIR / "assets"))
    compiler.set("texturedir", str(SCENE_DIR / "assets"))
    world = root.find("worldbody")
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
    for index, camera in enumerate(cameras):
        mount = camera.get("mount") or {}
        if mount.get("parent") != "table":
            continue
        position, quat = mounts.table_pose(mount)
        ET.SubElement(world, "camera", name=CAMERA_NAMES[index], mode="fixed", pos=_fmt(position), quat=_fmt(quat), fovy=str(mounts.FOVY))
    out = generated_dir() / "bench.xml"
    tree.write(out)
    return out


def write_arm(arm: str, cameras: list[dict]) -> Path:
    """The arm's MJCF with one camera per gripper mount (the stock wrist camera is replaced)."""
    tree = ET.parse(ARM_XML[arm])
    root = tree.getroot()
    parent, stock = None, None
    for body in root.iter("body"):
        for camera in body.findall("camera"):
            if camera.get("name") == "wrist_camera":
                parent, stock = body, camera
    if parent is None:
        raise ValueError(f"{ARM_XML[arm]} has no wrist_camera")
    frame = mounts.gripper_frame(arm)
    parent.remove(stock)
    for index, camera in enumerate(cameras):
        mount = camera.get("mount") or {}
        if mount.get("parent") != "gripper":
            continue
        position, quat = mounts.gripper_pose(frame, mount)
        ET.SubElement(parent, "camera", name=CAMERA_NAMES[index], pos=_fmt(position), quat=_fmt(quat), fovy=str(mounts.FOVY))
    out = generated_dir() / f"{arm}.xml"
    tree.write(out)
    return out


def _fmt(values) -> str:
    return " ".join(f"{float(v):.6g}" for v in values)


def compose(arm: str | None = None, scene_xml: Path | None = None, robot_mjcf: Path | None = None):
    """The bench with an arm at the origin, as MujocoSimModule composes it. Returns MjModel."""
    import mujoco

    build_tag()
    scene = mujoco.MjSpec.from_file(str(scene_xml or write_scene([])))
    if arm is not None:
        robot = mujoco.MjSpec.from_file(str(robot_mjcf or ARM_XML[arm]))
        robot.meshdir = str(arm_meshdir(arm))
        scene.option.timestep = robot.option.timestep
        scene.attach(robot, prefix=None, frame=scene.worldbody.add_frame(pos=[0.0, 0.0, MOUNT_Z[arm]]))
    return scene.compile()
