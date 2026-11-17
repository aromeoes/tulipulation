"""The app's own API (under api/): the project store and what the page cannot do itself."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

BLUEPRINT = "tulipulation.project"
#: The zenoh domain of every simulated run: its streams live under dimos-domains/<this>/,
#: apart from the un-domained streams a real stack on the same machine would use.
SIM_DOMAIN = "tulipulation-sim"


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


def configure(data_dir: Path, desktop_url: str, dimos_dir: str | None, dimos_python: str | None) -> None:
    CONFIG.data_dir, CONFIG.desktop_url = Path(data_dir), desktop_url.rstrip("/")
    CONFIG.dimos_dir, CONFIG.dimos_python = dimos_dir, dimos_python
    (CONFIG.data_dir / "projects").mkdir(parents=True, exist_ok=True)


def state_dir() -> Path:
    """Where the blueprint process looks for the active project (tulipulation.project)."""
    return Path(os.environ.get("TULIPULATION_STATE") or Path.home() / ".local/state/tulipulation")


# ───────── catalog ─────────
# `tcp` is the planning tip the blueprint gives each arm (tulipulation/arms.py), for the page's pose readout;
# `mount_z` the height of the arm's origin above the table; `gripper_joint` the coordinator's gripper joint.
ARMS = [
    {"id": "b601", "name": "Seeed B601-DM", "model": "b601", "sim": True, "mount_z": 0.0,
     "tcp": {"link": "link6", "xyz": [0.0, 0.0, 0.15539], "rpy": [0.0, 0.0, 0.0]}, "gripper_joint": "arm/finger_left",
     # the B601's first three joints turn at 0.2 rad/s at most: a slower jog stays on its axis (docs/build-notes.md)
     "jog": {"lin": 0.025, "ang": 0.3}},
    {"id": "xarm7", "name": "UFACTORY xArm7", "model": "xarm7", "sim": True, "mount_z": 0.0,
     "tcp": {"link": "link_tcp", "xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]}, "gripper_joint": "arm/gripper", "jog": {"lin": 0.06, "ang": 0.5}},
    {"id": "openyam", "name": "OpenYAM", "model": "openyam", "sim": True, "mount_z": 0.0764,
     "tcp": {"link": "arm_tcp", "xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 1.5707963, 0.0]}, "gripper_joint": "arm/joint7", "jog": {"lin": 0.05, "ang": 0.5}},
]
CAMERAS = [
    {"id": "oak", "name": "OAK-D S2", "model": "oak-d-s2"},
    {"id": "d435i", "name": "RealSense D435i", "model": "d435i"},
    {"id": "d405", "name": "RealSense D405", "model": "d405"},
    {"id": "gemini2", "name": "Orbbec Gemini 2", "model": "gemini2"},
    {"id": "uvc", "name": "USB camera", "model": "uvc32"},
]


# ───────── projects ─────────
def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "project"


def _project_file(project_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{1,80}", project_id):
        raise ApiError(404, f"no project {project_id}")
    return CONFIG.data_dir / "projects" / project_id / "project.json"


def load_project(project_id: str) -> dict:
    path = _project_file(project_id)
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        raise ApiError(404, f"no project {project_id}") from None


def save_project(project: dict) -> dict:
    path = _project_file(project["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(project, indent=1))
    tmp.replace(path)
    return project


def public(project: dict) -> dict:
    """A project as the page sees it: everything but the key itself."""
    out = {key: value for key, value in project.items() if key != "api_key"}
    out["has_key"] = bool(_read_key(project["id"]))
    return out


def list_projects() -> list[dict]:
    out = []
    for path in sorted((CONFIG.data_dir / "projects").glob("*/project.json")):
        try:
            out.append(public(json.loads(path.read_text())))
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
        task = str(body.get("task") or "").strip() or "Put the duck in the bin"
        project = {
            "id": project_id,
            "name": name,
            "arm": arm,
            "cameras": [{"type": c["type"], "mount": c.get("mount")} for c in cameras],
            "tasks": [{"id": uuid.uuid4().hex[:8], "name": task}],
            "task": 0,
            "poses": [],
            "created_at": time.time(),
            "opened_at": time.time(),
        }
        save_project(project)
    if str(body.get("api_key") or "").strip():
        _write_key(project_id, str(body["api_key"]).strip())
    return public(project)


def update_project(project_id: str, body: dict) -> dict:
    with _lock:
        project = load_project(project_id)
        for key in ("name", "cameras", "tasks", "task", "poses", "layout", "calibration"):
            if key in body:
                project[key] = body[key]
        save_project(project)
    return public(project)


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
    active = {
        "session_dir": str(session_dir),
        "id": project["id"],
        "name": project["name"],
        "arm": project["arm"],
        "cameras": project["cameras"],
        "task": task["name"],
        "features": body.get("features") or {},
    }
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / "active-project.tmp"
    tmp.write_text(json.dumps(active, indent=1))
    tmp.replace(directory / "active-project.json")
    return {
        "blueprint": BLUEPRINT,
        "domain": SIM_DOMAIN,
        "config": {
            "global": {"viewer": "none", "simulation": "mujoco", "zenoh_domain": SIM_DOMAIN},
            "modules": {},
        },
        "project": public(project),
    }


# ───────── routes ─────────
def route(method: str, path: str, query: dict, body: dict):
    parts = path.split("/") if path else []
    if parts == ["state"] and method == "GET":
        return {"arms": ARMS, "cameras": CAMERAS, "projects": list_projects(), "blueprint": BLUEPRINT, "domain": SIM_DOMAIN}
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
    if len(parts) == 2 and parts[0] == "projects":
        if method == "GET":
            return public(load_project(parts[1]))
        if method in ("PUT", "PATCH"):
            return update_project(parts[1], body)
    if len(parts) == 3 and parts[0] == "projects" and method == "POST":
        if parts[2] == "activate":
            return activate(parts[1], body)
        if parts[2] == "key":
            load_project(parts[1])
            key = str(body.get("api_key") or "").strip()
            if not key:
                raise ApiError(400, "paste a key first")
            _write_key(parts[1], key)
            return {"has_key": True}
    raise ApiError(404, f"no route {method} api/{path}")
