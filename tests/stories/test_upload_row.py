"""The cloud in a recordings row, in every state, on a stand-in (no DimOS, no cloud, nothing uploaded): the look the
owner chose on 2026-11-23 from dim-playground/cloud-flow-variations (U2's written Upload button, U3 for the rest).

The episodes and the cloud's answers are put into the page; the row is the app's own code. Not uploaded: a small
"Upload" button. Signed out: the same button, off, with the reason in its tooltip. Queued: an empty track along the
row's bottom edge. Uploading: a Cobalt line growing along that edge, the percent where the button was, the row not
drawn again while it grows. Uploaded: one Verdant flash, then a plain grey arrow that is the link to that recording.
Failed: the line stopped in Ember, the reason in the row, retry where the button was.
"""

from __future__ import annotations

import json

import pytest

from test_home import BENCH_MODULES, SHOTS as HOME_SHOTS, arrive, chrome, stand  # noqa: F401  (fixtures)

SHOTS = HOME_SHOTS.parent / "recordings"
SIGNED = {"loggedIn": True, "email": "owner@example.invalid", "login": {"state": "idle", "url": None, "urlComplete": None, "code": None, "expiresAt": None, "email": None, "error": None}}
OUT_ACCOUNT = {**SIGNED, "loggedIn": False, "email": None}
PAGE_OF_DATA = "https://console.example.invalid/console/data"
COBALT, VERDANT, EMBER = "rgb(27, 58, 255)", "rgb(46, 217, 86)", "rgb(245, 44, 84)"


def episodes(n: int = 5) -> list[dict]:
    return [{"id": f"ep{k}", "task_id": "t1", "task": "Put the block in the bin", "name": f"Episode {k}", "note": "a note" if k == 2 else "", "file": f"p/ep{k}.db", "path": f"/rec/p/ep{k}.db", "exists": True,
             "start": 1.0, "end": 5.0, "duration": 4.0 + k, "created": 1_795_300_000 + 60 * k, "size": 140_000_000 + k, "mode": "sim", "warnings": [],
             "streams": [{"name": "color_image", "count": 100}, {"name": "coordinator_joint_state", "count": 400}]} for k in range(1, n + 1)]


def open_recordings(chrome, stand, width: int = 1440, height: int = 900):
    made = stand.projects(1)
    stand.modules(BENCH_MODULES)
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
    stand.says(running=made[0]["id"], mode="sim", since_s=60)
    page = arrive(chrome, stand, width, height)
    page.click("#hrun-open")
    page.wait_js("tulip.ready && !!tulip.cloud", 40, "the project")
    # the project's episodes and what happens to them are the page's to show: they are put into it
    page.js("(() => { const real = tulip.api.get; window.__eps = %s; window.__puts = []; tulip.api.get = p => /\\/episodes$/.test(p) ? Promise.resolve({dir: '/rec/p', episodes: window.__eps}) : real(p); tulip.api.put = (p, b) => { window.__puts.push([p, b]); const e = window.__eps.find(x => p.endsWith('/' + x.id)); if (e && b.cloud) e.cloud = b.cloud; return Promise.resolve(e || {}) }; window.__uploads = []; tulip.cloud.upload = p => { window.__uploads.push(p); return Promise.resolve() }; window.__opened = []; window.open = u => { window.__opened.push(u); return null } })()" % json.dumps(episodes()))
    cloud(page, SIGNED)
    page.js("(() => { const s = document.getElementById('r-task'); s.value = 'all'; s.dispatchEvent(new Event('change')) })()")   # every task's episodes
    page.js("tulip.loadEpisodes()")
    page.wait_js("document.querySelectorAll('#rlist .rrow').length === 5", 10, "the rows")
    page.pump(0.4)
    return page


def cloud(page, account: dict, uploads: list[dict] | None = None, by_path: dict | None = None) -> None:
    """The cloud's answers, as DimOS's gateway gives them (cloud/account and cloud/uploads), put into the page."""
    page.js(f"(() => {{ const c = tulip.cloud; c.frozen = true; clearTimeout(c.timer); c.account = {json.dumps(account)}; c.uploads = {json.dumps(uploads or [])}; c.byPath = {json.dumps(by_path or {})}; c.render() }})()")
    page.pump(0.45)


