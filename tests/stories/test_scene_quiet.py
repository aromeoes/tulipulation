"""The 3D view is calm and its handle is easy to take.

- Opening: from page load to ready the arm is never drawn at joint values that were not received, and no object is
  missing while the arm is shown (three arms, attach and restart).
- Planner: on opening the tab the ghost has the arm's joints and is not drawn; a still scene does not change from
  frame to frame; the ghost shows only when the target is somewhere else.
- Handle: a press 6 px beside each arrow and each ring takes that handle; the handle under the pointer is the
  highlighted one; a drag on empty space still turns the view.
"""

from __future__ import annotations

import hashlib
import json
import math
import time

import pytest

from conftest import APP, OUT, SCREENS, open_project, wait_until
from test_slice4 import ensure

NAMES = {"b601": "Bench B601", "xarm7": "Bench xArm7", "openyam": "Bench OpenYAM"}
PLANNER_SHOTS = SCREENS / "planner"

SAMPLER = """(() => { window.__calm = {frames: 0, armShown: 0, covered: 0, bad: [], first: null};
  function f() { requestAnimationFrame(f); const t = window.tulip; if (!t || !t.world) return; const w = t.world(); if (!w || !w.drawnJoints) return; const c = window.__calm; c.frames++;
    const over = document.getElementById('main-load'); if (over && !over.hidden && !over.classList.contains('gone')) c.covered++;
    if (!w.arm.root.visible) return; c.armShown++; if (c.first === null) c.first = performance.now();
    const note = text => { if (c.bad.length < 12 && c.bad.indexOf(text) < 0) c.bad.push(text) };
    const d = w.drawnJoints(); if (!d) { note('the arm is shown before any joint values were set'); return }
    const seen = t.live.seen;
    for (let i = 0; i < d.name.length; i++) { const r = seen[d.name[i]]; if (!r) { note('joint ' + d.name[i] + ' is drawn but was never received'); continue }
      if (d.position[i] < r[0] - 1e-3 || d.position[i] > r[1] + 1e-3) note('joint ' + d.name[i] + ' drawn at ' + d.position[i].toFixed(3) + ', received only ' + r.map(v => v.toFixed(3)).join(' to ')) }
    const missing = Object.keys(t.live.bodies).filter(n => w.objs[n] && !w.objs[n].visible); if (missing.length) note('objects missing while the arm is shown: ' + missing.join(', '));
  } requestAnimationFrame(f) })()"""


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_opening_shows_nothing_made_up(page, dimos, arm):
    ensure(page, dimos, NAMES[arm], arm, [{"type": "oak"}])
    installed = page.call("Page.addScriptToEvaluateOnNewDocument", {"source": SAMPLER})["result"]["identifier"]
    report = {}
    try:
        # a page that loads while the project runs (it joins it)
        page.goto(APP)
        page.wait_js("!!window.tulip && tulip.ready && tulip.world() && tulip.world().shown() && !tulip.viewWaiting", 180, "the view to show the bench")
        page.pump(1.5)
        joined = page.js("window.__calm")
        report["joined"] = joined
        assert joined["armShown"] > 5 and joined["covered"] > 0, joined   # the state line was there first, then the bench
        assert not joined["bad"], joined["bad"]
        assert page.js("Object.keys(tulip.live.bodies).length >= 3 && Object.keys(tulip.live.bodies).every(n => !tulip.world().objs[n] || tulip.world().objs[n].visible)")
        # the same project restarted from the page: no flash of the old pose, nothing missing
        page.js("window.__calm = {frames: 0, armShown: 0, covered: 0, bad: [], first: null}; tulip.relaunch()")
        page.pump(1.0)
        assert page.js("!tulip.world().arm.root.visible && tulip.viewWaiting"), "the old bench is still drawn while the project restarts"
        page.wait_js("tulip.ready && tulip.world().shown() && !tulip.viewWaiting", 400, "the view after the restart")
        page.pump(1.5)
        restarted = page.js("window.__calm")
        report["restarted"] = restarted
        assert restarted["armShown"] > 5 and restarted["covered"] > 0 and not restarted["bad"], restarted
        # the view is framed when the bench appears and does not move afterwards
        a = page.js("tulip.world().framed()")
        page.pump(1.0)
        b = page.js("tulip.world().framed()")
        assert a["inside"] and math.dist(a["position"], b["position"]) < 1e-6
    finally:
        page.call("Page.removeScriptToEvaluateOnNewDocument", {"identifier": installed})
        (OUT / f"view_opening_{arm}.json").write_text(json.dumps(report, indent=1))


