"""Between any two stacked panels, in every column and every layout, the same separator: 5 px of the line colour,
made by the same rule (.hs). On a stand-in (no DimOS). The owner saw none between Agent, Perception and Poses
(2026-11-23); in the default layout all three columns measured the same; beside a minimised panel the gap was 1 px."""

from __future__ import annotations

import json

from test_chat_panel import SESSION, TALK, TURN, open_chat
from test_home import SHOTS as HOME_SHOTS, chrome, stand  # noqa: F401  (fixtures)

SHOTS = HOME_SHOTS.parent / "layout"
GAPS = """(() => [...document.querySelectorAll('#dock > .dcol')].map(col => { const kids = [...col.children];
  return kids.map((e, i) => e.classList.contains('panel') ? null : {cls: e.className, h: Math.round(e.getBoundingClientRect().height), colour: getComputedStyle(e).backgroundColor,
    between: [kids[i - 1] && kids[i - 1].dataset.id, kids[i + 1] && kids[i + 1].dataset.id]}).filter(Boolean) }))()"""


def gaps(page) -> list:
    return page.js(GAPS)


def same(page, where: str) -> list:
    found = gaps(page)
    flat = [g for col in found for g in col]
    assert flat, f"{where}: no separator at all: {found}"
    assert all(g["h"] == 5 and g["colour"] == "rgb(214, 214, 214)" and g["cls"].startswith("hs") for g in flat), f"{where}: {json.dumps(found)}"
    return found


def test_every_column_separates_its_stacked_panels_the_same_way(chrome, stand):
    page = open_chat(chrome, stand, TALK, {"working": False, "doing": None, "turn": None, "last": TURN, "session": dict(SESSION)}, [TURN])
    try:
        default = same(page, "the default layout")
        assert [len(col) for col in default] == [2, 1, 1], default          # cam / perception / teleop; view / recordings; agent / poses
        assert default[0][0]["between"] == ["cam0", "perception"] and default[0][1]["between"] == ["perception", "teleop"], default[0]
        assert default[2][0]["between"] == ["agent", "poses"], default[2]
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.shot(SHOTS / "separators.png")
        # a panel minimised, in the right column and in the left one
        page.click('#dock .panel[data-id="perception"] [data-act="min"]')
        page.click('#dock .panel[data-id="teleop"] [data-act="min"]')
        page.pump(0.4)
        same(page, "with panels minimised")
        page.click('#dock .panel[data-id="perception"] [data-act="min"]')
        page.click('#dock .panel[data-id="teleop"] [data-act="min"]')
        # maximised: one panel, nothing to separate; back, all separators as before
        page.click('#dock .panel[data-id="agent"] [data-act="max"]')
        page.pump(0.3)
        assert sum(len(col) for col in gaps(page)) == 0
        page.click('#dock .panel[data-id="agent"] [data-act="max"]')
        page.pump(0.3)
        assert same(page, "after maximise and back") == default
        # a panel closed and reopened from the Panels menu
        page.click('#dock .panel[data-id="poses"] [data-act="close"]')
        page.pump(0.3)
        page.click("#panels-btn") if page.js("!!document.getElementById('panels-btn')") else page.js("[...document.querySelectorAll('.top .btn')].find(b => b.textContent.trim() === 'Panels').click()")
        page.pump(0.3)
        page.js("[...document.querySelectorAll('.menu button, .menu [role=menuitemcheckbox], .menu label')].find(b => /Poses/.test(b.textContent)).click()")
        page.pump(0.5)
        after = same(page, "after Poses was reopened from the Panels menu")
        assert any("poses" in g["between"] for col in after for g in col), after
    finally:
        stand.says()
        chrome.close_tab(page.ident)
