"""V4 and V5: what the planner believes is in the way, and how the arm means to grasp, drawn in the 3D view.

Both layers are read from DimOS's planner module; the checks compare what the page draws with what the module
reports, and use the simulator only to move an object behind the planner's back.
"""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import OUT, SCREENS, api, ensure_calibrated, open_project, point, rotation_between, scene_rect, story, story_project, wait_until

PROMPTS = ["blue cube", "brown box", "red can", "black box"]


@pytest.fixture()
def scanned(page, dimos):
    """The calibrated story project, at its start pose, with a fresh scan by DimOS's own scan_objects."""
    project = story_project()
    open_project(page, dimos, project)
    ensure_calibrated(page, dimos, project)
    if page.js("tulip.layers.on"):
        page.click("#obs-toggle")
    dimos.rpc("manipulationmodule", "door_clear_obstacles")
    if dimos.rpc("manipulationmodule", "door_grasps")["grasps"]:
        dimos.rpc("grasppreview", "clear_grasps")
    dimos.rpc("mujocosimmodule", "reset")
    dimos.rpc("manipulationskills", "go_home")   # picks start from here (a pick from the start pose closed short, twice)
    time.sleep(2.0)
    yield page
    dimos.rpc("manipulationmodule", "door_clear_obstacles")
    if page.js("tulip.layers.on"):
        page.click("#obs-toggle")


def scan(dimos) -> list[dict]:
    for _ in range(3):   # the first scan after a start can come back empty
        result = dimos.rpc("objectsceneregistrationmodule", "scan_objects", PROMPTS)
        if result["metadata"]["objects"]:
            return result["metadata"]["objects"]
        time.sleep(1.0)
    raise AssertionError("scan_objects found nothing on the bench")


