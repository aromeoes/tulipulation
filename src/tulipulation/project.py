"""The project the blueprint is generated from.

The app's server writes the open project to one JSON file (the "active project") right
before it asks Desktop's Launcher to launch `tulipulation.project`; the blueprint process
reads it at import. Without a file the default project is used (B601, one wrist camera),
which is also what DimOS's catalog scan sees.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def state_dir() -> Path:
    return Path(os.environ.get("TULIPULATION_STATE") or Path.home() / ".local/state/tulipulation")


ACTIVE_FILE = "active-project.json"

DEFAULT: dict[str, Any] = {
    "id": "default",
    "name": "Project",
    "arm": "b601",
    "cameras": [{"type": "oak", "mount": None}],
    "task": "Put the block in the bin",
    "features": {},
}


def load_active() -> dict[str, Any]:
    path = state_dir() / ACTIVE_FILE
    try:
        project = json.loads(path.read_text())
    except (OSError, ValueError):
        return dict(DEFAULT)
    return {**DEFAULT, **project}


def write_active(project: dict[str, Any]) -> Path:
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ACTIVE_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(project, indent=1))
    tmp.replace(path)
    return path
