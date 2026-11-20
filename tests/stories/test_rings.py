"""The planner's rings turn the target the way the pointer goes.

For each arm and each ring: the ring has the colour of its DimOS axis (x red, y green, z blue), and a drag along it
by a known arc turns the target about that axis, in the direction the pointer went, by that arc. The turn is read
on DimOS's side: the tip pose the planner module was sent before and after the drag. Each ring is dragged from two
places on it, one each way round. The ghost arm's tip is where the handle is whenever DimOS found a solution.
"""

from __future__ import annotations

import json
import math
import time

import pytest

from conftest import OUT, SCREENS, point, quat_mul, rotation_between, story, wait_until
from test_scene_quiet import NAMES, to_current
from test_slice4 import ensure

SHOTS = SCREENS / "planner"
ARC = 40.0
COLOURS = {"x": "e5484d", "y": "3da35d", "z": "4c7dff"}

# A point on the ring about one DimOS axis at an angle, on screen. The ring's plane, its angles (right-handed about
# the axis) and the projection are worked out here from the camera and the handle's place, not by the app's code.
RING = """((axis, degrees) => { const w = tulip.world(), G = tulip.planner.ghost(), T = THREE, rect = w.main.domElement.getBoundingClientRect();
  w.scene.updateMatrixWorld(true);
  const d = {x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1]}[axis];
  const n = new T.Vector3(d[0], d[1], d[2]).applyQuaternion(w.world.quaternion).normalize();
  const u = new T.Vector3(1, 0, 0); if (Math.abs(n.dot(u)) > 0.9) u.set(0, 1, 0); u.sub(n.clone().multiplyScalar(n.dot(u))).normalize();
  const v = new T.Vector3().crossVectors(n, u);
  const centre = G.handle.getWorldPosition(new T.Vector3());
  const ring = G.gizmos[1].children[0].gizmo.rotate.children.find(c => c.name.length === 1 && c.visible);
  const radius = ring.getWorldScale(new T.Vector3()).x, t = degrees * Math.PI / 180;
  const at = centre.clone().add(u.clone().multiplyScalar(radius * Math.cos(t))).add(v.clone().multiplyScalar(radius * Math.sin(t)));
  const p = at.clone().project(w.cam), c = centre.clone().project(w.cam);
  const px = q => [rect.left + (q.x + 1) / 2 * rect.width, rect.top + (1 - q.y) / 2 * rect.height];
  return {px: px(p), centre: px(c), radius_px: Math.hypot(px(p)[0] - px(c)[0], px(p)[1] - px(c)[1]), facing: Math.abs(n.dot(w.cam.position.clone().sub(centre).normalize())),
          rect: [rect.left, rect.top, rect.width, rect.height]} })"""

# What is drawn: each ring's colour by the DimOS axis the app says it is, and the ring's own axis in DimOS's frame.
DRAWN = """(() => { const w = tulip.world(), G = tulip.planner.ghost(), T = THREE; w.scene.updateMatrixWorld(true);
  const out = {}, inv = w.world.quaternion.clone().invert();
  G.gizmos[1].children[0].gizmo.rotate.children.forEach(c => { if (c.name.length !== 1) return;
    // the ring's axis: the direction in which its points have no extent
    c.geometry.computeBoundingBox(); const size = c.geometry.boundingBox.getSize(new T.Vector3());
    const thin = size.x < size.y ? (size.x < size.z ? [1, 0, 0] : [0, 0, 1]) : (size.y < size.z ? [0, 1, 0] : [0, 0, 1]);
    const a = new T.Vector3(thin[0], thin[1], thin[2]).transformDirection(c.matrixWorld).applyQuaternion(inv);
    out[tulip.planner.axes[c.name]] = {three: c.name, colour: c.material.color.clone().convertLinearToSRGB().getHexString(), axis: [a.x, a.y, a.z]} });
  return out })()"""