def up(k: int, state: str, done: int = 0, **more) -> dict:
    return {"id": f"u{k}", "path": f"/rec/p/ep{k}.db", "name": f"ep{k}.db", "size": 1000, "state": state, "bytesDone": done * 10, "bytesTotal": 1000, "error": None, "uploadId": None, "link": None, "finishedAt": None, **more}


def row(page, k: int) -> dict:
    page.mouse("mouseMoved", 2, 2)      # the pointer away from the row: the colours at rest, not under a hover
    return page.js("""((id) => { const r = document.querySelector('.rrow[data-episode="' + id + '"]'), b = r.querySelector('[data-act=upload]'), line = r.querySelector('.upline'), fill = line && line.firstElementChild, acts = r.querySelector('.acts');
      const q = e => e.getBoundingClientRect(), cs = getComputedStyle(b), tops = [...acts.children].map(c => Math.round(q(c).top + q(c).height / 2));
      return {state: r.dataset.cloud, tag: b.tagName, cls: b.className, text: b.textContent.trim(), title: b.title, off: !!b.disabled, radius: cs.borderRadius, colour: cs.color, role: b.getAttribute('role'), link: b.dataset.link || null, exact: b.dataset.exact || null, focusable: b.tabIndex >= 0 && !b.disabled,
        line: line ? {track: getComputedStyle(line).backgroundColor, fill: getComputedStyle(fill).backgroundColor, share: Math.round(100 * q(fill).width / q(line).width), at_bottom: Math.abs(q(line).bottom - q(r).bottom) <= 2, wide: Math.round(q(line).width) === Math.round(q(r).width)} : null,
        meta: r.querySelector('.meta').textContent, why: (r.querySelector('.upwhy') || {}).textContent || '', height: Math.round(q(r).height), just: r.classList.contains('upjust'),
        inside: q(acts).right <= q(r).right + 0.5 && q(b).left >= q(r).left, one_line: Math.max(...tops) - Math.min(...tops) <= 3, shimmer: getComputedStyle(r, '::before').animationName, ground: getComputedStyle(r).backgroundColor} })(%s)""" % json.dumps(f"ep{k}"))


def shot(page, name: str) -> None:
    """The recordings list alone."""
    from PIL import Image

    SHOTS.mkdir(parents=True, exist_ok=True)
    whole = SHOTS / f"_{name}.png"
    page.js("(() => { const l = document.getElementById('rlist'); l.scrollTop = 0 })()")
    page.pump(0.2)
    page.shot(whole)
    box = page.rect('#dock .panel[data-id="recs"]')
    picture = Image.open(whole)
    scale = picture.width / page.js("innerWidth")
    picture.crop((int(box["x"] * scale), int(box["y"] * scale), int((box["x"] + box["w"]) * scale), int(min(box["y"] + box["h"], box["y"] + 470) * scale))).save(SHOTS / f"upload-u2u3-{name}.png")
    whole.unlink()


