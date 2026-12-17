"""The app's own API (under api/): the project store and what the page cannot do itself."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import shutil
import threading
import time
import subprocess
import uuid

import episodes as ep
import hardware
import owner
import session

BLUEPRINT = "tulipulation.project"
#: The zenoh domain of every simulated run: its streams live under dimos-domains/<this>/,
#: apart from the un-domained streams a real stack on the same machine would use.
SIM_DOMAIN = "tulipulation-sim"
#: A run stays on this app's private zenoh bus (desktop/zenoh_hub.py): it dials nothing. DimOS's gateway (API 9) gives
#: every launch Desktop's own endpoint (config.yaml `zenoh.connect`, env ZENOH_CONNECT), which here is the hub's
#: outside port: the run's processes then sit on both sides of the hub. Every message arrives twice (measured
#: 2026-12-10: the coordinator's 100 Hz joint states at 200 Hz, twice the pictures in a recording), and its
#: processes are linked to Desktop's side of the hub, where the hub is there to let no RPC through. The empty flag overrides it.
PRIVATE_BUS = {"zenoh_connect": ""}


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


@dataclass
class Raw:
    body: bytes
    content_type: str


class Config:
    data_dir: Path = Path(".")
    desktop_url: str = ""
    dimos_dir: str | None = None
    dimos_python: str | None = None


CONFIG = Config()
_lock = threading.RLock()
KEEPER: session.Keeper | None = None


def configure(data_dir: Path, desktop_url: str, dimos_dir: str | None, dimos_python: str | None) -> None:
    CONFIG.data_dir, CONFIG.desktop_url = Path(data_dir), desktop_url.rstrip("/")
    CONFIG.dimos_dir, CONFIG.dimos_python = dimos_dir, dimos_python
    (CONFIG.data_dir / "projects").mkdir(parents=True, exist_ok=True)
    # the recorder's session is kept under its ceiling from here (and removed when the project stops)
    global KEEPER
    KEEPER = session.Keeper(data_dir=CONFIG.data_dir, state_file=state_dir() / "active-project.json", desktop_url=CONFIG.desktop_url, blueprint=BLUEPRINT)
    KEEPER.begin()


def state_dir() -> Path:
    """Where the blueprint process looks for the active project (tulipulation.project)."""
    return Path(os.environ.get("TULIPULATION_STATE") or Path.home() / ".local/state/tulipulation")


# ───────── catalog ─────────
# `tcp` is the planning tip the blueprint gives each arm (tulipulation/arms.py), for the page's pose readout;
# `mount_z` the height of the arm's origin above the table; `gripper_joint` the coordinator's gripper joint; `real`: the
# app runs it on real hardware too (REAL_ARMS says how it finds the arm's bus).
ARMS = [
    {"id": "b601", "name": "Seeed B601-DM", "model": "b601", "sim": True, "real": True, "mount_z": 0.0,
     "tcp": {"link": "link6", "xyz": [0.0, 0.0, 0.15539], "rpy": [0.0, 0.0, 0.0]}, "gripper_joint": "arm/finger_left", "dof": 6,
     # the B601's first three joints turn at 0.2 rad/s at most: a slower jog stays on its axis (docs/build-notes.md)
     "jog": {"lin": 0.025, "ang": 0.3}},
    {"id": "xarm7", "name": "UFACTORY xArm7", "model": "xarm7", "sim": True, "mount_z": 0.0,
     "tcp": {"link": "link_tcp", "xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]}, "gripper_joint": "arm/drive_joint", "gripper_asset": "drive_joint", "dof": 7, "jog": {"lin": 0.06, "ang": 0.5}},
    {"id": "openyam", "name": "OpenYAM", "model": "openyam", "sim": True, "real": True, "mount_z": 0.0764,
     "tcp": {"link": "tcp", "xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]}, "gripper_joint": "arm/joint7", "dof": 6, "jog": {"lin": 0.05, "ang": 0.5},
     # DimOS's OpenYAM (real and mock connections) reports joint7 open at the lower end of its range (the gripper task's
     # open_at "lower"); the drawn model opens at the upper end. The page mirrors the value in that range to draw it
     # (seen 2026-11-30: the real jaw open, drawn closed)
     "real_jaw": {"range": [0.01081, 0.0594641], "open_at": "lower"}},
]
#: The bench as tulipulation/bench.py builds it (kept in step by tests/stories/test_slice4.py).
SCENE = {
    # body name in the simulator -> what the app calls it and its shape for the 3D view (metres)
    "objects": {
        "block35": {"label": "block", "box": [0.035, 0.035, 0.035], "color": [0.11, 0.23, 1.0]},
        "box_tall": {"label": "box", "box": [0.060, 0.040, 0.045], "color": [0.505, 0.341, 0.153]},
        "can_small": {"label": "can", "cylinder": [0.0165, 0.061], "color": [0.78, 0.10, 0.10]},
    },
    "bin_centre": [0.17, 0.0],
    "bin_inner": [[0.092, 0.248], [-0.100, 0.100]],
    "tag": {"position": [0.17, -0.21, 0.001], "size": 0.06},
    # what the agent stories ask for first: the block, which DimOS's stock pick skill takes with every arm
    "pick_target": {"body": "block35", "say": "block"},
}
WRIST_MOUNT = {
    # above the gripper, the lens row across the hand, as on the real bench (the simulated arm's stock camera)
    "b601": {"parent": "gripper", "fwd": -10.5, "left": 0.0, "up": 7.5, "tilt": 20.0, "pan": 0.0, "roll": 0.0},
    "xarm7": {"parent": "gripper", "fwd": -17.2, "left": 0.0, "up": 5.0, "tilt": 0.0, "pan": 0.0, "roll": 0.0},
    "openyam": {"parent": "gripper", "fwd": -7.0, "left": 0.0, "up": 7.0, "tilt": 15.0, "pan": 0.0, "roll": 0.0},
}
TABLE_MOUNTS = [
    {"parent": "table", "fwd": 95, "left": 0, "up": 42, "tilt": 30, "pan": 180, "roll": 0},
    {"parent": "table", "fwd": 95, "left": 0, "up": 42, "tilt": 30, "pan": 180, "roll": 0},
    {"parent": "table", "fwd": 30, "left": 70, "up": 40, "tilt": 28, "pan": -90, "roll": 0},
    {"parent": "table", "fwd": 28, "left": 0, "up": 95, "tilt": 90, "pan": 0, "roll": 0},
]


def default_mount(arm: str, index: int) -> dict:
    return dict(WRIST_MOUNT.get(arm, WRIST_MOUNT["b601"])) if index == 0 else dict(TABLE_MOUNTS[min(index, 3)])


#: A kit's wrist camera as its maker builds it and publishes it, for a person who would rather not calibrate with a
#: chessboard. The OpenYAM's is Anvil's (github.com/anvil-robotics/anvil-hw at a081f845be, Apache-2.0): the camera's
#: place on the hand (`openyam/openyam-cameras.yaml`: `wrist_cam` in `hand`, the optical frame) and one lens per
#: camera module (`anvil-camera-intrinsics/`, 1920x1080, equidistant). Anvil's `hand` has the axes of this app's `tcp`
#: and its `hand_tcp` (hand + 8 cm along the approach) is the same point: both are 13 cm from link 6 along the approach
#: (checked by forward kinematics on Anvil's model and DimOS's at random joint angles: same rotation, same point). So
#: the camera from the tcp is Anvil's xyz less 8 cm along z, with Anvil's rotation. On the owner's arm a chessboard
#: calibration (2026-11-26) found the same rotation within 0.2 degrees and the same lens within 1.1 degrees.
KIT_CAMERAS = {
    "openyam": {
        "maker": "Anvil",
        "source": "github.com/anvil-robotics/anvil-hw a081f845be",
        "translation_xyz": [0.074, 0.001, -0.071],
        "rotation_xyzw": [-0.28364, -0.28364, 0.64773, 0.64772],
        # the same place said as a mount (tulipulation.mounts.mount_of_hand; a check keeps the two equal)
        "mount": {"parent": "gripper", "fwd": -7.1, "left": -0.1, "up": 7.4, "tilt": 47.3, "pan": 0.0, "roll": 0.0},
        "lenses": [
            {"id": "fisheye", "name": "Fisheye", "say": "a round picture with black corners",
             "size": [1920, 1080], "fx": 601.947, "fy": 602.143, "cx": 974.947, "cy": 564.127,
             "distortion": [-0.0361109, -0.0040187, 0.000732895, -0.000256313]},
            {"id": "pseudo-fisheye", "name": "Pseudo-fisheye", "say": "a wide picture that fills the frame",
             "size": [1920, 1080], "fx": 768.104, "fy": 768.401, "cx": 990.846, "cy": 617.391,
             "distortion": [0.12223, -0.0343989, -0.00417198, 0.00219976]},
            {"id": "standard", "name": "Standard", "say": "the narrowest picture of the three",
             "size": [1920, 1080], "fx": 651.917, "fy": 652.233, "cx": 977.454, "cy": 561.954,
             "distortion": [0.332533, 0.107706, 0.0281643, 0.0126473]},
        ],
    },
}
#: The size the app runs a USB camera at (generator.WEBCAM_SIZE: a check keeps them equal). The 1280x720 picture is
#: the 1920x1080 one scaled (measured on the owner's camera: the focal length within 0.8 % of Anvil's, scaled), so the
#: lens scales with it; an equidistant lens's coefficients do not change with the scale.
KIT_LENS_SIZE = (1280, 720)
#: The table heights a calibration may carry (generator.calibrated_table believes up to 6 cm).
KIT_TABLE_LIMIT_M = 0.06


def kit_offer(project: dict) -> dict | None:
    """What the page offers for the project's arm in place of a chessboard: its maker and lenses, or None."""
    kit = KIT_CAMERAS.get(project.get("arm") or "")
    if kit is None:
        return None
    return {"maker": kit["maker"], "source": kit["source"], "mount": dict(kit["mount"]),
            "lenses": [{"id": lens["id"], "name": lens["name"], "say": lens["say"]} for lens in kit["lenses"]]}


