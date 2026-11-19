"""S3: one project, two modes. Opening a project whose arm is plugged in asks "Simulation" or "Real hardware";
real hardware needs a held confirmation that says what will happen; every launch shows in an overlay over the
workbench. The real variant itself (DimOS's stock connection in place of the simulator) is run here on DimOS's
MOCK connection only: these checks never connect to an arm and never hold the confirmation to its end.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import time

import pytest

from conftest import APP, OUT, SCREENS, api, call, in_simulation, point, serial_ports_held, story, story_project, wait_until

SHOTS = SCREENS / "real"


def b601_plugged_in() -> bool:
    return any(a["id"] == "b601" and a.get("found") for a in api("GET", "state")["arms"])


def test_a_real_launch_needs_this_launchs_own_confirmation():
    """Offline: the blueprint is the real variant only for a confirmation stamped moments ago; anything older, and
    every project file without one, builds the simulated bench. Nothing is started and no port is opened."""
    os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-real-check-"))
    from tulipulation import generator

    now = time.time()
    assert generator.real_request({}) is None and generator.real_request({"real": True}) is None
    assert generator.real_request({"real": {"connection": "b601_dm", "can_port": "/dev/ttyACM0", "confirmed_at": now - generator.REAL_WINDOW_S - 5}}) is None
    assert generator.real_request({"real": {"connection": "b601_dm", "can_port": "can0", "confirmed_at": now}}) is None      # not a serial bridge
    assert generator.real_request({"real": {"connection": "other", "can_port": "/dev/ttyACM0", "confirmed_at": now}}) is None
    assert generator.real_request({"real": {"connection": "mock", "confirmed_at": now}})["connection"] == "mock"
    # the real variant's tasks, as built (objects only): the jog's joint speed bound is DimOS's parameter at 2.0,
    # and the trajectory and gripper tasks are untouched
    from dimos.robot.manipulators.damiao import damiao_blueprint

    seen: dict = {}
    stock = damiao_blueprint.DamiaoTwistCoordinator.blueprint

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return stock(*args, **kwargs)

    damiao_blueprint.DamiaoTwistCoordinator.blueprint = spy
    try:
        generator.build_real({"arm": "b601"}, {"connection": "mock"})
    finally:
        damiao_blueprint.DamiaoTwistCoordinator.blueprint = stock
    tasks = {t.type: t for t in seen["tasks"]}
    assert tasks["eef_twist"].params["max_joint_velocity_rad_s"] == 2.0
    assert "max_joint_velocity_rad_s" not in (tasks["trajectory"].params or {}) and "max_joint_velocity_rad_s" not in (tasks["gripper"].params or {})
    # the real model has the manufacturer's velocity limits, the simulated one DimOS's override
    from tulipulation import arms

    real = {j.name: j.velocity for j in arms.spec("b601", real=True).model.model.load().joints}
    simulated = {j.name: j.velocity for j in arms.spec("b601").model.model.load().joints}
    assert [real[f"arm/joint{i}"] for i in range(1, 7)] == [50.0, 50.0, 50.0, 200.0, 200.0, 200.0]
    assert [simulated[f"arm/joint{i}"] for i in range(1, 7)] == [0.2, 0.2, 0.2, 0.8, 0.8, 0.8]


def test_S3_opening_asks_where_to_run_and_every_launch_shows_over_the_workbench(page, dimos):
    SHOTS.mkdir(parents=True, exist_ok=True)
    if not b601_plugged_in():
        pytest.skip("no B601 bridge is plugged in: the choice is only offered when the arm is detected")
    project = next(p for p in api("GET", "projects")["projects"] if p["name"] == "Bench B601")
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    story("S3")
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden && !tulip.launching", 120, "the project dialog")
    page.click("#tab-open")
    page.wait_js(f"!!document.querySelector('[data-project=\"{project['id']}\"]')", 20)
    page.click(f'[data-project="{project["id"]}"]')
    page.wait_js("!document.getElementById('modeask').hidden", 5, "the choice of mode")
    choice = page.js("({h: document.getElementById('modeask-h').textContent, options: [...document.querySelectorAll('.modes .mode b')].map(b => b.textContent), real: document.getElementById('mode-real-say').textContent})")
    assert choice["h"] == f"Open {project['name']}" and sorted(choice["options"]) == ["Real hardware", "Simulation"] and "Seeed B601-DM" in choice["real"], choice
    page.shot(SHOTS / "open-choice.png")
    point(page, "#modeask .modal", 3.5, "simulation or real hardware")
    # real hardware: a confirmation that says what will happen; nothing connects unless the button is HELD
    page.click("#mode-real")
    page.wait_js("!document.getElementById('sheet').hidden", 5, "the confirmation")
    said = page.js("document.querySelector('#sheet .body').textContent")
    for words in ("folded", "24 V", "calibrates the gripper", "no torque", "E-STOP", "no brakes", "drops"):
        assert words in said, f"the confirmation does not say {words!r}: {said}"
    page.shot(SHOTS / "real-confirmation.png")
    point(page, "#sheet .modal", 4.0, "what happens on connect, before anything connects")
    stamp_before = (api("GET", "active") or {}).get("real")
    hold = page.rect("#hold")
    page.mouse("mouseMoved", hold["x"] + hold["w"] / 2, hold["y"] + hold["h"] / 2)
    page.mouse("mousePressed", hold["x"] + hold["w"] / 2, hold["y"] + hold["h"] / 2, button="left", clickCount=1)
    page.pump(0.5)   # a third of the hold, never the whole of it: this check does not connect to an arm
    filled = page.js("parseFloat(document.getElementById('hold-fill').style.width)")
    page.mouse("mouseReleased", hold["x"] + hold["w"] / 2, hold["y"] + hold["h"] / 2, button="left", clickCount=1)
    page.pump(0.6)
    assert 10 < filled < 70, filled
    assert page.js("!document.getElementById('sheet').hidden && parseFloat(document.getElementById('hold-fill').style.width || '0') === 0"), "a short press did not reset"
    assert (api("GET", "active") or {}).get("real") == stamp_before and not dimos.active().get("running") and page.js("document.getElementById('lov').hidden"), "a short press started something"
    page.click("#stay")
    page.wait_js("document.getElementById('sheet').hidden && !document.getElementById('setup').hidden", 5, "back at the projects")
    # simulation: the launch shows at once, over the workbench, and clears by itself
    page.click(f'[data-project="{project["id"]}"]')
    page.wait_js("!document.getElementById('modeask').hidden", 5)
    t0 = time.time()
    page.click("#mode-sim")
    page.wait_js("!document.getElementById('lov').hidden", 1.5, "the launch overlay")
    first = page.js("({after_s: 0, h: document.getElementById('lov-h').textContent, mode: document.getElementById('lov-mode').textContent, setup: !document.getElementById('setup').hidden, st: document.getElementById('prog-st').textContent})")
    first["after_s"] = round(time.time() - t0, 2)
    assert first["h"] == f"Starting {project['name']}" and first["mode"] == "simulation" and not first["setup"] and first["st"], first
    samples = []
    while time.time() - t0 < 300 and not page.js("tulip.ready && document.getElementById('lov').hidden"):
        samples.append(page.js("({setup: !document.getElementById('setup').hidden, lines: document.querySelectorAll('#logt div').length, t: document.getElementById('prog-t').textContent, st: document.getElementById('prog-st').textContent})"))
        if len(samples) == 12:
            page.shot(SHOTS / "launch-overlay.png")
            point(page, "#lov .modal", 3.0, "the launch's own output, over the workbench")
        page.pump(0.4)
    assert page.js("tulip.ready && document.getElementById('lov').hidden && document.getElementById('setup').hidden"), "the overlay did not clear"
    assert samples and not any(s["setup"] for s in samples), "the project list came back during the launch"
    assert max(s["lines"] for s in samples) >= 3 and len({s["st"] for s in samples}) >= 3 and samples[-1]["t"].endswith(" s"), samples[-3:]
    assert api("GET", f"projects/{project['id']}")["last_mode"] == "sim"
    # a relaunch (here: project settings applied) is shown the same way; the project list never comes back
    page.click("#pset-btn")
    page.wait_js("!document.getElementById('pset').hidden", 10)
    page.click('#pset-seeing .words .chip button[aria-label="Remove black box"]')
    page.click("#pset-yes")
    page.wait_js("!document.getElementById('lov').hidden", 3, "the overlay on a relaunch")
    seen_setup = False
    t0 = time.time()
    while time.time() - t0 < 300 and not page.js("tulip.ready && document.getElementById('lov').hidden"):
        seen_setup = seen_setup or page.js("!document.getElementById('setup').hidden")
        page.pump(0.4)
    assert page.js("tulip.ready") and not seen_setup, "the project list showed during the relaunch"
    api("PUT", f"projects/{project['id']}", {"perception": {"prompts": ["blue cube", "brown box", "red can", "black box"]}})
    (OUT / "S3_open.json").write_text(json.dumps({"choice": choice, "first": first, "samples": len(samples)}, indent=1))
    story()


def test_S3_real_variant_runs_on_the_mock_connection(page, dimos):
    """The real variant, with DimOS's MockJointConnection in place of the arm (what DimOS's own blueprints compose
    under --simulation): the same coordinator, tasks, planner and page as on the real arm. No bus is opened."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    project = story_project()
    answer = api("POST", f"projects/{project['id']}/activate", {"real": "mock"})
    assert answer["real"] == {"connection": "mock", "can_port": None, "camera": None}, answer["real"]
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    call("POST", "apps/@launcher/launch", {"blueprint": answer["blueprint"], "config": answer["config"]})
    wait_until(lambda: dimos.active().get("running") and (dimos.active().get("launch") or {}).get("phase") in (None, "running"), 240, "the real variant on the mock connection")
    try:
        classes = {m["id"]: m["class"] for m in dimos.active_modules()}
        assert classes["controlcoordinator"] == "DamiaoTwistCoordinator" and classes["mockjointconnection"] == "MockJointConnection", classes
        assert classes["manipulationmodule"] == "PlannerDoor" and "mujocosimmodule" not in classes and "primer" not in classes, classes
        assert serial_ports_held() == []
        story("S3")
        page.goto(APP)
        page.wait_js("!!window.tulip && tulip.ready && tulip.world() && tulip.world().shown()", 120, "the arm")
        page.pump(1.5)
        shown = page.js("({real: tulip.real, mode: document.getElementById('app').dataset.mode, what: document.getElementById('band-what').textContent, say: document.getElementById('band-say').textContent, toSim: !document.getElementById('to-sim').hidden, toReal: !document.getElementById('to-real').hidden, panels: [...document.querySelectorAll('#dock .panel')].map(p => p.dataset.id), objects: Object.keys(tulip.world().objs).filter(k => tulip.world().objs[k].visible), speeds: null})")
        assert shown["real"] == "mock" and shown["mode"] == "real" and shown["what"] == "REAL" and "no arm is driven" in shown["say"], shown
        assert shown["toSim"] and not shown["toReal"] and "cam0" not in shown["panels"] and shown["objects"] == [], shown
        page.shot(SHOTS / "real-mode-mock.png")
        point(page, "#band", 3.0, "REAL: here on DimOS's mock connection")
        # jog through DimOS's twist task; E-STOP stops a held key; Clear; gripper
        page.js("document.activeElement && document.activeElement.blur()")
        page.click('[data-tab="kb"]')
        page.click("#mainbox")
        j0 = dimos.joints()
        page.key_hold("q", 1.5)
        page.pump(0.6)
        j1 = dimos.joints()
        moved = max(abs(j1[k] - j0[k]) for k in j0)
        assert moved > 0.05, f"the jog moved the joints by {moved:.3f} rad"
        page.click("#stop")
        page.wait_js("tulip.state().estop", 5)
        assert dimos.hold().get("estopped") and page.js("document.getElementById('band-mode').textContent") == "REAL"
        page.key_hold("q", 1.0)
        page.pump(0.5)
        j2 = dimos.joints()
        assert max(abs(j2[k] - j1[k]) for k in j1) < 1e-4, "a held key moved the arm under E-STOP"
        dimos.clear_estop()
        page.wait_js("!tulip.state().estop", 10)
        page.click("#mainbox")
        page.key("keyDown", "[")
        page.key("keyUp", "[")
        page.pump(1.5)
        opened = dimos.joints()["arm/finger_left"]
        page.key("keyDown", "]")
        page.key("keyUp", "]")
        page.pump(1.5)
        assert opened > 0.03 and dimos.joints()["arm/finger_left"] < 0.005, (opened, dimos.joints()["arm/finger_left"])
        # the planner and Home, through DimOS's ManipulationModule
        page.click('[data-tab="gz"]')
        page.wait_js("tulip.planner.ghost() && tulip.planner.state.door && tulip.planner.state.feasible !== null", 30, "the planner tab")
        tip = dimos.rpc("manipulationmodule", "door_status")["tip"]
        target = None
        for offset in ((0.0, 0.05, 0.05), (0.0, 0.0, 0.06), (0.03, 0.03, 0.03), (0.0, -0.05, 0.05)):
            candidate = [tip["position"][i] + offset[i] for i in range(3)]
            if dimos.rpc("manipulationmodule", "door_evaluate_pose", {"position": candidate, "orientation": tip["orientation"]})["feasible"]:
                target = candidate
                break
        assert target is not None
        page.js(f"tulip.planner.setHandle({json.dumps({'position': target, 'orientation': tip['orientation']})})")
        page.wait_js("!tulip.planner.state.evalBusy && document.getElementById('pl-feas').textContent === 'feasible'", 15)
        page.click("#pl-plan")
        page.wait_js("tulip.planner.state.status !== 'Planning'", 30)
        assert page.js("tulip.planner.state.status") == "Planned"
        page.click("#pl-exec")
        wait_until(lambda: dimos.rpc("manipulationmodule", "door_status")["state"] not in ("EXECUTING", "PLANNING") and math.dist(dimos.rpc("manipulationmodule", "door_status")["tip"]["position"], target) < 0.01, 40, "the planned move")
        page.click('[data-tab="kb"]')
        page.click("#home")
        time.sleep(1.0)
        wait_until(lambda: dimos.rpc("manipulationmodule", "door_status")["state"] not in ("EXECUTING", "PLANNING"), 60, "Home")
        home = dimos.joints()
        assert max(abs(home[f"arm/joint{i}"]) for i in range(1, 7)) < 0.01 and home["arm/finger_left"] > 0.03, home   # DimOS's home for this arm: folded, gripper open
        # an episode recorded here is tagged, and carries the commands sent to the connection
        page.click("#rec")
        page.pump(1.0)
        page.click("#mainbox")
        page.key_hold("q", 1.2)
        page.pump(0.8)
        page.click("#rec-finish")
        page.wait_js("!document.getElementById('save').hidden", 30, "the save dialog")
        page.pump(1.0)
        streams = {r[0]: int(r[3]) for r in page.js("[...document.querySelectorAll('#sv-streams tr')].map(r => [...r.children].map(c => c.textContent))") if r and len(r) > 3 and r[3].isdigit()}
        assert streams.get("arm_position_command", 0) > 50 and streams.get("coordinator_joint_state", 0) > 50 and streams.get("ee_twist_command", 0) > 10, streams
        page.click("#save-yes")
        page.pump(3.0)
        last = api("GET", f"projects/{project['id']}/episodes")
        last = (last.get("episodes") if isinstance(last, dict) else last)[-1]
        assert last["mode"] == "mock" and "no joint commands (the arm was not moved)" not in last["warnings"], last
        assert page.js("document.querySelector('#rlist .rrow .meta').textContent").startswith("mock · ")
        # going back says what stops; a mock run may be restarted by the app, a real one may not
        page.click("#to-sim")
        page.wait_js("!document.getElementById('leave').hidden", 5)
        assert page.js("document.getElementById('leave-h').textContent") == "Back to simulation?"
        page.click("#leave-no")
        (OUT / "S3_mock.json").write_text(json.dumps({"shown": shown, "jog_rad": moved, "streams": streams, "episode": {k: last[k] for k in ("name", "mode", "warnings")}}, indent=1))
        story()
    finally:
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the mock run to stop")


