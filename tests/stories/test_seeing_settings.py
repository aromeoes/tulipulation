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
    import dimos
    from dimos.perception.experimental.object_scene_registration import ObjectSceneRegistrationConfig

    from tulipulation import seeing

    shipped = set(typing.get_args(ObjectSceneRegistrationConfig.model_fields["detector_backend"].annotation))
    server = server_lists()
    offered = [d["id"] for d in server["DETECTORS"]]
    assert set(offered) <= shipped and set(offered) == set(seeing.PRESETS), (offered, shipped)
    for detector in server["DETECTORS"]:
        assert detector["what"] and detector["cost"] and "GB" in detector["cost"] and "s a look" in detector["cost"], detector
    # the module's own default, and what DimOS's grasp blueprint sets when it is simulated
    assert ObjectSceneRegistrationConfig.model_fields["detector_backend"].default == "yoloe"
    grasp = (Path(dimos.__file__).parent / "robot" / "manipulators" / "xarm" / "blueprints" / "grasp.py").read_text()
    simulated = grasp[grasp.index("def _scene_registration()") :]
    simulated = simulated[simulated.index("if SIMULATED:") : simulated.index("return ObjectSceneRegistrationModule.blueprint(", simulated.index("if SIMULATED:") + 60)]
    own = {key: re.search(rf'{key}=("?)([\w.]+)\1', simulated).group(2) for key in ("detector_backend", "segmentation_backend", "detector_confidence", "segmentation_confidence")}
    default = seeing.PRESETS[seeing.DEFAULT_DETECTOR]
    assert server["DEFAULT_DETECTOR"] == seeing.DEFAULT_DETECTOR == own["detector_backend"] == "owlv2"
    assert [d["id"] for d in server["DETECTORS"] if d.get("default")] == ["owlv2"]
    assert default["segmentation_backend"] == own["segmentation_backend"] and default["detector_confidence"] == float(own["detector_confidence"]) and default["segmentation_confidence"] == float(own["segmentation_confidence"])
    # every preset is a setting the module takes
    for preset in seeing.PRESETS.values():
        ObjectSceneRegistrationConfig(**preset)
    # no list of things is written in the server or in the module: it is the project's data and the scene's
    assert "DEFAULT_PROMPTS" not in server and not hasattr(seeing, "DEFAULT_PROMPTS")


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
