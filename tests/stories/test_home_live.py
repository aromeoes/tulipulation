"""P7, live: the home card, joining a running project after a visible countdown, Close project, and Restore on
minimised and maximised panels. test_home.py checks the same and more on a stand-in Desktop (30 projects, a slow
server, every way of answering the countdown); this one is the real app with a real run."""

from __future__ import annotations

import json
import time

from conftest import APP, OUT, SCREENS, api, in_simulation, point, show_projects, story, story_project, wait_until, top_menu

SHOTS = SCREENS / "home"


def notice(page) -> dict:
    return page.js("(() => { const h = document.getElementById('hrun'); return {shown: !h.hidden, counting: h.dataset.count === 'on', text: h.textContent.replace(/\\s+/g, ' ').trim(), count: document.getElementById('hrun-count').textContent} })()")


def test_P7_the_home_card_a_running_project_and_close_project(page, dimos):
    SHOTS.mkdir(parents=True, exist_ok=True)
    project = story_project()
    if dimos.active().get("running"):
        dimos.stop()
        wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    story("P7")
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('setup').hidden && !tulip.launching", 120, "the home")
    page.pump(1.0)
    # one card: the mark and the name, then two choices of equal standing; the list of projects scrolls inside it
    home = page.js("(() => { const c = document.querySelector('#setup .hwrap').getBoundingClientRect(), l = document.getElementById('plist'); const heads = ['hstart-h', 'hopen-h'].map(id => { const e = document.getElementById(id), cs = getComputedStyle(e); return [e.tagName, e.textContent, cs.fontSize, cs.fontWeight, Math.round(e.getBoundingClientRect().x)] }); return {card: [Math.round(c.width), Math.round(c.height)], inside: c.top >= 0 && c.bottom <= innerHeight, page_scrolls: document.documentElement.scrollHeight > innerHeight + 1, heads, primaries: [...document.querySelectorAll('#setup .btn.pri')].filter(b => b.offsetParent).map(b => b.textContent.trim()), rows: document.querySelectorAll('#plist .prow:not(.skel)').length, list_scrolls: l.scrollHeight > l.clientHeight + 1, notice: !document.getElementById('hrun').hidden, text: document.getElementById('setup').textContent} })()")
    listed = len(api("GET", "projects")["projects"])
    assert home["inside"] and not home["page_scrolls"] and home["card"][0] <= 780 and home["card"][1] <= 700, home
    assert [h[1] for h in home["heads"]] == ["Start new project", "Open project"] and home["heads"][0][0] == home["heads"][1][0] and home["heads"][0][2:] == home["heads"][1][2:], home["heads"]
    assert home["primaries"] == ["New project"] and "Pick an arm" not in home["text"] and not home["notice"], home
    assert home["rows"] == listed and (home["list_scrolls"] or listed <= 12), home
    point(page, "#hstart", 3.0, "start a new project")
    point(page, "#plist", 3.0, "or open one: the list scrolls inside the card")
    page.shot(SHOTS / "live-home.png")
    # the New project form opens in the same card, whole, with the detector as a plain field
    card = page.rect("#setup .hwrap")
    page.click("#tab-new")
    page.wait_js("!document.getElementById('pane-new').hidden && document.querySelectorAll('#arms .arm:not(.skel)').length >= 3", 20, "the form")
    page.pump(1.5)
    form = page.js("(() => { const f = document.querySelector('#setup .hform'), s = document.getElementById('np-det'), r = s.getBoundingClientRect(), rf = f.getBoundingClientRect(); return {over: f.scrollHeight - f.clientHeight, detector: [...s.options].map(o => o.textContent), in_sight: r.top >= rf.top && r.bottom <= rf.bottom, folded: document.querySelectorAll('#pane-new details').length} })()")
    assert page.rect("#setup .hwrap") == card, "the card changed between the list and the form"
    assert form["over"] <= 0 and form["in_sight"] and form["folded"] == 0 and len(form["detector"]) == 3 and "(DimOS default)" in form["detector"][0], form
    point(page, "#np-det", 3.0, "the detector: a plain field of the form")
    page.shot(SHOTS / "live-new-project.png")
    page.click("#tab-open")
    show_projects(page)
    # opening a project from this page: no countdown, it starts
    page.click(f'[data-project="{project["id"]}"]')
    in_simulation(page)
    page.wait_js("tulip.ready", 400, "the project")
    page.wait_js("tulip.live.images[0] > 3", 60)
    run = dimos.active()["runId"]
    # arriving while it runs: the home says so, counts five seconds down, and Stay here keeps the home
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('hrun').hidden", 60, "the running project on the home")
    said = notice(page)
    assert said["counting"] and project["name"] in said["text"] and "SIMULATION" in said["text"].upper() and "Opening in" in said["count"], said
    assert page.js("!tulip.ready"), "the page joined the running project without showing the home"
    point(page, "#hrun", 2.0, "a project is running: it opens in five seconds")
    page.shot(SHOTS / "live-running.png")
    # a press on another project's row during the countdown lands on that row: the home does not move under the pointer
    other = next(p for p in api("GET", "projects")["projects"] if p["id"] != project["id"])
    boxes = [page.rect("#hrun"), page.rect(f'[data-project="{other["id"]}"]')]
    page.click(f'[data-project="{other["id"]}"]')
    page.pump(0.4)
    assert [page.rect("#hrun"), page.rect(f'[data-project="{other["id"]}"]')] == boxes, "the home moved when the countdown was answered"
    assert page.js("!document.getElementById('leave').hidden && document.getElementById('leave').dataset.then") == "open-other", "the press on another project's row did nothing"
    assert project["name"] in page.js("document.getElementById('leave-say').textContent")
    page.click("#leave-no")
    page.pump(6.5)
    stayed = notice(page)
    assert stayed["shown"] and not stayed["counting"] and page.js("!tulip.ready && !document.getElementById('setup').hidden"), stayed
    assert dimos.active()["runId"] == run, "Stay here stopped or restarted the project"
    # arriving again and doing nothing: it opens by itself after the countdown, the same run
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.booted && !document.getElementById('hrun').hidden", 60, "the running project on the home")
    began = time.time()
    page.wait_js("tulip.ready", 30, "the project to open after the countdown")
    took = time.time() - began
    assert 3.5 < took < 12.0 and dimos.active()["runId"] == run, f"it opened after {took:.1f} s"
    page.wait_js("tulip.live.images[0] > 3", 60)
    # a minimised panel offers Restore, a maximised one too; both bring the layout back
    panels = {}
    for ident in ("poses", "cam0", "agent"):
        sel = f'#dock .panel[data-id="{ident}"]'
        before = page.rect(sel)
        page.click(f'{sel} [data-act="min"]')
        page.pump(0.5)
        small = page.js(f"(() => {{ const p = document.querySelector('{sel}'), b = p.querySelector('[data-act=min]'); return {{h: Math.round(p.getBoundingClientRect().height), title: b.title, state: b.dataset.state}} }})()")
        assert small["title"] == "Restore" and small["state"] == "min" and small["h"] < before["h"] / 2, (ident, small)
        if ident == "poses":
            point(page, f'{sel} [data-act="min"]', 2.5, "minimised: the control now restores")
        page.click(f'{sel} [data-act="min"]')
        page.pump(0.5)
        assert abs(page.rect(sel)["h"] - before["h"]) < 3, f"{ident} did not come back from minimised"
        page.click(f'{sel} [data-act="max"]')
        page.pump(0.5)
        big = page.js(f"(() => {{ const p = document.querySelector('{sel}'), b = p.querySelector('[data-act=max]'); return {{w: Math.round(p.getBoundingClientRect().width), title: b.title, state: b.dataset.state}} }})()")
        assert big["title"] == "Restore" and big["state"] == "max" and big["w"] > before["w"] * 1.5, (ident, big)
        page.click(f'{sel} [data-act="max"]')
        page.pump(0.5)
        after = page.rect(sel)
        assert abs(after["w"] - before["w"]) < 3 and abs(after["h"] - before["h"]) < 3, f"{ident} did not come back from maximised"
        panels[ident] = {"minimised": small, "maximised": big}
    # Close project, in the top bar: it asks, stops the project and lands on the home with nothing running
    bar = page.js("(() => { const c = document.getElementById('ptask-btn'); return {text: c.textContent.trim(), visible: !!c.offsetParent, closeInBar: !!document.getElementById('setup-btn')} })()")
    assert bar["visible"] and bar["text"].startswith("Project") and "Task" in bar["text"] and not bar["closeInBar"], bar   # Close project is in the pill's menu
    point(page, "#ptask-btn", 3.0, "the project, its task and Close project")
    top_menu(page, "setup-btn")
    page.wait_js("!document.getElementById('leave').hidden", 5, "the question")
    page.click("#leave-yes")
    page.wait_js("!document.getElementById('setup').hidden", 30, "the home")
    wait_until(lambda: not dimos.active().get("running"), 60, "the project to stop")
    page.pump(1.5)
    end = notice(page)
    assert not end["shown"] and page.js("!tulip.ready && !tulip.launching"), end
    page.shot(SHOTS / "live-closed.png")
    (OUT / "P7_home.json").write_text(json.dumps({"home": {k: v for k, v in home.items() if k != "text"}, "form": form, "notice": said["text"], "opened_after_s": round(took, 1), "panels": panels}, indent=1))
    story()
