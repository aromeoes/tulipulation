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
    put_down(dimos)
    dimos.rpc("mujocosimmodule", "reset")
    dimos.rpc("manipulationskills", "go_home")
    time.sleep(2.0)
    yield page
    dimos.rpc("mujocosimmodule", "reset")


def put_down(dimos) -> dict:
    said: dict = {}
    for x, y, z in ((0.46, -0.03, 0.05), (0.46, -0.03, 0.07), (0.17, 0.0, 0.08), (0.40, 0.10, 0.06)):
        said = dimos.rpc("pickandplacemodule", "place_at", x, y, z)
        text = json.dumps(said)
        if "Place complete" in text or "Not holding" in text:
            break
    return said


def scan_for(dimos, word: str) -> dict:
    for _ in range(3):   # the first scan after a start can come back empty
        objects = dimos.rpc("objectsceneregistrationmodule", "scan_objects", PROMPTS)["metadata"]["objects"]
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
    # put it down, or DimOS's pick module goes on believing it holds it. place_at keeps the grasp's angle: from the
    # side the bin by the base is out of reach (2026-11-24, "IK failed"), a place farther out is not
    assert "Place complete" in json.dumps(put_down(dimos)), "the can could not be put down"


def test_a_can_out_of_all_reach_gets_no_grasp_and_nothing_moves(bench, dimos):
    can = dimos.bodies()["can_small"]
    # 0.78 m from the base, at the edge of what the camera sees from Home. This check had the can straight ahead at
    # 0.72 m, the farthest the camera sees there. On DimOS main of 2026-12-03 the planner reaches it from the side
    # (measured 2026-12-10 in simulation: the low and side grasps reach to 0.77 m, joint 2 then 0.1 rad from its
    # stop, and the pick there completes). Why it did not on the DimOS before was not found.
    dimos.rpc("mujocosimmodule", "move_body", "can_small", [0.70, -0.34, can[2]])
    time.sleep(1.0)
    target = scan_for(dimos, "can")
    before = dimos.rpc("manipulationmodule", "door_status")["joints"]["position"]
    picked = dimos.rpc("pickandplacemodule", "pick_object", target["object_id"])
    offered = dimos.rpc("heuristicgraspmodule", "standing")
    assert offered.get("unreachable") and "0 grasp candidates" in json.dumps(picked), (picked, offered)
    after = dimos.rpc("manipulationmodule", "door_status")["joints"]["position"]
    assert max(abs(a - b) for a, b in zip(before, after)) < 0.02, "the arm moved toward a can it cannot reach"
