"""The OpenYAM kit's calibration: its maker's published numbers in place of a chessboard round.

Calibrate on an OpenYAM with its own USB camera on the gripper offers two ways: the kit's numbers (Anvil's camera place
on the hand and lens, nothing moves) and the chessboard. The kit's numbers are saved as the camera's real calibration
(`calibration_real`, `source: "kit"`), so the run uses them as it uses a chessboard's: the camera placed on the hand,
the lens reported by the webcam, depth from the table, the pick skills. Offline: no Desktop, no arm.
"""

from __future__ import annotations

import math
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "server"))
PAGE = REPO / "frontend"

generator = pytest.importorskip("tulipulation.generator")
from tulipulation import arms, mounts  # noqa: E402

import api  # noqa: E402

WRIST_USB = {"type": "uvc", "mount": {"parent": "gripper", "fwd": -7, "left": 0, "up": 7.0, "tilt": 15, "pan": 0, "roll": 0}}


def test_the_kit_calibration_is_one_the_real_run_takes_as_it_takes_a_chessboards():
    made = api.kit_calibration("openyam", WRIST_USB, "fisheye", 0.025)
    camera = {**WRIST_USB, "calibration_real": made}
    tip = arms.spec("openyam", real=True).tip_frame
    # placed on the hand (CameraPoses), the lens reported by the webcam at the size it runs at, the table's height
    assert generator.real_calibration(camera, tip) is made
    assert generator.lens_usable(made)
    assert generator.calibrated_table(made) == 0.025
    info = generator.lens_info(made["lens"], "wrist/camera_optical")
    assert info.distortion_model == "equidistant" and (info.width, info.height) == generator.WEBCAM_SIZE
    assert made["source"] == "kit" and made["pass"] is True and made["kit"]["lens"] == "fisheye"


def test_the_numbers_are_anvils_said_in_the_apps_terms():
    kit = api.KIT_CAMERAS["openyam"]
    # Anvil's wrist_cam in its hand frame, less the 8 cm from hand to hand_tcp (this app's tcp), same rotation
    assert all(math.isclose(a, b, abs_tol=1e-9) for a, b in zip(kit["translation_xyz"], [0.074, 0.001, 0.009 - 0.08]))
    assert math.isclose(sum(v * v for v in kit["rotation_xyzw"]), 1.0, abs_tol=1e-4)
    # the mount the page shows is the app's own wording of that place
    assert mounts.mount_of_hand("openyam", kit["translation_xyz"], kit["rotation_xyzw"]) == kit["mount"]
    # the size the lens is scaled to is the size the app runs the USB camera at
    assert api.KIT_LENS_SIZE == generator.WEBCAM_SIZE
    fisheye = api.kit_calibration("openyam", WRIST_USB, "fisheye")["lens"]
    assert math.isclose(fisheye["fx"], 601.947 * 1280 / 1920, abs_tol=1e-3) and math.isclose(fisheye["cy"], 564.127 * 720 / 1080, abs_tol=1e-3)
    assert fisheye["distortion"] == [-0.0361109, -0.0040187, 0.000732895, -0.000256313]
    # without a table height the run keeps the model's table (0)
    assert generator.calibrated_table(api.kit_calibration("openyam", WRIST_USB)) == 0.0


def test_only_the_kits_own_camera_on_its_own_arm_gets_it():
    with pytest.raises(api.ApiError):
        api.kit_calibration("b601", WRIST_USB)
    with pytest.raises(api.ApiError):
        api.kit_calibration("openyam", {"type": "oak", "mount": {"parent": "gripper"}})
    with pytest.raises(api.ApiError):
        api.kit_calibration("openyam", {"type": "uvc", "mount": {"parent": "table"}})
    with pytest.raises(api.ApiError):
        api.kit_calibration("openyam", WRIST_USB, "zoom")
    for wrong in (0.07, -0.2, "high"):
        with pytest.raises(api.ApiError):
            api.kit_calibration("openyam", WRIST_USB, "fisheye", wrong)
    assert {lens["id"] for lens in api.KIT_CAMERAS["openyam"]["lenses"]} == {"fisheye", "pseudo-fisheye", "standard"}
    assert api.kit_offer({"arm": "openyam"})["maker"] == "Anvil" and api.kit_offer({"arm": "b601"}) is None


def test_the_step_offers_the_kit_first_and_moves_nothing_until_the_chessboard_is_chosen():
    page = (PAGE / "calibrate.js").read_text()
    opened = page[page.index("  function open(i) {"):]
    opened = opened[: opened.index("\n  }\n")]
    assert opened.index("if (kitFor(i)) { kitChoice(i); return; }") < opened.index("board(i);")
    chosen = page[page.index("  function kitChoice(i) {"):]
    chosen = chosen[: chosen.index("\n  }\n")]
    # the choice neither starts the lens step's live looks nor shows the demo of the arm's round
    assert "rpc(" not in chosen and "calibDemo" not in chosen and "$('calib-go').hidden = true;" in chosen
    assert "$('calib-board-go').addEventListener('click', function () { board(+$('calib').dataset.camera); });" in page
    used = page[page.index("$('calib-kit-use').addEventListener"):]
    used = used[: used.index("\n  });\n")]
    # the button only asks once more (the owner's ask, 2026-12-14): nothing is saved and nothing moves yet
    assert "$('kitask').hidden = false" in used and "saveProject" not in used and "rpc(" not in used
    yes = page[page.index("$('kitask-yes').addEventListener"):]
    yes = yes[: yes.index("\n  });\n")]
    # yes saves what the server makes of the kit's numbers, as a chessboard's result is saved, then closes the step
    assert "/kit-calibration?camera=" in yes and "C.saveProject({ cameras: allCams() })" in yes and "rpc(" not in yes
    assert yes.index("C.saveProject") < yes.index("$('calib').hidden = true")
    html = (PAGE / "index.html").read_text()
    assert html.index('id="calib-kit-use"') < html.index('id="calib-board-go"')
    # the card: its title, the diagram with the three numbers, no table height (the table is not the kit's)
    card = html[html.index('id="calib-choice"'):html.index('id="calib-board-go"')]
    assert "Anvil's OpenYAM kit default calibration" in card and 'id="calib-kit-fig"' in card
    assert all(f'id="calib-kit-d-{k}"' in card for k in ("up", "fwd", "tilt")) and "calib-kit-table" not in html
    assert 'id="kitask"' in html and "!$('kitask').hidden" in (PAGE / "app.js").read_text()