def test_V4_planner_obstacles_layer(scanned, dimos):
    page = scanned
    story("V4")
    # off by default: nothing of the planner's is drawn
    assert page.js("document.getElementById('obs-toggle').getAttribute('aria-pressed')") == "false"
    assert page.js("tulip.layers.report().obstacles.length") == 0
    point(page, "#obs-toggle", 2.5, "off by default")
    page.click("#obs-toggle")
    page.wait_js("tulip.layers.on && /planner: \\d+ obstacle/.test(document.getElementById('view-sub').textContent)", 10)
    # scan the bench (DimOS's scan_objects)
    objects = scan(dimos)
    page.wait_js("/[1-9]\\d* scanned/.test(document.getElementById('view-sub').textContent)", 10, "the scan to reach the planner")
    planner = dimos.rpc("manipulationmodule", "door_obstacles")
    (OUT / "V4_after_scan.json").write_text(json.dumps(planner, indent=1))
    # stock DimOS keeps the scan in a cache and puts it into the planning world when refresh_obstacles is called
    if not planner["obstacles"]:
        assert page.js("tulip.layers.report().obstacles.length") == 0, "the page draws obstacles the planner does not have"
        point(page, "#view-sub", 3.0, "scanned, but not yet in the planner's world")
        point(page, "#obs-sync", 2.5, "DimOS's refresh_obstacles")
        page.click("#obs-sync")
    wait_until(lambda: len(dimos.rpc("manipulationmodule", "door_obstacles")["obstacles"]) >= len(objects), 10, "the planner to take the scanned objects")
    planner = dimos.rpc("manipulationmodule", "door_obstacles")["obstacles"]
    page.wait_js(f"tulip.layers.report().obstacles.length === {len(planner)}", 10, "the obstacles to be drawn")
    drawn = {o["id"]: o for o in page.js("tulip.layers.report().obstacles")}
    # an obstacle on each detected object, and each drawn where and as large as the planner has it
    assert {f"object_{o['object_id']}" for o in objects} <= {o["id"] for o in planner} and {o["id"] for o in planner} == set(drawn)
    for obstacle in planner:
        mine = drawn[obstacle["id"]]
        assert mine["visible"] and math.dist(mine["position"], obstacle["position"]) < 1e-4, (mine, obstacle)
        assert rotation_between(mine["orientation"], obstacle["orientation"])[1] < 0.1
        assert all(abs(a - b) < 1e-6 for a, b in zip(mine["dimensions"], obstacle["dimensions"]))
    page.shot(SCREENS / "planner-obstacles.png")
    point(page, scene_rect(page, "block35") or "#mainbox", 3.0, "an amber outline with its id on each detected object")
    # move an object without scanning again: its obstacle stays where it was
    cube = next(o for o in objects if o["name"] == "blue cube")
    box_before = next(o for o in planner if o["id"] == f"object_{cube['object_id']}")
    real_before = dimos.bodies()["block35"]
    assert math.dist(real_before[:2], box_before["position"][:2]) < 0.03, "the cube's obstacle is not on the cube"
    dimos.rpc("mujocosimmodule", "move_body", "block35", [0.36, -0.20, 0.03])
    wait_until(lambda: math.dist(dimos.bodies()["block35"][:2], [0.36, -0.20]) < 0.02, 5, "the block to be moved")
    page.pump(2.5)
    after = {o["id"]: o for o in dimos.rpc("manipulationmodule", "door_obstacles")["obstacles"]}
    mine = {o["id"]: o for o in page.js("tulip.layers.report().obstacles")}[box_before["id"]]
    assert math.dist(after[box_before["id"]]["position"], box_before["position"]) < 1e-6, "the planner's obstacle moved by itself"
    assert math.dist(mine["position"], box_before["position"]) < 1e-4
    real_drawn = page.js("tulip.world().objs.block35.position.toArray()")
    gap = math.dist(real_drawn[:2], mine["position"][:2])
    assert gap > 0.15, f"the view does not show the mismatch: the block is drawn {gap:.3f} m from its obstacle"
    (OUT / "V4_mismatch.json").write_text(json.dumps({"obstacle": mine["position"], "block_drawn": real_drawn, "gap_m": round(gap, 3)}, indent=1))
    page.shot(SCREENS / "planner-obstacles-mismatch.png")
    point(page, scene_rect(page, "block35") or "#mainbox", 3.0, "the block was moved")
    point(page, "#view-sub", 2.5, "the planner still believes the old place")
    # Clear takes them out of the planner's world again; off hides the layer
    page.click("#obs-clear")
    wait_until(lambda: not dimos.rpc("manipulationmodule", "door_obstacles")["obstacles"], 10, "the obstacles to be cleared")
    page.wait_js("tulip.layers.report().obstacles.length === 0", 10)
    page.click("#obs-toggle")
    assert page.js("tulip.layers.report().obstacles.length") == 0
    story()


