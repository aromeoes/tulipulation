"""ONE real upload to Dimensional Cloud, through the app's "Save and upload", to prove the whole path.

Not part of the suite: it sends a file to the account this machine is signed in to. It records a 2 second episode
in the project "Cloud check", presses Save and upload in the save dialog, follows the row until the upload ends,
reloads the page and looks again. It never signs in or out. Run:
    <venv python> tests/manual/cloud_real_upload.py
Result: tests/out/cloud_real_upload.json (what was uploaded: name, size, upload id, link). The project "Cloud check"
and its episode stay on disk until removed by hand (tests/stories/cleanup.py: remove_project("cloud-check")).
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "stories"))

from browser import Browser  # noqa: E402
from conftest import APP, OUT, SCREENS, Dimos, api, call, wait_until  # noqa: E402
from test_slice2 import episodes, monitor  # noqa: E402
from test_slice4 import ensure  # noqa: E402


def main() -> int:
    dimos = Dimos()
    account = call("GET", "gateways/dimos/cloud/account")
    if not account.get("loggedIn"):
        print("this machine is not signed in to Dimensional Cloud: nothing done")
        return 1
    report: dict = {"account": "signed in", "cloud": account.get("cloudUrl")}
    with Browser.launch() as browser:
        page = browser.open(APP, 1440, 900)
        page.wait_js("!!window.tulip", 30)
        project = ensure(page, dimos, "Cloud check", "b601", [{"type": "oak"}])
        page.wait_js("tulip.cloud && tulip.cloud.signedIn()", 30, "the page to know the account")
        before = {e["id"] for e in episodes(project["id"])}
        queued_before = {u["id"] for u in call("GET", "gateways/dimos/cloud/uploads")["uploads"]}
        page.click("#rec")
        wait_until(lambda: monitor(dimos)["state"] == "recording", 6, "the episode monitor to record")
        page.key_hold("a", 1.0)
        page.key_hold("d", 1.0)
        page.click("#rec-finish")
        page.wait_js("!document.getElementById('save').hidden && !document.getElementById('save-yes').disabled", 20, "the save dialog")
        page.type("#save-name", "Tulipulation cloud check")
        assert not page.js("document.getElementById('save-up').disabled"), "Save and upload is off although signed in"
        page.click("#save-up")                                   # the one real upload
        page.wait_js("document.getElementById('save').hidden", 60, "the episode to be saved")
        episode = wait_until(lambda: [e for e in episodes(project["id"]) if e["id"] not in before], 10, "the new episode")[0]
        report["episode"] = {"name": episode["name"], "path": episode["path"], "size_mb": round(episode["size"] / 1e6, 1), "duration_s": episode["duration"]}
        row = f'.rrow[data-episode="{episode["id"]}"]'
        seen: list[str] = []
        end = time.time() + 900
        final = None
        while time.time() < end:
            text = page.js(f"(() => {{ const r = document.querySelector({json.dumps(row)}); return r ? r.querySelector('.meta').textContent.split(' · ').pop() + (r.querySelector('.upwhy') ? ' | ' + r.querySelector('.upwhy').textContent : '') : null }})()")
            if text and (not seen or seen[-1] != text):
                seen.append(text)
                print(time.strftime("%H:%M:%S"), text, flush=True)
            mine = [u for u in call("GET", "gateways/dimos/cloud/uploads")["uploads"] if u["id"] not in queued_before and u["path"] == episode["path"]]
            if mine and mine[-1]["state"] in ("done", "failed", "cancelled"):
                final = mine[-1]
                break
            page.pump(1.0)
        report["states_shown_in_the_row"] = seen
        report["upload"] = final
        page.pump(3.0)
        page.shot(SCREENS / "cloud-real-upload.png")
        report["row_after"] = page.js(f"(() => {{ const r = document.querySelector({json.dumps(row)}); return {{meta: r.querySelector('.meta').textContent, cloud: r.querySelector('[data-act=upload]').dataset.cloud, button_title: r.querySelector('[data-act=upload]').title, why: r.querySelector('.upwhy') ? r.querySelector('.upwhy').textContent : null}} }})()")
        report["link"] = page.js(f"tulip.cloud.of({json.dumps(episode['path'])})")
        # the state survives a reload
        page.goto(APP)
        page.wait_js("!!window.tulip && tulip.ready && tulip.cloud && tulip.cloud.account", 120, "the page after a reload")
        page.wait_js(f"!!document.querySelector({json.dumps(row)})", 30)
        page.pump(2.0)
        report["row_after_reload"] = page.js(f"(() => {{ const r = document.querySelector({json.dumps(row)}); return {{meta: r.querySelector('.meta').textContent, cloud: r.querySelector('[data-act=upload]').dataset.cloud}} }})()")
        # the row's menu: View in Dimensional Cloud
        page.click(f"{row} [data-act=more]")
        page.pump(0.8)
        report["menu"] = page.js("[...document.querySelectorAll('.menu button')].map(b => [b.textContent, b.disabled, b.dataset.menu || ''])")
        page.shot(SCREENS / "cloud-real-view.png")
    (OUT / "cloud_real_upload.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1)[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