def kit_calibration(arm: str, camera: dict, lens_id: str = "fisheye", table_z: float | None = None) -> dict:
    """The kit's published numbers as the camera's real calibration (`calibration_real`): the place on the hand and
    the lens a chessboard round would measure, here taken from the maker. Only for the kit's own USB camera on the
    gripper. `table_z`: the table top's height in the arm's world (metres, 0 when the arm stands on the table), which
    no published number can know."""
    kit = KIT_CAMERAS.get(arm)
    if kit is None:
        raise ApiError(400, "Only the OpenYAM kit has published camera numbers: calibrate this camera with a chessboard.")
    if camera.get("type") != "uvc" or (camera.get("mount") or {}).get("parent") != "gripper":
        raise ApiError(400, "The kit's numbers are for its own USB camera on the gripper: calibrate this camera with a chessboard.")
    lens = next((one for one in kit["lenses"] if one["id"] == lens_id), None)
    if lens is None:
        raise ApiError(400, f"The kit has no lens {lens_id!r}: one of " + ", ".join(one["id"] for one in kit["lenses"]) + ".")
    try:
        table = None if table_z is None or table_z == "" else float(table_z)
    except (TypeError, ValueError):
        raise ApiError(400, "The table height is a number of metres.") from None
    if table is not None and not abs(table) <= KIT_TABLE_LIMIT_M:
        raise ApiError(400, f"The table height is at most {KIT_TABLE_LIMIT_M * 100:.0f} cm above or below the arm's base.")
    sx, sy = KIT_LENS_SIZE[0] / lens["size"][0], KIT_LENS_SIZE[1] / lens["size"][1]
    return {
        "ok": True, "pass": True, "source": "kit",
        "why": f"{kit['maker']}'s published numbers for the kit's wrist camera ({lens['name'].lower()} lens), not measured on this arm",
        "kit": {"maker": kit["maker"], "source": kit["source"], "lens": lens["id"]},
        "parent": "tcp",
        "translation_xyz": list(kit["translation_xyz"]), "rotation_xyzw": list(kit["rotation_xyzw"]),
        "mount": dict(kit["mount"]),
        "error_mm": None, "reprojection_px": None, "samples": 0,
        "table_z": None if table is None else round(table, 4),
        "date": time.time(),
        "lens": {
            "model": "equidistant", "width": KIT_LENS_SIZE[0], "height": KIT_LENS_SIZE[1],
            "fx": round(lens["fx"] * sx, 3), "fy": round(lens["fy"] * sy, 3), "cx": round(lens["cx"] * sx, 3), "cy": round(lens["cy"] * sy, 3),
            "distortion": list(lens["distortion"]), "kit": lens["id"],
        },
    }


def kit_calibration_for(project_id: str, query: dict) -> dict:
    """The kit calibration for one of the project's cameras (`camera`, `lens`, `table_z` in the query), not saved:
    the page saves it with the project as it saves a chessboard's."""
    project = load_project(project_id)
    cameras = project.get("cameras") or []
    try:
        index = int(query.get("camera", 0))
    except (TypeError, ValueError):
        raise ApiError(400, "camera is the camera's number") from None
    if not 0 <= index < len(cameras):
        raise ApiError(400, f"no camera {index} in this project")
    return kit_calibration(project.get("arm") or "", cameras[index], str(query.get("lens") or "fisheye"), query.get("table_z"))


CAMERAS = [
    {"id": "oak", "name": "OAK-D S2", "model": "oak-d-s2"},
    {"id": "d435i", "name": "RealSense D435i", "model": "d435i"},
    {"id": "d405", "name": "RealSense D405", "model": "d405"},
    {"id": "gemini2", "name": "Orbbec Gemini 2", "model": "gemini2"},
    {"id": "uvc", "name": "USB camera", "model": "uvc32"},
    {"id": "other", "name": "Other camera", "model": None},
]


# ───────── projects ─────────
def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "project"


