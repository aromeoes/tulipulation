"""The detector setting offers only what this DimOS ships, and its default is DimOS's own. No project runs."""

from __future__ import annotations

from pathlib import Path
import re
import typing

REPO = Path(__file__).resolve().parents[2]


def server_lists() -> dict:
    source = (REPO / "server" / "api.py").read_text()
    namespace: dict = {}
    exec(source[source.index('DEFAULT_DETECTOR = "') : source.index("def perception(")], namespace)
    return namespace


def test_detectors_offered_are_the_ones_dimos_ships_and_the_default_is_dimos_own():
    import importlib.util
    import inspect

    from dimos.manipulation.manipulation_localize import ManipulationLocalizeConfig

    from tulipulation import localize_models, perception_tester as pt, seeing

    server = server_lists()
    offered = [d["id"] for d in server["DETECTORS"]]
    assert set(offered) == set(seeing.PRESETS) == {"owlv2", "moondream", "yoloe"}, offered
    # each is a model DimOS ships, made from DimOS's own class (localize_models): none is this app's
    made = inspect.getsource(localize_models)
    for module, name in (("dimos.perception.detection.detectors.owlv2", "Owlv2Detector"), ("dimos.models.vl.moondream", "MoondreamVlModel"), ("dimos.perception.detection.detectors.yoloe", "Yoloe2DDetector")):
        assert f"from {module} import {name}" in made and importlib.util.find_spec(module) is not None, module
    for detector in server["DETECTORS"]:
        assert detector["what"] and detector["cost"] and "GB" in detector["cost"] and "s a look" in detector["cost"], detector
    # the detector of DimOS's localize (which holds the models since DimOS #5204) is the app's default
    assert ManipulationLocalizeConfig.model_fields["detector"].default == "owlv2"
    assert server["DEFAULT_DETECTOR"] == seeing.DEFAULT_DETECTOR == "owlv2"
    assert [d["id"] for d in server["DETECTORS"] if d.get("default")] == ["owlv2"]
    # its settings are the ones DimOS's simulated grasp blueprint had before localize, as measured on this bench
    assert seeing.PRESETS[seeing.DEFAULT_DETECTOR] == {"detector_backend": "owlv2", "segmentation_backend": "yolo", "detector_confidence": 0.07, "segmentation_confidence": 0.05}
    # every preset is a setting the module takes, with what DimOS's localize is given for it: the project's models
    # under the project's name, and one threshold (the detector's) for a box to count
    for name in seeing.PRESETS:
        settings = {**seeing.module_settings({"detector": name}), **seeing.localize_settings({"detector": name})}
        config = pt.SceneRegistrationConfig(**settings)
        assert config.detector == config.segmenter == seeing.PROJECT_MODEL and config.embedder == "siglip"
        floor = settings.get("detector_confidence") or seeing.DEFAULT_CONFIDENCE[name]
        assert config.params.candidate_floor == config.params.accept_score == floor and config.params.min_views == 1
    # no list of things is written in the server or in the module: it is the project's data and the scene's
    assert "DEFAULT_PROMPTS" not in server and not hasattr(seeing, "DEFAULT_PROMPTS")


