"""The perception tester's own arithmetic and choices (src/tulipulation/perception_tester.py), without a model or
a running project: the outline drawn for a mask, the position a depth picture gives, the words taken from a
description, who describes a picture, and the settings a try runs with."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

pt = pytest.importorskip("tulipulation.perception_tester")
from tulipulation import seeing  # noqa: E402

K = [600.0, 0.0, 320.0, 0.0, 600.0, 240.0, 0.0, 0.0, 1.0]


def test_a_mask_becomes_an_outline_the_page_can_draw():
    mask = np.zeros((480, 640), np.uint8)
    mask[100:200, 300:400] = 255
    assert pt.outline(mask) == [[[300, 100], [300, 199], [399, 199], [399, 100]]]
    # a round mask is cut down to a drawable number of points, and specks are left out
    yy, xx = np.mgrid[:480, :640]
    disc = (((xx - 320) ** 2 + (yy - 240) ** 2) < 150**2).astype(np.uint8) * 255
    disc[5:7, 5:7] = 255
    shapes = pt.outline(disc, most_points=40)
    assert len(shapes) == 1 and 8 <= len(shapes[0]) <= 40
    assert pt.outline(np.zeros((480, 640), np.uint8)) == []


def test_the_position_is_the_middle_of_the_mask_at_its_median_depth():
    depth = np.full((480, 640), 0.5, np.float32)
    mask = np.zeros((480, 640), np.uint8)
    mask[100:200, 300:400] = 255
    x, y, z = pt.point_in_camera([300, 100, 400, 200], mask, depth, K)
    assert z == 0.5 and abs(x - (349.5 - 320) / 600 * 0.5) < 1e-3 and abs(y - (149.5 - 240) / 600 * 0.5) < 1e-3
    # without a mask: the inner half of the box; a far wall around the thing does not move it
    depth[:] = 3.0
    depth[120:180, 320:380] = 0.4
    assert pt.point_in_camera([300, 100, 400, 200], None, depth, K)[2] == pytest.approx(0.4)
    # no depth there, or no camera matrix: no position
    assert pt.point_in_camera([0, 0, 10, 10], None, np.zeros((480, 640), np.float32), K) is None
    assert pt.point_in_camera([300, 100, 400, 200], mask, depth, [0.0] * 9) is None


def test_a_description_offers_short_words_for_the_list():
    said = "A red mug, the black tape; a small blue screwdriver and two pens.\nThis is a long sentence that is not a thing at all"
    assert pt.words_from(said) == ["red mug", "black tape", "small blue screwdriver", "pens"]
    assert pt.words_from("") == [] and pt.words_from("Red Mug, red mug") == ["red mug"]
    assert len(pt.words_from(", ".join(f"thing {i}" for i in range(40)))) == seeing.MOST_WORDS


@pytest.mark.parametrize("asked, local_can, has_key, who", [
    ("auto", True, True, "local"), ("auto", True, False, "local"), ("auto", False, True, "openai"), ("auto", False, False, None),
    ("local", True, True, "local"), ("local", False, True, None),
    ("openai", True, True, "openai"), ("openai", True, False, None),
])
def test_who_describes_the_picture(asked, local_can, has_key, who):
    chosen, why = pt.who_describes(asked, local_can, has_key)
    assert chosen == who and why
    if chosen is None:
        assert why[0].isupper() and why.endswith("."), "said plainly when neither can"
    if asked == "auto" and chosen == "openai":
        assert "because the local one cannot run" in why


def test_a_try_runs_the_projects_settings_unless_it_names_a_detector():
    # no detector named: what the project's own scene registration runs (on real hardware, DimOS's default for it)
    assert pt.settings_for(seeing.DEFAULT_DETECTOR, True, False) == seeing.module_settings({})
    assert pt.settings_for(seeing.DEFAULT_DETECTOR, True, True) == seeing.REAL_DEFAULT
    # a detector named for the try: DimOS's preset for it, also on real hardware
    assert pt.settings_for("owlv2", False, True)["detector_backend"] == "owlv2"
    tried = pt.settings_for("owlv2", False, False, {"detector_confidence": 0.3, "segmentation_backend": "none"})
    assert tried["detector_confidence"] == 0.3 and tried["segmentation_backend"] == "none"
    assert seeing.PRESETS["owlv2"]["detector_confidence"] != 0.3, "the project's setting is not changed by a try"
    assert set(seeing.PRESETS) == {"owlv2", "moondream", "yoloe"}


def test_a_try_runs_on_the_models_the_project_already_holds():
    # Camera only: the project looks with Moondream and EdgeTAM (about 5 GB of an 8 GB card): a try loads nothing
    camera_only = {"detector_backend": "moondream", "segmentation_backend": "edgetam", "has_segmenter": True}
    assert pt.sharing({"detector_backend": "moondream", "segmentation_backend": "edgetam"}, camera_only) == {"detector": "project", "segmenter": "project"}
    assert pt.sharing({"detector_backend": "moondream", "segmentation_backend": "none"}, camera_only) == {"detector": "project", "segmenter": "none"}
    # the simulated default: owlv2 takes its threshold with each call, so another threshold needs no other model
    simulated = {"detector_backend": "owlv2", "segmentation_backend": "yolo", "detector_confidence": 0.07, "has_segmenter": True}
    assert pt.sharing({"detector_backend": "owlv2", "segmentation_backend": "yolo", "detector_confidence": 0.4}, simulated) == {"detector": "project", "segmenter": "project"}
    # only a different detector, or different masks, loads something beside the project's
    assert pt.sharing({"detector_backend": "owlv2", "segmentation_backend": "yolo"}, camera_only) == {"detector": "extra", "segmenter": "extra"}
    assert pt.sharing({"detector_backend": "moondream", "segmentation_backend": "edgetam"}, simulated) == {"detector": "extra", "segmenter": "extra"}
    assert pt.sharing({"detector_backend": "owlv2", "segmentation_backend": "edgetam", "detector_confidence": 0.07}, simulated) == {"detector": "project", "segmenter": "extra"}
    # YOLO-E fixes its threshold when it is made, and brings its own masks
    yoloe = {"detector_backend": "yoloe", "segmentation_backend": "none", "detector_confidence": 0.25, "prompt_mode": "prompt", "has_segmenter": False}
    assert pt.sharing({"detector_backend": "yoloe", "segmentation_backend": "yolo", "detector_confidence": 0.25, "prompt_mode": "prompt"}, yoloe) == {"detector": "project", "segmenter": "none"}
    assert pt.sharing({"detector_backend": "yoloe", "segmentation_backend": "yolo", "detector_confidence": 0.5, "prompt_mode": "prompt"}, yoloe)["detector"] == "extra"


def test_the_tries_are_part_of_scene_registration_and_leave_no_trace_in_it():
    # DimOS #5204 replaced its scene registration by localize: the app's module is DimOS's localize for manipulation
    from dimos.manipulation.manipulation_localize import ManipulationLocalize

    assert issubclass(pt.SceneRegistration, ManipulationLocalize), "the tries run inside the module that holds the project's models"
    assert {"try_words", "describe", "tried", "tester_status", "describe_picture", "scan_scene", "get_detected_objects"} <= set(dir(pt.SceneRegistration))
    import inspect

    source = (REPO / "src" / "tulipulation" / "perception_tester.py").read_text()
    body = source[source.index("class ObjectSceneRegistrationModule("):]
    # a try asks the detector and the segmenter and stops there: no object list, no published detections, no scan
    tries = "".join(inspect.getsource(getattr(pt.SceneRegistration, name)) for name in ("try_words", "_look", "_ask", "describe", "_describe", "_describe_openai", "_picture"))
    for trace in ("self._objects", ".publish(", "_localize", "scan_scene(", "_look_now(", "_tell(", "self._found"):
        assert trace not in tries, f"a try touches {trace}"
    assert "with self._processing_lock:" in tries, "a try holds the module's lock around the models, as its own pass does"
    # when another model does not fit, the answer names what is in the way and the way on
    assert "try with it instead" in body and '"instead": "project"' in body
    # the description uses the project's own model when that is Moondream
    assert 'self._detector_backend == "moondream"' in body and "self._detector.query(" in body
