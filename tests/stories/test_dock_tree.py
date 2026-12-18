"""The dock as a tree of splits (2026-11-30). The owner tried to put the wrist camera beside the 3D view with the
recordings across both below; with columns only, the camera took a whole column and the recordings stayed under the
view alone. Now dropping on a panel's side splits that panel's place, the dock's outer edges take a panel across the
whole width or height, and while dragging one placeholder shows where the panel will land, with words. On a stand-in."""

from __future__ import annotations

from test_chat_panel import SESSION, TALK, TURN, open_chat
from test_home import SHOTS as HOME_SHOTS, chrome, stand  # noqa: F401  (fixtures)

SHOTS = HOME_SHOTS.parent / "layout"
BOXES = """(() => Object.fromEntries([...document.querySelectorAll('#dock .panel')].map(p => { const r = p.getBoundingClientRect();
  return [p.dataset.id, {l: Math.round(r.left), t: Math.round(r.top), r: Math.round(r.right), b: Math.round(r.bottom)}]; })))()"""
GHOST = """(() => { const g = document.querySelector('.dropghost'); if (!g || g.hidden) return null; const r = g.getBoundingClientRect();
  return {l: Math.round(r.left), t: Math.round(r.top), r: Math.round(r.right), b: Math.round(r.bottom), say: g.textContent}; })()"""


def drag(page, panel: str, x: float, y: float, release: bool = True):
    """Press a panel's header, move to (x, y) in steps, read the placeholder there, and drop (or not)."""
    head = page.rect(f'#dock .panel[data-id="{panel}"] .ph .t')
    x0, y0 = head["x"] + head["w"] / 2, head["y"] + head["h"] / 2
    page.mouse("mouseMoved", x0, y0)
    page.mouse("mousePressed", x0, y0, button="left", clickCount=1)
    for k in range(1, 9):
        page.mouse("mouseMoved", x0 + (x - x0) * k / 8, y0 + (y - y0) * k / 8, button="left", buttons=1)
        page.pump(0.03)
    page.pump(0.2)
    ghost = page.js(GHOST)
    if release:
        page.mouse("mouseReleased", x, y, button="left", clickCount=1)
        page.pump(0.4)
    return ghost


