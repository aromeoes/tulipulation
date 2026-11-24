"""A pick beyond the top-down reach, in simulation on the B601 (2026-11-24: on the real arm a cup at 0.51 m failed
with "IK did not converge"). The can is moved to 0.51 m in front of the arm, where the B601 cannot reach down to it
from above; DimOS's scan and pick then take it with one of the grasp provider's angled or side grasps. Moved to
0.70 m it is out of reach altogether: the provider offers nothing and says so, and nothing moves toward it.
"""

from __future__ import annotations

import json
import time

import pytest

from conftest import OUT, ensure_calibrated, open_project, story_project, wait_until
from test_layers import PROMPTS

FAR = (0.51, -0.03)


@pytest.fixture()
def bench(page, dimos):
    project = story_project()
    open_project(page, dimos, project)
    ensure_calibrated(page, dimos, project)
    dimos.rpc("manipulationmodule", "door_clear_obstacles")
    # DimOS's pick module may still believe it holds something from an earlier pick: put that down first
    for z in (0.08, 0.10):
        said = json.dumps(dimos.rpc("pickandplacemodule", "place_at", 0.17, 0.0, z))
        if "Place complete" in said or "not holding" in said.lower() or "no object" in said.lower():
            break
    dimos.rpc("mujocosimmodule", "reset")
    dimos.rpc("manipulationskills", "go_home")
    time.sleep(2.0)
    yield page
    dimos.rpc("mujocosimmodule", "reset")


def scan_for(dimos, word: str) -> dict:
    for _ in range(3):   # the first scan after a start can come back empty
        objects = dimos.rpc("pickandplacemodule", "scan_objects", PROMPTS)["metadata"]["objects"]
        found = [o for o in objects if word in o.get("name", "")]
        if found:
            return found[0]
        time.sleep(1.0)
    raise AssertionError(f"scan_objects did not find the {word}")


def test_a_can_beyond_the_top_down_reach_is_picked_from_the_side(bench, dimos):
    can = dimos.bodies()["can_small"]
    dimos.rpc("mujocosimmodule", "move_body", "can_small", [FAR[0], FAR[1], can[2]])
    time.sleep(1.0)
    target = scan_for(dimos, "can")
    began = time.time()
    picked = dimos.rpc("pickandplacemodule", "pick_object", target["object_id"])
    took = time.time() - began
    offered = dimos.rpc("heuristicgraspmodule", "standing")
    (OUT / "far_pick.json").write_text(json.dumps({"pick": picked, "offered": offered, "seconds": took}, indent=1, default=str))
    top = [o for o in offered.get("offered", []) if o["kind"] == "top-down"]
    assert top and top[0]["reachable"] is False, f"top-down was reachable at 0.51 m: the check does not test the side grasps: {offered}"
    assert any(o["reachable"] for o in offered["offered"] if o["kind"] != "top-down"), offered
    assert "Pick complete" in json.dumps(picked), picked
    lifted = dimos.bodies()["can_small"]
    assert lifted[2] > can[2] + 0.02, f"the can did not leave the table: {lifted}"
    # put it down (in the bin, as the agent's notes say), or DimOS's pick module goes on believing it holds it
    placed = None
    for z in (0.08, 0.07, 0.09, 0.10):
        placed = dimos.rpc("pickandplacemodule", "place_at", 0.17, 0.0, z)
        if "Place complete" in json.dumps(placed):
            break
    assert "Place complete" in json.dumps(placed), placed


def test_a_can_out_of_all_reach_gets_no_grasp_and_nothing_moves(bench, dimos):
    can = dimos.bodies()["can_small"]
    dimos.rpc("mujocosimmodule", "move_body", "can_small", [0.72, -0.03, can[2]])
    time.sleep(1.0)
    target = scan_for(dimos, "can")
    before = dimos.rpc("manipulationmodule", "door_status")["joints"]["position"]
    picked = dimos.rpc("pickandplacemodule", "pick_object", target["object_id"])
    offered = dimos.rpc("heuristicgraspmodule", "standing")
    assert offered.get("unreachable") and "0 grasp candidates" in json.dumps(picked), (picked, offered)
    after = dimos.rpc("manipulationmodule", "door_status")["joints"]["position"]
    assert max(abs(a - b) for a, b in zip(before, after)) < 0.02, "the arm moved toward a can it cannot reach"