# Two points on the arrow of one DimOS axis (at 50 and 95 percent of its drawn length from the centre), on screen
# and in metres along the axis: a drag from the first to the second should move the target by that distance.
ARROW = """((axis) => { const w = tulip.world(), G = tulip.planner.ghost(), T = THREE, rect = w.main.domElement.getBoundingClientRect();
  w.scene.updateMatrixWorld(true);
  const d = {x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1]}[axis];
  const n = new T.Vector3(d[0], d[1], d[2]).applyQuaternion(w.world.quaternion).normalize();
  const centre = G.handle.getWorldPosition(new T.Vector3());
  const three = Object.keys(tulip.planner.axes).find(k => tulip.planner.axes[k] === axis);
  const shaft = G.gizmos[0].children[0].gizmo.translate.children.filter(c => c.name === three && c.visible);
  // how far the drawn arrow reaches from the centre, and which way it points, in the world
  let far = 0, way = new T.Vector3();
  shaft.forEach(c => { const p = c.geometry.attributes.position; for (let i = 0; i < p.count; i += 3) { const v = new T.Vector3().fromBufferAttribute(p, i).applyMatrix4(c.matrixWorld).sub(centre); if (v.length() > far) { far = v.length(); way.copy(v).normalize() } } });
  const px = q => { const p = q.clone().project(w.cam); return [rect.left + (p.x + 1) / 2 * rect.width, rect.top + (1 - p.y) / 2 * rect.height] };
  const a = centre.clone().add(n.clone().multiplyScalar(far * 0.5)), b = centre.clone().add(n.clone().multiplyScalar(far * 0.95));
  const inv = w.world.quaternion.clone().invert(); way.applyQuaternion(inv);
  return {from: px(a), to: px(b), metres: far * 0.45, points: [way.x, way.y, way.z], three, colour: shaft.length ? shaft[0].material.color.clone().convertLinearToSRGB().getHexString() : null,
          on_screen_px: Math.hypot(px(b)[0] - px(a)[0], px(b)[1] - px(a)[1])} })"""

TIP = """(() => { const w = tulip.world(), G = tulip.planner.ghost(), T = THREE; w.scene.updateMatrixWorld(true);
  const p = w.world.worldToLocal(G.gtcp.getWorldPosition(new T.Vector3())), q = w.world.quaternion.clone().invert().multiply(G.gtcp.getWorldQuaternion(new T.Quaternion()));
  return {position: [p.x, p.y, p.z], orientation: [q.x, q.y, q.z, q.w], feasible: tulip.planner.state.feasible, shown: G.ghost.root.visible} })()"""

HOVER = "[tulip.planner.ghost().gizmos[0].axis, tulip.planner.ghost().gizmos[1].axis]"


def sent(dimos) -> dict:
    return dimos.rpc("manipulationmodule", "door_last_pose") or {"count": 0}


def settled(page, dimos) -> dict:
    """The pose DimOS has once the page has sent what the handle shows."""
    page.wait_js("!tulip.planner.state.evalBusy && !tulip.planner.state.evalDirty", 15, "the target sent to the planner")
    last = sent(dimos)
    for _ in range(20):
        page.pump(0.25)
        now = sent(dimos)
        if now.get("count") == last.get("count") and page.js("!tulip.planner.state.evalBusy && !tulip.planner.state.evalDirty"):
            return now
        last = now
    return last


def same_colour(a: str | None, b: str) -> bool:
    """Equal up to the rounding of the colour space conversion (two steps of 255 a channel)."""
    return bool(a) and all(abs(int(a[k : k + 2], 16) - int(b[k : k + 2], 16)) <= 2 for k in (0, 2, 4))


