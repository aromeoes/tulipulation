"""How a project sees: which of DimOS's detectors finds the things, and what it is asked to look for.

DimOS's scene registration module (ObjectSceneRegistrationModule) ships three detector backends. What is DimOS's
own default depends on where one looks (checked in the checkout this app runs, tag desktop-gateway-v8.5.1):

- the module's config default: `yoloe` (prompt mode LRPC, confidence 0.6), masks from the same model;
- DimOS's grasp blueprint when simulated (dimos/robot/manipulators/xarm/blueprints/grasp.py, `if SIMULATED`):
  `owlv2` at confidence 0.07 with `yolo` masks, objects 5 cm apart kept apart, one sighting is enough;
- the same blueprint on real hardware, and the xArm simulation and teleop blueprints: `moondream` with `edgetam`.

This bench is simulated and its pick skills are the grasp blueprint's, so the default here is that blueprint's
simulated setting: owlv2 at 0.07 with yolo masks. The others are offered as a project setting, with what was
measured on this bench (docs/perception-report-2026-11-18.md). The page's list is server/api.py's DETECTORS; a
check keeps the two and DimOS's own list of backends in step.
"""

from __future__ import annotations

from typing import Any

#: What a new project looks for: the four things on the bench, by the words the detectors know them by.
DEFAULT_PROMPTS = ["blue cube", "brown box", "red can", "black box"]

DEFAULT_DETECTOR = "owlv2"

#: Per detector: the scene registration module's settings.
PRESETS: dict[str, dict[str, Any]] = {
    # DimOS's simulated grasp blueprint
    "owlv2": {"detector_backend": "owlv2", "segmentation_backend": "yolo", "detector_confidence": 0.07, "segmentation_confidence": 0.05},
    # as measured on this bench: moondream's boxes, the same masks
    "moondream": {"detector_backend": "moondream", "segmentation_backend": "yolo", "segmentation_confidence": 0.05},
    # the module's own default model, asked by text (its LRPC mode takes no words); 0.25 as measured
    "yoloe": {"detector_backend": "yoloe", "segmentation_backend": "yolo", "prompt_mode": "prompt", "detector_confidence": 0.25},
}


def detector(perception: dict | None) -> str:
    chosen = (perception or {}).get("detector") or DEFAULT_DETECTOR
    return chosen if chosen in PRESETS else DEFAULT_DETECTOR


def prompts(perception: dict | None) -> list[str]:
    """The project's list of things to look for (its own, or the bench's four)."""
    listed = (perception or {}).get("prompts")
    if not isinstance(listed, list):
        return list(DEFAULT_PROMPTS)
    out: list[str] = []
    for word in listed:
        word = " ".join(str(word).split())[:40]
        if word and word.lower() not in [w.lower() for w in out]:
            out.append(word)
    return out[:12] or list(DEFAULT_PROMPTS)


#: DimOS's own setting on real hardware (the not-simulated branch of its grasp blueprint, and its xArm blueprints):
#: synthetic pictures score far lower than real ones, so the simulated default (owlv2 at 0.07) calls a real desk
#: full of things (12 "black boxes" on the owner's desk, 2026-11-19).
REAL_DEFAULT = {"detector_backend": "moondream", "segmentation_backend": "edgetam"}


def module_settings(perception: dict | None, real: bool = False) -> dict[str, Any]:
    """Keyword settings for ObjectSceneRegistrationModule.blueprint (without the frame). `real`: a project that
    is on the default detector gets DimOS's default for real hardware instead of its default for simulation."""
    perception = perception or {}
    settings = dict(REAL_DEFAULT if real and detector(perception) == DEFAULT_DETECTOR else PRESETS[detector(perception)])
    # single settings a check or a measurement overrides (tests/manual/perception_bench.py)
    for key, name in (("segmenter", "segmentation_backend"), ("detector_confidence", "detector_confidence"), ("segmentation_confidence", "segmentation_confidence"), ("prompt_mode", "prompt_mode")):
        if perception.get(key):
            settings[name] = perception[key] if isinstance(perception[key], str) else float(perception[key])
    return settings
