"""The home screen: the first thing the app shows, and the screen between projects.

One screen that does not scroll: the Dimensional symbol and the name, one large "Start new project", and below it
"Open project" with the list; the list scrolls inside its own area. What to show is decided before anything of it
is painted: no view that flashes and is replaced. Checked on a stand-in (home_stand.py: this repository's own app
server with a data folder of its own and a gateway that says what the check wants): no DimOS, no Desktop, and not
the app a person may be using."""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

import conftest

from browser import Browser

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SHOTS = REPO / "docs" / "screens" / "home"

#: Injected before the page's first script: every frame for nine seconds, where the home's main elements are.
RECORDER = """
window.__frames = [];
(function () {
  var t0 = performance.now();
  function box(sel) { var e = document.querySelector(sel); if (!e) return null; var s = getComputedStyle(e); if (s.visibility === 'hidden' || s.display === 'none' || e.closest('[hidden]')) return null;
    var r = e.getBoundingClientRect(); return r.width && r.height ? [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)] : null; }
  function frame() { snap(); if (performance.now() - t0 < 9000) requestAnimationFrame(frame); }
  function snap() {
    var home = document.getElementById('setup');
    window.__frames.push({ t: Math.round(performance.now() - t0), home: home ? { hidden: home.hidden, state: home.dataset.state, view: home.dataset.view } : null,
      card: box('#setup .hwrap'), mark: box('#setup .hbrand img'), name: box('#setup .hname'), start: box('#tab-new'), heading: box('#hopen-h'), list: box('#plist'), form: box('#pane-new'),
      rows: document.querySelectorAll('#plist .prow:not(.skel)').length, skeleton: document.querySelectorAll('#plist .prow.skel').length, overlay: box('#lov') });
  }
  requestAnimationFrame(frame);
  // a busy machine draws few frames: every change of what the home shows is also looked at when it happens
  new MutationObserver(function () { if (performance.now() - t0 < 9000) snap(); }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-state', 'data-view', 'hidden', 'class'] });
})();
"""


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def get(url: str, method: str = "GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method, headers={"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read())


