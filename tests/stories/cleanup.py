"""Remove projects (and their recordings and exports) that checks and manual scripts made.

The app has no route to delete a project, so this removes the project's folders from the app's Desktop home, with
no blueprint of that project running. The standing projects the suite reuses, and anything a person made, are
kept: only projects whose name ends in the number a check stamps it with are taken ("Sorting 43577",
"Fresh bench 33236", "New xarm7 55698", ...), or the ids given explicitly.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil

HOME = Path(os.environ.get("TULIP_DESKTOP_HOME", "/home/tule/dimos/dim-playground/desktop-home"))
DATA = HOME / "data" / "apps" / "tulipulation"

#: names a check gives a project it makes for itself: a label and a number from the clock
DISPOSABLE = re.compile(r"^(Sorting|Fresh bench|Key bench|Seeing|Looking|New (b601|xarm7|openyam)|Walk (b601|xarm7|openyam)|First (b601|xarm7|openyam)) \d{3,}$")


def size_of(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def folders_of(project_id: str) -> list[Path]:
    assert project_id and "/" not in project_id and project_id not in (".", "..")
    found = [DATA / "projects" / project_id, DATA / "sessions" / project_id, DATA / "exports" / project_id, HOME / "recordings" / project_id]
    datasets = HOME / "datasets"
    if datasets.is_dir():
        found += [d for d in datasets.iterdir() if d.name == project_id or d.name.startswith(project_id + "-")]
    # the memory folders TemporalMemory keeps beside a session
    sessions = DATA / "sessions"
    if sessions.is_dir():
        found += [d for d in sessions.iterdir() if d.name.startswith(project_id + "-") and d.name.endswith("-memory")]
    return [f for f in found if f.exists()]


def remove_project(project_id: str) -> int:
    """Delete a project's folders; returns the bytes freed. The caller makes sure it is not running."""
    freed = 0
    for folder in folders_of(project_id):
        freed += size_of(folder)
        shutil.rmtree(folder) if folder.is_dir() else folder.unlink()
    return freed