def _project_file(project_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{1,80}", project_id):
        raise ApiError(404, f"no project {project_id}")
    return CONFIG.data_dir / "projects" / project_id / "project.json"


#: The B601's default wrist mount until 2026-11-19: the same place on the hand in the numbers of the frame used
#: then, with the picture a quarter turn from the real camera's. A project that still has it gets today's default.
_B601_WRIST_BEFORE = {"fwd": -10.5, "left": -7.5, "up": 0.0, "tilt": 0.0, "pan": 20.0, "roll": 0.0}


def _current(project: dict) -> dict:
    """A stored project in today's terms."""
    if project.get("arm") == "b601":
        for camera in project.get("cameras") or []:
            mount = camera.get("mount") or {}
            if mount.get("parent") == "gripper" and all(abs(float(mount.get(k, 0.0)) - v) < 0.06 for k, v in _B601_WRIST_BEFORE.items()):
                camera["mount"] = dict(WRIST_MOUNT["b601"])
                camera["calibration"] = None   # it was made with the picture turned
                camera.pop("calibration_real", None)
    return project


def load_project(project_id: str) -> dict:
    path = _project_file(project_id)
    try:
        return _current(json.loads(path.read_text()))
    except (OSError, ValueError):
        raise ApiError(404, f"no project {project_id}") from None


def save_project(project: dict) -> dict:
    path = _project_file(project["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(project, indent=1))
    tmp.replace(path)
    return project


#: The detectors DimOS's scene registration module ships, as a project setting. The settings behind each id are
#: src/tulipulation/seeing.py's (a check keeps the two lists and DimOS's own in step). The numbers are measured on
#: this bench on an 8 GB GPU (docs/perception-report-2026-11-18.md): seconds for one look, GPU memory of the run.
DEFAULT_DETECTOR = "owlv2"
DETECTORS = [
    {
        "id": "owlv2", "name": "OWLv2", "default": True,
        "what": "DimOS's own detector. Quick. It takes some things for others: from the xArm7 it misses one of the bench's three things.",
        "cost": "0.6 GB to download · 0.8 s a look · 3.1 GB of GPU memory",
    },
    {
        "id": "moondream", "name": "Moondream",
        "what": "Found every thing on this bench in every look, with nothing made up. Slower and larger.",
        "cost": "3.6 GB to download · 2.1 s a look · 5.2 GB of GPU memory · does not fit together with Watch on 8 GB",
    },
    {
        "id": "yoloe", "name": "YOLO-E",
        "what": "Quickest and smallest. On this bench it found only the block.",
        "cost": "0.07 GB to download · 0.1 s a look · 1.0 GB of GPU memory",
    },
]
#: Who answers "describe the picture" in the Perception panel: DimOS's local vision-language model, DimOS's
#: VLMAgent through the project's OpenAI key, or whichever can run ("auto": the local one, else the key).
DESCRIBERS = ("auto", "local", "openai")
MOST_WORDS = 12


def _words(listed) -> list[str]:
    """A list of words as typed, tidied (src/tulipulation/seeing.py cleans the same way)."""
    out: list[str] = []
    for word in listed if isinstance(listed, list) else []:
        word = " ".join(str(word).split())[:40]
        if word and word.lower() not in [w.lower() for w in out]:
            out.append(word)
    return out[:MOST_WORDS]


def perception(project: dict, given: dict | None = None) -> dict:
    """A project's seeing settings, cleaned: the detector (one DimOS ships) and the user's changes to what is
    looked for.

    There is no list of things to look for in this code. A simulated run starts from the words of the things on
    its bench (scene data, read from the run) and the project stores what the user added and took out
    (`look_for.sim`); on real hardware and in Camera only the list is only what the user said is on the bench
    (`look_for.real`, empty at first). A project from before stored one whole list (`prompts`): it is kept as it
    is until the user changes the simulated list, and read as changes to the scene's words."""
    out = dict(project.get("perception") or {}) if given is None else dict(given)
    if out.get("detector") not in {d["id"] for d in DETECTORS}:
        if given is not None and out.get("detector"):
            raise ApiError(400, f"unknown detector {out.get('detector')}")
        out["detector"] = DEFAULT_DETECTOR
    look = out.get("look_for") if isinstance(out.get("look_for"), dict) else {}
    cleaned: dict = {"real": _words(look.get("real"))}
    if isinstance(look.get("sim"), dict):
        cleaned["sim"] = {"added": _words(look["sim"].get("added")), "removed": _words(look["sim"].get("removed")), "order": _words(look["sim"].get("order"))}
        out.pop("prompts", None)
    elif isinstance(out.get("prompts"), list):
        out["prompts"] = _words(out["prompts"])
    else:
        out.pop("prompts", None)
    out["look_for"] = cleaned
    if out.get("describe_with") not in DESCRIBERS:
        if given is not None and out.get("describe_with"):
            raise ApiError(400, f"describe_with is one of {', '.join(DESCRIBERS)}")
        out["describe_with"] = "auto"
    return out


def trust_mount(project: dict) -> bool:
    """Whether a project may see with its cameras where their mounts say they are, before any calibration.

    Every project runs in simulation today, where the mount's numbers are exactly where the simulated camera is
    (measured: the same detections, position error and pick success as after calibrating), so the default is yes.
    A project can switch it off (`trust_mount: false`); a project on real hardware must not have it.
    """
    return bool(project.get("trust_mount", True))


def public(project: dict) -> dict:
    """A project as the page sees it: everything but the key itself."""
    out = {key: value for key, value in project.items() if key != "api_key"}
    out["has_key"] = bool(_read_key(project["id"]))
    out["trust_mount"] = trust_mount(project)
    out["kit_camera"] = kit_offer(project)
    out["perception"] = perception(project)
    out["episodes"] = len(load_episodes(project["id"]))
    return out


def list_projects() -> list[dict]:
    out = []
    for path in sorted((CONFIG.data_dir / "projects").glob("*/project.json")):
        try:
            out.append(public(_current(json.loads(path.read_text()))))
        except (OSError, ValueError):
            continue
    out.sort(key=lambda p: p.get("opened_at") or p.get("created_at") or 0, reverse=True)
    return out


def create_project(body: dict) -> dict:
    name = str(body.get("name") or "").strip() or "My first project"
    arm = body.get("arm") or "b601"
    if arm not in {a["id"] for a in ARMS}:
        raise ApiError(400, f"unknown arm {arm}")
    cameras = body.get("cameras")
    if cameras is None:
        cameras = [{"type": "oak"}]
    known = {c["id"] for c in CAMERAS}
    for camera in cameras:
        if camera.get("type") not in known:
            raise ApiError(400, f"unknown camera {camera.get('type')}")
    if len(cameras) > 4:
        raise ApiError(400, "a project has at most 4 cameras")
    with _lock:
        base, project_id, n = slug(name), slug(name), 1
        while _project_file(project_id).exists():
            n += 1
            project_id = f"{base}-{n}"
        task = str(body.get("task") or "").strip() or "Put the block in the bin"
        project = {
            "id": project_id,
            "name": name,
            "arm": arm,
            "cameras": [{"type": c["type"], "mount": c.get("mount") or default_mount(arm, i), "calibration": c.get("calibration")} for i, c in enumerate(cameras)],
            "tasks": [{"id": uuid.uuid4().hex[:8], "name": task}],
            "task": 0,
            "poses": [],
            "created_at": time.time(),
            "opened_at": time.time(),
        }
        if isinstance(body.get("perception"), dict):   # the form's "Advanced": detector and things to look for
            project["perception"] = perception(project, body["perception"])
        save_project(project)
    if str(body.get("api_key") or "").strip():
        _write_key(project_id, str(body["api_key"]).strip())
    return public(project)


def gripper_open_cap(given: object) -> dict | None:
    """How far this project's real gripper may open, as measured on the arm (tests/manual/gripper_open_limit.py)."""
    if given is None:
        return None
    try:
        cap = float(given["cap"])  # type: ignore[index]
    except (KeyError, TypeError, ValueError):
        raise ApiError(400, "the gripper's open limit needs a cap") from None
    if not 0.5 <= cap <= 1.0:
        raise ApiError(400, f"a gripper open limit of {cap} is not between 0.5 and 1.0")
    return {"cap": round(cap, 3), **{k: given[k] for k in ("measured_at", "table", "stop_at", "free_torque_nm", "how") if k in given}}  # type: ignore[index]


def joint_offsets(given: object) -> dict | None:
    """The real arm's joint zero corrections, in degrees by joint ("yam_joint3": -3.75): the true angle is the reading
    plus it. The reach check measures them (tools/reach_check.py); the run puts them in its model (arms.py)."""
    if not given:
        return None
    if not isinstance(given, dict):
        raise ApiError(400, "joint corrections are degrees by joint name")
    out = {}
    for name, value in given.items():
        short = str(name).split("/")[-1]
        if not re.fullmatch(r"(yam_)?joint[1-6]", short):
            raise ApiError(400, f"{name!r} is not one of the arm's turning joints (joint1 to joint6)")
        try:
            degrees = float(value)
        except (TypeError, ValueError):
            raise ApiError(400, f"the correction of {short} is a number of degrees") from None
        if not math.isfinite(degrees) or abs(degrees) > 10:
            raise ApiError(400, f"a correction of {degrees} degrees on {short} is not a joint reading's error (at most 10)")
        if degrees:
            out[short] = round(degrees, 3)
    return out or None


def pick_reach_cm(given: object) -> float | None:
    """How far from the arm's base (cm) the real arm picks: as far as the reach check found it accurate."""
    if given is None:
        return None
    try:
        reach = float(given)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ApiError(400, "the pick reach is a number of centimetres") from None
    if not 15 <= reach <= 100:
        raise ApiError(400, f"a pick reach of {reach} cm is not between 15 and 100")
    return round(reach, 1)


def taught_grasps(given: object) -> dict:
    """The grasps taught from the arm's pose, one per thing (taught_grasp.py), checked."""
    if not isinstance(given, dict):
        raise ApiError(400, "taught grasps are one per thing")
    out = {}
    for thing, taught in given.items():
        try:
            out[str(thing).strip().lower()] = {
                **{key: float(taught[key]) for key in ("tilt_deg", "heading_deg", "roll_deg")},
                "offset_m": [float(v) for v in taught["offset_m"]][:3],
                **{key: taught[key] for key in ("object_size_cm", "from", "taught_at") if key in taught},
            }
        except (KeyError, TypeError, ValueError):
            raise ApiError(400, f"the taught grasp for {thing!r} is not complete") from None
    return out


def calibration_target(given: object) -> dict | None:
    """A project's calibration target as the page sends it, checked: the bench's AprilTag (simulation), or a printed
    chessboard with its inner corners (long side, short side) and its measured square edge in metres."""
    if given is None:
        return None
    if not isinstance(given, dict) or given.get("type") not in ("apriltag", "chessboard"):
        raise ApiError(400, "the calibration target is an AprilTag or a chessboard")
    if given["type"] == "apriltag":
        return {"type": "apriltag"}
    try:
        inner = [int(v) for v in given.get("inner") or (9, 6)]
        square = float(given.get("square_m") or 0.024)
    except (TypeError, ValueError):
        raise ApiError(400, "the chessboard's corners and square size are numbers") from None
    if len(inner) != 2 or min(inner) < 2 or max(inner) > 30 or inner[0] == inner[1]:
        raise ApiError(400, "a chessboard needs two different numbers of inner corners, such as 9 x 6")
    if not 0.005 <= square <= 0.2:
        raise ApiError(400, f"a square edge of {square * 1000:.1f} mm is not a printed board's (5 to 200 mm)")
    return {"type": "chessboard", "inner": sorted(inner, reverse=True), "square_m": round(square, 5)}


def update_project(project_id: str, body: dict) -> dict:
    with _lock:
        project = load_project(project_id)
        for key in ("name", "cameras", "tasks", "task", "poses", "layout", "calibration", "headset", "watch", "trust_mount", "perception", "software_sim"):
            if key in body:
                project[key] = body[key]
        if "gripper_open_cap" in body:
            project["gripper_open_cap"] = gripper_open_cap(body["gripper_open_cap"])
        if "joint_offsets" in body:
            project["joint_offsets"] = joint_offsets(body["joint_offsets"])
        if "pick_reach_cm" in body:
            project["pick_reach_cm"] = pick_reach_cm(body["pick_reach_cm"])
        if "reach_check" in body:
            # where the corrections and the reach came from: the tool's summary, kept as it sent it
            project["reach_check"] = body["reach_check"] if isinstance(body["reach_check"], dict) else None
        if "taught_grasps" in body:
            project["taught_grasps"] = taught_grasps(body["taught_grasps"])
        if "calibration_target" in body:
            project["calibration_target"] = calibration_target(body["calibration_target"])
        if isinstance(body.get("perception"), dict):
            # the settings the page does not send (a measurement's single overrides) stay
            stored = load_project(project_id).get("perception") or {}
            merged = {**stored, **body["perception"]}
            if isinstance(body["perception"].get("look_for"), dict):   # one mode's list at a time: the other stays
                merged["look_for"] = {**(stored.get("look_for") if isinstance(stored.get("look_for"), dict) else {}), **body["perception"]["look_for"]}
            project["perception"] = perception(project, merged)
        save_project(project)
    return public(project)


def check_key(key: str) -> bool | None:
    """Ask OpenAI whether it accepts the key (its model list: no tokens are spent). True: yes. False: it said
    no (401 or 403). None: it could not be asked (no network), so the key is kept unchecked."""
    import urllib.error
    import urllib.request

    # a key is plain ASCII with no spaces: a "…" means it was cut short when copied. Asking OpenAI with it fails before
    # the request leaves (UnicodeEncodeError is a ValueError) and used to keep the key as "unchecked".
    if not key.isascii() or any(c.isspace() for c in key):
        return False
    request = urllib.request.Request("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.status == 200
    except urllib.error.HTTPError as error:
        return False if error.code in (401, 403) else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


# The agent's API key: one file per project, mode 0600, never sent back to the page.
def _key_file(project_id: str) -> Path:
    return _project_file(project_id).parent / "agent-key"


def _read_key(project_id: str) -> str:
    try:
        return _key_file(project_id).read_text().strip()
    except OSError:
        return ""


def _write_key(project_id: str, key: str) -> None:
    path = _key_file(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(key)


#: Real hardware this app can run, per arm: the USB id of what carries the arm's bus, DimOS's connection for it, and
#: what kind of bus that is ("serial": a /dev port the connection opens; "can": a SocketCAN interface, up beforehand).
REAL_ARMS = {
    "b601": {"usb": "2e88:4603", "connection": "b601_dm", "bus": "serial", "what": "the Damiao USB-CAN bridge of the Seeed B601-DM"},
    "openyam": {"usb": "1d50:606f", "connection": "openyam", "bus": "can", "what": "the OpenYAM's USB-CAN adapter (CANable / candleLight, gs_usb)"},
}
#: The bitrate DimOS's OpenYAM connection expects on its SocketCAN interface (classical CAN, openyam_integration.md).
CAN_BITRATE = 1_000_000
#: Wrist cameras a real run drives: the OAK (tulipulation/oak_camera.py) and a USB camera such as the OpenYAM's own
#: (DimOS's WebcamModule). Project camera types (CAMERAS above).
REAL_CAMERAS = ("oak", "uvc")


def _real_arm_names() -> str:
    return " and the ".join(a["name"] for a in ARMS if a["id"] in REAL_ARMS)


def real_launch(project: dict, body: dict) -> dict | None:
    """What to write into the launch for real hardware, or None for a simulated launch.

    Real hardware is asked for only by `"real": true` in this one request, which the page sends after the person
    held the confirmation. It is stamped with the time and is good for this launch only (the blueprint ignores an
    older stamp). `"real": "mock"` composes the same real variant on DimOS's mock connection: no bus is opened
    (the checks use it). `"real": "camera"` is the page's "Camera only": the same mock connection with the
    project's real camera. Nothing can move, so it needs no confirmation, and it never names a port."""
    asked = body.get("real")
    if not asked:
        return None
    if asked == "mock":
        return {"connection": "mock", "can_port": None, "confirmed_at": time.time()}
    if asked == "camera":
        if project.get("arm") not in REAL_ARMS:
            raise ApiError(400, f"This version runs the real camera only in a project with the {_real_arm_names()} (this one has the {project.get('arm')}).")
        return {"connection": "mock", "can_port": None, "confirmed_at": time.time(), "camera_only": True}
    if asked is not True:
        raise ApiError(400, "real must be true")
    known = REAL_ARMS.get(project.get("arm"))
    if known is None:
        raise ApiError(400, f"This version cannot run the {project.get('arm')} on real hardware (only the {_real_arm_names()}).")
    if known["bus"] == "can":
        # DimOS's connection opens an interface that is already up: bringing it up needs root, so the page says how
        interface = hardware.can_interface_of(known["usb"])
        if interface is None:
            raise ApiError(409, f"No real arm found: {known['what']} (USB {known['usb']}) is not plugged into this machine, or it has no CAN interface.")
        link = hardware.can_link(interface)
        if not link["up"] or link["bitrate"] != CAN_BITRATE:
            now = "down" if not link["up"] else f"up at {link['bitrate']} bit/s" if link["bitrate"] else "up, bitrate unknown"
            raise ApiError(409, f"The arm's CAN interface {interface} is {now}; it must be up at 1 Mbit/s. Bring it up in a terminal (once after each plug-in): sudo ip link set {interface} down; sudo ip link set {interface} type can bitrate 1000000; sudo ip link set {interface} up")
        if link["state"] == "BUS-OFF":
            raise ApiError(409, f"The arm's CAN bus on {interface} is off after errors (BUS-OFF): check the arm's power and its CANH/CANL wires, then bring {interface} down and up again.")
        return {"connection": known["connection"], "can_port": interface, "confirmed_at": time.time()}
    port = hardware.serial_port_of(known["usb"])
    if port is None:
        raise ApiError(409, f"No real arm found: {known['what']} (USB {known['usb']}) is not plugged into this machine.")
    if not os.access(port, os.R_OK | os.W_OK):
        raise ApiError(409, f"The arm's port {port} cannot be used by this user (it needs read and write access: on this system the group uucp).")
    return {"connection": known["connection"], "can_port": port, "confirmed_at": time.time()}


def real_camera(cameras: list[dict], real: dict, body: dict) -> list[dict]:
    """The project's cameras a real run has, and which driver: sets real["camera"] ("oak", "uvc" or None) and, for a
    USB camera, real["camera_device"].

    Of the project's cameras, the real run has the wrist camera when its driver is here and one is plugged in: an OAK
    (the app's OakCamera module) or a USB camera (DimOS's WebcamModule, the way DimOS's OpenYAM blueprints run the
    OpenYAM's own wrist camera); the others are simulated cameras and stay out. Camera only: the OAK only."""
    kinds = REAL_CAMERAS   # Camera only too: the OAK, or a USB camera such as the OpenYAM's own (the arm unplugged)
    wrist = [c for c in cameras[:1] if c.get("type") in kinds and (c.get("mount") or {}).get("parent") == "gripper"]
    scanned = hardware.scan()["cameras"] if real["connection"] != "mock" or body.get("camera") or real.get("camera_only") else {}
    found = bool(wrist) and bool(scanned.get(wrist[0]["type"], {}).get("found"))
    if real.get("camera_only") and not found:
        kind = ("OAK" if wrist[0]["type"] == "oak" else "USB") if wrist else ""
        raise ApiError(409, "Camera only needs the project's wrist camera: " + (f"no {kind} camera is plugged into this machine." if wrist else "this project's first camera is not an OAK or a USB camera on the gripper."))
    chosen = wrist if found else []
    real["camera"] = chosen[0]["type"] if chosen else None
    if real["camera"] == "uvc":
        # the device's stable name (/dev/v4l/by-id/...), read now: video numbers change across replugs
        real["camera_device"] = hardware.video_device(scanned["uvc"].get("node"))
        if real["camera_device"] is None:
            chosen, real["camera"] = [], None
    return chosen


def activate(project_id: str, body: dict) -> dict:
    """Write the project where the blueprint reads it; answer what to hand the Launcher."""
    with _lock:
        project = load_project(project_id)
        project["opened_at"] = time.time()
        save_project(project)
    tasks = project.get("tasks") or [{"name": "Task"}]
    task = tasks[min(int(project.get("task") or 0), len(tasks) - 1)]
    # the recorder's session: one new folder per launch; older sessions are only scratch (episodes are cut out of
    # them into the recordings folder when saved), so they go
    sessions = CONFIG.data_dir / "sessions"
    if sessions.exists():
        shutil.rmtree(sessions, ignore_errors=True)
    session_dir = sessions / project["id"] / time.strftime("%Y%m%d-%H%M%S")
    session_dir.parent.mkdir(parents=True, exist_ok=True)
    session.write_in_place(session_dir.parent)   # btrfs: the session's pages are rewritten all the time
    active = {
        "session_dir": str(session_dir),
        # where the blueprint process reads the agent's key from (never the key itself)
        "key_file": str(_key_file(project["id"])) if _read_key(project["id"]) else None,
        "id": project["id"],
        "name": project["name"],
        "arm": project["arm"],
        "cameras": [{**c, "mount": c.get("mount") or default_mount(project["arm"], i)} for i, c in enumerate(project["cameras"])],
        "task": task["name"],
        # `software_sim`: a project can be run as on a server without a GPU (fewer pictures, no shadows, the
        # simulation makes up the time each picture takes); the checks use it, the page has no switch for it
        "features": {"headset": bool(project.get("headset")), "watch": bool(project.get("watch")), **({"software_sim": project["software_sim"]} if project.get("software_sim") else {}), **(body.get("features") or {})},
        # see with the mount's numbers before any calibration (the default in simulation), and which detector and
        # segmenter DimOS's scene registration uses (a project setting)
        "trust_mount": trust_mount(project),
        "perception": perception(project),
        # where the run reads and writes the project while it runs (the agent's saved-pose tools)
        "project_api": f"{CONFIG.desktop_url.rstrip('/')}/apps/tulipulation/api/projects/{project['id']}",
    }
    real = real_launch(project, body)
    if real is not None:
        active["cameras"] = real_camera(active["cameras"], real, body)
        active["real"] = real
        active["trust_mount"] = False   # a real camera's place is never taken from its mount
        # the arm's joint zero corrections and how far it picks, as the reach check measured them (tools/reach_check.py)
        active["joint_offsets"] = project.get("joint_offsets") or None
        if project.get("pick_reach_cm") is not None:
            active["pick_reach_cm"] = project["pick_reach_cm"]
    # the mode the project last ran in: offered first the next time it is opened (the bare mock connection is a check's)
    if real is None or real["connection"] != "mock" or real.get("camera_only"):
        with _lock:
            stored = load_project(project_id)
            stored["last_mode"] = "sim" if real is None else "camera" if real.get("camera_only") else "real"
            save_project(stored)
    # whose launch this is: the checks and tools send a token, a person's page sends none (server/owner.py)
    claim_launch(body.get("launched_by"))
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / "active-project.tmp"
    tmp.write_text(json.dumps(active, indent=1))
    tmp.replace(directory / "active-project.json")
    return {
        "blueprint": BLUEPRINT,
        "domain": SIM_DOMAIN,
        "config": {
            # a real launch does not carry DimOS's simulation flag; its streams stay in the same domain, where the page listens
            "global": {**PRIVATE_BUS, "viewer": "none", "zenoh_domain": SIM_DOMAIN} if real is not None else {**PRIVATE_BUS, "viewer": "none", "simulation": "mujoco", "zenoh_domain": SIM_DOMAIN},
            "modules": {},
        },
        "project": public(project),
        "real": {"connection": real["connection"], "can_port": real["can_port"], "camera": real.get("camera"), **({"camera_only": True} if real.get("camera_only") else {})} if real is not None else None,
    }


# ───────── whose run it is (server/owner.py has the rule) ─────────
def _owner_file() -> Path:
    return state_dir() / "run-owner.json"


def _owner_note() -> dict | None:
    try:
        return json.loads(_owner_file().read_text())
    except (OSError, ValueError):
        return None


def _write_owner(record: dict) -> None:
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / "run-owner.tmp"
    tmp.write_text(json.dumps(record))
    tmp.replace(_owner_file())


def claim_launch(launched_by) -> dict:
    """Note who asks for the next launch: a token (the checks and tools send theirs) or nobody (a person)."""
    with _lock:
        record = owner.note(launched_by, time.time(), _owner_note())
        _write_owner(record)
    return record


def person_present(by) -> dict:
    """A page is in the run that is up. Without the run's token it is a person's page: the run is theirs from now."""
    with _lock:
        before = _owner_note()
        record, taken = owner.present(before, by, time.time())
        if taken:
            _write_owner(record)
    return {"taken": taken}


def run_state() -> dict:
    """The run that is up and whose it is. A run tied to no token is a person's."""
    import urllib.request

    with urllib.request.urlopen(f"{CONFIG.desktop_url}/gateways/dimos/active", timeout=10) as response:
        active = json.loads(response.read())
    with _lock:
        before = _owner_note()
        said, record = owner.describe(active, before, BLUEPRINT)
        if record is not None and record != before:
            _write_owner(record)
    return said


# ───────── episodes ─────────
def _episodes_file(project_id: str) -> Path:
    return _project_file(project_id).parent / "episodes.json"


def load_episodes(project_id: str) -> list[dict]:
    try:
        return json.loads(_episodes_file(project_id).read_text())["episodes"]
    except (OSError, ValueError, KeyError):
        return []


def save_episodes(project_id: str, items: list[dict]) -> None:
    path = _episodes_file(project_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"episodes": items}, indent=1))
    tmp.replace(path)


def session_db() -> Path:
    try:
        active = json.loads((state_dir() / "active-project.json").read_text())
        path = Path(active["session_dir"]) / "recording.db"
    except (OSError, ValueError, KeyError):
        raise ApiError(409, "no recorder session: the project is not running") from None
    if not path.exists():
        raise ApiError(409, "the recorder has not written anything yet")
    return path


def _recordings() -> Path:
    try:
        return ep.recordings_dir(CONFIG.desktop_url)
    except Exception as error:
        raise ApiError(502, f"the dimos gateway did not say where recordings go ({error})") from None


def _run_mode() -> str:
    """"sim", "real" or "mock": what the active launch was confirmed as."""
    try:
        active = json.loads((state_dir() / "active-project.json").read_text())
    except (OSError, ValueError):
        return "sim"
    real = active.get("real") or {}
    return {**{known["connection"]: "real" for known in REAL_ARMS.values()}, "mock": "mock"}.get(real.get("connection"), "sim")


def episode_view(project: dict, item: dict, root: Path | None = None) -> dict:
    root = root or _recordings()
    path = root / item["file"]
    out = dict(item)
    out["path"] = str(path)
    out["exists"] = path.exists()
    out["size"] = path.stat().st_size if out["exists"] else 0
    return out


def list_episodes(project_id: str) -> dict:
    project = load_project(project_id)
    root = _recordings()
    return {"dir": str(root / ep.slug(project["name"])), "episodes": [episode_view(project, item, root) for item in load_episodes(project_id)]}


def preview_episode(body: dict) -> dict:
    """What an episode that started at `start` and ends now would save, read from the recorder's session."""
    start = float(body.get("start") or 0)
    end = float(body.get("end") or ep.now())
    if not start or end <= start:
        raise ApiError(400, "an episode needs a start before its end")
    # the episode's end is known now: the session keeps its range for the save and lets the seconds after it go
    ended_at_limit = KEEPER.ended_at_limit(start) is not None
    end = KEEPER.end_of(start, end)
    KEEPER.finished(start, end)
    time.sleep(0.6)  # let the recorder commit the last messages
    info = ep.stats(session_db(), start, end)
    info["warnings"] = ep.warnings_of(info)
    if ended_at_limit:
        info["warnings"].insert(0, f"ended at the session limit ({KEEPER.settings()['limit_gb']:g} GB)")
    info["end"] = end
    return info


def create_episode(project_id: str, body: dict) -> dict:
    project = load_project(project_id)
    start, end = float(body.get("start") or 0), float(body.get("end") or 0)
    if not start or end <= start:
        raise ApiError(400, "an episode needs a start before its end")
    end = KEEPER.end_of(start, end)   # an episode that reached the session limit ends there
    tasks = project.get("tasks") or []
    task = next((t for t in tasks if t.get("id") == body.get("task_id")), None)
    if task is None:
        raise ApiError(400, "the episode's task is not one of this project's tasks")
    with _lock:
        items = load_episodes(project_id)
        number = 1 + sum(1 for item in items if item["task_id"] == task["id"])
        name = str(body.get("name") or "").strip() or f"Episode {number}"
        root = _recordings()
        folder = ep.slug(project["name"])
        base = f"{ep.slug(task['name'])[:48]}--{ep.slug(name)[:48]}"
        file, n = f"{folder}/{base}.db", 1
        while (root / file).exists():
            n += 1
            file = f"{folder}/{base}-{n}.db"
        with KEEPER.cutting(start, end):   # its rows are held until the copy is done
            time.sleep(ep.PAD + 0.35)  # the recorder commits in batches: wait for the moments after the end
            ep.cut(session_db(), root / file, start, end, task["name"])
            # the recording schema stays with the project: the export wants it, and the session goes when the run stops
            try:
                shutil.copyfile(session_db().parent / "schema.json", _project_file(project_id).parent / "schema.json")
            except OSError:
                pass
        info = ep.stats(root / file)
        item = {
            "id": ep.new_id(), "task_id": task["id"], "task": task["name"], "name": name, "note": str(body.get("note") or "").strip(),
            "file": file, "start": start, "end": end, "duration": end - start, "created": ep.now(),
            "streams": [{k: s[k] for k in ("name", "type", "count", "rate", "bytes")} for s in info["streams"]],
            "warnings": ep.warnings_of({**info, "duration": end - start}),
            # where it was recorded: the simulated bench, the real arm, or the real variant on DimOS's mock connection
            "mode": _run_mode(),
        }
        items.append(item)
        save_episodes(project_id, items)
    return episode_view(project, item, root)


def _find_episode(project_id: str, episode_id: str) -> tuple[list[dict], dict]:
    items = load_episodes(project_id)
    for item in items:
        if item["id"] == episode_id:
            return items, item
    raise ApiError(404, f"no episode {episode_id}")


def update_episode(project_id: str, episode_id: str, body: dict) -> dict:
    project = load_project(project_id)
    with _lock:
        items, item = _find_episode(project_id, episode_id)
        root = _recordings()
        if "note" in body:
            item["note"] = str(body["note"] or "").strip()
        if "cloud" in body and body["cloud"] is None:
            item.pop("cloud", None)
        if isinstance(body.get("cloud"), dict) and body["cloud"].get("upload_id"):
            # what Dimensional Cloud answered for this episode's upload, kept with the episode: the id it gave and the
            # console's data page, from which the page builds the address of this one recording. It stays with the
            # episode through a rename (DimOS's gateway remembers uploads by file path only).
            given = body["cloud"]
            item["cloud"] = {"upload_id": str(given["upload_id"])[:80], "console": str(given.get("console") or "")[:300] or None, "uploaded_at": given.get("uploaded_at")}
        new_name = str(body.get("name") or "").strip()
        if new_name and new_name != item["name"]:
            folder = ep.slug(project["name"])
            base = f"{ep.slug(item['task'])[:48]}--{ep.slug(new_name)[:48]}"
            file, n = f"{folder}/{base}.db", 1
            while (root / file).exists():
                n += 1
                file = f"{folder}/{base}-{n}.db"
            if (root / item["file"]).exists():
                (root / item["file"]).rename(root / file)
            item["name"], item["file"] = new_name, file
        save_episodes(project_id, items)
    return episode_view(project, item, root)


def delete_episode(project_id: str, episode_id: str) -> dict:
    with _lock:
        items, item = _find_episode(project_id, episode_id)
        path = _recordings() / item["file"]
        if path.exists():
            path.unlink()
        save_episodes(project_id, [other for other in items if other["id"] != episode_id])
    return {"ok": True}


def duplicate_episode(project_id: str, episode_id: str) -> dict:
    project = load_project(project_id)
    with _lock:
        items, item = _find_episode(project_id, episode_id)
        root = _recordings()
        copy = dict(item, id=ep.new_id(), name=item["name"] + " copy", created=ep.now())
        stem = item["file"][:-3]
        file, n = f"{stem}-copy.db", 1
        while (root / file).exists():
            n += 1
            file = f"{stem}-copy-{n}.db"
        shutil.copyfile(root / item["file"], root / file)
        copy["file"] = file
        items.append(copy)
        save_episodes(project_id, items)
    return episode_view(project, copy, root)


def _episode_path(project_id: str, episode_id: str) -> Path:
    _, item = _find_episode(project_id, episode_id)
    path = _recordings() / item["file"]
    if not path.exists():
        raise ApiError(404, "the episode's file is gone")
    return path


# ───────── jobs: LeRobot export through `dimos imitation prepare` ─────────
JOBS: dict[str, dict] = {}


def datasets_dir() -> Path:
    return _recordings().parent / "datasets"


def export_plan(project_id: str, task_id: str) -> dict:
    project = load_project(project_id)
    root = _recordings()
    items = [episode_view(project, item, root) for item in load_episodes(project_id) if item["task_id"] == task_id]
    items = [item for item in items if item["exists"]]
    return {"episodes": len(items), "duration": sum(i["duration"] for i in items), "size": sum(i["size"] for i in items), "dir": str(datasets_dir())}


def start_export(project_id: str, body: dict) -> dict:
    project = load_project(project_id)
    task_id = body.get("task_id")
    root = _recordings()
    chosen = sorted((item for item in load_episodes(project_id) if item["task_id"] == task_id and (root / item["file"]).exists()), key=lambda item: item["start"])
    files = [root / item["file"] for item in chosen]
    names = [item["name"] for item in chosen]
    if not files:
        raise ApiError(400, "this task has no episodes to export")
    name = ep.slug(str(body.get("name") or "dataset"))
    out = datasets_dir() / name
    if out.exists():
        raise ApiError(409, f"a dataset named {name} already exists in {datasets_dir()}")
    if not CONFIG.dimos_dir or not CONFIG.dimos_python:
        raise ApiError(500, "Desktop did not say where DimOS is")
    schema = None
    try:
        schema = json.loads((session_db().parent / "schema.json").read_text())
    except (ApiError, OSError, ValueError):
        stored = _project_file(project_id).parent / "schema.json"
        if stored.exists():
            schema = json.loads(stored.read_text())
    if schema is None:
        raise ApiError(409, "the recording schema is not known yet: open the project once")
    job_id = ep.new_id()
    job = {"id": job_id, "state": "running", "step": "Collecting the episodes", "done": 0, "total": len(files), "log": [], "output": str(out), "error": None, "skipped": [], "exported": 0}
    JOBS[job_id] = job

    def run() -> None:
        work = CONFIG.data_dir / "exports" / job_id
        try:
            work.mkdir(parents=True)
            schema["payload"] = "recording.db"
            (work / "schema.json").write_text(json.dumps(schema, indent=2))
            ep.merge(files, work / "recording.db")
            out.parent.mkdir(parents=True, exist_ok=True)
            dimos = str(Path(CONFIG.dimos_python).parent / "dimos")
            env = {k: v for k, v in os.environ.items() if k != "DIMOS_APP"}
            # DimOS's own quality check first: an episode that fails it is left out of the dataset by `prepare`
            job["step"] = "Checking the episodes (dimos imitation inspect)"
            checked = subprocess.run([dimos, "imitation", "inspect", str(work), "-v"], cwd=CONFIG.dimos_dir, env=env, capture_output=True, text=True, timeout=1800)
            text = re.sub(r"\s*\n\s*", " ", checked.stdout)
            for found in re.finditer(r"ep_(\d+) · (PASS|FAIL)", checked.stdout):
                index, verdict = int(found.group(1)), found.group(2)
                if verdict == "FAIL" and index < len(names):
                    why = re.search(rf"ep_{found.group(1)}: (.*?)(?= ep_\d+ ·|$)", text)
                    job["skipped"].append({"episode": names[index], "why": (why.group(1).strip() if why else "failed DimOS's quality check")[:300]})
            job["step"] = "Converting with dimos imitation prepare"
            process = subprocess.Popen([dimos, "imitation", "prepare", str(work), "--output", str(out)], cwd=CONFIG.dimos_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            assert process.stdout is not None
            for line in process.stdout:
                line = line.rstrip()
                if line:
                    job["log"].append(line[-400:])
                    del job["log"][:-200]
                found = re.search(r"episode[ _](\d+)", line, re.I)
                if found:
                    job["done"] = min(len(files), int(found.group(1)) + 1)
            code = process.wait()
            if code != 0 or not out.exists():
                raise RuntimeError(next((l for l in reversed(job["log"]) if "rror" in l), f"dimos imitation prepare ended with code {code}"))
            try:
                exported = int(json.loads((out / "meta" / "info.json").read_text())["total_episodes"])
            except (OSError, ValueError, KeyError):
                exported = len(files) - len(job["skipped"])
            job["exported"] = exported
            job["done"], job["state"] = len(files), "done"
            job["step"] = f"Exported {exported} of {len(files)} episode" + ("" if len(files) == 1 else "s")
        except Exception as error:
            job["state"], job["error"] = "failed", str(error)[:600]
        finally:
            shutil.rmtree(work, ignore_errors=True)

    threading.Thread(target=run, daemon=True).start()
    return job


#: The WebXR teleop page of the run (generator.HEADSET_PORT reads the same variable: a second Desktop on one machine
#: gives its projects another port).
HEADSET_PORT = int(os.environ.get("TULIPULATION_HEADSET_PORT") or 8453)


def host_names() -> dict:
    """Names a headset on the same network can reach this machine by (the Tailscale name first when there is one)."""
    import socket

    names = []
    try:
        status = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=5).stdout)
        dns = str(status.get("Self", {}).get("DNSName", "")).rstrip(".")
        if dns:
            names.append(dns)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    names.append(socket.gethostname())
    return {"names": names, "headset_port": HEADSET_PORT}


# ───────── routes ─────────
def route(method: str, path: str, query: dict, body: dict):
    parts = path.split("/") if path else []
    if parts == ["hardware"] and method == "GET":
        return hardware.scan()
    if parts == ["state"] and method == "GET":
        found = hardware.scan()
        arms = [{**arm, "found": bool(found["arms"].get(arm["id"], {}).get("found")), "found_how": found["arms"].get(arm["id"], {}).get("how", "")} for arm in ARMS]
        cameras = [{**camera, "found": bool(found["cameras"].get(camera["id"], {}).get("found")), "found_how": found["cameras"].get(camera["id"], {}).get("how", "")} for camera in CAMERAS]
        return {"arms": arms, "cameras": cameras, "projects": list_projects(), "blueprint": BLUEPRINT, "domain": SIM_DOMAIN, "scene": SCENE, "detectors": DETECTORS, "describers": list(DESCRIBERS), "wrist_mount": WRIST_MOUNT, "table_mounts": TABLE_MOUNTS,
                "session": KEEPER.settings(),
                "sim": {"gpu": os.environ.get("TULIP_SIM_MODE") != "software", "camera_hz": float(os.environ.get("TULIP_SIM_CAMERA_HZ") or 30)}}
    if parts == ["host"] and method == "GET":
        return host_names()
    if parts == ["scene"] and method == "GET":
        return SCENE
    if parts == ["active"] and method == "GET":
        try:
            return json.loads((state_dir() / "active-project.json").read_text())
        except (OSError, ValueError):
            return {}
    if parts == ["projects"]:
        if method == "GET":
            return {"projects": list_projects()}
        if method == "POST":
            return create_project(body)
    if parts == ["recording", "preview"] and method == "POST":
        return preview_episode(body)
    if parts == ["run"]:
        # whose run is up: the checks ask before they start, stop, switch or record anything
        if method == "GET":
            return run_state()
        if method == "POST":
            return {k: v for k, v in claim_launch(body.get("launched_by")).items() if k != "also"}
    if parts == ["present"] and method == "POST":
        # a page in the running project says so (owner.py): a person's presence makes the run the person's
        return person_present(body.get("by"))
    if parts == ["session"]:
        # the recorder's session: its ceiling (a setting), what it takes on disk, the episode being recorded
        if method == "GET":
            return KEEPER.state()
        if method in ("PUT", "PATCH"):
            try:
                return KEEPER.set(body)
            except (TypeError, ValueError) as error:
                raise ApiError(400, str(error)) from None
    if len(parts) == 2 and parts[0] == "jobs" and method == "GET":
        if parts[1] not in JOBS:
            raise ApiError(404, "no such job")
        return JOBS[parts[1]]
    if len(parts) >= 3 and parts[0] == "projects" and parts[2] == "episodes":
        project_id = parts[1]
        if len(parts) == 3:
            if method == "GET":
                return list_episodes(project_id)
            if method == "POST":
                return create_episode(project_id, body)
        if len(parts) == 4:
            if method in ("PUT", "PATCH"):
                return update_episode(project_id, parts[3], body)
            if method == "DELETE":
                return delete_episode(project_id, parts[3])
        if len(parts) == 5 and method == "POST" and parts[4] == "duplicate":
            return duplicate_episode(project_id, parts[3])
        if len(parts) == 5 and method == "GET":
            path = _episode_path(project_id, parts[3])
            if parts[4] in ("thumb", "frame"):
                jpeg = ep.jpeg_at(path, t=float(query["t"]) if "t" in query else None, stream=query.get("stream", "color_image"))
                if jpeg is None:
                    raise ApiError(404, "no picture in this recording")
                return Raw(jpeg, "image/jpeg")
            if parts[4] == "samples":
                return ep.samples(path, query.get("stream", "coordinator_joint_state"), float(query.get("max_hz", 20)))
            if parts[4] == "info":
                return ep.stats(path)
    if len(parts) == 3 and parts[0] == "projects" and parts[2] == "export":
        if method == "GET":
            return export_plan(parts[1], query.get("task_id", ""))
        if method == "POST":
            return start_export(parts[1], body)
    if len(parts) == 2 and parts[0] == "projects":
        if method == "GET":
            return public(load_project(parts[1]))
        if method in ("PUT", "PATCH"):
            return update_project(parts[1], body)
    if len(parts) == 3 and parts[0] == "projects" and parts[2] == "kit-calibration" and method == "GET":
        # the kit's published camera numbers as a calibration, for the page to save as it saves a chessboard's
        return kit_calibration_for(parts[1], query)
    if len(parts) == 3 and parts[0] == "projects" and method == "POST":
        if parts[2] == "activate":
            return activate(parts[1], body)
        if parts[2] == "key":
            load_project(parts[1])
            key = str(body.get("api_key") or "").strip()
            if not key:
                raise ApiError(400, "paste a key first")
            checked = check_key(key)
            if checked is False:
                raise ApiError(400, "OpenAI did not accept this key. Check that it was copied whole and is still valid.")
            _write_key(parts[1], key)
            return {"has_key": True, "checked": bool(checked)}
    raise ApiError(404, f"no route {method} api/{path}")
