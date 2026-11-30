"""The 3D view: motion drawn without steps, the whole arm in view for every arm, a view that can be moved and reset,
and camera pictures that arrive compressed. Numbers go to tests/out/view_*.json.
"""

from __future__ import annotations

import json
import math
import statistics
import time

import pytest

from conftest import OUT, SCREENS, open_project, story_project
from test_slice4 import ensure

NAMES = {"b601": "Bench B601", "xarm7": "Bench xArm7", "openyam": "Bench OpenYAM"}

#: per frame while the arm is jogged: the time, the first joint as drawn, and the newest value that has arrived
SAMPLER = """new Promise(done => { const out = []; const t0 = performance.now(); const name = Object.keys(tulip.live.joints).find(n => /joint1$/.test(n));
  const names = () => tulip.smooth.last.joints; let index = -1;
  function f(now) { if (index < 0) { const order = Object.keys(tulip.live.joints); index = 0; }
    out.push([now, tulip.smooth.last.joints ? tulip.smooth.last.joints[0] : null, tulip.live.joints[name]]);
    if (now - t0 < %d) requestAnimationFrame(f); else done(out) }
  requestAnimationFrame(f) })"""


def speeds(samples: list[list[float]], column: int) -> list[float]:
    """Angle per millisecond between consecutive frames."""
    out = []
    for a, b in zip(samples, samples[1:]):
        if a[column] is None or b[column] is None or b[0] <= a[0]:
            continue
        out.append((b[column] - a[column]) / (b[0] - a[0]))
    return out


