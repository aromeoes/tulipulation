"""The 3D view's live objects (2026-12-18): the Perception list's things, found in the camera's newest picture about once
a second while the header's Objects button is on, drawn where they stand.

The perception module's `peek` places each detection in the world (`peeked`): with the project's table height the
shape its outline fits standing on the table, else the median depth inside its mask, as the panel's tries do. It is
read only: no memory, nothing for the planner or the agent. Offline: no Desktop, no arm, no models.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

np = pytest.importorskip("numpy")
tester = pytest.importorskip("tulipulation.perception_tester")

W, H = 640, 480
K = [500.0, 0.0, 320.0, 0.0, 500.0, 240.0, 0.0, 0.0, 1.0]
# the camera 0.5 m above the table at (0.3, 0), looking straight down: its x to the world's -y, its y to -x
TO_WORLD = np.array([[0.0, -1.0, 0.0, 0.3], [-1.0, 0.0, 0.0, 0.0], [0.0, 0.0, -1.0, 0.5], [0.0, 0.0, 0.0, 1.0]])


def _disc(cx=320, cy=240, r=20):
    yy, xx = np.mgrid[0:H, 0:W]
    return ((xx - cx) ** 2 + (yy - cy) ** 2) <= r * r


def test_a_thing_is_placed_from_the_depth_inside_its_mask():
    depth = np.full((H, W), 0.42, dtype=np.float32)   # the top of a thing 8 cm tall
    thing = tester.peeked("cup", 0.8123, [300, 220, 340, 260], _disc(), depth, K, TO_WORLD, None)
    assert thing["name"] == "cup" and thing["score"] == 0.812 and not thing["fitted"]
    assert thing["position"] == pytest.approx([0.3, 0.0, 0.08], abs=0.005)
    assert thing["foot"] is None and thing["height"] is None


def test_off_to_one_side_the_position_follows_the_picture():
    depth = np.full((H, W), 0.5, dtype=np.float32)
    thing = tester.peeked("pill bottle", 0.5, [400, 220, 440, 260], _disc(cx=420), depth, K, TO_WORLD, None)
    # 100 px right of the centre at 0.5 m is 0.1 m along the camera's x, the world's -y
    assert thing["position"] == pytest.approx([0.3, -0.1, 0.0], abs=0.005)


def test_nothing_without_depth_or_beyond_the_distance():
    assert tester.peeked("cup", 0.9, [300, 220, 340, 260], _disc(), np.zeros((H, W), np.float32), K, TO_WORLD, None) is None
    depth = np.full((H, W), 0.5, dtype=np.float32)
    assert tester.peeked("cup", 0.9, [300, 220, 340, 260], _disc(), depth, K, TO_WORLD, None, max_distance=0.2) is None
    assert tester.peeked("cup", 0.9, [300, 220, 340, 260], _disc(), depth, K, TO_WORLD, None, max_distance=0.8) is not None


def test_with_the_table_height_a_thing_stands_or_falls_back():
    depth = np.full((H, W), 0.5, dtype=np.float32)   # the table depth: every pixel the table's
    thing = tester.peeked("cup", 0.7, [300, 220, 340, 260], _disc(), depth, K, TO_WORLD, 0.0)
    assert thing is not None
    if thing["fitted"]:
        assert thing["foot"][:2] == pytest.approx([0.3, 0.0], abs=0.03) and thing["foot"][2] == 0.0
        assert thing["height"] > 0 and thing["width"] > 0
        assert thing["position"][2] == pytest.approx(thing["height"] / 2, abs=1e-3)
    else:
        assert thing["position"][:2] == pytest.approx([0.3, 0.0], abs=0.01)


class _Turns:
    def ask(self, name, work, seconds):
        assert name == "peek" and seconds == tester.WAIT_S["peek"]
        return work()


def test_a_peek_without_a_picture_says_why_and_an_empty_list_asks_nothing():
    module = object.__new__(tester.ObjectSceneRegistrationModule)
    module._turns = _Turns()
    module._latest_aligned_frames = None
    module._latest_color = None
    module.config = tester.SceneRegistrationConfig()
    said = module.peek.__wrapped__(module, ["cup"]) if hasattr(module.peek, "__wrapped__") else module.peek(["cup"])
    assert said["ok"] is False and "no picture" in said["why"] and said["things"] == []
    empty = module.peek.__wrapped__(module, []) if hasattr(module.peek, "__wrapped__") else module.peek([])
    assert empty == {"ok": True, "things": [], "words": []}


def test_the_page_offers_it_only_when_the_run_has_it_and_stops_when_off():
    page = (REPO / "frontend" / "layers.js").read_text()
    app = (REPO / "frontend" / "app.js").read_text()
    html = (REPO / "frontend" / "index.html").read_text()
    assert "if (has('peek')) mods.peek = m.id;" in app
    assert re.search(r'id="live-objs" aria-pressed="false" hidden', html)
    assert "lb.hidden = !tulip.mods().peek" in page
    assert "if (!O.on || O.busy || !W || document.hidden || !tulip.ready || !tulip.mods().peek || C.agentBusy) return;" in page
    assert "LIVE_MS = 1000" in page and "rpc('peek', 'peek', [O.words])" in page
