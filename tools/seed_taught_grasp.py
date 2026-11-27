"""Store a taught grasp for a thing in a project from a tool pose read on the arm (taught_grasp.py), through the
app's server. Used once, at the install of 2026-11-24, for the owner's cup grasp in Real Demo.

usage: seed_taught_grasp.py PROJECT THING  (with the numbers below), or edit them for another pose.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tulipulation import taught_grasp  # noqa: E402

#: read on the real B601 on 2026-11-24 while the owner held the cup grasp by teleop, and the cup as scanned
TIP = [0.464, -0.003, 0.068]
ORIENTATION = [0.8199, -0.0070, 0.5724, -0.0007]
CENTRE, SIZE_CM = [0.46, 0.00, 0.07], [10.0, 8.0, 8.0]

project, thing = sys.argv[1], sys.argv[2].strip().lower()
api = f"http://127.0.0.1:5575/apps/tulipulation/api/projects/{project}"
made = taught_grasp.teach(thing, [{"name": thing, "position": CENTRE, "size_cm": SIZE_CM, "seen": 1.0}], TIP, ORIENTATION)
assert made["ok"], made
stored = json.loads(urllib.request.urlopen(api, timeout=10).read()).get("taught_grasps") or {}
stored[thing] = made["taught"]
request = urllib.request.Request(api, method="PUT", data=json.dumps({"taught_grasps": stored}).encode(), headers={"content-type": "application/json"})
answer = json.loads(urllib.request.urlopen(request, timeout=10).read())
print(json.dumps(answer.get("taught_grasps", {}).get(thing)), taught_grasp.describe(made["taught"]))
