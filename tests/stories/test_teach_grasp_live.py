"""Teach a grasp in simulation on the B601, then pick from another spot with it (2026-11-24).

The can is scanned, the planner puts the gripper around it at the owner's angle (70 degrees from vertical, along the
line from the base, the tool tip at its centre), teach_now stores that relative to the can; the can is moved and
turned elsewhere, and pick_object takes it with the taught grasp first.
"""
from __future__ import annotations

import json
import math
import time

import pytest

from conftest import OUT, api, story_project
from test_far_pick import bench, put_down, scan_for  # noqa: F401  (fixture)
from tulipulation import taught_grasp

OWNER_LIKE = {"tilt_deg": 70.0, "heading_deg": 0.0, "roll_deg": 0.0, "offset_m": [0.0, 0.0, 0.0]}


def test_a_grasp_taught_on_the_can_is_used_first_where_it_stands_next(bench, dimos):
    project = story_project()
    api("PUT", f"projects/{project['id']}", {"taught_grasps": {}})
    can = dimos.bodies()["can_small"]
    dimos.rpc("mujocosimmodule", "move_body", "can_small", [0.38, 0.05, can[2]])
    time.sleep(1.0)
    seen = scan_for(dimos, "can")
    centre = next(o for o in dimos.rpc("scenefacts", "scene_facts") if o["object_id"] == seen["object_id"])["position"]
    position, orientation = taught_grasp.grasp_for(OWNER_LIKE, centre)
    # the gripper to the owner's angle around the can, through the planner
    planned = dimos.rpc("manipulationmodule", "door_plan_pose", {"position": position, "orientation": orientation})
    assert planned.get("ok"), f"the planner cannot put the gripper around the can at the owner's angle: {planned}"
    dimos.rpc("manipulationmodule", "door_execute")
    for _ in range(100):
        if dimos.rpc("manipulationmodule", "door_status")["state"] != "EXECUTING":
            break
        time.sleep(0.2)
    made = dimos.rpc("taughtgrasps", "teach_now", seen["name"])
    assert made["ok"], made
    stored = api("GET", f"projects/{project['id']}")["taught_grasps"][seen["name"].lower()]
    assert abs(stored["tilt_deg"] - 70) < 3 and abs(stored["heading_deg"]) < 3, stored
    # elsewhere, turned: home, move the can, scan, pick
    dimos.rpc("manipulationskills", "go_home")
    time.sleep(2.0)
    dimos.rpc("mujocosimmodule", "move_body", "can_small", [0.34, -0.12, can[2]])
    time.sleep(1.0)
    again = scan_for(dimos, "can")
    picked = dimos.rpc("pickandplacemodule", "pick_object", again["object_id"])
    note = dimos.rpc("heuristicgraspmodule", "standing")
    (OUT / "teach_grasp.json").write_text(json.dumps({"taught": stored, "pick": picked, "note": note}, indent=1, default=str))
    assert note.get("taught", {}).get("reachable") is True, note
    assert "Pick complete" in json.dumps(picked) and picked["metadata"].get("rank") == 0, picked
    assert dimos.bodies()["can_small"][2] > can[2] + 0.02, "the can did not leave the table"
    assert "Place complete" in json.dumps(put_down(dimos))
    api("PUT", f"projects/{project['id']}", {"taught_grasps": {}})