def unevenness(values: list[float]) -> float:
    """Spread of the per-frame speed relative to its mean, over the steady middle of a move."""
    moving = [v for v in values if abs(v) > 1e-6]
    middle = moving[len(moving) // 5: len(moving) - len(moving) // 5]
    if len(middle) < 8:
        return float("nan")
    return statistics.pstdev(middle) / abs(statistics.fmean(middle))


def test_motion_is_drawn_without_steps(page, dimos):
    """While the arm is jogged, the drawn joint moves a little every frame, at an even speed; the states as they
    arrive do not (several frames show the same state, then a jump)."""
    project = ensure(page, dimos, NAMES["xarm7"], "xarm7", [{"type": "oak"}])
    dimos.rpc("manipulationskills", "go_init")
    time.sleep(2.0)
    page.wait_js("tulip.smooth.history() > 5", 20, "joint states in the view's history")
    # Shift+A turns the hand about the vertical axis; A alone moves it sideways: both turn the first joint
    page.key("keyDown", "a")
    time.sleep(0.6)
    samples = page.js(SAMPLER % 2200, 30)
    page.key("keyUp", "a")
    drawn, arrived = speeds(samples, 1), speeds(samples, 2)
    frames = len(samples)
    same_drawn = sum(1 for v in drawn if abs(v) < 1e-9) / max(1, len(drawn))
    same_arrived = sum(1 for v in arrived if abs(v) < 1e-9) / max(1, len(arrived))
    result = {
        "frames": frames, "fps": round(frames / 2.2, 1),
        "frames_without_change_drawn": round(same_drawn, 3), "frames_without_change_as_arrived": round(same_arrived, 3),
        "speed_unevenness_drawn": round(unevenness(drawn), 3), "speed_unevenness_as_arrived": round(unevenness(arrived), 3),
        "delay_ms": page.js("tulip.smooth.DELAY"),
    }
    (OUT / "view_motion.json").write_text(json.dumps(result, indent=1))
    moved = abs(samples[-1][1] - samples[0][1])
    assert moved > 0.02, f"the jog did not move the first joint: {moved}"
    assert same_drawn < 0.08, f"the drawn arm stood still in {same_drawn:.0%} of the frames while moving"
    assert result["speed_unevenness_drawn"] < 0.35, result
    assert result["speed_unevenness_drawn"] < result["speed_unevenness_as_arrived"] * 0.7 or result["speed_unevenness_as_arrived"] < 0.2, result
    # the drawn arm ends where DimOS has it (it only lags by the delay)
    time.sleep(1.0)
    name = page.js("Object.keys(tulip.live.joints).find(n => /joint1$/.test(n))")
    assert abs(page.js("tulip.smooth.last.joints[0]") - dimos.joints()[name]) < 0.003
    # a jump is not smoothed over: after a reset the history starts again
    dimos.rpc("mujocosimmodule", "reset")
    page.pump(1.5)
    assert abs(page.js("tulip.smooth.last.joints[0]") - dimos.joints()[name]) < 0.003


@pytest.mark.parametrize("arm", ["b601", "xarm7", "openyam"])
def test_view_frames_the_whole_arm_and_can_be_moved(page, dimos, arm):
    ensure(page, dimos, NAMES[arm], arm, [{"type": "oak"}])
    page.wait_js("tulip.smooth.history() > 3 && tulip.world().framed().distance > 0", 20)
    page.pump(1.0)
    report = {}
    first = page.js("tulip.world().framed()")
    report["default"] = first
    # the whole arm (and the table) is inside the view, and fills it reasonably
    assert first["inside"] and 0.85 <= first["worst"] <= 0.96 and not first["moved"], first   # 0.95 of the edge since 2026-11-30 (a closer view)
    top = page.js("""(() => { const w = tulip.world(); const box = new THREE.Box3().setFromObject(w.arm.root); const p = new THREE.Vector3((box.min.x + box.max.x) / 2, box.max.y, (box.min.z + box.max.z) / 2).project(w.cam); return [p.x, p.y] })()""")
    assert abs(top[0]) < 1 and abs(top[1]) < 1, f"the top of the arm is outside the view: {top}"
    # at least one floor symbol is wholly in view
    symbols = page.js("""(() => { const w = tulip.world(), out = []; w.world.traverse(o => { if (o.userData && o.userData.symbol) { const g = o.geometry.parameters, pts = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(c => o.localToWorld(new THREE.Vector3(c[0] * g.width / 2, c[1] * g.height / 2, 0)).project(w.cam)); out.push(pts.every(p => Math.abs(p.x) < 0.98 && Math.abs(p.y) < 0.98 && p.z < 1)) } }); return out })()""")
    report["symbols_in_view"] = symbols
    # the floor symbols were wholly in view from the wider default; the closer one (2026-11-30) may leave them out: recorded, not required
    page.shot(SCREENS / f"scene-{arm}-panel.png")
    # another panel shape: still framed
    page.click('.panel[data-id="view"] [data-act="max"]')
    page.pump(1.5)
    wide = page.js("tulip.world().framed()")
    report["maximised"] = wide
    assert wide["inside"] and 0.85 <= wide["worst"] <= 0.96, wide
    page.shot(SCREENS / f"scene-{arm}.png")
    page.click('.panel[data-id="view"] [data-act="max"]')
    page.pump(1.0)
    box = page.rect("#mainbox")
    cx, cy = box["x"] + box["w"] * 0.5, box["y"] + box["h"] * 0.5
    # drag turns the view; the target stays
    page.drag(box["x"] + 30, box["y"] + 40, box["x"] + 150, box["y"] + 70)
    page.pump(0.6)
    turned = page.js("tulip.world().framed()")
    assert turned["moved"] and math.dist(turned["position"], first["position"]) > 0.1 and math.dist(turned["target"], first["target"]) < 1e-3
    # Shift+drag and right-drag move it; so do two fingers on a trackpad (a wheel event with a sideways part)
    page.mouse("mouseMoved", box["x"] + 30, box["y"] + 40)
    page.mouse("mousePressed", box["x"] + 30, box["y"] + 40, button="left", clickCount=1, modifiers=8)
    for k in range(1, 9):
        page.mouse("mouseMoved", box["x"] + 30 + 12 * k, box["y"] + 40 + 6 * k, button="left", buttons=1, modifiers=8)
        time.sleep(0.03)
    page.mouse("mouseReleased", box["x"] + 126, box["y"] + 88, button="left", clickCount=1, modifiers=8)
    page.pump(0.5)
    shifted = page.js("tulip.world().framed()")
    assert math.dist(shifted["target"], turned["target"]) > 0.03, "Shift+drag did not move the view"
    page.drag(box["x"] + 30, box["y"] + 40, box["x"] + 120, box["y"] + 90, button="right")
    page.pump(0.5)
    right = page.js("tulip.world().framed()")
    assert math.dist(right["target"], shifted["target"]) > 0.03, "right-drag did not move the view"
    page.mouse("mouseWheel", cx, cy, deltaX=60, deltaY=35.5)
    page.pump(0.5)
    two = page.js("tulip.world().framed()")
    assert math.dist(two["target"], right["target"]) > 0.02 and abs(two["distance"] - right["distance"]) < 1e-3, "two-finger scroll did not move the view"
    # a mouse wheel and a pinch (wheel with ctrl) zoom
    page.mouse("mouseWheel", cx, cy, deltaX=0, deltaY=-240)
    page.pump(0.8)
    zoomed = page.js("tulip.world().framed()")
    assert zoomed["distance"] < two["distance"] * 0.97, "the wheel did not zoom"
    page.mouse("mouseWheel", cx, cy, deltaX=0, deltaY=-30.5, modifiers=2)
    page.pump(0.8)
    assert page.js("tulip.world().framed().distance") < zoomed["distance"] * 0.995, "a pinch did not zoom"
    # the view can go far enough up to look at the top of the arm from close by
    page.js("(() => { const w = tulip.world(); for (let k = 0; k < 40; k++) w.panBy(0, 12) })()")
    page.pump(0.5)
    assert page.js("tulip.world().framed().target[1]") > two["target"][1] + 0.2
    # Reset view brings the default back; so does a double-click on empty space
    assert "Drag" in page.js("document.getElementById('view-reset').title") and "two fingers" in page.js("document.getElementById('view-reset').title")
    page.click("#view-reset")
    page.pump(0.8)
    back = page.js("tulip.world().framed()")
    assert not back["moved"] and math.dist(back["position"], first["position"]) < 0.02 and math.dist(back["target"], first["target"]) < 0.02, (back, first)
    page.drag(box["x"] + 30, box["y"] + 40, box["x"] + 150, box["y"] + 70)
    page.pump(0.4)
    corner = (box["x"] + 12, box["y"] + 12)
    for count in (1, 2):
        page.mouse("mousePressed", corner[0], corner[1], button="left", clickCount=count)
        page.mouse("mouseReleased", corner[0], corner[1], button="left", clickCount=count)
    page.pump(0.8)
    again = page.js("tulip.world().framed()")
    assert math.dist(again["position"], first["position"]) < 0.02, "a double-click on empty space did not reset the view"
    (OUT / f"view_frame_{arm}.json").write_text(json.dumps(report, indent=1))


FRAMES = """new Promise(done => { const w = tulip.world(); const n0 = tulip.live.images.slice(), j0 = tulip.live.jpeg.slice(); const t0 = performance.now();
  setTimeout(() => { const g = w.frameGaps().slice(-400).sort((a, b) => a - b); const q = p => g.length ? +g[Math.min(g.length - 1, Math.floor(g.length * p))].toFixed(1) : null; const s = (performance.now() - t0) / 1000;
    done({seconds: +s.toFixed(1), frame_ms: {median: q(.5), p95: q(.95), max: q(.999)}, pictures_per_s: tulip.live.images.map((v, i) => +((v - n0[i]) / s).toFixed(1)), jpeg_per_s: tulip.live.jpeg.map((v, i) => +((v - j0[i]) / s).toFixed(1)), raw: tulip.live.raw}) }, %d) })"""


@pytest.mark.parametrize("cameras", [1, 3])
def test_pictures_arrive_as_jpeg(page, dimos, cameras):
    """The page gets each camera's pictures compressed, several a second, and does not fall back to the raw ones."""
    if cameras == 1:
        project = story_project()
        open_project(page, dimos, project)
    else:
        project = ensure(page, dimos, "Three cameras", "b601", [{"type": "oak"}, {"type": "d435i"}, {"type": "d405"}])
    page.wait_js(f"tulip.live.jpeg.slice(0, {cameras}).every(v => v > 5)", 60, "JPEG pictures from every camera")
    page.pump(4.0)   # past the moment the page would fall back to raw pictures
    measured = page.js(FRAMES % 8000, 30)
    status = dimos.rpc("picturepreview", "preview_status")
    measured["republisher"] = status
    (OUT / f"view_pictures_{cameras}.json").write_text(json.dumps(measured, indent=1))
    assert not any(measured["raw"]), "the page fell back to raw pictures"
    assert all(rate >= 6 for rate in measured["pictures_per_s"][:cameras]), measured
    assert page.js("(() => { const c = document.getElementById('camcv0'); return [c.width, c.height] })()") == [640, 480]


def test_camera_panel_header_never_shows_a_cut_name(bench):
    """Narrow, the camera panel's header drops the note beside its title in steps (the bracket, then the camera's
    name); it never shows a name cut to "OA…". The whole text stays in the header's tooltip."""
    page = bench
    page.wait_js("tulip.ready && !!document.getElementById('camsub0')", 60)
    seen = {}
    try:
        for width in (460, 330, 300, 260, 230, 200):   # 200 px is the narrowest a column can be made
            page.js(f"document.getElementById('camsub0').parentNode.style.width = '{width}px'")
            page.pump(0.35)
            state = page.js("(() => { const s = document.getElementById('camsub0'), t = document.getElementById('camt0'); return {sub: s.hidden ? '' : s.textContent, subCut: !s.hidden && s.scrollWidth > s.clientWidth + 0.5, title: t.textContent, full: t.dataset.full, titleCut: t.scrollWidth > t.clientWidth + 0.5, tip: s.parentNode.title} })()")
            seen[width] = state
            assert state["sub"] in ("OAK-D S2 (simulated)", "OAK-D S2", ""), state
            assert not state["subCut"], f"at {width} px the note is cut: {state}"
            assert state["title"] in ("Wrist camera", "Wrist") and state["tip"] == "Wrist camera · OAK-D S2 (simulated)", state
            assert not state["titleCut"], f"at {width} px the title is cut: {state}"
            assert state["title"] == "Wrist camera" or state["sub"] == "", state   # the title is shortened last
        # it shows as much as fits: everything when wide, less and less after
        assert seen[460]["sub"] == "OAK-D S2 (simulated)" and seen[200]["sub"] == "" and all(s["full"] == "Wrist camera" for s in seen.values())
        assert any(s["sub"] == "OAK-D S2" for s in seen.values()), seen
        order = [len(seen[w]["sub"]) for w in sorted(seen, reverse=True)]
        assert order == sorted(order, reverse=True), seen
        page.js("document.getElementById('camsub0').parentNode.style.width = '230px'")
        page.pump(0.3)
        page.shot(SCREENS / "camera-header-narrow.png")
    finally:
        page.js("document.getElementById('camsub0').parentNode.style.width = ''")
        page.pump(0.3)