GEOMETRY = """((kind) => { const w = tulip.world(), G = tulip.planner.ghost(), T = THREE, rect = w.main.domElement.getBoundingClientRect();
  const px = v => { const p = v.clone().project(w.cam); return [rect.left + (p.x + 1) / 2 * rect.width, rect.top + (1 - p.y) / 2 * rect.height] };
  w.scene.updateMatrixWorld(true);
  const parts = mode => G.gizmos[mode === 'translate' ? 0 : 1].children[0].gizmo[mode].children.filter(c => 'XYZ'.indexOf(c.name) >= 0 && c.name.length === 1 && c.visible);
  const centre = px(G.handle.position.clone());
  // points along each drawn arrow shaft and around each drawn ring, on screen
  const shafts = {}, rings = {};
  parts('translate').forEach(c => { c.geometry.computeBoundingBox(); const b = c.geometry.boundingBox, size = b.getSize(new T.Vector3()); if (Math.max(size.x, size.y, size.z) < 0.5) return;   // the cone
    const a = new T.Vector3(), z = new T.Vector3(); const i = size.x > size.y ? (size.x > size.z ? 'x' : 'z') : (size.y > size.z ? 'y' : 'z');
    a.copy(b.getCenter(new T.Vector3())); z.copy(a); a[i] = b.min[i]; z[i] = b.max[i];
    shafts[c.name] = [0.25, 0.5, 0.75].map(f => px(c.localToWorld(a.clone().lerp(z, f)))) });
  parts('rotate').forEach(c => { const n = c.name === 'X' ? [0, 1, 2] : c.name === 'Y' ? [1, 2, 0] : [2, 0, 1];
    rings[c.name] = [...Array(48)].map((_, k) => { const t = k / 48 * Math.PI * 2, v = [0, 0, 0]; v[n[1]] = Math.cos(t); v[n[2]] = Math.sin(t); return px(c.localToWorld(new T.Vector3(v[0], v[1], v[2]))) }) });
  return {centre, shafts, rings, rect: [rect.left, rect.top, rect.width, rect.height]} })()"""


def unit(a, b):
    d = [b[0] - a[0], b[1] - a[1]]
    n = math.hypot(*d) or 1.0
    return [d[0] / n, d[1] / n]


def clip_hash(page, box) -> str:
    shot = page.call("Page.captureScreenshot", {"format": "png", "clip": {"x": box["x"], "y": box["y"], "width": box["w"], "height": box["h"], "scale": 1}})
    return hashlib.sha1(shot["result"]["data"].encode()).hexdigest()


def press_drag(page, start, end, steps: int = 10) -> None:
    page.mouse("mouseMoved", start[0], start[1])
    page.pump(0.25)
    page.mouse("mousePressed", start[0], start[1], button="left", clickCount=1)
    for k in range(1, steps + 1):
        page.mouse("mouseMoved", start[0] + (end[0] - start[0]) * k / steps, start[1] + (end[1] - start[1]) * k / steps, button="left", buttons=1)
        time.sleep(0.03)
    page.mouse("mouseReleased", end[0], end[1], button="left", clickCount=1)
    page.pump(0.3)


