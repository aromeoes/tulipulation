"""Launch a project by id (or the story project) and leave it running.   <venv python> tests/manual/launch.py [project id] ['{"features": ...}']"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stories"))

from conftest import Dimos, api, call, story_project, wait_until  # noqa: E402

dimos = Dimos()
project = api("GET", f"projects/{sys.argv[1]}") if len(sys.argv) > 1 and sys.argv[1] != "-" else story_project()
features = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
answer = api("POST", f"projects/{project['id']}/activate", {"features": features})
if dimos.active().get("running"):
    dimos.stop()
    wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
call("POST", "apps/@launcher/launch", {"blueprint": answer["blueprint"], "config": answer["config"]})
wait_until(lambda: dimos.active().get("running") and (dimos.active().get("launch") or {}).get("phase") in (None, "running"), 300, "the run")
time.sleep(8.0)
print("running", project["id"], sorted(m["id"] for m in dimos.active_modules()))