class Stand:
    def __init__(self, folder: Path) -> None:
        self.port, self.data = free_port(), folder / "data"
        (folder / "state").mkdir(parents=True)
        self.data.mkdir()
        env = {**os.environ, "TULIP_DATA": str(self.data), "TULIPULATION_STATE": str(folder / "state")}
        self.process = subprocess.Popen([sys.executable, str(HERE / "home_stand.py"), str(self.port)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.url = f"http://127.0.0.1:{self.port}"
        end = time.time() + 20
        while True:
            try:
                get(f"{self.url}/api/state")
                break
            except Exception:
                if time.time() > end:
                    raise RuntimeError("the stand-in did not start")
                time.sleep(0.1)

    def says(self, running: str = "", slow_ms: int = 0, mode: str = "sim", since_s: int = 754) -> None:
        get(f"{self.url}/__stand?running={running}&slow_ms={slow_ms}&mode={mode}&since_s={since_s}")

    def acts(self, clear: bool = False) -> list[dict]:
        """What the page asked for that would start, stop or change a run on a real Desktop."""
        return get(f"{self.url}/__stand/acts", "POST", {"clear": clear})

    def modules(self, modules: list[dict]) -> None:
        get(f"{self.url}/__stand/modules", "POST", modules)

    def rpc(self, module: str, name: str, result=None, results: list | None = None) -> None:
        get(f"{self.url}/__stand/rpc", "POST", {"module": module, "name": name, **({"results": results} if results is not None else {"result": result})})

    def calls(self) -> list[dict]:
        return get(f"{self.url}/__stand/calls", "POST", {})

    def projects(self, count: int) -> list[dict]:
        """Exactly `count` projects, with different arms, cameras, last uses and last modes."""
        import shutil

        shutil.rmtree(self.data / "projects", ignore_errors=True)
        (self.data / "projects").mkdir()
        arms, cameras, modes = ["b601", "xarm7", "openyam"], [["oak"], ["oak", "d435i"], []], ["sim", "real", "camera", None]
        made = []
        for n in range(count):
            project = get(f"{self.url}/api/projects", "POST", {"name": f"Bench {n + 1:02d}", "task": "Put the block in the bin", "arm": arms[n % 3], "cameras": [{"type": t} for t in cameras[n % 3]]})
            file = self.data / "projects" / project["id"] / "project.json"
            stored = json.loads(file.read_text())
            stored["created_at"] = time.time() - 40 * 86400 - n
            stored["opened_at"] = time.time() - n * 5400 if n % 7 != 6 else None      # some were never opened
            stored["last_mode"] = modes[n % 4]
            file.write_text(json.dumps(stored))
            made.append(project)
        return made

    def stop(self) -> None:
        self.process.terminate()


@pytest.fixture(scope="module")
def stand(tmp_path_factory):
    instance = Stand(tmp_path_factory.mktemp("home-stand"))
    yield instance
    instance.stop()


@pytest.fixture(scope="module")
def chrome():
    with Browser.launch(port=free_port()) as instance:
        yield instance


def load(chrome, stand, width: int, height: int):
    """A fresh navigation with the recorder in the page; returns the page once it has settled."""
    page, ident = chrome.new_tab("about:blank", width, height)
    page.guard = None   # this page is the stand-in's, not the app's: nobody else's run can be touched from it
    page.call("Page.addScriptToEvaluateOnNewDocument", {"source": RECORDER})
    page.goto(stand.url + "/")
    page.wait_js("!!window.tulip && tulip.booted", 30, "the page to have decided what to show")
    page.pump(1.2)
    page.ident = ident
    return page


def frames(page) -> list[dict]:
    return page.js("window.__frames")


def steady(seen: list[dict], key: str) -> list:
    """Every box an element had while it was visible: one box, if it never moved or changed size."""
    return sorted({tuple(f[key]) for f in seen if f[key] is not None})


@pytest.mark.parametrize("width, height", [(1440, 900), (1280, 720)])
def test_the_home_is_one_screen_and_nothing_on_it_moves_while_it_loads(chrome, stand, width, height):
    SHOTS.mkdir(parents=True, exist_ok=True)
    stand.says(running="", slow_ms=0)
    stand.projects(12)
    page = load(chrome, stand, width, height)
    try:
        seen = frames(page)
        assert len(seen) > 5, f"the recorder did not run: {len(seen)} frames"   # the first frame is the first the browser drew
        # from the first frame to idle: the mark, the name, the action, the heading and the list each had one box
        for key in ("card", "mark", "name", "start", "heading", "list"):
            boxes = steady(seen, key)
            assert len(boxes) == 1, f"{key} changed its box while the page loaded: {boxes}"
        # one card in the middle of the screen, inside it, with a hairline border and square corners
        card = page.js("(() => { const c = document.querySelector('#setup .hwrap'), a = document.getElementById('setup'); const rc = c.getBoundingClientRect(), ra = a.getBoundingClientRect(), cs = getComputedStyle(c); return {x: rc.x - ra.x, right: ra.right - rc.right, y: rc.y - ra.y, bottom: ra.bottom - rc.bottom, w: rc.width, h: rc.height, border: cs.borderTopWidth, radius: cs.borderTopLeftRadius, ground: getComputedStyle(a).backgroundColor, panel: cs.backgroundColor, scrolls: c.scrollHeight > c.clientHeight + 1} })()")
        assert abs(card["x"] - card["right"]) <= 1 and abs(card["y"] - card["bottom"]) <= 1 and card["y"] >= 10, f"the card is not in the middle: {card}"
        assert card["w"] <= 780 and card["h"] <= 700 and card["border"] == "1px" and card["radius"] == "0px" and card["ground"] != card["panel"] and not card["scrolls"], card
        # no view was shown and then replaced: the form never appeared, the view never changed, no reload
        assert all(f["form"] is None for f in seen), "the New project form was on the screen while the page loaded"
        assert {f["home"]["view"] for f in seen if f["home"]} == {"list"}
        states = [f["home"]["state"] for f in seen if f["home"]]
        assert states[0] == "boot" and states[-1] == "home" and states == sorted(states), f"the home's state went {sorted(set(states))}"
        # before the page knew, only the mark and the name were there; the list came once, already filled
        early = [f for f in seen if f["home"] and f["home"]["state"] == "boot"]
        assert early and all(f["start"] is None and f["list"] is None and f["mark"] is not None for f in early)
        shown = [f for f in seen if f["list"] is not None]
        assert shown, "the list never showed"
        filled_at = next(f["t"] for f in shown if f["rows"])
        if filled_at < 600:
            assert all(f["rows"] == 12 and f["skeleton"] == 0 for f in shown), "the list was first shown empty or as a skeleton on a fast server"
        else:
            # the machine was busy and the page needed longer than the skeleton's delay (a third of a second) to learn
            # its projects: then the rule of a slow server holds, skeleton rows in the list's own place, never both
            assert all((f["rows"] == 12 and f["skeleton"] == 0) or (f["rows"] == 0 and f["skeleton"] > 0) for f in shown), f"rows and skeleton rows together (the list filled after {filled_at} ms)"
            assert len({tuple(f["list"]) for f in shown}) == 1, "the list moved when the rows replaced the skeleton"
        # what is on it
        said = page.js("({mark: document.querySelector('#setup .hbrand img').getAttribute('src'), drawn: document.querySelector('#setup .hbrand img').naturalWidth > 0, name: document.querySelector('#setup .hname').textContent, start: document.getElementById('tab-new').textContent, heading: document.getElementById('hopen-h').textContent, count: document.getElementById('pcount').textContent})")
        assert said == {"mark": "assets/dimensional-symbol.svg", "drawn": True, "name": "Tulipulation", "start": "New project", "heading": "Open project", "count": "12 projects"}, said
        box = page.js("(() => { const s = document.getElementById('tab-new').getBoundingClientRect(), l = document.getElementById('plist').getBoundingClientRect(), m = document.querySelector('#setup .hbrand img').getBoundingClientRect(), w = document.querySelector('#setup .hwrap').getBoundingClientRect(), a = document.getElementById('app').getBoundingClientRect(); return {start: [s.x, s.y, s.width, s.height], list: [l.x, l.y, l.width, l.height], mark: [m.x, m.y], wrap: [w.x, w.right], app: [a.x, a.right]} })()")
        assert box["start"][3] >= 38 and box["start"][1] < box["list"][1] and box["mark"][1] < box["start"][1], box
        assert abs((box["wrap"][0] - box["app"][0]) - (box["app"][1] - box["wrap"][1])) <= 1, f"the content's left and right edges are not equal: {box}"
        # two choices of equal standing: the same heading for both, on the same left edge; the first is set apart only
        # by holding the one primary button of the screen; no line that explains
        heads = page.js("['hstart-h', 'hopen-h'].map(id => { const e = document.getElementById(id), cs = getComputedStyle(e), r = e.getBoundingClientRect(); return {tag: e.tagName, text: e.textContent, size: cs.fontSize, weight: cs.fontWeight, face: cs.fontFamily, colour: cs.color, x: Math.round(r.x), h: Math.round(r.height)} })")
        assert [h["text"] for h in heads] == ["Start new project", "Open project"] and heads[0]["tag"] == heads[1]["tag"] == "H2", heads
        assert all(heads[0][k] == heads[1][k] for k in ("size", "weight", "face", "colour", "x", "h")), f"the two headings are not equals: {heads}"
        primaries = page.js("[...document.querySelectorAll('#setup .btn.pri')].filter(b => b.offsetParent).map(b => b.textContent.trim())")
        assert primaries == ["New project"], f"the home's primary actions: {primaries}"
        assert "Pick an arm" not in page.js("document.getElementById('setup').textContent") and page.js("!document.querySelector('#setup .hsay')")
        rhythm = page.js("(() => { const a = document.getElementById('hstart').getBoundingClientRect(), h1 = document.getElementById('hstart-h').getBoundingClientRect(), b = document.querySelector('#setup .hopen').getBoundingClientRect(), h2 = document.getElementById('hopen-h').getBoundingClientRect(), btn = document.getElementById('tab-new').getBoundingClientRect(), list = document.getElementById('plist').getBoundingClientRect(); return {under_first_heading: Math.round(btn.top - h1.bottom), under_second_heading: Math.round(list.top - h2.bottom), button_x: Math.round(btn.x), list_x: Math.round(list.x), head_x: Math.round(h1.x)} })()")
        assert abs(rhythm["under_first_heading"] - rhythm["under_second_heading"]) <= 4 and rhythm["button_x"] == rhythm["head_x"] == rhythm["list_x"], rhythm
        # one screen: the page does not scroll, at this size
        scroll = page.js("({page: document.scrollingElement.scrollHeight, view: innerHeight, wide: document.scrollingElement.scrollWidth, width: innerWidth})")
        assert scroll["page"] <= scroll["view"] and scroll["wide"] <= scroll["width"], scroll
        # each row: name, arm, cameras, last used, last run
        rows = page.js("[...document.querySelectorAll('#plist .prow')].map(r => ({cells: [...r.children].map(c => c.textContent), top: r.getBoundingClientRect().top, bottom: r.getBoundingClientRect().bottom, h: r.getBoundingClientRect().height}))")
        assert rows[0]["cells"] == ["Bench 01", "Seeed B601-DM", "OAK-D S2", "just now", "simulation"], rows[0]
        assert rows[1]["cells"][1:] == ["UFACTORY xArm7", "OAK-D S2, RealSense D435i", "2 hours ago", "real hardware"], rows[1]
        assert rows[2]["cells"][2:] == ["no camera", "3 hours ago", "camera only"] and rows[3]["cells"][4] == "not run yet", rows[2:4]
        assert {r["cells"][3] for r in rows} >= {"never"}, "a project that was never opened says so"
        fits = sum(1 for r in rows if r["top"] >= box["list"][1] - 0.5 and r["bottom"] <= box["list"][1] + box["list"][3] + 0.5)
        (REPO / "tests" / "out").mkdir(parents=True, exist_ok=True)
        (REPO / "tests" / "out" / f"home_{width}x{height}.json").write_text(json.dumps({"rows_visible_of_12": fits, "row_height": rows[0]["h"], "list": box["list"], "first_frames": seen[:3], "frames": len(seen)}, indent=1))
        assert fits >= 10, f"{fits} project rows fit at {width}x{height}"
        page.shot(SHOTS / f"home-{width}x{height}.png")
    finally:
        chrome.close_tab(page.ident)


def test_with_thirty_projects_the_list_scrolls_and_the_page_does_not(chrome, stand):
    stand.says(running="", slow_ms=0)
    stand.projects(30)
    for width, height in ((1440, 900), (1280, 720)):
        page = load(chrome, stand, width, height)
        try:
            before = page.js("({page: document.scrollingElement.scrollHeight, view: innerHeight, list: document.getElementById('plist').scrollHeight, shown: document.getElementById('plist').clientHeight, rows: document.querySelectorAll('#plist .prow').length})")
            assert before["rows"] == 30 and before["page"] <= before["view"], before
            assert before["list"] > before["shown"] + 400, f"the list holds everything without scrolling: {before}"
            # the wheel over the list moves the list, not the page; and at the list's end the page still stays
            rect = page.rect("#plist")
            for _ in range(40):
                page.wheel(rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2, 400)
            page.pump(0.4)
            assert page.js("(() => { const c = document.querySelector('#setup .hwrap'); return c.scrollHeight <= c.clientHeight + 1 && c.scrollTop === 0 })()"), "the card itself scrolls"
            after = page.js("({list: document.getElementById('plist').scrollTop, most: document.getElementById('plist').scrollHeight - document.getElementById('plist').clientHeight, page: scrollY, app: document.getElementById('setup').scrollTop, last: document.querySelector('#plist .prow:last-child').getBoundingClientRect().bottom, bottom: document.getElementById('plist').getBoundingClientRect().bottom})")
            assert after["list"] >= after["most"] - 1 > 0 and after["page"] == 0 and after["app"] == 0 and after["last"] <= after["bottom"] + 1, after
            # the mark and the action did not move with it
            assert len(steady(frames(page), "start")) == 1 and len(steady(frames(page), "mark")) == 1
            if (width, height) == (1440, 900):
                page.shot(SHOTS / "home-30-projects-scrolled.png")
        finally:
            chrome.close_tab(page.ident)


def test_no_projects_says_so_and_offers_the_one_action(chrome, stand):
    stand.says(running="", slow_ms=0)
    stand.projects(0)
    page = load(chrome, stand, 1440, 900)
    try:
        said = page.js("({rows: document.querySelectorAll('#plist .prow').length, empty: (document.querySelector('#plist .hempty') || {}).textContent, start: !!document.getElementById('tab-new').offsetParent, form: document.getElementById('pane-new').hidden, count: document.getElementById('pcount').textContent, cols: !!document.querySelector('#setup .hcols')})")
        assert said["rows"] == 0 and "No projects yet" in said["empty"] and said["start"] and said["form"] and said["count"].strip() == "" and not said["cols"], said
        assert all(f["form"] is None for f in frames(page)), "with no projects the form was shown by itself"
        page.shot(SHOTS / "home-empty.png")
    finally:
        chrome.close_tab(page.ident)


def test_the_new_project_form_opens_from_the_action_and_has_a_way_back(chrome, stand):
    stand.says(running="", slow_ms=0)
    stand.projects(3)
    page = load(chrome, stand, 1280, 720)
    try:
        mark = page.rect("#setup .hbrand img")
        card_before = page.rect("#setup .hwrap")
        page.click("#tab-new")
        page.wait_js("!document.getElementById('pane-new').hidden && document.getElementById('pane-open').hidden", 5, "the form")
        form = page.js("({view: document.getElementById('setup').dataset.view, title: document.getElementById('hnew-h').textContent, back: document.getElementById('tab-open').textContent.trim(), focus: document.activeElement.id, create: document.getElementById('launch').textContent, page: document.scrollingElement.scrollHeight <= innerHeight, arms: document.querySelectorAll('#arms .arm').length})")
        assert form == {"view": "new", "title": "New project", "back": "Projects", "focus": "pname", "create": "Create project", "page": True, "arms": 3}, form
        assert page.rect("#setup .hbrand img") == mark, "the mark moved between the list and the form"
        assert page.rect("#setup .hwrap") == card_before, "the card changed its size or place between the list and the form"
        create = page.rect("#launch")
        assert create["y"] + create["h"] <= 720, "Create project is below the screen"
        # the whole form is in sight without scrolling inside the card
        fits = page.js("(() => { const f = document.querySelector('#setup .hform'); return {over: f.scrollHeight - f.clientHeight, last: Math.round(f.lastElementChild.getBoundingClientRect().bottom), form_bottom: Math.round(f.getBoundingClientRect().bottom)} })()")
        assert fits["over"] <= 0 and fits["last"] <= fits["form_bottom"], f"part of the New project form is out of sight: {fits}"
        # what used to sit under "Advanced" is one setting now, the detector: a plain field of the form, in sight, with
        # DimOS's default chosen; nothing in the form is folded away
        det = page.js("(() => { const s = document.getElementById('np-det'), r = s.getBoundingClientRect(), f = document.querySelector('#setup .hform').getBoundingClientRect(); return {label: document.querySelector('label[for=np-det]').firstChild.textContent.trim(), options: [...s.options].map(o => o.textContent), value: s.value, inside: r.top >= f.top && r.bottom <= f.bottom, folded: document.querySelectorAll('#pane-new details').length, same_row: Math.abs(r.top - document.getElementById('pkey').getBoundingClientRect().top) < 2} })()")
        assert det["label"] == "Finds with" and det["options"][0] == "OWLv2 + YOLOE (DimOS default)" and len(det["options"]) == 3 and "(DimOS default)" in det["options"][0] and det["value"] == "owlv2" and det["inside"] and det["folded"] == 0 and det["same_row"], det
        page.shot(SHOTS / "home-new-project.png")
        page.click("#tab-open")
        page.wait_js("document.getElementById('pane-new').hidden && !document.getElementById('pane-open').hidden && document.querySelectorAll('#plist .prow').length === 3", 5, "the list again")
        assert page.js("document.getElementById('setup').dataset.view") == "list"
    finally:
        chrome.close_tab(page.ident)


def test_a_slow_server_shows_skeleton_rows_in_the_lists_own_place(chrome, stand):
    stand.projects(12)
    stand.says(running="", slow_ms=1500)
    page = load(chrome, stand, 1440, 900)
    try:
        seen = frames(page)
        waiting = [f for f in seen if f["skeleton"] and f["list"] is not None]
        assert waiting and waiting[0]["t"] < 1200 and all(f["rows"] == 0 for f in waiting), "no skeleton rows while the server was slow"
        for key in ("mark", "name", "start", "heading", "list"):
            assert len(steady(seen, key)) == 1, f"{key} moved when the projects arrived: {steady(seen, key)}"
        assert seen[-1]["rows"] == 12 and seen[-1]["skeleton"] == 0 and all(f["form"] is None for f in seen)
    finally:
        stand.says(running="", slow_ms=0)
        chrome.close_tab(page.ident)


BENCH_MODULES = [
    {"id": "mujocosimmodule", "class": "BenchSim", "rpcs": [{"name": n} for n in ("scene_path", "scene_things", "camera_views", "sim_status")]},
    {"id": "controlcoordinator", "class": "ControlCoordinator", "rpcs": [{"name": "set_estop"}, {"name": "task_invoke"}]},
]


def arrive(chrome, stand, width: int = 1440, height: int = 900):
    """A fresh visit, to the point where the page has decided what to show."""
    page, ident = chrome.new_tab("about:blank", width, height)
    page.guard = None
    page.call("Page.addScriptToEvaluateOnNewDocument", {"source": RECORDER})
    page.goto(stand.url + "/")
    page.wait_js("!!window.tulip && tulip.booted", 30, "the page to have decided")
    page.ident = ident
    return page


def notice(page) -> dict:
    return page.js("(() => { const h = document.getElementById('hrun'); return {shown: !h.hidden, mode: h.dataset.mode, counting: h.dataset.count === 'on', name: document.getElementById('hrun-name').textContent, arm: document.getElementById('hrun-arm').textContent, tag: document.getElementById('hrun-mode').textContent, real: document.getElementById('hrun-mode').classList.contains('real'), since: document.getElementById('hrun-for').textContent, count: document.getElementById('hrun-count').textContent, open: document.getElementById('hrun-open').textContent, stay: !document.getElementById('hrun-stay').hidden, stop: !document.getElementById('hrun-stop').hidden, home: !document.getElementById('setup').hidden, joined: tulip.launching || tulip.state().project || null} })()")


def test_arriving_while_a_project_runs_says_so_and_opens_it_after_five_seconds(chrome, stand):
    made = stand.projects(4)
    stand.modules(BENCH_MODULES)
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
    stand.says(running=made[1]["id"], mode="sim", since_s=754)
    stand.acts(clear=True)
    page = arrive(chrome, stand)
    try:
        began = time.time()
        first = notice(page)
        assert first["shown"] and first["home"] and first["joined"] is None, f"the running project was opened without a word: {first}"
        assert first["name"] == made[1]["name"] and first["arm"] == "UFACTORY xArm7" and first["tag"] == "SIMULATION" and first["since"] == "for 13 min", first
        assert first["counting"] and first["count"].startswith("Opening in ") and first["open"] == "Open now" and first["stay"] and not first["stop"], first
        # also with the notice, the screen has one primary button
        assert page.js("[...document.querySelectorAll('#setup .btn.pri')].filter(b => b.offsetParent).map(b => b.textContent.trim())") == ["New project"]
        page.shot(SHOTS / "home-running-countdown.png")
        # the home is there meanwhile, with the running project first in the list and marked
        rows = page.js("[...document.querySelectorAll('#plist .prow')].map(r => [r.children[0].textContent, r.children[4].textContent])")
        assert rows[0] == [made[1]["name"], "running"], rows[:2]
        # it counts down in words, second by second, and a thin line fills
        seen = set()
        while time.time() - began < 9 and not notice(page)["joined"]:
            seen.add(notice(page)["count"])
            page.pump(0.2)
        took = time.time() - began
        assert {"Opening in 3…", "Opening in 2…", "Opening in 1…"} <= seen, seen
        assert took < 14.0, f"it opened after {took:.1f} s"
        # five seconds by the page's own clock, from the notice showing to the project being joined
        seen_frames = frames(page)
        shown_at = next(f["t"] for f in seen_frames if f["home"] and f["home"]["state"] == "home")
        gone_at = next((f["t"] for f in seen_frames if f["home"] and f["home"]["hidden"]), None)
        assert gone_at is not None and 4500 <= gone_at - shown_at <= 6500, f"the countdown took {(gone_at or 0) - shown_at} ms"
        page.wait_js(f"tulip.state().project === {json.dumps(made[1]['id'])} || tulip.launching === {json.dumps(made[1]['id'])}", 10, "the project to be joined")
        assert page.js("document.getElementById('setup').hidden")
        # joining started and stopped nothing
        assert stand.acts() == [], f"arriving asked the Desktop to act: {stand.acts()}"
        assert page.js("getComputedStyle(document.querySelector('.hrun-bar i')).animationName") in ("hcount", "none")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def stand_api(stand, method: str, path: str, body=None):
    import urllib.request

    request = urllib.request.Request(stand.url + "/api/" + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


@pytest.mark.parametrize("who", ["a person", "the checks' own page"])
def test_a_run_started_by_checks_is_not_offered_as_the_persons_project(chrome, stand, who):
    """2026-11-22: the owner arrived while a check's run was up, the home invited him into it like into his own
    project, and the check relaunched the bench under him. The home now says that an automated check is running, never
    opens it by itself, and offers Take over: that makes the run his (the checks stop before their next action)."""
    made = stand.projects(6)
    stand.modules(BENCH_MODULES)
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
    token = "checks-of-another-session" if who == "a person" else conftest.TOKEN
    stand_api(stand, "POST", "run", {"launched_by": token})        # a launch with a token, as the checks and tools ask for one
    stand.says(running=made[1]["id"], mode="sim", since_s=0)
    assert stand_api(stand, "GET", "run")["launched_by"] == token
    page, ident = chrome.new_tab("about:blank", 1440, 900)
    page.guard = None
    if who == "a person":
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__tulipChecks = null"})   # a person's browser carries no token
    page.goto(stand.url + "/")
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('hrun').hidden", 30, "the running project on the home")
    page.ident = ident
    try:
        said = page.js("(() => { const h = document.getElementById('hrun'); return {by: h.dataset.by || '', lead: document.getElementById('hrun-lead').textContent, counting: h.dataset.count === 'on', count: document.getElementById('hrun-count').textContent, open: document.getElementById('hrun-open').textContent, stay: !document.getElementById('hrun-stay').hidden, note: document.getElementById('hrun-note').hidden ? '' : document.getElementById('hrun-note').textContent, name: document.getElementById('hrun-name').textContent} })()")
        if who == "the checks' own page":
            # the token's own page sees its run as before: Open now, counted down
            assert said["by"] == "" and said["lead"] == "Running now" and said["counting"] and said["open"] == "Open now" and not said["note"], said
            return
        assert said["by"] == "checks" and said["lead"] == "An automated check is running" and said["name"] == made[1]["name"], said
        assert not said["counting"] and said["count"] == "" and said["open"] == "Take over" and not said["stay"], said
        assert "not by a person" in said["note"] and "Take over stops the checks" in said["note"], said["note"]
        page.shot(SHOTS / "home-check-running.png")
        # it never opens by itself, and looking at the home takes nothing
        page.pump(6.5)
        assert page.js("!tulip.ready && !tulip.launching && !document.getElementById('setup').hidden"), "the page went into a check's run by itself"
        assert stand_api(stand, "GET", "run")["launched_by"] == token, "the run was taken from the checks by a page that only looked"
        # Take over: the page joins the bench as it is, and the run is the person's from that moment
        page.click("#hrun-open")
        page.wait_js(f"tulip.state().project === {json.dumps(made[1]['id'])} || tulip.launching === {json.dumps(made[1]['id'])}", 10, "the bench")
        after = stand_api(stand, "GET", "run")
        assert after["running"] and after["launched_by"] is None and after["taken_from"] == token, after
        assert stand.acts() == [] or all(a["path"] != "/gateways/dimos/active/stop" for a in stand.acts()), "taking over stopped the bench"
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_a_press_on_a_projects_row_during_the_countdown_lands_on_that_row(chrome, stand):
    """Seen live (2026-11-20): answering the countdown made the notice one line shorter, the list jumped up under the
    pointer, and the first press on a project's row did nothing."""
    made = stand.projects(14)
    stand.modules(BENCH_MODULES)
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
    stand.says(running=made[2]["id"], mode="sim", since_s=42)
    page = arrive(chrome, stand)
    try:
        assert notice(page)["counting"]
        other = made[5]
        row = f'[data-project="{other["id"]}"]'
        boxes = {"notice": page.rect("#hrun"), "list": page.rect("#plist"), "row": page.rect(row)}
        page.click(row)
        page.pump(0.4)
        after = notice(page)
        assert not after["counting"], after
        assert {"notice": page.rect("#hrun"), "list": page.rect("#plist"), "row": page.rect(row)} == boxes, "the home moved when the countdown was answered"
        asked = page.js("({shown: !document.getElementById('leave').hidden, then: document.getElementById('leave').dataset.then || null, title: document.getElementById('leave-h').textContent})")
        assert asked == {"shown": True, "then": "open-other", "title": f"Open {other['name']}?"}, f"the press on the row did not ask to open it: {asked}"
        page.click("#leave-no")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


@pytest.mark.parametrize("how", ["stay", "wheel", "key", "pointer", "open"])
def test_the_countdown_is_answered_by_a_button_or_by_doing_something_else(chrome, stand, how):
    made = stand.projects(14)
    stand.modules(BENCH_MODULES)
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
    stand.says(running=made[2]["id"], mode="camera", since_s=42)
    stand.acts(clear=True)
    page = arrive(chrome, stand)
    try:
        first = notice(page)
        assert first["counting"] and first["tag"] == "CAMERA ONLY" and first["since"] in ("for 42 s", "for 43 s", "for 44 s"), first
        if how == "open":
            page.click("#hrun-open")
            page.wait_js(f"tulip.state().project === {json.dumps(made[2]['id'])} || tulip.launching === {json.dumps(made[2]['id'])}", 10, "Open now to join at once")
            assert stand.acts() == []
            return
        if how == "stay":
            page.click("#hrun-stay")
        elif how == "wheel":
            rect = page.rect("#plist")
            page.wheel(rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2, 200)
        elif how == "key":
            page.key("keyDown", "Tab")   # into the home: towards Start new project or the list
            page.key("keyUp", "Tab")
            page.js("document.getElementById('tab-new').focus()")
        else:
            rect = page.rect("#hopen-h")
            page.mouse("mousePressed", rect["x"] + 5, rect["y"] + 5, button="left", clickCount=1)
            page.mouse("mouseReleased", rect["x"] + 5, rect["y"] + 5, button="left", clickCount=1)
        page.pump(0.4)
        after = notice(page)
        assert after["shown"] and not after["counting"] and after["count"] == "" and after["open"] == "Open" and after["stop"] and not after["stay"], (how, after)
        page.pump(6.5)   # well past the five seconds: nothing opens by itself any more
        still = notice(page)
        assert still["home"] and still["joined"] is None and still["shown"], (how, still)
        assert stand.acts() == []
        if how == "stay":
            page.shot(SHOTS / "home-running-stayed.png")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_a_real_run_is_only_ever_joined_and_stopping_it_or_opening_another_warns(chrome, stand):
    made = stand.projects(5)
    stand.modules(BENCH_MODULES)
    stand.says(running=made[0]["id"], mode="real", since_s=7300)
    stand.acts(clear=True)
    page = arrive(chrome, stand)
    try:
        first = notice(page)
        assert first["shown"] and first["mode"] == "real" and first["tag"] == "REAL" and first["real"] and first["since"] == "for 2.0 h" and first["counting"], first
        page.shot(SHOTS / "home-running-real.png")
        page.click("#hrun-stay")
        page.pump(0.3)
        # opening another project says that it stops the running one, with the real arm's warning, before doing anything
        other = made[3]
        page.click(f'[data-project="{other["id"]}"]')
        page.wait_js("!document.getElementById('leave').hidden", 5, "the question before another project stops the running one")
        asked = page.js("({h: document.getElementById('leave-h').textContent, say: document.getElementById('leave-say').textContent, yes: document.getElementById('leave-yes').textContent})")
        assert asked["h"] == f"Open {other['name']}?" and f"{made[0]['name']} is running. Opening {other['name']} stops it." in asked["say"], asked
        assert "motors off" in asked["say"] and "DROPS" in asked["say"] and asked["yes"] == f"Stop it and open {other['name']}", asked
        page.shot(SHOTS / "home-open-other-real.png")
        page.click("#leave-no")
        page.pump(0.3)
        assert stand.acts() == [] and notice(page)["shown"] and page.js("document.getElementById('modeask').hidden && document.getElementById('lov').hidden")
        # Stop asks with the same words, and only then stops
        page.click("#hrun-stop")
        page.wait_js("!document.getElementById('leave').hidden", 5, "the question before stopping")
        asked = page.js("({h: document.getElementById('leave-h').textContent, say: document.getElementById('leave-say').textContent, yes: document.getElementById('leave-yes').textContent})")
        assert asked["h"] == f"Stop {made[0]['name']}?" and "motors off" in asked["say"] and "DROPS" in asked["say"] and asked["yes"] == "Stop project", asked
        assert stand.acts() == []
        page.click("#leave-yes")
        wait = time.time() + 5
        while not stand.acts() and time.time() < wait:
            page.pump(0.2)
        assert stand.acts() == [{"method": "POST", "path": "/gateways/dimos/active/stop"}], stand.acts()
        page.wait_js("document.getElementById('hrun').hidden", 10, "the notice to go with the run")
        assert page.js("!document.getElementById('setup').hidden") and notice(page)["joined"] is None
        # the real run counted down too, and five seconds of it would only have joined: wait it out on a fresh visit
        stand.says(running=made[0]["id"], mode="real", since_s=30)
        stand.acts(clear=True)
        again = arrive(chrome, stand)
        try:
            again.wait_js(f"tulip.state().project === {json.dumps(made[0]['id'])} || tulip.launching === {json.dumps(made[0]['id'])}", 12, "the real run to be joined after the countdown")
            again.pump(1.0)
            assert stand.acts() == [], f"joining a real run asked the Desktop to act: {stand.acts()}"
        finally:
            chrome.close_tab(again.ident)
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_close_project_is_in_the_top_bar_and_lands_on_the_home_without_a_countdown(chrome, stand):
    made = stand.projects(3)
    stand.modules(BENCH_MODULES)
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
    stand.says(running=made[0]["id"], mode="sim", since_s=60)
    page = arrive(chrome, stand)
    try:
        page.click("#hrun-open")
        page.wait_js("tulip.ready", 40, "the project")
        page.pump(0.5)
        # one element for the project and its task; Close project is not in the bar until it is pressed
        bar = page.js("(() => { const c = document.getElementById('ptask-btn'), r = c.getBoundingClientRect(); return {text: c.textContent.trim(), visible: !!c.offsetParent, tab: c.tabIndex, disabled: c.disabled, title: c.title, closeInBar: !!document.getElementById('setup-btn'), psetInBar: !!document.getElementById('pset-btn'), h: Math.round(r.height)} })()")
        assert bar["visible"] and bar["tab"] == 0 and not bar["disabled"] and not bar["closeInBar"] and not bar["psetInBar"], bar
        assert bar["text"].startswith("Project" + made[0]["name"]) and "Task" in bar["text"] and "Close project" in bar["title"], bar
        sizes = page.js("({stop: Math.round(document.getElementById('stop').getBoundingClientRect().height), panels: Math.round(document.getElementById('panels-btn').getBoundingClientRect().height)})")
        assert sizes["stop"] == sizes["panels"], f"E-STOP and Panels differ in size: {sizes}"
        page.shot(SHOTS / "close-project-bar.png")
        # the band says the mode and has no mode buttons: the mode is chosen when a project is opened
        assert page.js("[...document.querySelectorAll('#band .btn')].filter(b => !!b.offsetParent).map(b => b.textContent.trim())") == ["Restart"], "the band offers a mode (only Restart: the same mode again)"
        assert page.js("document.getElementById('band-what').textContent") == "SIMULATION"
        # by keyboard: Enter on the pill opens its menu (Project settings, the tasks, Close project); Enter on Close project asks
        page.js("document.getElementById('ptask-btn').focus()")
        page.key("keyDown", "Enter")
        page.key("keyUp", "Enter")
        page.wait_js("!!document.getElementById('setup-btn')", 5, "the project menu")
        menu = page.js("[...document.querySelector('.menu').children].map(e => e.id || e.textContent.trim())")
        assert menu[0] == made[0]["name"] and menu[1] == "pset-btn" and menu[-1] == "setup-btn" and "Task" in menu, menu
        assert page.js("document.getElementById('setup-btn').textContent.trim()") == "Close project"
        page.js("document.getElementById('setup-btn').focus()")
        page.key("keyDown", "Enter")
        page.key("keyUp", "Enter")
        page.wait_js("!document.getElementById('leave').hidden", 5, "the Leave dialog")
        assert page.js("document.getElementById('leave-h').textContent") == f"Leave {made[0]['name']}?"
        # the owner's words, nothing else (no episode is being recorded)
        said = page.js("({say: document.getElementById('leave-say').textContent, yes: document.getElementById('leave-yes').textContent, no: document.getElementById('leave-no').textContent})")
        assert said["say"] == "By closing the project you are ending the blueprint. Make sure the arm is in its resting position.", said
        assert said["yes"] == "Leave project", said
        page.pump(0.3)
        page.shot(SHOTS / "close-project.png")
        # the chip opens the settings, not the way out
        page.click("#leave-no")
        conftest.top_menu(page, "pset-btn")
        page.wait_js("!document.getElementById('pset').hidden", 5, "the project's settings")
        page.click("#pset-no")
        # closing lands on the home; the project that winds down is not announced or counted down
        stand.acts(clear=True)
        conftest.top_menu(page, "setup-btn")
        page.click("#leave-yes")
        page.wait_js("!document.getElementById('setup').hidden && document.getElementById('setup').dataset.view === 'list'", 10, "the home")
        page.pump(2.5)
        after = notice(page)
        assert not after["shown"] and after["home"] and after["joined"] is None, after
        assert stand.acts() == [{"method": "POST", "path": "/gateways/dimos/active/stop"}], stand.acts()
        assert page.js("document.querySelectorAll('#plist .prow').length") == 3
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_a_minimised_panel_offers_to_open_it_and_a_maximised_one_to_put_it_back(chrome, stand):
    made = stand.projects(1)
    stand.modules(BENCH_MODULES)
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
    stand.says(running=made[0]["id"], mode="sim")
    page = arrive(chrome, stand)
    try:
        page.click("#hrun-open")
        page.wait_js("tulip.ready", 40, "the project")
        page.pump(0.5)
        panels = page.js("[...document.querySelectorAll('#dock .panel')].map(p => [p.dataset.id, p.dataset.title])")
        assert {"teleop", "view", "recs", "agent", "perception", "poses"} <= {i for i, _ in panels}, panels
        head = "(() => {{ const p = document.querySelector('#dock .panel[data-id=\"{id}\"]'); const mn = p.querySelector('[data-act=min]'), mx = p.querySelector('[data-act=max]'); return {{min: p.classList.contains('min'), mnLabel: mn.getAttribute('aria-label'), mnTitle: mn.title, mnIcon: mn.innerHTML, mnExpanded: mn.getAttribute('aria-expanded'), mxLabel: mx.getAttribute('aria-label'), mxTitle: mx.title, mxIcon: mx.innerHTML, mxHidden: mx.hidden, height: Math.round(p.getBoundingClientRect().height), alone: document.querySelectorAll('#dock .panel').length === 1}} }})()"
        for ident, title in panels:
            if ident == "view" or ident.startswith("cam"):
                continue   # the middle column keeps one panel open; a camera panel waits for pictures the stand-in never sends (the live check covers it)
            before = page.js(head.format(id=ident))
            assert not before["min"] and before["mnLabel"] == f"Minimise {title}" and before["mnTitle"] == "Minimise" and before["mxLabel"] == f"Maximise {title}" and before["mnExpanded"] == "true", (ident, before)
            # minimised: the same place now offers to open it again, with another icon, tooltip and name
            page.click(f'#dock .panel[data-id="{ident}"] [data-act="min"]')
            page.pump(0.2)
            small = page.js(head.format(id=ident))
            assert small["min"] and small["height"] <= 32 and small["mnLabel"] == f"Restore {title}" and small["mnTitle"] == "Restore" and small["mnIcon"] != before["mnIcon"] and small["mnExpanded"] == "false" and small["mxHidden"], (ident, small)
            if ident == "perception":
                page.shot(SHOTS / "panel-minimised.png")
            # by keyboard: the button has the focus after the press, Enter opens the panel again
            assert page.js("document.activeElement.getAttribute('aria-label')") == f"Restore {title}"
            page.key("keyDown", "Enter")
            page.key("keyUp", "Enter")
            page.pump(0.2)
            again = page.js(head.format(id=ident))
            assert not again["min"] and again["mnLabel"] == f"Minimise {title}" and again["mnIcon"] == before["mnIcon"] and not again["mxHidden"], (ident, again)
            # pressing the header of a minimised panel opens it too
            page.click(f'#dock .panel[data-id="{ident}"] [data-act="min"]')
            rect = page.rect(f'#dock .panel[data-id="{ident}"] .ph .t')
            page.mouse("mousePressed", rect["x"] + 4, rect["y"] + rect["h"] / 2, button="left", clickCount=1)
            page.mouse("mouseReleased", rect["x"] + 4, rect["y"] + rect["h"] / 2, button="left", clickCount=1)
            page.pump(0.3)
            assert not page.js(head.format(id=ident))["min"], f"pressing the header of the minimised {title} did not open it"
            # maximised: the maximise button now puts it back
            page.click(f'#dock .panel[data-id="{ident}"] [data-act="max"]')
            page.pump(0.2)
            big = page.js(head.format(id=ident))
            assert big["alone"] and big["mxLabel"] == f"Restore {title}" and big["mxTitle"] == "Restore" and big["mxIcon"] != before["mxIcon"], (ident, big)
            page.click(f'#dock .panel[data-id="{ident}"] [data-act="max"]')
            page.pump(0.2)
            back = page.js(head.format(id=ident))
            assert not back["alone"] and back["mxLabel"] == f"Maximise {title}" and back["mxIcon"] == before["mxIcon"], (ident, back)
    finally:
        stand.says()
        chrome.close_tab(page.ident)