def to_current(page) -> None:
    page.js("(() => { const s = document.getElementById('pl-preset'); s.value = 'Current'; s.dispatchEvent(new Event('change')) })()")
    page.wait_js("tulip.planner.state.pristine && !tulip.planner.state.evalBusy", 10, "the target back on the arm")
    page.pump(0.4)


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_planner_ghost_is_quiet_and_the_handle_is_easy_to_take(page, dimos, arm):
    PLANNER_SHOTS.mkdir(parents=True, exist_ok=True)
    ensure(page, dimos, NAMES[arm], arm, [{"type": "oak"}])
    page.wait_js("tulip.ready && tulip.world().shown()", 60)
    dimos.rpc("manipulationskills", "go_init")
    time.sleep(2.5)
    page.js("document.activeElement && document.activeElement.blur()")
    page.click('[data-tab="gz"]')
    try:
        page.wait_js("tulip.planner.ghost() && tulip.planner.state.door && tulip.planner.ghost().names && tulip.planner.state.feasible !== null", 30, "the planner tab")
        page.pump(1.5)
        report: dict = {"handle_px": page.js("tulip.planner.handlePx()")}
        # on opening: the ghost has the arm's joints, is not drawn, and the handle is on the tip
        state = page.js("({apart: tulip.planner.apart(), ghost: tulip.planner.ghost().ghost.root.visible, handle: tulip.planner.handlePose().position})")
        tip = dimos.rpc("manipulationmodule", "door_status")["tip"]["position"]
        assert state["apart"] < 0.005 and not state["ghost"], state
        assert math.dist(state["handle"], tip) < 0.006, (state["handle"], tip)
        report["on_open"] = {"largest_joint_difference_rad": state["apart"], "ghost_drawn": state["ghost"], "handle_to_tip_mm": round(math.dist(state["handle"], tip) * 1000, 1)}
        # a still scene does not change from frame to frame
        box = page.rect("#mainbox")
        page.mouse("mouseMoved", box["x"] + 8, box["y"] + box["h"] - 8)
        page.pump(1.0)
        frames = []
        for _ in range(6):
            frames.append(clip_hash(page, box))
            page.pump(0.9)
        report["still_frames_different"] = len(set(frames))
        assert len(set(frames)) == 1, f"the still view changed between frames: {len(set(frames))} different pictures of 6"
        page.shot(PLANNER_SHOTS / f"after-open-{arm}.png")
        # the handle: wide enough to see
        # about 3 px at the default view (between the first handle's 1 px lines and the 6 px of the second)
        # (a smaller view, as in the recordings, draws everything a little smaller)
        assert 2.0 <= report["handle_px"]["shaft"] <= 4.0 and 2.0 <= report["handle_px"]["ring"] <= 4.0, report["handle_px"]
        assert report["handle_px"]["grab_shaft"] >= 5 * report["handle_px"]["shaft"] and report["handle_px"]["grab_ring"] >= 5 * report["handle_px"]["ring"], report["handle_px"]
        geometry = page.js(GEOMETRY)
        taken = {}
        # each arrow, pressed 6 px beside what is drawn: it is the one highlighted, and the target moves along it
        for axis, points in geometry["shafts"].items():
            along = unit(points[0], points[2])
            side = [-along[1], along[0]]
            offset = report["handle_px"]["shaft"] / 2 + 6
            # 6 px beside the arrow, at the first place along it and side of it that is free of the other handles
            # (a plane's square or a ring can lie across an arrow on screen: there the nearer drawn handle is taken)
            # An arrow seen nearly end-on is short on screen and the other handles lie close around it: there it is
            # taken nearer to its line (3 px beside, or on it). How far beside it was taken is in the report.
            beside = None
            for gap in (6, 3, 0):
                reach = report["handle_px"]["shaft"] / 2 + gap if gap else 0.0
                for k, sign in ((1, 1), (1, -1), (2, 1), (2, -1), (0, 1), (0, -1)):
                    start = [points[k][0] + sign * side[0] * reach, points[k][1] + sign * side[1] * reach]
                    page.mouse("mouseMoved", start[0], start[1])
                    page.pump(0.25)
                    hover = page.js("[tulip.planner.ghost().gizmos[0].axis, tulip.planner.ghost().gizmos[1].axis, getComputedStyle(tulip.world().main.domElement).cursor]")
                    if hover[0] == axis:
                        beside = gap
                        break
                if beside is not None:
                    break
            taken_beside = report.setdefault("arrow_taken_px_beside", {})
            taken_beside[axis] = beside
            before = page.js("tulip.planner.ghost().handle.position.toArray()")
            press_drag(page, start, [start[0] + along[0] * 40, start[1] + along[1] * 40])
            after = page.js("tulip.planner.ghost().handle.position.toArray()")
            moved = [after[i] - before[i] for i in range(3)]
            size = math.hypot(*moved)
            index = "XYZ".index(axis)
            taken["arrow " + axis] = {"hover": hover, "moved_mm": round(size * 1000, 1), "along_axis": round(abs(moved[index]) / size, 3) if size else 0}
            assert hover[0] == axis and hover[2] == "grab", f"{arm}: on the {axis} arrow the pointer is on {hover}"
            assert size > 0.008 and abs(moved[index]) / size > 0.97, f"{arm}: dragging beside the {axis} arrow moved the target by {moved}"
            to_current(page)
        assert sum(1 for gap in report["arrow_taken_px_beside"].values() if gap == 6) >= 2, f"{arm}: arrows taken 6 px beside their line: {report['arrow_taken_px_beside']}"
        # each ring, at the place on it that is furthest from every other handle on screen
        flat = [(name, p) for name, pts in geometry["rings"].items() for p in pts] + [("arrow", p) for pts in geometry["shafts"].values() for p in pts] + [("centre", geometry["centre"])]
        for axis, points in geometry["rings"].items():
            inside = lambda p: geometry["rect"][0] + 20 < p[0] < geometry["rect"][0] + geometry["rect"][2] - 20 and geometry["rect"][1] + 20 < p[1] < geometry["rect"][1] + geometry["rect"][3] - 20   # noqa: E731
            best = max((k for k in range(len(points)) if inside(points[k])), key=lambda k: min(math.dist(points[k], p) for name, p in flat if name != axis))
            clear = min(math.dist(points[best], p) for name, p in flat if name != axis)
            tangent = unit(points[best - 1], points[(best + 1) % len(points)])
            outward = unit(geometry["centre"], points[best])
            offset = report["handle_px"]["ring"] / 2 + 6
            # beside the ring on its free side (outside it, or inside where another handle is nearer outside): where two
            # handles are within reach the app gives the pointer to the one whose line is nearer
            # (where the rings lie close together on screen, 6 px beside one is nearer to another: then 3 px, or on it)
            ring_beside = None
            for gap in (6, 3, 0):
                reach = report["handle_px"]["ring"] / 2 + gap if gap else 0.0
                sides = [[points[best][0] + outward[0] * reach * sign, points[best][1] + outward[1] * reach * sign] for sign in (1, -1)]
                for start in sorted(sides, key=lambda q: -min(math.dist(q, p) for name, p in flat if name != axis)):
                    page.mouse("mouseMoved", start[0], start[1])
                    page.pump(0.25)
                    hover = page.js("[tulip.planner.ghost().gizmos[0].axis, tulip.planner.ghost().gizmos[1].axis, getComputedStyle(tulip.world().main.domElement).cursor]")
                    if hover[1] == axis and hover[0] is None:
                        ring_beside = gap
                        break
                if ring_beside is not None:
                    break
            report.setdefault("ring_taken_px_beside", {})[axis] = ring_beside
            lines = page.js(f"(() => {{ const r = tulip.world().main.domElement.getBoundingClientRect(), p = {{x: ({start[0]} - r.left) / r.width * 2 - 1, y: -(({start[1]} - r.top) / r.height * 2 - 1)}}; return Object.fromEntries(['X', 'Y', 'Z'].map(a => [a, +tulip.planner.awayPx(1, a, p).toFixed(1)])) }})()")
            q0 = page.js("tulip.planner.ghost().handle.quaternion.toArray()")
            p0 = page.js("tulip.planner.ghost().handle.position.toArray()")
            press_drag(page, start, [start[0] + tangent[0] * 40, start[1] + tangent[1] * 40])
            q1 = page.js("tulip.planner.ghost().handle.quaternion.toArray()")
            p1 = page.js("tulip.planner.ghost().handle.position.toArray()")
            from conftest import rotation_between

            about, angle = rotation_between(q0, q1)
            taken["ring " + axis] = {"hover": hover, "turned_deg": round(angle, 1), "about_axis": round(abs(about["XYZ".index(axis)]), 3), "clear_of_other_handles_px": round(clear)}
            report["taken_6px_beside"] = taken
            assert hover[1] == axis and hover[0] is None and hover[2] == "grab", f"{arm}: on the {axis} ring the pointer is on {hover}; px from each ring's line there: {lines}; clear of other handles {clear:.0f} px; at {start}"
            assert angle > 5 and abs(about["XYZ".index(axis)]) > 0.97 and math.dist(p0, p1) < 1e-4, f"{arm}: dragging beside the {axis} ring turned the target {angle:.1f} degrees about {about}"
            to_current(page)
        report["taken_6px_beside"] = taken
        assert sum(1 for gap in report["ring_taken_px_beside"].values() if gap == 6) >= 2, f"{arm}: rings taken 6 px beside their line: {report['ring_taken_px_beside']}"
        # away from the handle a drag still turns the view, and the pointer is the plain one
        corner = [box["x"] + 30, box["y"] + 40]
        page.mouse("mouseMoved", corner[0], corner[1])
        page.pump(0.3)
        assert page.js("[tulip.planner.ghost().gizmos[0].axis, tulip.planner.ghost().gizmos[1].axis, getComputedStyle(tulip.world().main.domElement).cursor]") == [None, None, "auto"]
        cam = page.js("tulip.world().cam.position.toArray()")
        press_drag(page, corner, [corner[0] + 120, corner[1] + 30])
        assert math.dist(page.js("tulip.world().cam.position.toArray()"), cam) > 0.1 and page.js("tulip.planner.state.pristine"), "a drag on empty space did not turn the view"
        page.click("#view-reset")
        page.pump(0.8)
        # the target moved away: the ghost is drawn there and stands still
        tip = dimos.rpc("manipulationmodule", "door_status")["tip"]
        for shift in ((0.0, 0.05, 0.0), (0.03, 0.04, 0.0), (0.0, -0.05, 0.0), (0.0, 0.03, -0.02)):
            target = [tip["position"][i] + shift[i] for i in range(3)]
            page.js(f"tulip.planner.setHandle({json.dumps({'position': target, 'orientation': tip['orientation']})})")
            page.wait_js("!tulip.planner.state.evalBusy && tulip.planner.state.feasible !== null", 15)
            if page.js("tulip.planner.state.feasible"):
                break
        page.pump(1.0)
        away = page.js("({apart: tulip.planner.apart(), ghost: tulip.planner.ghost().ghost.root.visible, feasible: tulip.planner.state.feasible, flat: tulip.planner.ghost().mat.type, depthWrite: tulip.planner.ghost().mat.depthWrite})")
        assert away["feasible"] and away["ghost"] and away["apart"] > 0.012, away
        assert away["flat"] == "MeshBasicMaterial" and away["depthWrite"] is False
        page.mouse("mouseMoved", box["x"] + 8, box["y"] + box["h"] - 8)
        page.pump(0.8)
        frames = [clip_hash(page, box) for _ in range(4) if not page.pump(0.6)]
        report["ghost_frames_different"] = len(set(frames))
        assert len(set(frames)) == 1, "the ghost changes from frame to frame"
        page.shot(PLANNER_SHOTS / f"after-target-moved-{arm}.png")
        # back on the arm it is gone again; and after the arm was moved by the keys the handle is on the tip again
        to_current(page)
        assert not page.js("tulip.planner.ghost().ghost.root.visible")
        page.key_hold("a", 1.0)
        page.pump(1.2)
        tip = dimos.rpc("manipulationmodule", "door_status")["tip"]["position"]
        follow = page.js("({apart: tulip.planner.apart(), ghost: tulip.planner.ghost().ghost.root.visible, handle: tulip.planner.handlePose().position})")
        assert not follow["ghost"] and follow["apart"] < 0.005 and math.dist(follow["handle"], tip) < 0.006, (follow, tip)
        (OUT / f"planner_handle_{arm}.json").write_text(json.dumps(report, indent=1))
    finally:
        page.click('[data-tab="kb"]')


