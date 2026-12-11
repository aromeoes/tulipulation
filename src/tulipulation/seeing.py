"""How a project sees: which detector finds the things, and what it is asked to look for.

The three detectors and their settings are the ones DimOS's scene registration module shipped until DimOS #5204
removed it (as checked at tag desktop-gateway-v8.5.1):

- that module's config default: `yoloe` (prompt mode LRPC, confidence 0.6), masks from the same model;
- DimOS's grasp blueprint when simulated: `owlv2` at confidence 0.07 with `yolo` masks, objects 5 cm apart kept
  apart, one sighting is enough;
- the same blueprint on real hardware, and the xArm simulation and teleop blueprints: `moondream` with `edgetam`.

This bench is simulated, so the default here is the simulated setting: owlv2 at 0.07 with yolo masks. The others
are offered as a project setting, with what was measured on this bench (docs/perception-report-2026-11-18.md). The
page's list is server/api.py's DETECTORS; a check keeps the two in step.

DimOS now sees through localize (dimos/perception/localize), whose own setting is SigLIP, OWLv2 and EdgeTAM with
thresholds fit on real recordings from two arm poses. `localize_settings` gives localize the project's detector and
masks instead, with the thresholds that keep a project seeing as it did (perception_tester.py runs it).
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


#: The name under which a run's perception module gives the project's detector and masks to DimOS's localize.
PROJECT_MODEL = "tulipulation-project"
#: A detector's threshold when the project sets none. Moondream gives no score: every box it returns counts.
DEFAULT_CONFIDENCE = {"owlv2": 0.1, "yoloe": 0.25, "moondream": 0.25}
#: A rise no cloud stays under: localize's surface-patch test never drops a thing (`localize_settings`, `flat_depth`).
NO_SURFACE_TEST = -1.0


def localize_settings(perception: dict | None, real: bool = False, flat_depth: bool = False) -> dict[str, Any]:
    """DimOS's localize settings for a project (perception_tester.SceneRegistration.blueprint): its models and its
    thresholds.

    - The detector and the masks are the project's, made by the perception module under `PROJECT_MODEL`; the
      embedding model that indexes the camera's memory is localize's own (SigLIP).
    - `candidate_floor` and `accept_score`: the project's detector threshold for both. The module this replaces had
      one threshold; localize's defaults (0.25 and 0.40) are for real pictures, and the simulated bench's pictures
      score far lower (which is why DimOS's own simulated setting was 0.07).
    - `min_views` 1: one look from where the arm is answers. DimOS's own flow looks from two arm poses.
    - `cluster_radius_m` 0.05: two things 5 cm apart are two things, as before.
    - `min_camera_range_m` 0.05: the wrist camera of a small arm looks at the table from 20 to 40 cm; localize's
      default (0.28) would drop what is nearer.
    - `embed_hz` 2: a scan reads the pictures taken since it was asked, and the next one is at most half a second away.
    - `flat_depth`: the camera's depth is the table's (table_depth.py), one plane under every pixel. Localize drops a
      thing whose points lie within 3 mm of the plane it fits as the support (a patch of the table, not an object),
      and on that depth every thing does: the real OpenYAM's scans found nothing (2026-12-11). With it the test is
      off (`surface_patch_max_rise_m` below any height); the base's own patch is already cut out of the depth.
    """
    from dimos.perception.localize.types import LocalizeParams

    settings = module_settings(perception, real=real)
    floor = float(settings.get("detector_confidence") or DEFAULT_CONFIDENCE.get(settings["detector_backend"], 0.25))
    return {
        "embedder": "siglip", "detector": PROJECT_MODEL, "segmenter": PROJECT_MODEL,
        "params": LocalizeParams(candidate_floor=floor, accept_score=floor, min_views=1, cluster_radius_m=0.05, min_camera_range_m=0.05, embed_hz=2.0,
                                 **({"surface_patch_max_rise_m": NO_SURFACE_TEST} if flat_depth else {})),
    }


def module_settings(perception: dict | None, real: bool = False) -> dict[str, Any]:
    """The project's detector and masks, as the perception module's settings (without the frame). `real`: a project
    that is on the default detector gets DimOS's default for real hardware instead of its default for simulation."""
    perception = perception or {}
    settings = dict(REAL_DEFAULT if real and detector(perception) == DEFAULT_DETECTOR else PRESETS[detector(perception)])
    # single settings a check or a measurement overrides (tests/manual/perception_bench.py)
    for key, name in (("segmenter", "segmentation_backend"), ("detector_confidence", "detector_confidence"), ("segmentation_confidence", "segmentation_confidence"), ("prompt_mode", "prompt_mode")):
        if perception.get(key):
            settings[name] = perception[key] if isinstance(perception[key], str) else float(perception[key])
    return settings
