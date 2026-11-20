"""The checks and tools act only on runs they launched themselves (server/owner.py, conftest.py, tools/gw.py).

A run is known as the checks' own by the token they send with its launch, which the app's server ties to the run
that starts and reads back. A run without this session's token is a person's, whatever its kind (simulated, camera
only, mock or real): the checks then start, stop, switch and record nothing, and the session ends at once.

None of this needs a running app: the server's rule is called directly, and the helpers talk to a stand-in."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest

import browser
import conftest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "server"))
import owner  # noqa: E402

BLUEPRINT = "tulipulation.project"
T0 = 1_795_000_000.0


def gateway(run_id: str | None, began: float = T0, phase: str = "running", blueprint: str = BLUEPRINT) -> dict:
    stamp = __import__("datetime").datetime.fromtimestamp(began, __import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if run_id is None and phase != "starting":
        return {"running": False, "runId": None, "launch": {"phase": "stopped", "startedAt": stamp, "blueprint": blueprint}}
    return {"running": phase == "running", "runId": run_id if phase == "running" else None, "blueprint": blueprint if phase == "running" else None,
            "launch": {"phase": phase, "startedAt": stamp, "blueprint": blueprint}}


# ───────── the server's rule ─────────
def test_a_run_belongs_to_the_token_of_the_launch_that_started_it():
    record = owner.note("checks-a", T0)
    # nothing runs yet
    said, record = owner.describe(gateway(None, T0 - 500), record, BLUEPRINT)
    assert said == {"running": False, "starting": False, "run_id": None, "launched_by": None, "blueprint": None}
    # the launch is starting: already the token's
    said, record = owner.describe(gateway(None, T0 + 1, phase="starting"), record, BLUEPRINT)
    assert said["starting"] and said["launched_by"] == "checks-a" and record["run_id"] is None
    # it runs: tied to this run from now on
    said, record = owner.describe(gateway("run-1", T0 + 1), record, BLUEPRINT)
    assert said["running"] and said["run_id"] == "run-1" and said["launched_by"] == "checks-a" and record["run_id"] == "run-1"
    # another run later, started without a new request (the Launcher used directly): nobody's token
    said, _ = owner.describe(gateway("run-2", T0 + 300), record, BLUEPRINT)
    assert said["running"] and said["launched_by"] is None


@pytest.mark.parametrize("kind", ["simulated", "camera only", "mock", "real"])
def test_a_launch_from_a_persons_page_has_no_token_whatever_its_kind(kind):
    # the page of a person sends no token: the kind of run plays no part in the rule
    record = owner.note(None, T0)
    said, record = owner.describe(gateway("run-1", T0 + 2), record, BLUEPRINT)
    assert said["running"] and said["launched_by"] is None and record["run_id"] is None, kind
    # and an empty or blank token is no token
    assert owner.note("", T0)["launched_by"] is None and owner.note("   ", T0)["launched_by"] is None


def test_a_person_taking_over_ends_the_checks_ownership_at_once():
    record = owner.note("checks-a", T0)
    said, record = owner.describe(gateway("run-1", T0 + 1), record, BLUEPRINT)
    assert said["launched_by"] == "checks-a"
    # a person presses "Camera only" in the page: a request without a token, while the checks' run is still up
    record = owner.note(None, T0 + 60, record)
    said, record = owner.describe(gateway("run-1", T0 + 1), record, BLUEPRINT)
    assert said["running"] and said["launched_by"] is None, "the run being replaced is no longer the checks' to act on"
    said, record = owner.describe(gateway("run-2", T0 + 62), record, BLUEPRINT)
    assert said["launched_by"] is None


def test_a_relaunch_by_the_same_token_keeps_the_run_it_replaces():
    record = owner.note("checks-a", T0)
    _, record = owner.describe(gateway("run-1", T0 + 1), record, BLUEPRINT)
    record = owner.note("checks-a", T0 + 100, record)          # the checks relaunch: the old run is stopped by the launch
    said, record = owner.describe(gateway("run-1", T0 + 1), record, BLUEPRINT)
    assert said["launched_by"] == "checks-a", "its own earlier run, winding down"
    said, record = owner.describe(gateway("run-2", T0 + 105), record, BLUEPRINT)
    assert said["launched_by"] == "checks-a" and record["run_id"] == "run-2"
    # another session's token does not inherit anything
    other = owner.note("checks-b", T0 + 200, record)
    assert other["also"] == []
    said, _ = owner.describe(gateway("run-2", T0 + 105), other, BLUEPRINT)
    assert said["launched_by"] is None


def test_a_run_that_was_up_before_the_request_or_long_after_it_is_not_the_tokens():
    record = owner.note("checks-a", T0)
    said, _ = owner.describe(gateway("run-0", T0 - 600), record, BLUEPRINT)
    assert said["launched_by"] is None, "it was running before the checks asked for anything"
    said, _ = owner.describe(gateway("run-9", T0 + owner.WINDOW_S + 60), record, BLUEPRINT)
    assert said["launched_by"] is None, "a run that starts long after the request is not the one asked for"
    said, _ = owner.describe(gateway("run-x", T0 + 1, blueprint="someone.elses"), record, BLUEPRINT)
    assert said["running"] and said["launched_by"] is None, "another app's blueprint"
    said, _ = owner.describe(gateway("run-1", T0 + 1), None, BLUEPRINT)
    assert said["launched_by"] is None, "no note at all"


# ───────── the checks' helpers ─────────
class App:
    """Stands in for the Desktop and the app's server: answers `api/run`, remembers every request."""

    def __init__(self, run: dict | None, knows: bool = True) -> None:
        self.run, self.knows, self.seen = run, knows, []

    def __call__(self, method: str, path: str, body=None, timeout: float = 180):
        path = path.lstrip("/")
        self.seen.append((method, path, body))
        if path == "apps/tulipulation/api/run" and method == "GET":
            if not self.knows:
                raise RuntimeError("GET apps/tulipulation/api/run: 404 no route")
            return self.run or {"running": False, "starting": False, "run_id": None, "launched_by": None}
        if path == "gateways/dimos/active" and method == "GET":
            return {"running": bool(self.run and self.run.get("running")), "runId": (self.run or {}).get("run_id")}
        return {"ok": True, "result": {}}

    def acted(self) -> list[tuple[str, str]]:
        return [(m, p) for m, p, _ in self.seen if m != "GET"]