def test_the_camera_beside_the_view_and_the_recordings_across_both_below(chrome, stand):  # noqa: F811
    page = open_chat(chrome, stand, TALK, {"working": False, "doing": None, "turn": None, "last": TURN, "session": dict(SESSION)}, [TURN])
    try:
        page.pump(0.5)
        before = page.js(BOXES)
        view = before["view"]
        # the camera onto the left part of the 3D view: the placeholder is the view's left half, and says so
        ghost = drag(page, "cam0", view["l"] + (view["r"] - view["l"]) * 0.12, (view["t"] + view["b"]) / 2)
        assert ghost and abs(ghost["l"] - view["l"]) <= 2 and abs(ghost["r"] - (view["l"] + view["r"]) / 2) <= 2, ghost
        assert abs(ghost["t"] - view["t"]) <= 2 and abs(ghost["b"] - view["b"]) <= 2, ghost
        assert "left of 3D view" in ghost["say"], ghost
        after = page.js(BOXES)
        cam, view, recs = after["cam0"], after["view"], after["recs"]
        assert abs(cam["t"] - view["t"]) <= 2 and cam["r"] < view["l"], f"the camera is beside the view: {cam} {view}"
        assert recs["t"] > max(cam["b"], view["b"]), f"the recordings are below both: {recs}"
        assert abs(recs["l"] - cam["l"]) <= 2 and abs(recs["r"] - view["r"]) <= 2, f"the recordings span both: {recs} {cam} {view}"
        assert not page.js("!!document.querySelector('.dropghost')"), "the placeholder goes with the drop"
        tree = page.js("tulip.dockTree()")
        middle = next(k for k in tree["kids"] if k.get("kids") and any(x.get("id") == "recs" for x in k["kids"]))
        assert middle["d"] == "col" and middle["kids"][0]["d"] == "row" and [x["id"] for x in middle["kids"][0]["kids"]] == ["cam0", "view"], tree
        page.shot(SHOTS / "camera-beside-view.png")

        # the Poses panel onto the dock's bottom edge: across the whole width
        dock = page.rect("#dock")
        ghost = drag(page, "poses", dock["x"] + dock["w"] / 2, dock["y"] + dock["h"] - 8)
        assert ghost and "across the whole width, at the bottom" in ghost["say"], ghost
        assert abs(ghost["l"] - dock["x"]) <= 2 and abs(ghost["r"] - (dock["x"] + dock["w"])) <= 2, ghost
        poses = page.js(BOXES)["poses"]
        assert abs(poses["l"] - dock["x"]) <= 2 and abs(poses["r"] - (dock["x"] + dock["w"])) <= 2 and poses["b"] >= dock["y"] + dock["h"] - 2, poses
        assert page.js("tulip.dockTree().d") == "col"
        page.shot(SHOTS / "poses-across-the-bottom.png")

        # Escape cancels a drag: nothing moves
        layout = page.js("JSON.stringify(tulip.dockTree())")
        agent = page.js(BOXES)["agent"]
        drag(page, "agent", (agent["l"] + agent["r"]) / 2 - 200, agent["t"] + 120, release=False)
        page.key("keyDown", "Escape")
        page.key("keyUp", "Escape")
        page.mouse("mouseReleased", (agent["l"] + agent["r"]) / 2 - 200, agent["t"] + 120, button="left", clickCount=1)
        page.pump(0.3)
        assert page.js("JSON.stringify(tulip.dockTree())") == layout and not page.js("!!document.querySelector('.dropghost')")
        # every panel is still in the dock once, and resizing still works between the camera and the view
        ids = page.js("[...document.querySelectorAll('#dock .panel')].map(p => p.dataset.id)")
        assert len(ids) == len(set(ids)) and {"cam0", "view", "recs", "poses", "agent", "teleop", "perception"} <= set(ids), ids
        sep = page.js("(() => { const v = document.querySelector('#dock .panel[data-id=\"view\"]'), s = v.previousElementSibling; const r = s.getBoundingClientRect(); return {cls: s.className, x: r.left + r.width / 2, y: r.top + r.height / 2}; })()")
        assert sep["cls"] == "vs", sep
        width0 = page.js(BOXES)["cam0"]["r"] - page.js(BOXES)["cam0"]["l"]
        page.mouse("mouseMoved", sep["x"], sep["y"])
        page.mouse("mousePressed", sep["x"], sep["y"], button="left", clickCount=1)
        page.mouse("mouseMoved", sep["x"] + 80, sep["y"], button="left", buttons=1)
        page.mouse("mouseReleased", sep["x"] + 80, sep["y"], button="left", clickCount=1)
        page.pump(0.3)
        width1 = page.js(BOXES)["cam0"]["r"] - page.js(BOXES)["cam0"]["l"]
        assert 70 <= width1 - width0 <= 90, (width0, width1)

        # the Panels menu: an open eye for a shown panel, a closed one for a hidden panel, no words (2026-11-30)
        page.js("document.getElementById('panels-btn').click()")
        page.pump(0.3)
        items = page.js("[...document.querySelectorAll('.menu button.peye')].map(b => ({panel: b.dataset.panel, shown: b.dataset.shown, pressed: b.getAttribute('aria-pressed'), text: b.textContent.trim(), eye: !!b.querySelector('.eye svg'), open: !!b.querySelector('.eye svg circle'), slash: b.querySelectorAll('.eye svg path').length === 2}))")
        assert items and all(i["eye"] for i in items), items
        assert not [i for i in items if "shown" in i["text"] or "hidden" in i["text"]], "words instead of the eye"
        recs = next(i for i in items if i["panel"] == "recs")
        assert recs["shown"] == "1" and recs["pressed"] == "true" and recs["open"] and not recs["slash"], recs   # open eye: the outline and the circle
        page.js("[...document.querySelectorAll('.menu button.peye')].find(b => b.dataset.panel === 'recs').click()")
        page.pump(0.3)
        page.js("document.getElementById('panels-btn').click()")
        page.pump(0.3)
        recs = page.js("(() => { const b = [...document.querySelectorAll('.menu button.peye')].find(b => b.dataset.panel === 'recs'); return {shown: b.dataset.shown, title: b.title, open: !!b.querySelector('.eye svg circle'), slash: b.querySelectorAll('.eye svg path').length === 2}; })()")
        assert recs == {"shown": "0", "title": "Hidden: press to show it", "open": False, "slash": True}, recs   # closed eye: the outline and a slash
        assert not page.js("!!document.querySelector('#dock .panel[data-id=\"recs\"]')")
        page.shot(SHOTS / "panels-menu-eyes.png")
    finally:
        stand.says()
        chrome.close_tab(page.ident)
