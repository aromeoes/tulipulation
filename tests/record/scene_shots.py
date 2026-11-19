"""Screenshots of the 3D view for each arm (docs/screens/scene-<arm>.png), with the view maximised.

Run with the app's Desktop up: <venv python> tests/record/scene_shots.py [arm ...]
"""

from __future__ import annotations

from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "stories"))

from browser import Browser  # noqa: E402
from conftest import APP, SCREENS, Dimos, open_project  # noqa: E402
from test_slice4 import ensure  # noqa: E402

NAMES = {"b601": "Bench B601", "xarm7": "Bench xArm7", "openyam": "Bench OpenYAM"}


def main() -> int:
    arms = sys.argv[1:] or list(NAMES)
    dimos = Dimos()
    with Browser.launch() as browser:
        page = browser.open(APP, 1400, 900)
        page.wait_js("!!window.tulip", 30)
        for arm in arms:
            ensure(page, dimos, NAMES[arm], arm, [{"type": "oak"}])
            page.click('.panel[data-id="view"] [data-act="max"]')
            page.pump(2.5)
            page.shot(SCREENS / f"scene-{arm}.png")
            page.click('.panel[data-id="view"] [data-act="max"]')
            print(arm, "done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