@pytest.fixture()
def app(monkeypatch):
    def use(run: dict | None, knows: bool = True) -> App:
        stand_in = App(run, knows)
        monkeypatch.setattr(conftest, "_send", stand_in)
        monkeypatch.setattr(conftest, "_whose_cache", None)
        return stand_in

    return use


ACTS = {
    "stop": lambda: conftest.Dimos().stop(),
    "launch": lambda: conftest.call("POST", "apps/@launcher/launch", {"blueprint": BLUEPRINT, "config": {}}),
    "activate (start or switch mode)": lambda: conftest.api("POST", "projects/story-bench/activate", {"real": "camera"}),
    "record": lambda: conftest.Dimos().rpc("episodes", "command", "start"),
    "command the arm": lambda: conftest.Dimos().rpc("controlcoordinator", "set_estop", False),
    "save an episode": lambda: conftest.api("POST", "projects/story-bench/episodes", {"start": 1.0, "end": 2.0}),
    "change the session": lambda: conftest.api("PUT", "session", {"limit_gb": 1}),
    "restart the app's server": lambda: conftest.call("POST", "gateways/desktop/management/apps/tulipulation/stop", {}),
}
SOMEONE_ELSES = {
    "a person's run (no token)": {"running": True, "starting": False, "run_id": "run-7", "launched_by": None},
    "a person's launch in progress": {"running": False, "starting": True, "run_id": None, "launched_by": None},
    "another session's run": {"running": True, "starting": False, "run_id": "run-7", "launched_by": "checks-of-yesterday"},
}


@pytest.mark.parametrize("act", list(ACTS))
@pytest.mark.parametrize("whose", list(SOMEONE_ELSES))
def test_nothing_is_done_on_a_run_the_checks_did_not_launch(app, act, whose):
    stand_in = app(SOMEONE_ELSES[whose])
    with pytest.raises(pytest.exit.Exception) as stopped:
        ACTS[act]()
    assert "in use by someone else" in str(stopped.value) and stopped.value.returncode == 3
    assert stand_in.acted() == [], f"{act} reached the app on {whose}: {stand_in.acted()}"


@pytest.mark.parametrize("act", list(ACTS))
def test_the_checks_own_run_is_theirs_to_act_on(app, act):
    stand_in = app({"running": True, "starting": False, "run_id": "run-3", "launched_by": conftest.TOKEN})
    ACTS[act]()
    assert stand_in.acted(), act


def test_every_launch_of_the_checks_carries_their_token(app):
    stand_in = app(None)   # nothing runs: the checks may launch
    conftest.api("POST", "projects/story-bench/activate", {"features": {}})
    conftest.call("POST", "apps/@launcher/launch", {"blueprint": BLUEPRINT, "config": {}})
    sent = {path: body for method, path, body in stand_in.seen if method == "POST"}
    assert sent["apps/tulipulation/api/projects/story-bench/activate"] == {"features": {}, "launched_by": conftest.TOKEN}
    # a launch through the Launcher itself is announced to the server first, so that the run that starts is tied to the token
    order = [path for method, path, _ in stand_in.seen if method == "POST"]
    assert order.index("apps/tulipulation/api/run") < order.index("apps/@launcher/launch") and sent["apps/tulipulation/api/run"] == {"launched_by": conftest.TOKEN}
    # and the token is this session's own: not a fixed word
    assert conftest.TOKEN and (conftest.TOKEN.startswith("checks-") or conftest.TOKEN == __import__("os").environ.get("TULIP_CHECKS_TOKEN"))


