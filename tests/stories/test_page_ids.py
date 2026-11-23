"""Every id in the page exists once. The page's scripts find elements by id: a second element with the same id takes
the first one's handlers. On 2026-11-22 a new strip in the 3D view was given the id of the button that is held to
connect the real arm, and for a few minutes (offline, before any person saw it) the strip carried that button's
handler. Without the app."""

from __future__ import annotations

import collections
from pathlib import Path
import re

REPO = Path(__file__).resolve().parents[2]


def test_no_id_is_used_twice_in_the_page():
    page = (REPO / "frontend" / "index.html").read_text()
    ids = re.findall(r'\sid="([^"]+)"', page)
    twice = sorted(name for name, count in collections.Counter(ids).items() if count > 1)
    assert not twice, f"ids used more than once in index.html: {twice}"


def test_the_button_that_connects_the_real_arm_is_the_only_thing_that_does():
    page = (REPO / "frontend" / "index.html").read_text()
    held = re.findall(r'<(\w+)[^>]*\sid="hold"', page)
    assert held == ["button"], f"the element held to connect the real arm is {held}"
    script = (REPO / "frontend" / "app.js").read_text()
    assert script.count("goReal();") == 1, "connecting the real arm is started from more than one place in the page"
