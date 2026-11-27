"""The calibration page predicts where the board's corners land through a measured fisheye (OpenCV's equidistant
model) when it plans views, and keeps them to the parts of the picture the whole board was seen in during the lens
step (the gripper hides the others). The page's own projection is run in Node against OpenCV's."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
cv2 = pytest.importorskip("cv2")


def page_project_source() -> str:
    page = (REPO / "frontend" / "calibrate.js").read_text()
    start = page.index("    function project(p) {")
    end = page.index("\n    }\n", start) + len("\n    }\n")
    return page[start:end]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_page_s_fisheye_projection_is_opencv_s():
    K = np.array([[340.0, 0.0, 641.0], [0.0, 339.0, 362.0], [0.0, 0.0, 1.0]])
    D = np.array([0.06, -0.015, 0.004, -0.001])
    points = np.array([[0.0, 0.0, 0.4], [0.1, -0.05, 0.3], [-0.25, 0.1, 0.2], [0.3, 0.2, 0.15], [-0.05, -0.3, 0.12]])
    expected, _ = cv2.fisheye.projectPoints(points.reshape(-1, 1, 3), np.zeros((1, 1, 3)), np.zeros((1, 1, 3)), K, D)
    script = (
        "var K = {fx: 340, fy: 339, cx: 641, cy: 362}, fish = " + json.dumps(list(D)) + ";\n"
        + page_project_source()
        + "\nconsole.log(JSON.stringify(" + json.dumps(points.tolist()) + ".map(function (p) { return project({x: p[0], y: p[1], z: p[2]}); })));\n"
    )
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30, check=True).stdout
    got = np.array(json.loads(out))
    assert np.allclose(got, expected.reshape(-1, 2), atol=0.05), (got, expected.reshape(-1, 2))
    # without a fisheye the page projects as a pinhole
    plain = subprocess.run(["node", "-e", "var K = {fx: 340, fy: 339, cx: 641, cy: 362}, fish = null;\n" + page_project_source() + "\nconsole.log(JSON.stringify(project({x: 0.1, y: -0.05, z: 0.3})));"],
                           capture_output=True, text=True, timeout=30, check=True).stdout
    assert np.allclose(json.loads(plain), [340 * 0.1 / 0.3 + 641, 339 * -0.05 / 0.3 + 362])


def test_the_planned_views_keep_to_where_the_board_was_seen():
    page = (REPO / "frontend" / "calibrate.js").read_text()
    assert "look.lens_model === 'equidistant' && look.lens_distortion" in page
    assert "if (usable && !usable[" in page and "look.usable_cells" in page
    module = (REPO / "src" / "tulipulation" / "hand_eye.py").read_text()
    assert '"usable_cells":' in module and '"lens_model":' in module and '"lens_distortion":' in module
