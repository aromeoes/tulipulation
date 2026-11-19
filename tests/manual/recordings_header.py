"""Screenshots of the Recordings panel's header: normal width, narrow, while recording, in replay.

    <venv python> tests/manual/recordings_header.py <folder>
"""

from __future__ import annotations

from pathlib import Path
import sys
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "stories"))

from browser import Browser  # noqa: E402
from conftest import APP, Dimos, open_project, story_project  # noqa: E402


def main() -> int:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    dimos = Dimos()
    with Browser.launch() as browser:
        page = browser.open(APP, 1440, 900)
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__tulipMaskEmail = true"})
        page.goto(APP)
        page.wait_js("!!window.tulip", 30)
        open_project(page, dimos, story_project())
        page.pump(2.0)

        def shot(name: str) -> dict:
            box = page.js("(() => { const r = document.querySelector('.panel[data-id=recs] .rtools').getBoundingClientRect(); return {x: Math.max(0, r.left - 6), y: Math.max(0, r.top - 36), width: r.width + 12, height: r.height + 110} })()")
            data = page.call("Page.captureScreenshot", {"format": "png", "clip": {**box, "scale": 2}})["result"]["data"]
            import base64
            (folder / f"{name}.png").write_bytes(base64.b64decode(data))
            return page.js("Object.fromEntries(['rec', 'lr-btn', 'r-task', 'r-sort', 'cloud-btn', 'r-path'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return [id, {h: Math.round(r.height * 10) / 10, mid: Math.round((r.top + r.height / 2) * 10) / 10, font: getComputedStyle(document.getElementById(id)).fontSize}] }))")

        print("normal", shot("normal"))
        page.size(820, 900)
        page.pump(1.0)
        print("narrow", shot("narrow"))
        page.size(1440, 900)
        page.pump(1.0)
        page.click("#rec")
        page.pump(2.0)
        print("recording", shot("recording"))
        page.click("#rec-discard")
        page.pump(1.5)
        if page.js("!!document.querySelector('#rlist .rrow [data-act=replay]')"):
            page.click("#rlist .rrow [data-act=replay]")
            page.wait_js("tulip.state().replay", 30)
            page.pump(1.0)
            print("replay", shot("replay"))
            page.click("#rp-exit")
            page.pump(1.0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