def test_every_state_of_the_cloud_in_a_recordings_row(chrome, stand):
    page = open_recordings(chrome, stand)
    try:
        # not uploaded, signed in: a small written button with square corners; the row's other icons stay icons
        none = row(page, 1)
        assert none["state"] == "none" and none["tag"] == "BUTTON" and none["text"] == "Upload" and not none["off"] and none["title"] == "Upload to Dimensional Cloud", none
        assert none["radius"] == "0px" and none["line"] is None and none["one_line"] and none["inside"], none
        height = none["height"]
        page.click('.rrow[data-episode="ep1"] [data-act="upload"]')
        assert page.js("window.__uploads") == ["/rec/p/ep1.db"], "the Upload button did not ask for the upload"
        shot(page, "not-uploaded")
        # signed out: the same button, off, with the reason in its tooltip
        cloud(page, OUT_ACCOUNT)
        out = row(page, 1)
        assert out["text"] == "Upload" and out["off"] and out["title"] == "Sign in to Dimensional Cloud to upload" and out["height"] == height, out
        shot(page, "signed-out")
        # queued: an empty track along the row's bottom edge, the state in the facts line
        cloud(page, SIGNED, [up(1, "queued")])
        queued = row(page, 1)
        assert queued["state"] == "queued" and queued["line"] and queued["line"]["share"] == 0 and queued["line"]["at_bottom"] and queued["line"]["wide"], queued
        assert "waiting to upload" in queued["meta"] and queued["text"] == "" and "Waiting to upload" in queued["title"] and queued["height"] == height, queued
        # a queued upload with no reason from the gateway says none (it once said "Waiting: the upload failed.")
        assert queued["why"] == "", queued["why"]
        cloud(page, SIGNED, [up(1, "queued", error="Not logged in to Dimensional cloud.")])
        assert row(page, 1)["why"] == "Waiting: Not logged in to Dimensional cloud.", row(page, 1)["why"]
        cloud(page, SIGNED, [up(1, "queued")])
        shot(page, "queued")
        # uploading, played from 0 to 100: the line grows along the edge, the real percent stands where the button was,
        # and the row is not drawn again while it grows (the shimmer keeps going)
        page.js("window.__row = null")
        seen = []
        for done in (0, 12, 37, 64, 88, 100):
            cloud(page, SIGNED, [up(1, "uploading", done)])
            if page.js("window.__row === null"):
                page.js("window.__row = document.querySelector('.rrow[data-episode=ep1]')")
            now = row(page, 1)
            seen.append((done, now["text"], now["line"]["share"]))
            assert now["state"] == "uploading" and now["text"] == f"{done}%" and abs(now["line"]["share"] - done) <= 1, (done, now)
            assert now["line"]["fill"] == COBALT and now["colour"] == COBALT and now["shimmer"] == "upshimmer" and "uploading" in now["meta"] and now["height"] == height and now["one_line"], now
            assert page.js("window.__row === document.querySelector('.rrow[data-episode=ep1]')"), f"the row was drawn again at {done}%"
            if done == 37:
                shot(page, "uploading")
        # uploaded: one flash of Verdant along the edge, then at rest a plain grey arrow, which is the link
        entry = {"path": "/rec/p/ep1.db", "uploadId": "0123456789abcdef0123456789abcdef", "size": 1, "mtimeMs": 1, "uploadedAt": 5, "link": PAGE_OF_DATA, "changed": False}
        page.js("(() => { const c = tulip.cloud; c.uploads = %s; c.byPath = %s; c.render() })()" % (json.dumps([up(1, "done", 100, uploadId=entry["uploadId"], link=PAGE_OF_DATA)]), json.dumps({entry["path"]: entry})))
        flash = page.js("(() => { const r = document.querySelector('.rrow[data-episode=ep1]'); return {just: r.classList.contains('upjust'), colour: getComputedStyle(r, '::after').backgroundColor, name: getComputedStyle(r, '::after').animationName} })()")
        assert flash == {"just": True, "colour": VERDANT, "name": "upsettle"}, flash
        page.pump(2.3)
        done_row = row(page, 1)
        want = PAGE_OF_DATA + "?open=" + entry["uploadId"]
        assert done_row["state"] == "done" and not done_row["just"] and done_row["line"] is None and done_row["text"] == "", done_row
        assert done_row["tag"] == "BUTTON" and done_row["role"] == "link" and done_row["link"] == want and done_row["exact"] == "1" and done_row["focusable"], done_row
        assert done_row["title"] == "In Dimensional Cloud: opens this recording in the console" and "in cloud" in done_row["meta"] and done_row["height"] == height, done_row
        grey = page.js("getComputedStyle(document.querySelector('.rrow[data-episode=ep2] [data-act=replay]')).color")
        assert done_row["colour"] == grey and "34, 144, 58" not in done_row["colour"], f"the arrow is {done_row['colour']}, the row's other icons {grey}: no green at rest"
        page.click('.rrow[data-episode="ep1"] [data-act="upload"]')
        assert page.js("window.__opened") == [want], "the arrow did not open this recording"
        assert page.js("window.__puts.length") == 1 and page.js("window.__puts[0][1].cloud.upload_id") == entry["uploadId"], "what the cloud answered was not kept with the episode"
        shot(page, "uploaded")
        # the data page when there is no address for the one recording: the tooltip says which
        other = {**entry, "link": "https://example.invalid/recordings"}
        cloud(page, SIGNED, [], {entry["path"]: other})
        fallback = row(page, 1)
        assert fallback["link"] == other["link"] and not fallback["exact"] and "opens your data page" in fallback["title"], fallback
        # failed: the line stops in Ember where it failed, the reason in the row, retry where the button was
        cloud(page, SIGNED, [up(3, "failed", 42, error="Couldn't reach Dimensional cloud: timed out.")])
        failed = row(page, 3)
        assert failed["state"] == "failed" and failed["line"]["fill"] == EMBER and abs(failed["line"]["share"] - 42) <= 1 and failed["line"]["track"] != queued["line"]["track"], failed
        assert failed["why"] == "Upload failed: Couldn't reach Dimensional cloud: timed out." and "upload failed at 42%" in failed["meta"], failed
        assert failed["tag"] == "BUTTON" and failed["title"] == "Try the upload again" and not failed["off"] and failed["colour"] == EMBER and failed["one_line"] and failed["inside"], failed
        page.js("window.__uploads = []")
        page.click('.rrow[data-episode="ep3"] [data-act="upload"]')
        assert page.js("window.__uploads") == ["/rec/p/ep3.db"], "retry did not ask for the upload again"
        shot(page, "failed")
        # all of them at once, as a list looks on a busy day
        cloud(page, SIGNED, [up(2, "queued"), up(3, "failed", 42, error="Couldn't reach Dimensional cloud: timed out."), up(4, "uploading", 58)], {entry["path"]: entry})
        states = [row(page, k)["state"] for k in range(1, 6)]
        assert states == ["done", "queued", "failed", "uploading", "none"], states
        shot(page, "all")
        # reduced motion: the progress stands still where it is, nothing sweeps or flashes
        page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
        page.pump(0.3)
        calm = page.js("(() => { const r = document.querySelector('.rrow[data-episode=ep4]'), f = r.querySelector('.upline i'); return {shimmer: getComputedStyle(r, '::before').display, transition: getComputedStyle(f).transitionDuration, share: Math.round(100 * f.getBoundingClientRect().width / r.querySelector('.upline').getBoundingClientRect().width), pct: r.querySelector('.uppct').textContent} })()")
        assert calm == {"shimmer": "none", "transition": "0s", "share": 58, "pct": "58%"}, calm
        shot(page, "reduced-motion")
        page.call("Emulation.setEmulatedMedia", {"features": []})
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_in_a_narrow_panel_the_row_neither_wraps_nor_clips(chrome, stand):
    page = open_recordings(chrome, stand, 1024, 720)
    try:
        entry = {"path": "/rec/p/ep1.db", "uploadId": "0123456789abcdef0123456789abcdef", "size": 1, "mtimeMs": 1, "uploadedAt": 5, "link": PAGE_OF_DATA, "changed": False}
        cloud(page, SIGNED, [up(2, "queued"), up(3, "failed", 42, error="Couldn't reach Dimensional cloud: timed out."), up(4, "uploading", 58)], {entry["path"]: entry})
        width = page.rect('#dock .panel[data-id="recs"]')["w"]
        looks = {k: row(page, k) for k in range(1, 6)}
        for k, look in looks.items():
            assert look["inside"] and look["one_line"], f"episode {k} ({look['state']}) in a panel {width:.0f} px wide: its controls wrap or leave the row: {look}"
            assert look["line"] is None or (look["line"]["at_bottom"] and look["line"]["wide"]), (k, look["line"])
        assert page.js("(() => { const l = document.getElementById('rlist'); return l.scrollWidth <= l.clientWidth + 1 })()"), "the list scrolls sideways"
        assert looks[5]["text"] == "Upload" and looks[4]["text"] == "58%"
        shot(page, "narrow")
    finally:
        stand.says()
        chrome.close_tab(page.ident)
