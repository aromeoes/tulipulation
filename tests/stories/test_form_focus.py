"""Every control of the New project form shows its whole focus ring when it is reached with the keyboard, on a
stand-in (no DimOS). The form scrolls, and the rows of arm and camera cards scroll sideways: anything at an edge of
one of them used to lose the side of its ring that stood outside it (the left of Project name and API key, the right
of the task and Detector, the top and bottom of every card)."""

from __future__ import annotations

import pytest

from test_home import SHOTS, chrome, load, stand  # noqa: F401  (fixtures)

#: Every ancestor that clips (overflow other than visible), and how much of the focused control's ring it cuts.
RING = """(() => {
  const e = document.activeElement, cs = getComputedStyle(e), r = e.getBoundingClientRect();
  const ring = (parseFloat(cs.outlineWidth) || 0) + Math.max(0, parseFloat(cs.outlineOffset) || 0);
  const cut = []; let p = e.parentElement;
  while (p && p !== document.documentElement) {
    const pcs = getComputedStyle(p);
    if (/(auto|scroll|hidden|clip)/.test(pcs.overflowX + ' ' + pcs.overflowY)) {
      const c = p.getBoundingClientRect(), bw = parseFloat(pcs.borderLeftWidth) || 0;
      const out = {left: c.left + bw - (r.left - ring), right: (r.right + ring) - (c.right - bw), top: c.top - (r.top - ring), bottom: (r.bottom + ring) - c.bottom};
      for (const k in out) if (out[k] > 0.5) cut.push((p.id || p.className) + ':' + k + ' ' + out[k].toFixed(1) + 'px');
    }
    p = p.parentElement;
  }
  return {el: e.id || e.className || e.tagName, tag: e.tagName, ring: cs.outlineStyle !== 'none' && ring > 0, visible: e.matches(':focus-visible'), cut: cut, box: [r.left, r.top, r.width, r.height]};
})()"""


@pytest.mark.parametrize("size", [(1280, 720), (1440, 900)])
def test_every_control_of_the_new_project_form_shows_its_whole_focus_ring(chrome, stand, size):
    stand.says(running="", slow_ms=0)
    stand.projects(3)
    page = load(chrome, stand, *size)
    try:
        page.click("#tab-new")
        page.wait_js("!document.getElementById('pane-new').hidden && document.querySelectorAll('#arms .arm:not(.skel)').length >= 3", 10, "the form")
        page.pump(1.0)
        page.js("document.getElementById('tab-open').focus()")
        seen, shot_of = [], {}
        for _ in range(30):
            page.key("keyDown", "Tab")
            page.key("keyUp", "Tab")
            page.pump(0.15)
            now = page.js(RING)
            if not page.js("document.getElementById('pane-new').contains(document.activeElement)") or (seen and now["el"] == seen[0]["el"] and now["box"] == seen[0]["box"]):
                break
            seen.append(now)
            if now["tag"] in ("INPUT", "SELECT") and now["el"] not in shot_of and size == (1280, 720):
                from PIL import Image

                whole = SHOTS / f"_focus-{now['el']}.png"
                page.shot(whole)
                picture = Image.open(whole)
                scale = picture.width / page.js("innerWidth")
                x, y, w, h = now["box"]
                picture.crop((int((x - 14) * scale), int((y - 30) * scale), int((x + w + 14) * scale), int((y + h + 12) * scale))).save(SHOTS / f"focus-{now['el']}.png")
                whole.unlink()
                shot_of[now["el"]] = True
        names = [s["el"] for s in seen]
        assert {"pname", "goal", "pkey", "np-det", "launch"} <= set(names), names
        assert sum(1 for s in seen if "arm" in str(s["el"])) >= 3, f"the arm cards are not reached with Tab: {names}"
        for s in seen:
            assert s["visible"] and s["ring"], f"{s['el']} shows no focus ring when reached with Tab: {s}"
            assert not s["cut"], f"the focus ring of {s['el']} is cut: {s['cut']}"
    finally:
        chrome.close_tab(page.ident)