def test_a_thing_on_the_tables_depth_is_not_taken_for_the_table():
    """2026-12-11, the owner on the real OpenYAM: pick and place found nothing (six scans, "Detected 0 object(s)"),
    though the detector boxed the deodorant in the same picture. The fisheye's depth is the table's (table_depth.py),
    one plane under every pixel, so a thing's points lie on the plane localize fits as the support, and its
    surface-patch test dropped every one. Run through localize's own gate: dropped without `flat_depth`, kept with it."""
    from types import SimpleNamespace

    import numpy as np

    from dimos.msgs.geometry_msgs.Transform import Transform
    from dimos.perception.localize.localize import _lift
    from dimos.perception.localize.support_plane import SupportPlane

    from tulipulation import seeing

    mid = 0.045  # the depth's plane: the table top plus half a typical thing
    xs, ys = np.meshgrid(np.linspace(0.30, 0.36, 12), np.linspace(-0.04, 0.04, 12))
    on_plane = np.column_stack([xs.ravel(), ys.ravel(), np.full(xs.size, mid)])
    thing = SimpleNamespace(pointcloud=SimpleNamespace(pointcloud=SimpleNamespace(points=on_plane)))
    rig = SimpleNamespace(world_to_optical=lambda ts, frame: Transform(), lift=lambda detections, transform: [thing])
    picture = SimpleNamespace(ts=0.0, image=SimpleNamespace(frame_id="wrist/camera_optical"))
    support = SupportPlane((0.0, 0.0, 1.0, -mid))  # what localize fits on that depth: the same plane

    def kept(flat_depth: bool) -> int:
        params = seeing.localize_settings({"detector": "owlv2"}, real=True, flat_depth=flat_depth)["params"]
        return len(_lift(picture, rig, params, support))

    assert kept(False) == 0, "the gate this works around is still in localize"
    assert kept(True) == 1
    # a camera with depth of its own keeps localize's test: a patch of the table is not a thing
    assert seeing.localize_settings({"detector": "owlv2"}, real=True)["params"].surface_patch_max_rise_m == 0.003


def test_the_list_of_things_to_look_for_is_cleaned_and_reaches_the_agent():
    from tulipulation import arms, prompts, seeing

    assert seeing.clean(["  red   can ", "Red can", "", "pen"]) == ["red can", "pen"] and seeing.clean(None) == []
    assert seeing.look_for({"look_for": {"real": ["  red   can ", "pen"]}}, None) == ["red can", "pen"] and seeing.look_for(None, None) == []
    text = prompts.system_prompt(arms.spec("b601"), look_for=["red can", "pen"])
    assert '"red can, pen"' in text and "blue cube, brown box" not in text
    picture = prompts.system_prompt(arms.spec("b601"), sees=False, picture=True, look_for=["red can", "pen"])
    assert 'detect once with this whole list: "red can, pen"' in picture and "calibrate the camera first" in picture
    # the two answers are marked, and no model is named by the prompt
    assert '"Picture:"' in picture and '"Detector:"' in picture and "Moondream" not in picture and "OWL" not in picture
    blind = prompts.system_prompt(arms.spec("b601"), sees=False, cameras=0)
    assert "this project has no camera" in blind


def test_a_question_never_moves_the_arm_in_any_of_the_agents_instructions():
    """2026-11-22, the owner: "When I typed 'what do you see' the arm went back to home. Why?" The instructions sent
    the arm home before every look. Now a question is answered from where the camera is; the arm moves only when a
    movement is asked for, and says so in one line first."""
    from tulipulation import arms, prompts, turns

    arm = arms.spec("b601")
    variants = {
        "simulation, sees where things are": prompts.system_prompt(arm, look_for=["red can"]),
        "the picture only (not calibrated)": prompts.system_prompt(arm, sees=False, picture=True, look_for=["red can"]),
        "real hardware, the picture only": prompts.system_prompt(arm, sees=False, picture=True, look_for=["red can"], real=True),
        "camera only": prompts.system_prompt(arm, sees=False, picture=True, look_for=["red can"], real=True, stand_in=True),
    }
    for name, text in variants.items():
        ours = text[text.index("# This bench"):]
        flat = " ".join(ours.split())
        assert "A question never moves the arm or the gripper." in flat, name
        assert all(tool in flat for tool in turns.MOVES), f"{name}: the tools that move are not all named"
        assert "say that you see nothing" in flat and "Do not go home to look, do not offer to move the arm to see better, and do not ask whether you should." in flat, name
        assert "write one short line saying what you are about to do" in flat, name
        # nothing sends the arm anywhere before a look any more
        for gone in ("Call go_home before scan_objects", "call go_home (from the home pose the camera sees the whole bench), then", "go_home before a scan", "before every look"):
            assert gone not in flat, f"{name}: still says {gone!r}"
        look = flat[flat.index("When asked what you see"):][:400] if "When asked what you see" in flat else ""
        assert "go_home" not in look, f"{name}: the look itself mentions go_home: {look}"
    # going home is tied to a movement that was asked for
    sim = " ".join(variants["simulation, sees where things are"].split())
    assert "When asked to pick a thing (and only then, or when asked to go home): go_home first" in sim
