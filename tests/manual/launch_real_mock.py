"""Launch a B601 project in its real-hardware variant on DimOS's MOCK connection (no bus is opened) and leave it
running.   <venv python> tests/manual/launch_real_mock.py [project id]"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stories"))

from conftest import Dimos, api, call, story_project, wait_until  # noqa: E402

dimos = Dimos()
project = api("GET", f"projects/{sys.argv[1]}") if len(sys.argv) > 1 and sys.argv[1] != "-" else story_project()
# "camera": the real OAK camera, when one is plugged in (a camera only: nothing of the arm is touched)
camera = "camera" in sys.argv[2:]
answer = api("POST", f"projects/{project['id']}/activate", {"real": "mock", **({"camera": True} if camera else {})})
assert answer["real"]["connection"] == "mock" and answer["real"]["can_port"] is None, answer["real"]
print("launch:", answer["real"])
if dimos.active().get("running"):
    dimos.stop()
    wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
call("POST", "apps/@launcher/launch", {"blueprint": answer["blueprint"], "config": answer["config"]})
try:
    wait_until(lambda: dimos.active().get("running") and (dimos.active().get("launch") or {}).get("phase") in (None, "running"), 240, "the run")
except Exception:
    print(json.dumps(dimos.active().get("launch"))[-3000:])
    raise
time.sleep(6.0)
mods = call("GET", "gateways/dimos/active/modules")["modules"]
print("running", project["id"], sorted((m["id"], m["class"]) for m in mods))