def angle_between(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b)) / ((math.hypot(*a) * math.hypot(*b)) or 1.0)
    return math.degrees(math.acos(max(-1.0, min(1.0, dot))))


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_T3_rings_turn_the_target_the_way_the_pointer_goes(page, dimos, arm):
    SHOTS.mkdir(parents=True, exist_ok=True)
    ensure(page, dimos, NAMES[arm], arm, [{"type": "oak"}])
    page.wait_js("tulip.ready && tulip.world().shown()", 60)
    dimos.rpc("manipulationskills", "go_init")
    time.sleep(2.5)
    page.js("document.activeElement && document.activeElement.blur()")
    page.click('[data-tab="gz"]')
    report: dict = {"arm": arm, "arc_deg": ARC, "rings": {}}
    if arm == "b601":
        story("T3")   # the video shows this arm; the other two are checked the same way
    try:
        page.wait_js("tulip.planner.ghost() && tulip.planner.state.door && tulip.planner.ghost().names && tulip.planner.state.feasible !== null", 30, "the planner tab")
        page.click("#view-reset")
        page.pump(1.2)
        drawn = page.js(DRAWN)
        report["drawn"] = drawn
        sizes = page.js("tulip.planner.sizes")
        report["sizes"] = sizes
        for axis, colour in COLOURS.items():
            unit_axis = [1.0 if k == "xyz".index(axis) else 0.0 for k in range(3)]
            assert same_colour(drawn[axis]["colour"], colour), f"{arm}: the ring about DimOS's {axis} is drawn in #{drawn[axis]['colour']}, not #{colour}"
            off = min(angle_between(drawn[axis]["axis"], unit_axis), angle_between(drawn[axis]["axis"], [-v for v in unit_axis]))
            assert off < 1.0, f"{arm}: the {colour} ring lies about {drawn[axis]['axis']}, {off:.1f} degrees from DimOS's {axis}"
        # each arrow: it points along the plus direction of the axis of its colour, and a drag along it moves the
        # target that way by the distance the pointer went along it
        report["arrows"] = {}
        for axis, colour in COLOURS.items():
            unit_axis = [1.0 if k == "xyz".index(axis) else 0.0 for k in range(3)]
            to_current(page)
            page.js("tulip.planner.setHandle(tulip.planner.handlePose())")
            before = settled(page, dimos)
            arrow = page.js(f"{ARROW}({json.dumps(axis)})")
            entry = {"colour": arrow["colour"], "points_along": [round(v, 3) for v in arrow["points"]], "pointer_px": round(arrow["on_screen_px"]), "pointer_m": round(arrow["metres"], 4)}
            report["arrows"][axis] = entry
            assert same_colour(arrow["colour"], colour), f"{arm}: the arrow of DimOS's {axis} is drawn in #{arrow['colour']}, not #{colour}"
            assert angle_between(arrow["points"], unit_axis) < 2.0, f"{arm}: the {axis} arrow points along {arrow['points']}"
            if arrow["on_screen_px"] < 10:   # seen nearly end-on: there is nothing to drag along
                entry["skipped"] = "seen end-on"
                continue
            page.mouse("mouseMoved", *arrow["from"])
            page.pump(0.25)
            entry["hover"] = page.js(HOVER)
            page.mouse("mousePressed", *arrow["from"], button="left", clickCount=1)
            for k in range(1, 9):
                page.mouse("mouseMoved", arrow["from"][0] + (arrow["to"][0] - arrow["from"][0]) * k / 8, arrow["from"][1] + (arrow["to"][1] - arrow["from"][1]) * k / 8, button="left", buttons=1)
                time.sleep(0.04)
            page.mouse("mouseReleased", *arrow["to"], button="left", clickCount=1)
            page.pump(0.4)
            after = settled(page, dimos)
            moved = [after["position"][k] - before["position"][k] for k in range(3)]
            entry.update(moved_mm=[round(1000 * v, 1) for v in moved], off_axis_deg=round(angle_between(moved, unit_axis), 2) if math.hypot(*moved) > 1e-6 else None)
            assert entry["hover"] == [arrow["three"], None], f"{arm}: on the {axis} arrow the pointer is on {entry['hover']}"
            assert math.hypot(*moved) > 0.005 and angle_between(moved, unit_axis) < 4.0, f"{arm}: pulling the {axis} arrow outward moved the target by {entry['moved_mm']} mm"
            assert abs(math.hypot(*moved) - arrow["metres"]) < 0.15 * arrow["metres"], f"{arm}: the pointer went {arrow['metres'] * 1000:.0f} mm along the {axis} arrow and the target moved {math.hypot(*moved) * 1000:.0f} mm"
            _, turned = rotation_between(before["orientation"], after["orientation"])
            assert turned < 0.2, f"{arm}: pulling an arrow turned the target {turned:.2f} degrees"
        # each square moves the target in its plane: nothing along the axis of its colour, no turn
        report["planes"] = {}
        to_current(page)
        SQUARES = """(() => { const w = tulip.world(), G = tulip.planner.ghost(), T = THREE, rect = w.main.domElement.getBoundingClientRect(); w.scene.updateMatrixWorld(true);
          const px = v => { const p = v.clone().project(w.cam); return [rect.left + (p.x + 1) / 2 * rect.width, rect.top + (1 - p.y) / 2 * rect.height] };
          const out = {}; G.gizmos[0].children[0].gizmo.translate.children.forEach(c => { if (c.name.length !== 2 || !c.isMesh || !c.visible) return;
            c.geometry.computeBoundingBox(); const mid = c.localToWorld(c.geometry.boundingBox.getCenter(new T.Vector3()));
            const normal = {XY: 'Z', YZ: 'X', XZ: 'Y'}[c.name];
            out[c.name] = {at: px(mid), normal: tulip.planner.axes[normal], colour: c.material.color.clone().convertLinearToSRGB().getHexString()} });
          return out })()"""
        squares = page.js(SQUARES)
        assert len(squares) >= 2, f"{arm}: plane squares drawn: {list(squares)}"
        for name, square in squares.items():
            unit_axis = [1.0 if k == "xyz".index(square["normal"]) else 0.0 for k in range(3)]
            assert same_colour(square["colour"], COLOURS[square["normal"]]), f"{arm}: the {name} square is #{square['colour']}"
            to_current(page)
            page.js("tulip.planner.setHandle(tulip.planner.handlePose())")
            before = settled(page, dimos)
            square = page.js(SQUARES)[name]   # where it is now, with the target back on the hand
            page.mouse("mouseMoved", *square["at"])
            page.pump(0.25)
            hover = page.js(HOVER)
            page.mouse("mousePressed", *square["at"], button="left", clickCount=1)
            for k in range(1, 9):
                page.mouse("mouseMoved", square["at"][0] + 28 * k / 8, square["at"][1] - 20 * k / 8, button="left", buttons=1)
                time.sleep(0.04)
            page.mouse("mouseReleased", square["at"][0] + 28, square["at"][1] - 20, button="left", clickCount=1)
            page.pump(0.4)
            after = settled(page, dimos)
            moved = [after["position"][k] - before["position"][k] for k in range(3)]
            along = abs(sum(m * a for m, a in zip(moved, unit_axis)))
            _, turned = rotation_between(before["orientation"], after["orientation"])
            report["planes"][name] = {"hover": hover, "moved_mm": [round(1000 * v, 1) for v in moved], "off_plane_mm": round(1000 * along, 2), "normal": square["normal"]}
            assert hover == [name, None], f"{arm}: on the {name} square the pointer is on {hover}"
            assert math.hypot(*moved) > 0.008 and along < 0.03 * math.hypot(*moved) + 1e-4 and turned < 0.2, f"{arm}: dragging the {name} square moved the target by {report['planes'][name]}"
        ghost_checked = 0
        for axis in "xyz":
            unit_axis = [1.0 if k == "xyz".index(axis) else 0.0 for k in range(3)]
            name = drawn[axis]["three"]
            to_current(page)   # the handle back on the hand before its rings are looked for on screen
            # places on this ring where the pointer takes this ring and nothing else, inside the view
            free = []
            for degrees in range(0, 360, 10):
                spot = page.js(f"{RING}({json.dumps(axis)}, {degrees})")
                x, y = spot["px"]
                r = spot["rect"]
                if not (r[0] + 25 < x < r[0] + r[2] - 25 and r[1] + 25 < y < r[1] + r[3] - 25):
                    continue
                page.mouse("mouseMoved", x, y)
                page.pump(0.12)
                if page.js(HOVER) == [None, name]:
                    free.append(degrees)
            assert free, f"{arm}: no place on the {axis} ring where the pointer takes it"
            first = free[0]
            second = max(free, key=lambda d: min(abs(d - first), 360 - abs(d - first)))
            runs = []
            for start, arc in ((first, ARC), (second, -ARC)):
                to_current(page)
                # the pose DimOS has before the drag: the handle as it stands is sent once
                page.js("tulip.planner.setHandle(tulip.planner.handlePose())")
                before = settled(page, dimos)
                spots = [page.js(f"{RING}({json.dumps(axis)}, {start + arc * k / 8})") for k in range(9)]
                page.mouse("mouseMoved", *spots[0]["px"])
                page.pump(0.25)
                hover = page.js(HOVER)
                page.mouse("mousePressed", *spots[0]["px"], button="left", clickCount=1)
                for spot in spots[1:]:
                    page.mouse("mouseMoved", *spot["px"], button="left", buttons=1)
                    time.sleep(0.04)
                if arc > 0 and axis == "z":
                    point(page, "#mainbox", 1.5, "dragging the blue ring: the target turns about z, with the pointer")
                page.mouse("mouseReleased", *spots[-1]["px"], button="left", clickCount=1)
                page.pump(0.4)
                after = settled(page, dimos)
                assert after["count"] > before["count"], f"{arm}: the planner was not sent the turned target"
                about, angle = rotation_between(before["orientation"], after["orientation"])
                signed = angle if sum(a * b for a, b in zip(about, unit_axis)) > 0 else -angle
                off_axis = min(angle_between(about, unit_axis), angle_between(about, [-v for v in unit_axis]))
                handle = page.js("tulip.planner.handlePose()")
                tip = page.js(TIP)
                _, handle_off = rotation_between(handle["orientation"], after["orientation"])
                run = {"from_deg": start, "pointer_arc_deg": arc, "hover": hover, "turned_deg": round(signed, 2), "axis_off_deg": round(off_axis, 2), "moved_mm": round(1000 * math.dist(before["position"], after["position"]), 2),
                       "handle_vs_sent_deg": round(handle_off, 3), "radius_px": round(spots[0]["radius_px"]), "ring_facing": round(spots[0]["facing"], 2), "feasible": tip["feasible"]}
                if tip["feasible"]:
                    _, tip_off = rotation_between(tip["orientation"], after["orientation"])
                    run["ghost_tip_vs_handle"] = {"mm": round(1000 * math.dist(tip["position"], after["position"]), 2), "deg": round(tip_off, 2)}
                runs.append(run)
                assert hover == [None, name], f"{arm}: on the {axis} ring the pointer is on {hover}"
                assert off_axis < 4.0, f"{arm}: the {axis} ring turned the target about {about} ({off_axis:.1f} degrees off its axis)"
                assert signed * arc > 0, f"{arm}: the pointer went {arc:+.0f} degrees round the {axis} ring and the target turned {signed:+.1f}"
                assert abs(abs(signed) - ARC) < 0.15 * ARC, f"{arm}: the pointer went {ARC:.0f} degrees round the {axis} ring and the target turned {abs(signed):.1f}"
                assert run["moved_mm"] < 0.5 and handle_off < 0.2, run
                if tip["feasible"]:
                    assert run["ghost_tip_vs_handle"]["mm"] < 3.0 and run["ghost_tip_vs_handle"]["deg"] < 2.0, f"{arm}: the ghost's tip is not on the handle: {run['ghost_tip_vs_handle']}"
                    ghost_checked += 1
                if arc > 0:
                    page.shot(SHOTS / f"ring-{axis}-{arm}.png")
            report["rings"][axis] = runs
        assert ghost_checked >= 1, f"{arm}: no turned target had a solution, so the ghost was never compared with the handle"
        report["ghost_compared"] = ghost_checked
        to_current(page)
    finally:
        (OUT / f"rings_{arm}.json").write_text(json.dumps(report, indent=1))
        page.js("document.activeElement && document.activeElement.blur()")
        page.click('[data-tab="kb"]')
        story()
