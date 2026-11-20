"""Open the app's page in the checks' browser and evaluate JavaScript in it (one expression per argument).

    <venv python> tests/manual/page_js.py [--tab gz] [--shot file.png] 'expression' ...
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stories"))

from browser import Browser  # noqa: E402
from conftest import APP  # noqa: E402

args = sys.argv[1:]
tab = shot = None
while args and args[0] in ("--tab", "--shot"):
    if args[0] == "--tab":
        tab = args[1]
    else:
        shot = args[1]
    args = args[2:]
with Browser.launch() as browser:
    page = browser.open(APP, 1500, 950)
    page.call("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__tulipMaskEmail = true"})
    page.goto(APP)
    page.wait_js("!!window.tulip && tulip.ready && tulip.world() && tulip.world().shown()", 120, "the bench")
    if tab:
        page.click(f'[data-tab="{tab}"]')
        page.pump(2.5)
    for expression in args:
        if expression.startswith("pump:"):
            page.pump(float(expression[5:]))
            continue
        print(json.dumps(page.js(expression))[:3000], flush=True)
    if shot:
        page.shot(shot)