def test_V5_grasp_proposals_before_the_arm_moves(scanned, dimos):
    page = scanned
    story("V5")
    objects = scan(dimos)
    cube = next(o for o in objects if o["name"] == "blue cube")
    assert page.js("tulip.layers.report().grasps.length") == 0
    joints = dimos.joints()
    # on demand: the Grasps menu lists what was scanned
    point(page, "#grasp-btn", 2.5, "ask for an object's grasps")
    page.click("#grasp-btn")
    row = f'.menu button[data-object="{cube["object_id"]}"]'
    page.wait_js(f"!!document.querySelector({json.dumps(row)})", 10, "the scanned objects in the menu")
    point(page, row, 2.0, "the cube")
    page.click(row)
    # ten poses and their approaches through the planner's inverse kinematics: 8 s alone, 17 to 20 s with the page asking too
    page.wait_js("tulip.layers.asked && tulip.layers.report().grasps.length > 0", 60, "the proposals to be drawn")
    provider = page.js("tulip.layers.asked.result")           # what the grasp provider returned to this request
    planner = dimos.rpc("manipulationmodule", "door_grasps")   # what the planner module was given to show
    drawn = page.js("tulip.layers.report().grasps")
    (OUT / "V5_grasps.json").write_text(json.dumps({"provider": provider, "planner": planner, "drawn": drawn}, indent=1))
    assert provider["ok"] and provider["count"] >= 1
    shown = min(provider["count"], 20)   # DimOS's viser scene draws the 20 leaders; so does the page
    assert len(planner["grasps"]) == provider["count"] and len(drawn) == shown
    for rank in range(shown):
        assert math.dist(drawn[rank]["position"], provider["grasps"][rank]["position"]) < 1e-4
        assert rotation_between(drawn[rank]["orientation"], provider["grasps"][rank]["orientation"])[1] < 0.1
        assert abs(drawn[rank]["score"] - provider["grasps"][rank]["score"]) < 1e-9
    # they are on the block, the best one is marked, and the arm has not moved
    block = dimos.bodies()["block35"]
    assert math.dist(drawn[0]["position"][:2], block[:2]) < 0.03 and abs(drawn[0]["position"][2] - block[2]) < 0.06, (drawn[0], block)
    assert [g["best"] for g in drawn] == [True] + [False] * (shown - 1)
    assert all(a >= b for a, b in zip([g["score"] for g in drawn], [g["score"] for g in drawn][1:])), "not ranked best first"
    assert max(abs(dimos.joints()[n] - joints[n]) for n in joints) < 0.005, "the arm moved"
    page.shot(SCREENS / "grasp-proposals.png")
    point(page, scene_rect(page, "block35") or "#mainbox", 3.5, "the provider's proposal on the block, best marked")
    point(page, "#view-sub", 2.0, "before the arm moves")
    # cleared on request
    page.click("#grasp-btn")
    page.wait_js("!!document.querySelector('.menu button[data-act=clear]')", 10, "the Clear item")
    point(page, '.menu button[data-act="clear"]', 2.0, "Clear")
    page.click('.menu button[data-act="clear"]')
    page.wait_js("tulip.layers.report().grasps.length === 0", 10, "the proposals to clear")
    assert not dimos.rpc("manipulationmodule", "door_grasps")["grasps"]
    # and in a pick: the proposals appear when DimOS's pick_object asks for them, and clear afterwards
    start = dimos.bodies()["block35"]
    seen = {"count": 0}

    def watch():
        seen["count"] = max(seen["count"], page.js("tulip.layers.report().grasps.length"))
        return seen["count"] > 0

    import threading

    result: dict = {}
    worker = threading.Thread(target=lambda: result.update(pick=dimos.rpc("pickandplacemodule", "pick_object", cube["object_id"])))
    worker.start()
    wait_until(lambda: watch() or "pick" in result, 60, "the proposals of the pick to be drawn")
    assert seen["count"] > 0, f"no proposals were drawn during the pick: {result.get('pick')}"
    at_pick = page.js("tulip.layers.report().grasps")
    held_then = dimos.bodies()["block35"]
    assert at_pick and at_pick[0]["best"]
    assert held_then[2] < start[2] + 0.01, "the proposals appeared only after the block was lifted"
    point(page, scene_rect(page, "block35") or "#mainbox", 2.5, "shown as the pick starts")
    worker.join(120)
    (OUT / "V5_pick.json").write_text(json.dumps({"pick": result.get("pick"), "drawn_at_pick": at_pick}, indent=1))
    assert result.get("pick"), "pick_object did not return"
    cleared_by = "scan"
    if "Pick complete" in json.dumps(result["pick"]):
        # as the agent's notes say: the bin, at 8 cm, then a little lower or higher if the planner finds no way
        placed = None
        for z in (0.08, 0.07, 0.09, 0.10):
            placed = dimos.rpc("pickandplacemodule", "place_at", 0.17, 0.0, z)
            if "Place complete" in json.dumps(placed):
                break
        cleared_by = "place"
        if "Place complete" not in json.dumps(placed):
            # still holding and no way to the bin from here: start the project again rather than leave DimOS's
            # pick module believing it holds something (placing is story A3's business)
            cleared_by = "restart"
            page.js("tulip.relaunch()")
            page.pump(3.0)
            page.wait_js("tulip.ready", 400, "the project to restart")
    else:
        # the pick itself is story A3's business; when it stops short, DimOS drops the proposals at the next scan
        scan(dimos)
    page.wait_js("tulip.layers.report().grasps.length === 0", 15, "the proposals to clear afterwards")
    assert not dimos.rpc("manipulationmodule", "door_grasps")["grasps"]
    (OUT / "V5_pick.json").write_text(json.dumps({"pick": result.get("pick"), "drawn_at_pick": at_pick, "cleared_by": cleared_by}, indent=1))
    story()
