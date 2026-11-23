"""Dimensional Cloud stories C1 to C3: checked up to where a real sign-in or upload would start.

These checks never ask for a login code, never sign out and never upload: the owner does those (docs/qa-cloud.md).
What a signed-out page looks like is checked by handing the page a signed-out account (in the page's memory only)."""

from __future__ import annotations

import json
import time

from conftest import OUT, SCREENS, api, call, open_project, point, story, story_project, wait_until


def cloud_page(page, dimos):
    open_project(page, dimos, story_project())
    page.wait_js("tulip.cloud && tulip.cloud.account", 20)
    page.js("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
    return page


def freeze(page, account, uploads=None, by_path=None):
    """Give the page this account state and stop it from re-reading the real one."""
    page.js(f"(() => {{ const c = tulip.cloud; c.frozen = true; clearTimeout(c.timer); c.account = {json.dumps(account)}; c.uploads = {json.dumps(uploads or [])}; c.byPath = {json.dumps(by_path or {})}; c.render() }})()")


def test_C1_sign_in_state_and_code_flow(page, dimos):
    page = cloud_page(page, dimos)
    account = call("GET", "gateways/dimos/cloud/account")
    # the button says what the dimos gateway says about this machine's login
    text = page.js("document.getElementById('cloud-btn').textContent")
    if account["loggedIn"]:
        assert text == ("Dimensional Cloud: you@example.com" if account.get("email") else "Dimensional Cloud: signed in")   # the address itself is masked in recorded pages
    else:
        assert text == "Sign in to Dimensional Cloud"
    point(page, "#cloud-btn", 3.0, "who is signed in")
    # signed out: the popup offers a one-time code (not pressed here: that would send a real request)
    freeze(page, {"loggedIn": False, "email": None, "login": {"state": "idle", "url": None, "urlComplete": None, "code": None, "expiresAt": None, "email": None, "error": None}})
    assert page.js("document.getElementById('cloud-btn').textContent") == "Sign in to Dimensional Cloud"
    page.click("#cloud-btn")
    assert page.js("!!document.querySelector('#cloud-pop [data-act=start]') && document.querySelector('#cloud-pop [data-act=start]').textContent") == "Get a one-time code"
    page.shot(SCREENS / "cloud-signed-out.png")
    point(page, "#cloud-pop", 3.0, "signed out: get a one-time code")
    page.click("#cloud-btn")
    # a login in progress: the code and the address to enter it at, as the gateway's login record gives them
    freeze(page, {"loggedIn": False, "email": None, "login": {"state": "pending", "url": "https://example.invalid/activate", "urlComplete": "https://example.invalid/activate?code=ABCD-1234", "code": "ABCD-1234", "expiresAt": int(time.time() * 1000) + 600000, "email": None, "error": None}})
    page.click("#cloud-btn")
    shown = page.js("({code: document.querySelector('#cloud-code .digits').textContent, url: document.getElementById('cloud-url').textContent, href: document.getElementById('cloud-url').href, cancel: !!document.querySelector('#cloud-pop [data-act=cancel]')})")
    assert shown == {"code": "ABCD-1234", "url": "example.invalid/activate", "href": "https://example.invalid/activate?code=ABCD-1234", "cancel": True}
    page.shot(SCREENS / "cloud-code.png")
    point(page, "#cloud-code", 3.0, "the one-time code and where to enter it")
    page.click("#cloud-btn")
    # the whole sign-in, with the gateway's account answers scripted in the page (nobody is signed in or out):
    # the page must follow it to the end by itself, through a request that fails and through the moment the
    # gateway says "approved" while its cached account still says signed out (it then has to ask afresh)
    idle = {"state": "idle", "url": None, "urlComplete": None, "code": None, "expiresAt": None, "email": None, "error": None}
    pending = {**idle, "state": "pending", "url": "https://example.invalid/activate", "urlComplete": "https://example.invalid/activate?code=ABCD-1234", "code": "ABCD-1234", "expiresAt": int(time.time() * 1000) + 600000}
    out = {"loggedIn": False, "email": None, "cloudUrl": "https://api.example.invalid", "error": None}
    script = [{**out, "login": {**idle, "state": "starting"}}, {**out, "login": pending}, {**out, "login": pending}, "fail", {**out, "login": pending}]
    signed = {"loggedIn": True, "email": "owner@example.invalid", "cloudUrl": "https://api.example.invalid", "error": None, "login": {**idle, "state": "approved", "email": "owner@example.invalid"}}
    approved_cached = {**out, "login": {**idle, "state": "approved", "email": "owner@example.invalid"}}
    install = """((script, cached, signed, first) => { window.__realFetch = window.__realFetch || window.fetch; window.__cloud = {asked: 0, fresh: 0, posts: 0, script: script.slice(), first: first};
        const json = v => Promise.resolve(new Response(JSON.stringify(v), {status: 200, headers: {'content-type': 'application/json'}}));
        window.fetch = (url, init) => { const u = String(url), m = (init && init.method) || 'GET';
          if (/cloud[/]login$/.test(u) && m === 'POST') { window.__cloud.posts++; window.__cloud.first = null; return json(script[0].login) }
          if (/cloud[/]account/.test(u) && m === 'GET') { const c = window.__cloud; c.asked++;
            if (c.first) return json(c.first);                                  // until the sign-in is started
            if (c.script.length) { const next = c.script.shift(); return next === 'fail' ? Promise.reject(new TypeError('Failed to fetch')) : json(next) }
            if (/fresh/.test(u)) { c.fresh++; return json(signed) }
            return json(cached) }                                               // the gateway's cached account
          return window.__realFetch(url, init) } })(%s, %s, %s, %s)"""
    try:
        # (a) started from this page, the popup left open
        page.js(install % (json.dumps(script), json.dumps(approved_cached), json.dumps(signed), json.dumps({**out, "login": idle})))
        page.js("tulip.cloud.frozen = false; tulip.cloud.refresh()")
        page.wait_js("document.getElementById('cloud-btn').textContent === 'Sign in to Dimensional Cloud'", 10)
        page.click("#cloud-btn")
        page.click("#cloud-pop [data-act=start]")
        page.wait_js("!!document.querySelector('#cloud-code .digits')", 10, "the one-time code in the popup")
        assert page.js("document.getElementById('cloud-btn').textContent") == "Signing in to Dimensional Cloud…"
        point(page, "#cloud-code", 2.5, "the code, with a Copy button")
        page.wait_js("document.getElementById('cloud-btn').textContent === 'Dimensional Cloud: you@example.com'", 20, "the page to notice the sign-in by itself")
        assert page.js("!!document.getElementById('cloud-pop') && document.getElementById('cloud-who').textContent") == "Signed in as you@example.com."
        assert not page.js("document.getElementById('save-up').disabled")
        state = page.js("window.__cloud")
        assert state["posts"] == 1 and state["fresh"] >= 1, state
        assert page.js("performance.getEntriesByType('navigation').length") == 1   # no reload happened
        page.shot(SCREENS / "cloud-signed-in.png")
        point(page, "#cloud-pop", 3.0, "signed in, without a reload")
        page.click("#cloud-btn")
        # (b) a login this page did not start (a reload in the middle, or another page), the popup closed
        page.js(install % (json.dumps(script[1:]), json.dumps(approved_cached), json.dumps(signed), "null"))
        page.js("tulip.cloud.account = %s; tulip.cloud.refresh()" % json.dumps({**out, "login": pending}))
        page.wait_js("document.getElementById('cloud-btn').textContent === 'Signing in to Dimensional Cloud…'", 10)
        assert not page.js("!!document.getElementById('cloud-pop')")
        page.wait_js("document.getElementById('cloud-btn').textContent === 'Dimensional Cloud: you@example.com'", 20, "the page to notice the sign-in with the popup closed")
        # (c) a code that ran out says so
        page.js(install % (json.dumps([{**out, "login": {**idle, "state": "expired"}}] * 3), json.dumps({**out, "login": {**idle, "state": "expired"}}), json.dumps(signed), "null"))
        page.js("tulip.cloud.account = %s; tulip.cloud.refresh()" % json.dumps({**out, "login": pending}))
        page.wait_js("document.getElementById('cloud-btn').textContent === 'Sign in to Dimensional Cloud'", 10)
        page.click("#cloud-btn")
        assert page.js("document.getElementById('cloud-why').textContent") == "The last code ran out before it was confirmed."
        page.click("#cloud-btn")
    finally:
        page.js("if (window.__realFetch) window.fetch = window.__realFetch")
    # the real state again; nothing was changed on the gateway
    page.js("tulip.cloud.frozen = false; tulip.cloud.refresh()")
    page.wait_js(f"tulip.cloud.account && tulip.cloud.account.loggedIn === {json.dumps(account['loggedIn'])}", 10)
    assert call("GET", "gateways/dimos/cloud/account")["login"]["state"] == account["login"]["state"]


def test_C2_upload_only_when_signed_in(page, dimos):
    page = cloud_page(page, dimos)
    project = page.js("tulip.state().project")
    episodes = api("GET", f"projects/{project}/episodes")["episodes"]
    if not episodes:
        from test_slice2 import record

        record(page, dimos, seconds=2)
        episodes = api("GET", f"projects/{project}/episodes")["episodes"]
    page.js("(() => { const s = document.getElementById('r-task'); s.value = 'all'; s.dispatchEvent(new Event('change')) })()")
    queued_before = len(call("GET", "gateways/dimos/cloud/uploads")["uploads"])
    path = episodes[0]["path"]
    row = f'.rrow[data-episode="{episodes[0]["id"]}"] [data-act="upload"]'
    out = {"loggedIn": False, "email": None, "login": {"state": "idle", "url": None, "urlComplete": None, "code": None, "expiresAt": None, "email": None, "error": None}}
    freeze(page, out)
    # signed out: the written Upload button, off, the reason in its tooltip (the owner's choice: U2's button, U3 for the rest)
    assert page.js(f"document.querySelector({json.dumps(row)}).textContent.trim()") == "Upload"
    assert page.js(f"document.querySelector({json.dumps(row)}).disabled") and "Sign in" in page.js(f"document.querySelector({json.dumps(row)}).title")
    assert page.js("document.getElementById('save-up').disabled")
    point(page, row, 3.0, "signed out: upload is off")
    # signed in: enabled; while it uploads the row shows the progress the gateway reports, then "in cloud"
    signed = {**out, "loggedIn": True, "email": "owner@example.invalid"}
    freeze(page, signed)
    assert not page.js(f"document.querySelector({json.dumps(row)}).disabled") and not page.js("document.getElementById('save-up').disabled")
    point(page, row, 2.5, "signed in: upload is on")
    # the request the page would send, caught in the page before it leaves (nothing is uploaded): the cloud
    # accepts only these kinds and answered 400 to the 'episode' the app used to send
    page.js("""(() => { const real = window.fetch; window.__uploads = []; window.__realFetch = real;
        window.fetch = (url, init) => (init && init.method === 'POST' && /cloud[/]uploads$/.test(String(url)))
            ? (window.__uploads.push(JSON.parse(init.body)), Promise.resolve(new Response('{"ok":true}', {status: 200, headers: {'content-type': 'application/json'}})))
            : real(url, init) })()""")
    try:
        page.click(row)
        page.wait_js("window.__uploads.length === 1", 5, "the upload request")
        sent = page.js("window.__uploads[0]")
        # and the save dialog's "Save and upload" goes the same way
        page.js(f"tulip.cloud.upload({json.dumps(path)})")
        page.wait_js("window.__uploads.length === 2", 5)
        sent_again = page.js("window.__uploads[1]")
    finally:
        page.js("window.fetch = window.__realFetch")
    for request in (sent, sent_again):
        assert request["kind"] in ("recording", "video", "pointcloud", "log", "blob") and request["kind"] == "recording", request
        assert request["path"] == path
    assert len(call("GET", "gateways/dimos/cloud/uploads")["uploads"]) == queued_before, "something was queued for upload"
    freeze(page, signed)
    freeze(page, signed, uploads=[{"id": "u1", "path": path, "state": "uploading", "bytesDone": 30, "bytesTotal": 120}])
    meta = page.js(f"document.querySelector('.rrow[data-episode=\"{episodes[0]['id']}\"] .meta').textContent")
    # uploading: the state in the facts line, the percent where the button was, a line along the row's bottom edge
    assert "uploading" in meta and page.js(f"document.querySelector({json.dumps(row)}).textContent") == "25%"
    assert page.js(f"!!document.querySelector('.rrow[data-episode=\"{episodes[0]['id']}\"] .upline')")
    page.shot(SCREENS / "cloud-uploading.png")
    point(page, f'.rrow[data-episode="{episodes[0]["id"]}"] .meta', 3.0, "progress")
    # a failed upload says why in the list itself, in plain words, and the button tries the same upload again
    reason = "Dimensional cloud answered 400: kind must be one of: recording video pointcloud log blob"
    freeze(page, signed, uploads=[{"id": "u7", "path": path, "state": "failed", "error": reason + ".", "errorCode": "http"}])
    why = page.js(f"(() => {{ const w = document.querySelector('.rrow[data-episode=\"{episodes[0]['id']}\"] .upwhy'); return w && w.textContent }})()")
    assert why == f"Upload failed: {reason}.", why
    assert "upload failed" in page.js(f"document.querySelector('.rrow[data-episode=\"{episodes[0]['id']}\"] .meta').textContent")
    assert not page.js(f"document.querySelector({json.dumps(row)}).disabled") and page.js(f"document.querySelector({json.dumps(row)}).title") == "Try the upload again"
    page.shot(SCREENS / "cloud-failed.png")
    point(page, f'.rrow[data-episode="{episodes[0]["id"]}"] .upwhy', 3.5, "why it failed, and how to try again")
    page.js("""(() => { const real = window.fetch; window.__uploads = []; window.__realFetch = real;
        window.fetch = (url, init) => (init && init.method === 'POST' && /cloud[/]uploads$/.test(String(url)))
            ? (window.__uploads.push(JSON.parse(init.body)), Promise.resolve(new Response('{"ok":true}', {status: 200, headers: {'content-type': 'application/json'}})))
            : real(url, init) })()""")
    try:
        page.click(row)
        page.wait_js("window.__uploads.length === 1", 5, "the retry request")
        assert page.js("window.__uploads[0]") == {"retry": "u7"}, page.js("window.__uploads[0]")
    finally:
        page.js("window.fetch = window.__realFetch")
    freeze(page, signed, by_path={path: {"path": path, "uploadId": "x", "size": 1, "mtimeMs": 1, "uploadedAt": 1, "link": "https://example.invalid/recordings/x", "changed": False}})
    meta = page.js(f"document.querySelector('.rrow[data-episode=\"{episodes[0]['id']}\"] .meta').textContent")
    assert "in cloud" in meta and page.js(f"document.querySelector({json.dumps(row)}).dataset.cloud") == "done"
    # nothing was sent to the real queue
    assert len(call("GET", "gateways/dimos/cloud/uploads")["uploads"]) == queued_before
    page.js("tulip.cloud.frozen = false; tulip.cloud.refresh()")


def test_C3_view_in_cloud(page, dimos):
    page = cloud_page(page, dimos)
    project = page.js("tulip.state().project")
    episode = api("GET", f"projects/{project}/episodes")["episodes"][0]
    api("PUT", f"projects/{project}/episodes/{episode['id']}", {"cloud": None})     # nothing kept from an earlier run of this check
    page.js("tulip.loadEpisodes()")
    page.pump(1.0)
    page.js("(() => { const s = document.getElementById('r-task'); s.value = 'all'; s.dispatchEvent(new Event('change')) })()")
    signed = {"loggedIn": True, "email": "owner@example.invalid", "login": {"state": "idle", "url": None, "urlComplete": None, "code": None, "expiresAt": None, "email": None, "error": None}}
    more = f'.rrow[data-episode="{episode["id"]}"] [data-act="more"]'
    freeze(page, signed)
    page.click(more)
    assert page.js("document.querySelector('.menu [data-menu=view]').disabled"), "View must be off for a recording that is not in the cloud"
    page.click(more)
    # uploaded: the cloud gave this upload an id, DimOS's gateway gives the console's data page. The link is the
    # console's address of THIS recording, as DimOS's own command prints it after an upload (console/data?open=<id>)
    row_before = page.rect(f'.rrow[data-episode="{episode["id"]}"]')["h"]     # the row's height while its episode is not in the cloud
    data_page = "https://console.example.invalid/console/data"
    exact = "https://console.example.invalid/console/data?open=abc123"
    freeze(page, signed, by_path={episode["path"]: {"path": episode["path"], "uploadId": "abc123", "size": 1, "mtimeMs": 1, "uploadedAt": 1, "link": data_page, "changed": False}})
    page.js("window.__opened = []; window.open = (u) => { window.__opened.push(u); return null }")
    page.js("tulip.renderRecs()")
    mark = f'.rrow[data-episode="{episode["id"]}"] [data-act="upload"]'
    shown = page.js(f"(() => {{ const b = document.querySelector('{mark}'); return {{cloud: b.dataset.cloud, link: b.dataset.link, exact: b.dataset.exact, title: b.title, off: b.disabled}} }})()")
    assert shown == {"cloud": "done", "link": exact, "exact": "1", "title": "In Dimensional Cloud: opens this recording in the console", "off": False}, shown
    # at rest it is a plain grey arrow in the button's place, no green; it takes the keyboard's focus; the row keeps its height
    looks = page.js(f"(() => {{ const b = document.querySelector('{mark}'), row = b.closest('.rrow'), play = row.querySelector('[data-act=replay]'); b.focus(); return {{colour: getComputedStyle(b).color, grey: getComputedStyle(play).color, focus: document.activeElement === b, role: b.getAttribute('role'), row: Math.round(row.getBoundingClientRect().height), text: b.textContent.trim()}} }})()")
    assert looks["colour"] == looks["grey"] and looks["focus"] and looks["role"] == "link" and looks["text"] == "", looks
    assert abs(row_before - looks["row"]) <= 1, f"the row is {looks['row']} px high with the link and was {row_before} px without"
    box = page.rect(mark)
    page.shot(SCREENS / "recordings" / "cloud-link-stand-in.png")
    point(page, mark, 3.0, "in the cloud: the mark opens this recording in the console")
    page.click(mark)
    assert page.js("window.__opened") == [exact], "the arrow did not open this recording"
    page.click(more)
    assert not page.js("document.querySelector('.menu [data-menu=view]').disabled")
    page.shot(SCREENS / "cloud-view.png")
    point(page, ".menu [data-menu=view]", 3.0, "the same link, in the menu")
    page.js("document.querySelector('.menu [data-menu=view]').click()")
    assert page.js("window.__opened") == [exact, exact]
    # what the cloud answered is kept with the episode, so the link survives a reload and a rename
    wait_until(lambda: (api("GET", f"projects/{project}/episodes")["episodes"][0].get("cloud") or {}).get("upload_id") == "abc123", 8, "the upload's id to be kept with the episode")
    kept = api("GET", f"projects/{project}/episodes")["episodes"][0]["cloud"]
    assert kept["console"] == data_page, kept
    freeze(page, signed)                      # the gateway no longer lists the file (as after a rename)
    page.js("tulip.loadEpisodes()")
    page.wait_js(f"(() => {{ const b = document.querySelector('{mark}'); return !!b && b.dataset.link === {json.dumps(exact)} }})()", 10, "the link from what was kept with the episode")
    # no address for the one recording (a data page of another shape): the data page itself, and the tooltip says so
    other = "https://example.invalid/recordings"
    freeze(page, signed, by_path={episode["path"]: {"path": episode["path"], "uploadId": "abc123", "size": 1, "mtimeMs": 1, "uploadedAt": 1, "link": other, "changed": False}})
    page.js("tulip.renderRecs()")
    fallback = page.js(f"(() => {{ const b = document.querySelector('{mark}'); return {{link: b.dataset.link, exact: b.dataset.exact, title: b.title}} }})()")
    assert fallback == {"link": other, "exact": "", "title": "In Dimensional Cloud: opens your data page in the console (there is no address for this one recording)"}, fallback
    api("PUT", f"projects/{project}/episodes/{episode['id']}", {"cloud": None})   # the check's own trace off the episode
    page.js("tulip.cloud.frozen = false; tulip.cloud.refresh()")


def test_C3_the_mark_of_an_episode_that_really_is_in_the_cloud_opens_that_recording(page, dimos):
    """With the cloud's real answer, nothing put into the page: an episode that was uploaded from this machine (DimOS's
    gateway remembers it by its file) carries the arrow that is its link, and the arrow opens the console's address of that
    recording, built from the id the cloud gave that upload. Nothing is uploaded by the check, and the console's page
    is not opened (the address is what is checked; the owner confirmed on 2026-11-22 that it opens the recording)."""
    import re

    known = (call("GET", "gateways/dimos/cloud/uploads").get("byPath") or {})
    projects = api("GET", "projects")["projects"]
    found = None
    for project in projects:
        for episode in api("GET", f"projects/{project['id']}/episodes")["episodes"]:
            entry = known.get(episode["path"])
            if entry and episode["exists"] and not entry.get("changed"):
                found = (project, episode, entry)
    if found is None:
        pytest.skip("no episode on this machine is in the cloud (none was uploaded, or its file changed since)")
    project, episode, entry = found
    open_project(page, dimos, project)
    page.js("(() => { const s = document.getElementById('r-task'); s.value = 'all'; s.dispatchEvent(new Event('change')) })()")
    mark = f'.rrow[data-episode="{episode["id"]}"] [data-act="upload"]'
    page.wait_js(f"(() => {{ const b = document.querySelector('{mark}'); return !!b && b.dataset.cloud === 'done' }})()", 30, "the uploaded episode's mark")
    page.js(f"document.querySelector('{mark}').scrollIntoView({{block: 'center'}})")
    page.pump(0.5)
    shown = page.js(f"(() => {{ const b = document.querySelector('{mark}'), play = b.closest('.rrow').querySelector('[data-act=replay]'); return {{link: b.dataset.link, exact: b.dataset.exact, title: b.title, grey: getComputedStyle(b).color === getComputedStyle(play).color, arrow: !!b.querySelector('svg') && !b.textContent.trim(), off: b.disabled, role: b.getAttribute('role')}} }})()")
    want = f"https://console.dimensional.org/console/data?open={entry['uploadId']}"
    assert shown == {"link": want, "exact": "1", "title": "In Dimensional Cloud: opens this recording in the console", "grey": True, "arrow": True, "off": False, "role": "link"}, shown
    assert re.fullmatch(r"[0-9a-f]{32}", entry["uploadId"]), entry["uploadId"]
    page.js("window.__opened = []; window.open = (u) => { window.__opened.push(u); return null }")
    story("C3")
    point(page, mark, 4.0, "in the cloud: a link to this recording")
    page.click(mark)
    assert page.js("window.__opened") == [want], "the arrow did not open this recording"
    # the id is kept with the episode
    wait_until(lambda: (next(e for e in api("GET", f"projects/{project['id']}/episodes")["episodes"] if e["id"] == episode["id"]).get("cloud") or {}).get("upload_id") == entry["uploadId"], 8, "the upload's id kept with the episode")
    # a close look at the mark, for the stories page
    box = page.rect(f'.rrow[data-episode="{episode["id"]}"]')
    whole = SCREENS / "recordings" / "cloud-link-page.png"
    page.shot(whole)
    from PIL import Image

    picture = Image.open(whole)
    scale = picture.width / page.js("innerWidth")
    crop = picture.crop((int((box["x"] + box["w"] - 420) * scale), int((box["y"] - 8) * scale), int((box["x"] + box["w"] + 4) * scale), int((box["y"] + box["h"] + 8) * scale)))
    crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS).save(SCREENS / "recordings" / "cloud-link.png")
    whole.unlink()
    (OUT / "C3_real_upload.json").write_text(json.dumps({"project": project["name"], "episode": episode["name"], "upload_id": entry["uploadId"], "link": want}, indent=1))
    story()