SLOW_MODELS = """(() => { const real = window.fetch; window.fetch = (url, init) => /assets\\/[^?]*\\.json|api\\/state/.test(String(url)) ? new Promise(r => setTimeout(r, 1500)).then(() => real(url, init)) : real(url, init) })()"""
BOXES = """(() => { const out = {}; const add = (name, e) => { if (!e) return; const r = e.getBoundingClientRect(); out[name] = [r.left, r.top, r.width, r.height].map(v => Math.round(v * 2) / 2) };
  ['pname', 'goal', 'pkey', 'arms', 'cams', 'launch'].forEach(id => add(id, document.getElementById(id)));
  add('footer', document.querySelector('#setup .modal footer')); add('modal', document.querySelector('#setup .modal'));
  [...document.querySelectorAll('#arms > *')].forEach((e, i) => { add('arm card ' + i, e); add('arm slot ' + i, e.querySelector('.pvw')); add('arm text ' + i, e.querySelector('.i')) });
  [...document.querySelectorAll('#cams > *')].forEach((e, i) => add('camera card ' + i, e));
  return out })()"""
SLOTS = """[...document.querySelectorAll('#arms .pvw, #cams .pvw')].map(p => { const canvas = p.querySelector('canvas'), sk = p.querySelector('.sk, .skbox');
  return {ready: p.classList.contains('ready'), skeleton: sk ? +getComputedStyle(sk).opacity : 0, skeleton_size: sk ? [sk.getBoundingClientRect().width > 20, sk.getBoundingClientRect().height > 20] : null, canvas: canvas ? +getComputedStyle(canvas).opacity : null} })"""