REACHABLE = """(() => { const ids = ['tab-new', 'tab-open', 'launch', 'setup-btn', 'pset-btn', 'mode-sim', 'mode-real', 'to-real', 'to-sim'];
  const els = ids.map(i => document.getElementById(i)).concat([...document.querySelectorAll('#plist .prow')]).filter(Boolean);
  const seen = e => { if (e.closest('[inert]') || e.closest('[hidden]')) return false; const r = e.getBoundingClientRect(); if (!r.width || !r.height) return false;
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!top && (top === e || e.contains(top)); };
  // what Tab can reach
  const focusable = [...document.querySelectorAll('button, input, select, textarea, a[href], [tabindex]')].filter(e => !e.disabled && !e.closest('[inert]') && !e.closest('[hidden]') && e.getBoundingClientRect().width > 0).map(e => e.id || e.textContent.trim().slice(0, 30));
  return {reachable: els.filter(seen).map(e => e.id || e.dataset.project || e.className), focusable} })()"""


def test_P4_a_launch_shows_only_the_project_being_started_and_cancel_cancels(page, dimos):
    """While a project launches: its name, arm and mode, the phase, the seconds and the log, and one Cancel. Nothing
    that opens or creates a project can be seen, pointed at or focused. Cancel stops the launch and goes back."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    project = next(p for p in api("GET", "projects")["projects"] if p["name"] == "Bench xArm7")
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    story("P4")
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden && !tulip.launching", 120, "the project dialog")
    page.click("#tab-open")
    page.wait_js(f"!!document.querySelector('[data-project=\"{project['id']}\"]')", 20)
    page.click(f'[data-project="{project["id"]}"]')
    assert not in_simulation(page), "an arm that is not plugged in must not ask for a mode"
    page.wait_js("!document.getElementById('lov').hidden", 1.5, "the launch view")
    page.pump(3.0)
    view = page.js("({h: document.getElementById('lov-h').textContent, arm: document.getElementById('lov-arm').textContent, mode: document.getElementById('lov-mode').textContent, cancel: !document.getElementById('lov-cancel').hidden, st: document.getElementById('prog-st').textContent, t: document.getElementById('prog-t').textContent})")
    assert view["h"] == f"Starting {project['name']}" and view["arm"] == "UFACTORY xArm7" and view["mode"] == "simulation" and view["cancel"] and view["st"] and view["t"].endswith(" s"), view
    during = page.js(REACHABLE)
    assert during["reachable"] == [], f"reachable during a launch: {during['reachable']}"
    assert during["focusable"] == ["lov-cancel"], f"focusable during a launch: {during['focusable']}"
    page.shot(SHOTS / "launch-view.png")
    point(page, "#lov .modal", 3.5, "only the project being started, and Cancel")
    wait_until(lambda: (dimos.active().get("launch") or {}).get("phase") == "starting" or dimos.active().get("running"), 30, "the launch to be under way")
    # Cancel: the launch is stopped and the page is back at the projects
    page.click("#lov-cancel")
    wait_until(lambda: not dimos.active().get("running") and (dimos.active().get("launch") or {}).get("phase") != "starting", 90, "the cancelled launch to stop")
    page.wait_js("document.getElementById('lov').hidden && !document.getElementById('setup').hidden", 20, "the projects after Cancel")
    assert page.js("!tulip.launching && !tulip.ready && document.querySelector('#app > .top').inert === false")
    page.pump(4.0)
    assert not dimos.active().get("running") and page.js("document.getElementById('lov').hidden"), "the cancelled project came up anyway"
    # a relaunch cancelled once the old run is gone: back at the projects, nothing running, nothing of the old workbench left
    page.click(f'[data-project="{project["id"]}"]')
    in_simulation(page)
    page.wait_js("tulip.ready && document.getElementById('lov').hidden", 300, "the project")
    page.js("tulip.relaunch()")
    page.wait_js("!document.getElementById('lov').hidden", 3)
    wait_until(lambda: (dimos.active().get("launch") or {}).get("phase") == "starting", 60, "the relaunch to be under way")
    page.pump(2.0)
    assert page.js(REACHABLE)["reachable"] == []
    page.click("#lov-cancel")
    try:
        page.wait_js("document.getElementById('lov').hidden && !document.getElementById('setup').hidden", 120, "the projects after the cancelled relaunch")
    except TimeoutError as error:
        state = page.js("({lov: !document.getElementById('lov').hidden, setup: !document.getElementById('setup').hidden, h: document.getElementById('lov-h').textContent, st: document.getElementById('prog-st').textContent, cancel: [document.getElementById('lov-cancel').hidden, document.getElementById('lov-cancel').disabled], launching: tulip.launching, followed: tulip.followed || null})")
        raise TimeoutError(f"{error}; the page shows {state}; DimOS: running {dimos.active().get('running')}, launch {(dimos.active().get('launch') or {}).get('phase')}; page errors {page.errors()[-3:]}") from error
    wait_until(lambda: not dimos.active().get("running"), 60, "nothing running")
    assert page.js("!tulip.state().project && !tulip.ready")
    story()
