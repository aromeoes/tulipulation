"""The 3D view's "Table gap" (gap.js), asked for on 2026-11-27 to compare what the app believes with a ruler: the
distance from the drawn gripper's lowest point down to the table. Offline, from the page's source; checked live on the
real OpenYAM with a browser (docs/real-hardware.md)."""

from __future__ import annotations

from pathlib import Path

PAGE = Path(__file__).resolve().parents[2] / "frontend"


def test_the_3d_view_has_the_toggle_and_its_note_off_by_default():
    html = (PAGE / "index.html").read_text()
    head = html[html.index('<span class="t">3D view</span>'):]
    head = head[: head.index('id="mainbox"')]
    assert 'id="gap-btn" aria-pressed="false"' in head and ">Table gap</button>" in head, "the button sits in the 3D view's header"
    assert '<div class="gapnote" id="gap-note" hidden></div>' in html, "not a live region: it changes 6 times a second and holds a checkbox"
    assert html.index('<script src="layers.js"></script>') < html.index('<script src="gap.js"></script>'), "loads with the other layers"
    for token in ("var(--panel)", "var(--ink)", "var(--line)", "var(--accent)", "var(--stop)"):
        assert token in html[html.index(".gapnote{"): html.index(".gapnote{") + 600], f"the note uses the theme's {token}"


def test_it_measures_the_gripper_s_parts_against_the_table_the_app_uses():
    js = (PAGE / "gap.js").read_text()
    # the gripper's parts: the link its joint hangs from, everything on it (the fingers, the tip); the tip's link else
    assert "arm.joints[name] || arm.joints[name.split('/').pop()]" in js and "arm.links[J.j.parent]" in js and "W.tcp.parent" in js
    # every vertex of those meshes, in the world frame (z up): the lowest point
    assert "W.world.matrixWorld).invert()" in js and "fromBufferAttribute(p, i).applyMatrix4(m)" in js
    # the table: the real arm's calibrated one (what the table depth and the grasps use), else z 0
    assert "tulip.real === 'real' && z !== null" in js and "cal.table_z" in js and "Math.abs(cal.table_z) <= 0.06" in js
    # off by default, the choice remembered, the numbers for checks
    assert "localStorage.getItem('tulip.gap') === '1'" in js and "tulip.gap = {" in js
    assert "—" not in js, "no dashes in what it says"


def test_the_note_is_short_and_has_a_line_checkbox():
    """The owner's words (2026-11-30): "140 mm from lowest point down to table", and a checkbox to take the line out of the
    3D view. Built once, so the checkbox keeps its clicks; the table's height and the gap to z 0 are in the tooltip."""
    js = (PAGE / "gap.js").read_text()
    assert "' from lowest point down to table'" in js and "box2.type = 'checkbox'; box2.id = 'gap-line'" in js and "' Line'" in js
    assert "group.visible = gap.line;" in js and "localStorage.setItem('tulip.gap.line'" in js
    assert "if (noteBits) return noteBits;" in js, "the note is built once"
