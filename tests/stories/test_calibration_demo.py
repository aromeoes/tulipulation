"""The calibration step shows what it will do before it starts: this project's own arm (its model, as the planner
draws it) moves its wrist camera over a chessboard on the table, ten pictures are counted, the lens and the camera's
place on the hand are solved, and the round loops (frontend/calibdemo.js). It is shown when the step opens and gone
as soon as the calibration starts or the step closes. Offline: the page's files only.

Rendered on 2026-11-26 in a headless Chromium with the OpenYAM's and the B601's real models (a harness outside the
app): ten different views, the board straight in front of the arm, a round of 20.5 s.
"""

from __future__ import annotations

from pathlib import Path
import re

REPO = Path(__file__).resolve().parents[2]
PAGE = REPO / "frontend"


def test_the_demo_sits_in_the_step_before_its_log_and_loads_between_the_app_and_the_step():
    html = (PAGE / "index.html").read_text()
    step = html[html.index('<div class="scrim" id="calib"'):]
    step = step[: step.index("<!-- leave the project -->")]
    assert '<figure id="calib-demo" class="calib-demo" hidden>' in step
    assert step.index('id="calib-demo"') < step.index('id="calib-log"')
    for part in ('id="calib-demo-count"', 'id="calib-demo-pause"', 'id="calib-demo-say"', "<canvas"):
        assert part in step, part
    scripts = re.findall(r'<script src="([a-z0-9]+\.js)"></script>', html)
    assert scripts.index("app.js") < scripts.index("calibdemo.js") < scripts.index("calibrate.js"), scripts
    assert ".calib-demo{" in html and ".calib-demo-count[data-state=done]{color:var(--ok)}" in html


def test_the_step_shows_it_only_until_the_calibration_starts():
    page = (PAGE / "calibrate.js").read_text()
    opened = page[page.index("  function open(i) {"):]
    opened = opened[: opened.index("\n  }\n")]
    # open() shows the step, then the kit's choice (an OpenYAM's own camera) or the round itself (board)
    boarded = page[page.index("  function board(i) {"):]
    boarded = boarded[: boarded.index("\n  }\n")]
    assert "if (tulip.calibDemo) tulip.calibDemo.show(i);" in boarded
    assert opened.index("$('calib').hidden = false;") < opened.index("board(i);")
    started = page[page.index("  function start(i) {"):]
    assert started.split("\n")[1].strip() == "if (tulip.calibDemo) tulip.calibDemo.hide();   // the demo is shown only before the calibration starts"
    closed = page[page.index("$('calib-no').addEventListener"):]
    closed = closed[: closed.index("\n")]
    assert "tulip.calibDemo.hide()" in closed
    # shown on opening on the real arm too, before the lens step (the OpenYAM's USB camera): hidden at its first
    # shot or the arm's first move
    assert boarded.index("tulip.calibDemo.show(i)") < boarded.index("rpc('calibration', 'lens_status'")
    arm = page[page.index("  function lensArm() {"):]
    assert "tulip.calibDemo.hide()" in arm[: arm.index("rpc('planner', 'door_status')")]
    shown = page[page.index("  function lensShow(v) {"):]
    assert "if (v.shots > 0 && tulip.calibDemo) tulip.calibDemo.hide();" in shown[: shown.index("\n  }\n")]
    # First look on the real arm and Start in simulation both go through start()
    assert "$('calib-go').addEventListener('click', function () { start(+$('calib').dataset.camera); });" in page


def test_the_demo_draws_this_project_s_arm_and_its_camera_s_cone_never_a_drawn_arm():
    demo = (PAGE / "calibdemo.js").read_text()
    assert "C.loadArmData(info.model)" in demo and "C.buildArm(data)" in demo and "C.armOf(C.proj.arm)" in demo
    # the tip and the camera where the planner and DimOS put them
    assert "arm.links[armInfo.tcp.link]" in demo and "tulip.rpc('cameraposes', 'camera_poses')" in demo
    assert "function cone(" in demo and "LineSegments" in demo
    # its own renderer, never the workbench's; it only draws: nothing is sent to the arm
    assert "new T.WebGLRenderer({ canvas: canvas" in demo
    assert not re.search(r"rpc\('(planner|controlcoordinator|calibration|manipulationskills)'", demo)


def test_the_round_is_ten_shots_in_about_twenty_seconds_and_it_rests_on_request():
    demo = (PAGE / "calibdemo.js").read_text()
    consts = dict(re.findall(r"([A-Z_]+) = ([0-9.]+)", demo))
    shots = int(consts["SHOTS"])
    total = float(consts["FIRST_S"]) + (shots - 1) * float(consts["MOVE_S"]) + shots * float(consts["HOLD_S"]) + float(consts["SOLVE_S"]) + float(consts["BACK_S"]) + float(consts["REST_S"])
    assert shots == 10 and 15.0 <= total <= 25.0, total
    # reduced motion: a still frame, nothing hidden; a pause control for a loop longer than 5 s; nothing drawn while hidden
    assert "matchMedia('(prefers-reduced-motion: reduce)')" in demo and "$('calib-demo-pause').hidden = reduced;" in demo
    assert "document.hidden" in demo and "visibilitychange" in demo and "cancelAnimationFrame(raf)" in demo


def test_the_demo_s_words_have_no_dashes():
    html = (PAGE / "index.html").read_text()
    figure = html[html.index('<figure id="calib-demo"'): html.index("</figure>", html.index('<figure id="calib-demo"'))]
    texts = re.findall(r"'([^'\n]*[A-Za-z][^'\n]*)'", (PAGE / "calibdemo.js").read_text()) + [figure]
    for text in texts:
        assert "—" not in text and "–" not in text and " -- " not in text, text
