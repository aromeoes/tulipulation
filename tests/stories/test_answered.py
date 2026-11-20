"""Who answered (src/tulipulation/answered.py): the labels of the two answers to "What do you see?" are read from
the models that ran, travel in the tools' results, and are put on the agent's answer by the app, not by the model."""

from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tulipulation import answered  # noqa: E402


class EdgeTAMImageSegmenter:      # DimOS's class of that name keeps no model id: it is named by its class
    pass


MOONDREAM = SimpleNamespace(config=SimpleNamespace(model_name="vikhyatk/moondream2"))
OWL = SimpleNamespace(config=SimpleNamespace(model_name="google/owlv2-base-patch16-ensemble"))
YOLOE_MASKS = SimpleNamespace(model=SimpleNamespace(ckpt_path="/home/x/data/models_yoloe/yoloe-11s-seg.pt"))


def test_names_are_read_from_the_model_that_ran():
    assert answered.described_by(MOONDREAM) == "Moondream"
    assert answered.described_by("gpt-4o") == "gpt-4o" and answered.described_by("openai:gpt-4o-mini") == "gpt-4o-mini"
    # an id of no known family is shown as it is, without its provider or folder
    assert answered.readable("ollama:llava:13b") == "llava:13b" and answered.readable("some-org/new-vision-model") == "new-vision-model"
    box_segmenter = SimpleNamespace(_detector=SimpleNamespace(model=SimpleNamespace(ckpt_path="/d/models_yoloe/yoloe-11s-seg.pt")))
    assert answered.detected_by(OWL, box_segmenter) == "Perception module · OWLv2 + YOLOE"
    assert answered.detected_by(MOONDREAM, EdgeTAMImageSegmenter()) == "Perception module · Moondream + EdgeTAM"
    assert answered.detected_by(OWL, YOLOE_MASKS) == "Perception module · OWLv2 + YOLOE"
    assert answered.detected_by(OWL, None) == "Perception module · OWLv2" and answered.detected_by(OWL, "none") == "Perception module · OWLv2"
    # the label follows the model: another detector, another name
    assert answered.detected_by(SimpleNamespace(config=SimpleNamespace(model_name="IDEA-Research/grounding-dino-tiny")), None) == "Perception module · Grounding DINO"


def test_a_tools_result_carries_who_gave_it():
    result = answered.signed("Perception module · Moondream + EdgeTAM", "Detected 3 object(s):\n  - power bank (object_id='a637')\n  - red box (object_id='ca7b')\n  - red box (object_id='11aa')")
    by, rest = answered.unsigned(result)
    assert by == "Perception module · Moondream + EdgeTAM" and rest.startswith("Detected 3 object(s):")
    assert answered.counted(rest) == "1 power bank, 2 red box"
    assert answered.unsigned("No objects detected.") == (None, "No objects detected.") and answered.counted("No objects detected.") is None
    assert answered.signed(None, "No description: no key") == "No description: no key"


def test_the_agents_two_parts_get_the_names_of_what_ran_in_that_turn():
    text = "Picture: a black power adapter and a red case on a white desk.\n\nDetector: it found 1 power bank and 1 red box."
    by = {"description": "Moondream", "detection": "Perception module · Moondream + EdgeTAM"}
    assert answered.parts_of(text, by) == [
        {"kind": "description", "by": "Moondream", "text": "a black power adapter and a red case on a white desk."},
        {"kind": "detection", "by": "Perception module · Moondream + EdgeTAM", "text": "it found 1 power bank and 1 red box."},
    ]
    # the fallback answered in this turn: the same text of the agent, the other name
    assert answered.parts_of(text, {**by, "description": "gpt-4o"})[0]["by"] == "gpt-4o"
    # as the model sometimes writes them
    bold = "Here is what I see.\n\n**Picture:** a desk.\n- **Detector:** nothing from the list."
    assert [(p["kind"], p["by"], p["text"]) for p in answered.parts_of(bold, by)] == [("text", None, "Here is what I see."), ("description", "Moondream", "a desk."), ("detection", "Perception module · Moondream + EdgeTAM", "nothing from the list.")]
    # no description in this turn: that part keeps no name, none is made up
    assert answered.parts_of("Picture: no description, the local model cannot run.\nDetector: 1 red box.", {"description": None, "detection": "Perception module · OWLv2 + YOLOE"})[0]["by"] is None
    assert answered.parts_of("The arm is at home.", by) is None
