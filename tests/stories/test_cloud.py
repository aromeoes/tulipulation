"""Dimensional Cloud stories C1 to C3: checked up to where a real sign-in or upload would start.

These checks never ask for a login code, never sign out and never upload: the owner does those (docs/qa-cloud.md).
What a signed-out page looks like is checked by handing the page a signed-out account (in the page's memory only)."""

from __future__ import annotations

import json
import time

from conftest import SCREENS, api, call, open_project, point, story_project, wait_until


def cloud_page(page, dimos):
    open_project(page, dimos, story_project())
    page.wait_js("tulip.cloud && tulip.cloud.account", 20)
    page.js("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
    return page


def freeze(page, account, uploads=None, by_path=None):
    """Give the page this account state and stop it from re-reading the real one."""
    page.js(f"(() => {{ const c = tulip.cloud; clearTimeout(c.timer); c.account = {json.dumps(account)}; c.uploads = {json.dumps(uploads or [])}; c.byPath = {json.dumps(by_path or {})}; c.render() }})()")


def test_C1_sign_in_state_and_code_flow(page, dimos):
    page = cloud_page(page, dimos)
    account = call("GET", "gateways/dimos/cloud/account")
    # the button says what the dimos gateway says about this machine's login
    text = page.js("document.getElementById('cloud-btn').textContent")
    if account["loggedIn"]:
        assert text.startswith("Dimensional Cloud:") and (account.get("email") or "signed in") in text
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
    shown = page.js("({code: document.getElementById('cloud-code').textContent, url: document.getElementById('cloud-url').textContent, href: document.getElementById('cloud-url').href, cancel: !!document.querySelector('#cloud-pop [data-act=cancel]')})")
    assert shown == {"code": "ABCD-1234", "url": "https://example.invalid/activate", "href": "https://example.invalid/activate?code=ABCD-1234", "cancel": True}
    page.shot(SCREENS / "cloud-code.png")
    point(page, "#cloud-code", 3.0, "the one-time code and where to enter it")
    page.click("#cloud-btn")
    # the real state again; nothing was changed on the gateway
    page.js("tulip.cloud.refresh()")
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
    assert "uploading 25%" in meta and page.js(f"document.querySelector({json.dumps(row)}).disabled")
    page.shot(SCREENS / "cloud-uploading.png")
    point(page, f'.rrow[data-episode="{episodes[0]["id"]}"] .meta', 3.0, "progress")
    # a failed upload says why in the list itself, in plain words, and the button tries the same upload again
    reason = "Dimensional cloud answered 400: kind must be one of: recording video pointcloud log blob"
    freeze(page, signed, uploads=[{"id": "u7", "path": path, "state": "failed", "error": reason + ".", "errorCode": "http"}])
    why = page.js(f"(() => {{ const w = document.querySelector('.rrow[data-episode=\"{episodes[0]['id']}\"] .upwhy'); return w && w.textContent }})()")
    assert why == f"Upload failed: {reason}. Press the cloud button to try again.", why
    assert "upload failed" in page.js(f"document.querySelector('.rrow[data-episode=\"{episodes[0]['id']}\"] .meta').textContent")
    assert not page.js(f"document.querySelector({json.dumps(row)}).disabled")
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
    page.js("tulip.cloud.refresh()")


def test_C3_view_in_cloud(page, dimos):
    page = cloud_page(page, dimos)
    project = page.js("tulip.state().project")
    episode = api("GET", f"projects/{project}/episodes")["episodes"][0]
    page.js("(() => { const s = document.getElementById('r-task'); s.value = 'all'; s.dispatchEvent(new Event('change')) })()")
    signed = {"loggedIn": True, "email": "owner@example.invalid", "login": {"state": "idle", "url": None, "urlComplete": None, "code": None, "expiresAt": None, "email": None, "error": None}}
    more = f'.rrow[data-episode="{episode["id"]}"] [data-act="more"]'
    freeze(page, signed)
    page.click(more)
    assert page.js("document.querySelector('.menu [data-menu=view]').disabled"), "View must be off for a recording that is not in the cloud"
    page.click(more)
    link = "https://example.invalid/recordings/abc"
    freeze(page, signed, by_path={episode["path"]: {"path": episode["path"], "uploadId": "abc", "size": 1, "mtimeMs": 1, "uploadedAt": 1, "link": link, "changed": False}})
    page.js("window.__opened = []; window.open = (u) => { window.__opened.push(u); return null }")
    page.click(more)
    assert not page.js("document.querySelector('.menu [data-menu=view]').disabled")
    page.shot(SCREENS / "cloud-view.png")
    point(page, ".menu [data-menu=view]", 3.0, "opens the recording in the cloud")
    page.js("document.querySelector('.menu [data-menu=view]').click()")
    assert page.js("window.__opened") == [link]
    page.js("tulip.cloud.refresh()")