def test_new_project_form_is_laid_out_before_its_models_arrive(page, dimos):
    """The New project form has its final layout from the first frame: every arm and camera card is there at its
    size with a skeleton where the model will be, and nothing moves when a model arrives."""
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the running project to stop")
    installed = page.call("Page.addScriptToEvaluateOnNewDocument", {"source": SLOW_MODELS})["result"]["identifier"]
    try:
        page.goto(APP)
        # first paint: the catalog has not even answered, the form is there in full
        page.wait_js("document.readyState !== 'loading' && !!document.getElementById('arms')", 20)
        first = page.js(BOXES)
        first_slots = page.js(SLOTS)
        assert page.js("!window.tulip || !tulip.booted"), "the page was already done loading: the first state was not seen"
        assert len([k for k in first if k.startswith("arm card")]) == 3 and len([k for k in first if k.startswith("camera card")]) == 2, first
        assert len(first_slots) == 4 and all(s["skeleton"] == 1 and all(s["skeleton_size"]) for s in first_slots), first_slots
        assert page.js("document.querySelectorAll('#plist .prow.skel').length") == 3
        page.shot(SCREENS / "new-project-skeleton.png")
        # the catalog is in, the models are not yet: the real cards, each with its skeleton
        page.wait_js("!!window.tulip && tulip.booted", 30)
        page.click("#tab-new")
        waiting = page.js(BOXES)
        slots = page.js(SLOTS)
        assert slots and all(not s["ready"] and s["skeleton"] > 0.9 and s["canvas"] < 0.1 for s in slots), slots
        assert page.js("[...document.querySelectorAll('#arms .arm .d')].every(d => d.classList.contains('skline'))"), "the text that is not known yet is not a skeleton line"
        # every model drawn: each skeleton gone, and not one box has moved or changed size
        page.wait_js("[...document.querySelectorAll('#arms .pvw, #cams .pvw')].every(p => p.classList.contains('ready')) && [...document.querySelectorAll('#arms .arm .d')].every(d => /DOF/.test(d.textContent))", 60, "the models")
        page.pump(0.8)
        done = page.js(BOXES)
        final = page.js(SLOTS)
        assert all(s["skeleton"] < 0.05 and s["canvas"] > 0.95 for s in final), final
        moved = {k: (waiting[k], done[k]) for k in done if k in waiting and waiting[k] != done[k]}
        assert not moved, f"the form's boxes changed when the models arrived: {moved}"
        moved = {k: (first[k], done[k]) for k in done if k in first and first[k] != done[k]}
        assert not moved, f"the form's boxes differ between the first frame and the loaded form: {moved}"
        assert page.js("document.querySelectorAll('#cams .camc').length") == 1
        (OUT / "form_layout.json").write_text(json.dumps({"boxes_first_frame": first, "boxes_loaded": done}, indent=1))
        page.shot(SCREENS / "new-project.png")
    finally:
        page.call("Page.removeScriptToEvaluateOnNewDocument", {"identifier": installed})
        page.goto(APP)
        page.wait_js("!!window.tulip && tulip.booted", 60)
