"""Screenshots of every state of the Dimensional Cloud popup and of the cloud status in the Recordings header,
with the account and the uploads replaced in the page (nothing is asked of the cloud, nobody is signed in or out).

    <venv python> tests/manual/cloud_states.py <folder>      # writes <folder>/<nn>-<state>.png
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "stories"))

from browser import Browser  # noqa: E402
from conftest import APP, Dimos, api, open_project, story_project  # noqa: E402

IDLE = {"state": "idle", "url": None, "urlComplete": None, "code": None, "expiresAt": None, "email": None, "error": None}
OUT = {"loggedIn": False, "email": None, "cloudUrl": "https://api.dimensional.org", "error": None}
STATES = [
    ("signed-out", {**OUT, "login": IDLE}),
    ("starting", {**OUT, "login": {**IDLE, "state": "starting"}}),
    ("code", {**OUT, "login": {**IDLE, "state": "pending", "url": "https://console.dimensional.org/device", "urlComplete": "https://console.dimensional.org/device?code=WXYZ-1234", "code": "WXYZ-1234", "expiresAt": 9999999999999}}),
    ("approved-account-not-yet", {**OUT, "login": {**IDLE, "state": "approved", "email": "owner@example.invalid"}}),
    ("failed", {**OUT, "login": {**IDLE, "state": "failed", "error": "Couldn't reach Dimensional cloud: connection timed out"}}),
    ("expired", {**OUT, "login": {**IDLE, "state": "expired"}}),
    ("denied", {**OUT, "login": {**IDLE, "state": "denied"}}),
    ("signed-in", {"loggedIn": True, "email": "owner@example.invalid", "cloudUrl": "https://api.dimensional.org", "error": None, "login": IDLE}),
]


def main() -> int:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    dimos = Dimos()
    with Browser.launch() as browser:
        page = browser.open(APP, 1440, 900)
        page.wait_js("!!window.tulip", 30)
        open_project(page, dimos, story_project())
        page.wait_js("tulip.cloud && tulip.cloud.account", 30)
        page.click('.panel[data-id="recs"] [data-act="max"]')
        page.pump(1.0)

        def freeze(account, uploads=None, by_path=None):
            page.js(f"(() => {{ const c = tulip.cloud; c.frozen = true; clearTimeout(c.timer); c.account = {json.dumps(account)}; c.uploads = {json.dumps(uploads or [])}; c.byPath = {json.dumps(by_path or {})}; c.render() }})()")

        for index, (name, account) in enumerate(STATES, 1):
            page.js("document.body.click()")
            freeze(account)
            if page.js("!!document.getElementById('cloud-pop')"):
                page.click("#cloud-btn")
            page.click("#cloud-btn")
            page.pump(0.6)
            page.shot(folder / f"{index:02d}-{name}.png")
        # the code selected, as when someone drags over it to copy
        freeze(STATES[2][1])
        page.click("#cloud-btn") if page.js("!!document.getElementById('cloud-pop')") else None
        page.click("#cloud-btn")
        page.pump(0.4)
        page.js("(() => { const c = document.getElementById('cloud-code'); const r = document.createRange(); r.selectNodeContents(c.querySelector('.digits') || c); const s = getSelection(); s.removeAllRanges(); s.addRange(r); const b = document.querySelector('#cloud-pop button'); if (b) b.focus() })()")
        page.pump(0.4)
        page.shot(folder / "09-code-selected-and-focus.png")
        page.click("#cloud-btn")
        episodes = api("GET", f"projects/{page.js('tulip.state().project')}/episodes")["episodes"]
        if episodes:
            path = episodes[0]["path"]
            signed = STATES[-1][1]
            freeze(signed, uploads=[{"id": "u1", "path": path, "state": "uploading", "bytesDone": 30, "bytesTotal": 120}])
            page.pump(0.4)
            page.shot(folder / "10-uploading.png")
            freeze(signed, uploads=[{"id": "u1", "path": path, "state": "failed", "error": "Dimensional cloud answered 400: kind must be one of: recording video pointcloud log blob."}])
            page.pump(0.4)
            page.shot(folder / "11-upload-failed.png")
        page.js("tulip.cloud.frozen = false; tulip.cloud.refresh()")
    return 0


if __name__ == "__main__":
    sys.exit(main())
