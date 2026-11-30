"""An open page follows the project that is running, whoever started it.

Found by the owner: with the app open in their browser while another page opened another project, the cameras and
objects kept moving (the topics have the same names) but the arm stood still (its joint names were another arm's).
"""

from __future__ import annotations

from conftest import APP, api, open_project, story_project, top_menu
from test_slice4 import ensure


def shown(page) -> dict:
    return page.js("({project: tulip.state().project, ready: !!tulip.ready, setup: !document.getElementById('setup').hidden, joints: Object.keys(tulip.live.joints).filter(n => /joint\\d/.test(n)).length, drawn: tulip.world() ? Object.keys(tulip.world().arm.joints).length : 0, wrong: !!tulip.wrongArm, followed: tulip.followed || null})")


def test_an_open_page_follows_the_running_project(page, browser, dimos):
    a = page
    first = story_project()                                   # a Seeed B601-DM project
    open_project(a, dimos, first)
    assert shown(a)["project"] == first["id"] and shown(a)["joints"] == 6
    b, tab = browser.new_tab(APP)
    try:
        b.wait_js("!!window.tulip && tulip.booted", 30, "the second page")
        # page B opens a project with another arm
        second = ensure(b, dimos, "Bench xArm7", "xarm7", [{"type": "oak"}])
        assert second["id"] != first["id"]
        try:
            a.js("1", 20)
        except Exception as error:   # the page behind does not answer: say where its script is
            raise AssertionError(f"page A stopped answering while page B opened a project ({error!r}); its script is at: {a.where()}") from error
        a.wait_js(f"tulip.ready && tulip.state().project === {second['id']!r}", 120, "page A to follow to the xArm7 project")
        a.wait_js("Object.keys(tulip.live.joints).filter(n => /joint\\d/.test(n)).length === 7 && tulip.live.images[0] > 3", 60, "page A's streams of the new project")
        state = shown(a)
        assert not state["wrong"] and not state["setup"], state
        assert a.js("document.getElementById('setup-name').textContent") == second["name"]
        assert a.js("document.getElementById('band-hw-txt').textContent").find("xArm7") >= 0
        # the arm page A draws is the xArm7 and it moves when the arm is jogged (from page B)
        assert a.js("!!tulip.world().arm.joints['joint7'] || !!tulip.world().arm.joints['arm/joint7']"), "page A does not draw a 7 joint arm"
        a.call("Page.bringToFront")   # a page in the background does not draw (the browser stops its frames)
        a.pump(1.0)
        before = a.js("[tulip.world().tcpPose().x, tulip.world().tcpPose().y, tulip.world().tcpPose().z]")
        b.call("Page.bringToFront")
        b.key_hold("d", 1.5)
        a.call("Page.bringToFront")
        a.pump(1.0)
        after = a.js("[tulip.world().tcpPose().x, tulip.world().tcpPose().y, tulip.world().tcpPose().z]")
        assert sum((after[i] - before[i]) ** 2 for i in range(3)) ** 0.5 > 0.01, f"page A's drawn arm did not move: {before} -> {after}"
        # the same project restarted from page B: page A picks up the new run
        run = dimos.active()["runId"]
        marked = a.js("Date.now()")
        b.js("tulip.relaunch()")
        b.wait_js("tulip.ready", 300, "page B's restart")
        assert dimos.active()["runId"] != run
        a.wait_js(f"tulip.ready && tulip.state().project === {second['id']!r} && tulip.followed && tulip.followed.at > {marked}", 120, "page A to follow the restart")   # as "restarting", "restarted" or, if it saw the gap, "started elsewhere"
        count = a.js("tulip.live.images[0]")
        a.wait_js(f"tulip.live.images[0] > {count} + 5 && Object.keys(tulip.live.joints).length > 0", 60, "page A's streams of the new run")
        # page B leaves the project: page A shows the project list
        top_menu(b, "setup-btn")
        b.click("#leave-yes")
        # page A is looked at again: a page hidden for long has its timers slowed by the browser to one a minute
        # (Chrome's intensive throttling), and it needs two looks at the gateway to be sure the run is gone; in the
        # recorded run of 2026-11-23 page A had been hidden long enough for that to take more than the 60 s waited
        a.call("Page.bringToFront")
        a.wait_js("!document.getElementById('setup').hidden && !tulip.state().project && document.getElementById('setup').dataset.view === 'list'", 60, "page A to show the project list")
        assert not dimos.active().get("running")
    finally:
        browser.close_tab(tab)
