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

from browser import Browser

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SHOTS = REPO / "docs" / "screens" / "home"

#: Injected before the page's first script: every frame for six seconds, where the home's main elements are.
RECORDER = """
window.__frames = [];
(function () {
  var t0 = performance.now();
  function box(sel) { var e = document.querySelector(sel); if (!e) return null; var s = getComputedStyle(e); if (s.visibility === 'hidden' || s.display === 'none' || e.closest('[hidden]')) return null;
    var r = e.getBoundingClientRect(); return r.width && r.height ? [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)] : null; }
  function frame() {
    var home = document.getElementById('setup');
    window.__frames.push({ t: Math.round(performance.now() - t0), home: home ? { hidden: home.hidden, state: home.dataset.state, view: home.dataset.view } : null,
      mark: box('#setup .hbrand img'), name: box('#setup .hname'), start: box('#tab-new'), heading: box('#hopen-h'), list: box('#plist'), form: box('#pane-new'),
      rows: document.querySelectorAll('#plist .prow:not(.skel)').length, skeleton: document.querySelectorAll('#plist .prow.skel').length, overlay: box('#lov') });
    if (performance.now() - t0 < 6000) requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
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

    def says(self, running: str = "", slow_ms: int = 0) -> None:
        get(f"{self.url}/__stand?running={running}&slow_ms={slow_ms}")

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
        assert len(seen) > 10, f"the recorder did not run: {len(seen)} frames"   # the first frame is the first the browser drew
        # from the first frame to idle: the mark, the name, the action, the heading and the list each had one box
        for key in ("mark", "name", "start", "heading", "list"):
            boxes = steady(seen, key)
            assert len(boxes) == 1, f"{key} changed its box while the page loaded: {boxes}"
        # no view was shown and then replaced: the form never appeared, the view never changed, no reload
        assert all(f["form"] is None for f in seen), "the New project form was on the screen while the page loaded"
        assert {f["home"]["view"] for f in seen if f["home"]} == {"list"}
        states = [f["home"]["state"] for f in seen if f["home"]]
        assert states[0] == "boot" and states[-1] == "home" and states == sorted(states), f"the home's state went {sorted(set(states))}"
        # before the page knew, only the mark and the name were there; the list came once, already filled
        early = [f for f in seen if f["home"] and f["home"]["state"] == "boot"]
        assert early and all(f["start"] is None and f["list"] is None and f["mark"] is not None for f in early)
        shown = [f for f in seen if f["list"] is not None]
        assert shown and all(f["rows"] == 12 and f["skeleton"] == 0 for f in shown), "the list was first shown empty or as a skeleton on a fast server"
        # what is on it
        said = page.js("({mark: document.querySelector('#setup .hbrand img').getAttribute('src'), drawn: document.querySelector('#setup .hbrand img').naturalWidth > 0, name: document.querySelector('#setup .hname').textContent, start: document.getElementById('tab-new').textContent, heading: document.getElementById('hopen-h').textContent, count: document.getElementById('pcount').textContent})")
        assert said == {"mark": "assets/dimensional-symbol.svg", "drawn": True, "name": "Tulipulation", "start": "Start new project", "heading": "Open project", "count": "12 projects"}, said
        box = page.js("(() => { const s = document.getElementById('tab-new').getBoundingClientRect(), l = document.getElementById('plist').getBoundingClientRect(), m = document.querySelector('#setup .hbrand img').getBoundingClientRect(), w = document.querySelector('#setup .hwrap').getBoundingClientRect(), a = document.getElementById('app').getBoundingClientRect(); return {start: [s.x, s.y, s.width, s.height], list: [l.x, l.y, l.width, l.height], mark: [m.x, m.y], wrap: [w.x, w.right], app: [a.x, a.right]} })()")
        assert box["start"][3] >= 48 and box["start"][1] < box["list"][1] and box["mark"][1] < box["start"][1], box
        assert abs((box["wrap"][0] - box["app"][0]) - (box["app"][1] - box["wrap"][1])) <= 1, f"the content's left and right edges are not equal: {box}"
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
        assert said["rows"] == 0 and "No projects yet" in said["empty"] and said["start"] and said["form"] and said["count"] == "" and not said["cols"], said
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
        page.click("#tab-new")
        page.wait_js("!document.getElementById('pane-new').hidden && document.getElementById('pane-open').hidden", 5, "the form")
        form = page.js("({view: document.getElementById('setup').dataset.view, title: document.getElementById('hnew-h').textContent, back: document.getElementById('tab-open').textContent.trim(), focus: document.activeElement.id, create: document.getElementById('launch').textContent, page: document.scrollingElement.scrollHeight <= innerHeight, arms: document.querySelectorAll('#arms .arm').length})")
        assert form == {"view": "new", "title": "New project", "back": "Projects", "focus": "pname", "create": "Create project", "page": True, "arms": 3}, form
        assert page.rect("#setup .hbrand img") == mark, "the mark moved between the list and the form"
        create = page.rect("#launch")
        assert create["y"] + create["h"] <= 720, "Create project is below the screen"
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


def test_a_running_project_is_joined_without_the_home_showing_first(chrome, stand):
    made = stand.projects(3)
    stand.says(running=made[1]["id"], slow_ms=0)
    page, ident = chrome.new_tab("about:blank", 1440, 900)
    try:
        page.guard = None
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": RECORDER})
        page.goto(stand.url + "/")
        page.wait_js("!!window.tulip && tulip.booted", 30, "the page to have decided")
        page.pump(1.0)
        seen = frames(page)
        assert all(f["start"] is None and f["list"] is None and f["form"] is None for f in seen), "the home's action or list was on the screen before the running project"
        assert {f["home"]["state"] for f in seen if f["home"] and not f["home"]["hidden"]} <= {"boot"}
        now = page.js("({home: document.getElementById('setup').hidden, joining: tulip.launching, project: tulip.state().project, overlay: document.getElementById('lov-h').textContent})")
        assert now["home"] and made[1]["id"] in (now["joining"], now["project"]), f"the running project was not joined: {now}"
        assert now["project"] == made[1]["id"] or now["overlay"] == f"Joining {made[1]['name']}", now
    finally:
        stand.says(running="", slow_ms=0)
        chrome.close_tab(ident)
