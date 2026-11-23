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


#: At most this many words are asked for in one look (each word costs detector time, and long lists blur).
MOST_WORDS = 12


def clean(listed: Any) -> list[str]:
    """A list of words as typed, tidied: trimmed, no doubles (whatever the case), no more than MOST_WORDS."""
    out: list[str] = []
    for word in listed if isinstance(listed, (list, tuple)) else []:
        word = " ".join(str(word).split())[:40]
        if word and word.lower() not in [w.lower() for w in out]:
            out.append(word)
    return out[:MOST_WORDS]


def look_for(perception: dict | None, scene_words: list[str] | None) -> list[str]:
    """The things a run looks for. There is no list in the code: it is the project's data and the scene's.

    In simulation (`scene_words`: the words of the things that are on the simulated bench, bench.words()) it is
    those words, less the ones the user took out, plus the ones the user added: when the scene's objects change,
    the list follows. On real hardware and in Camera only (`scene_words` None) it is only what the user said is
    on the bench: it starts empty and never takes the simulated bench's words.

    The project stores the user's changes, not the list: perception.look_for = {"sim": {"added": [...],
    "removed": [...], "order": [...]}, "real": [...]}. A project from before stored one whole list (`prompts`): it is read as
    that many changes to the simulated bench's words."""
    perception = perception or {}
    edits = perception.get("look_for") if isinstance(perception.get("look_for"), dict) else {}
    if scene_words is None:
        return clean(edits.get("real"))
    scene = clean(scene_words)
    sim = edits.get("sim") if isinstance(edits.get("sim"), dict) else None
    if sim is None and isinstance(perception.get("prompts"), list):
        whole = clean(perception["prompts"])
        lowered = [w.lower() for w in whole]
        sim = {"added": [w for w in whole if w.lower() not in [x.lower() for x in scene]], "removed": [w for w in scene if w.lower() not in lowered], "order": whole}
    sim = sim or {}
    removed = [w.lower() for w in clean(sim.get("removed"))]
    listed = clean([w for w in scene if w.lower() not in removed] + clean(sim.get("added")))
    order = [w.lower() for w in clean(sim.get("order"))]   # the order the user gave the words, where they gave one
    return sorted(listed, key=lambda w: order.index(w.lower()) if w.lower() in order else len(order)) if order else listed


def changes(wanted: list[str], scene_words: list[str] | None) -> dict[str, Any] | list[str]:
    """What to store for a list the user made: for a simulated bench the changes to the scene's words, else the list."""
    wanted = clean(wanted)
    if scene_words is None:
        return wanted
    scene = clean(scene_words)
    lowered = [w.lower() for w in wanted]
    return {"added": [w for w in wanted if w.lower() not in [x.lower() for x in scene]], "removed": [w for w in scene if w.lower() not in lowered], "order": wanted}


#: DimOS's own setting on real hardware (the not-simulated branch of its grasp blueprint, and its xArm blueprints):
#: synthetic pictures score far lower than real ones, so the simulated default (owlv2 at 0.07) calls a real desk
#: full of things (one word came back 12 times on the owner's desk, 2026-11-19).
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