def test_a_server_that_cannot_say_whose_the_run_is_counts_as_someone_elses(app):
    stand_in = app({"running": True, "run_id": "run-1"}, knows=False)
    with pytest.raises(pytest.exit.Exception) as stopped:
        conftest.Dimos().stop()
    assert "does not say whose" in str(stopped.value) and stand_in.acted() == []
    # with nothing running there is nothing to protect
    stand_in = app(None, knows=False)
    assert conftest.someone_elses() is None


def test_reading_is_never_refused(app):
    stand_in = app(SOMEONE_ELSES["a person's run (no token)"])
    conftest.Dimos().active()
    conftest.api("GET", "projects")
    assert stand_in.acted() == [] and not any(path.endswith("api/run") for method, path, _ in stand_in.seen), "a read does not even ask"


def test_a_page_of_the_checks_carries_the_token_and_refuses_to_act(app):
    class Tab(browser.Page):
        def __init__(self) -> None:   # no browser: only what is sent to it is kept
            self.sent, self.guard, self.console = [], None, []

        def call(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
            self.sent.append((method, params or {}))
            return {}

        def js(self, expression: str, timeout: float = 60):
            return None

    assert conftest._guard_page in browser.ON_PAGE, "every page opened through browser.py is prepared by the checks"
    tab = Tab()
    conftest._guard_page(tab)
    scripts = [params["source"] for method, params in tab.sent if method == "Page.addScriptToEvaluateOnNewDocument"]
    assert scripts == [f'window.__tulipChecks = "{conftest.TOKEN}"'], scripts
    # the page's own launch sends it on: frontend/app.js
    source = (REPO / "frontend" / "app.js").read_text()
    assert "if (window.__tulipChecks) asks.launched_by = String(window.__tulipChecks);" in source
    # on a person's run: no click, key, typing or scroll leaves the checks; moving the pointer does
    stand_in = app(SOMEONE_ELSES["a person's run (no token)"])
    tab.sent.clear()
    tab.mouse("mouseMoved", 10, 10)
    assert [m for m, _ in tab.sent] == ["Input.dispatchMouseEvent"]
    for act in (lambda: tab.mouse("mousePressed", 10, 10, button="left", clickCount=1), lambda: tab.mouse("mouseWheel", 10, 10, deltaX=0, deltaY=5),
                lambda: tab.key("keyDown", "q"), lambda: tab.type("#say-in", "pick the cube"), lambda: tab.pump(0.3), lambda: tab.wait_js("false", 1)):
        tab.sent.clear()
        monkey_cache_clear()
        with pytest.raises(pytest.exit.Exception):
            act()
        assert not any(method.startswith("Input.") for method, _ in tab.sent)
    assert stand_in.acted() == []


def monkey_cache_clear() -> None:
    conftest._whose_cache = None


def test_outside_pytest_a_tool_ends_with_the_reason(app, monkeypatch):
    app(SOMEONE_ELSES["a person's run (no token)"])
    monkeypatch.setattr(conftest, "UNDER_PYTEST", False)
    with pytest.raises(SystemExit) as ended:
        conftest.Dimos().stop()
    assert isinstance(ended.value, conftest.InUse) and "in use by someone else" in str(ended.value)


# ───────── the shell tool ─────────
def test_the_gateway_tool_keeps_off_runs_without_its_shells_token(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("gw_tool", REPO / "tools" / "gw.py")
    gw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw)
    seen = []
    run = {"running": True, "starting": False, "run_id": "run-7", "launched_by": None}

    def fake(method: str, path: str, body=None, timeout: float = 120):
        seen.append((method, path))
        if path.endswith("api/run") and method == "GET":
            return run
        if path == "gateways/dimos/active/modules":
            return {"modules": []}
        return {"running": run["running"]}

    monkeypatch.setattr(gw, "call", fake)
    for token in ("", "my-shell"):
        monkeypatch.setattr(gw, "TOKEN", token)
        for command in (["stop"], ["launch"], ["rpc", "episodes", "command"], ["app-restart"]):
            seen.clear()
            monkeypatch.setattr(sys, "argv", ["gw.py", *command])
            assert gw.main() == 3, (token, command)
            assert all(method == "GET" for method, _ in seen), (command, seen)
    assert "in use by someone else" in capsys.readouterr().out
    # its own run: the stop goes through
    run["launched_by"] = "my-shell"
    seen.clear()
    monkeypatch.setattr(sys, "argv", ["gw.py", "stop"])
    gw.main()
    assert ("POST", "gateways/dimos/active/stop") in seen
    # nothing running and no token: a launch is refused all the same (the run could not be known as its own afterwards)
    run.update(running=False, launched_by=None)
    monkeypatch.setattr(gw, "TOKEN", "")
    seen.clear()
    monkeypatch.setattr(sys, "argv", ["gw.py", "launch"])
    assert gw.main() == 3 and all(method == "GET" for method, _ in seen)
