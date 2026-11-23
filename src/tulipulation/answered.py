"""Who answered: the names shown beside the two answers to "What do you see?", in the chat and in the Perception panel.

The free description is labelled with the model that wrote it in that very answer ("Moondream", "gpt-4o"); the
detection with the perception module and the models it ran ("Perception module · Moondream + EdgeTAM"). The names
are read from the objects that ran (their own model id), never written down as fixed strings, and they travel in
the tools' results, so that the page labels each part from what ran and the agent names no model by itself.

Plain Python: no DimOS and no model import.
"""

from __future__ import annotations

import re
from typing import Any

#: How model families are spelled. Only spelling: which family ran is read from the model's own id.
SPELLED = (("moondream", "Moondream"), ("owlv2", "OWLv2"), ("owl-v2", "OWLv2"), ("yoloe", "YOLOE"), ("yolo", "YOLO"), ("edgetam", "EdgeTAM"), ("edge_tam", "EdgeTAM"),
           ("grounding-dino", "Grounding DINO"), ("omdet", "OmDet"), ("sam2", "SAM 2"))
MODULE = "Perception module"
#: The first line of a tool's result that says who gave it.
SIGNED = "Answered by: "


def model_id(ran: Any) -> str:
    """The id of the model an object of DimOS runs, as that object itself holds it.

    DimOS's Hugging Face models keep it in `config.model_name` ("vikhyatk/moondream2"), its YOLO-E detector and
    segmenter hold an ultralytics model that knows its checkpoint; one that keeps neither is named by its class."""
    if isinstance(ran, str):
        return ran
    name = getattr(getattr(ran, "config", None), "model_name", None)
    if isinstance(name, str) and name:
        return name
    inner = getattr(ran, "_detector", None)      # DimOS's YOLO-E box segmenter wraps a detector of its own
    for holder in (ran, getattr(ran, "model", None), inner, getattr(inner, "model", None)):
        for key in ("ckpt_path", "model_name"):
            name = getattr(holder, key, None) if holder is not None else None
            if isinstance(name, str) and name or hasattr(name, "__fspath__"):
                return str(name)
    return type(ran).__name__


def readable(ident: Any) -> str:
    """A model id as people write it: "vikhyatk/moondream2" is Moondream, "/data/models_yoloe/yoloe-11s-seg.pt" is
    YOLOE, "openai:gpt-4o" is gpt-4o. An id of no known family is shown as it is, without its folder or provider."""
    text = str(ident or "").strip()
    last = re.sub(r"^[a-z_]+:(?!//)", "", text).split("/")[-1]      # without the provider ("openai:") and the folder
    low = last.lower() or text.lower()
    for family, spelled in SPELLED:
        if family in low:
            return spelled
    return re.sub(r"\.(pt|pth|onnx|safetensors)$", "", last) or text or "an unnamed model"


def described_by(model: Any) -> str:
    """The label of a free description: the model that wrote it."""
    return readable(model_id(model))


def detected_by(detector: Any, segmenter: Any = None) -> str:
    """The label of a detection: the perception module and what it ran, "Perception module · OWLv2 + YOLOE"."""
    models = [readable(model_id(detector))] if detector is not None else []
    if segmenter is not None and segmenter != "none":
        models.append(readable(model_id(segmenter)))
    return MODULE + (" · " + " + ".join(models) if models else "")


def signed(by: str | None, text: str) -> str:
    """A tool's result with who gave it on its first line."""
    return f"{SIGNED}{by}\n{text}" if by else text


def unsigned(text: str) -> tuple[str | None, str]:
    """(who gave it or None, the result without that line)."""
    if text.startswith(SIGNED):
        first, _, rest = text.partition("\n")
        return first[len(SIGNED):].strip() or None, rest
    return None, text


def counted(detect_result: str) -> str | None:
    """DimOS's detect answers "Detected 2 object(s):" and a line per thing: the same, counted by name, for a person."""
    names = re.findall(r"^\s*-\s*(.+?)\s*\(object_id=", detect_result, flags=re.M)
    if not names:
        return None
    counts: dict[str, int] = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    return ", ".join(f"{n} {name}" for name, n in counts.items())


#: The two parts of the agent's answer: it marks them with these words, and the page puts who answered in their place.
MARKS = {"picture": "description", "detector": "detection"}
_MARK = re.compile(r"^\s*(?:[-*•]\s*)?\**\s*(picture|detector)\s*\**\s*:\s*\**\s*", flags=re.I | re.M)


def parts_of(text: str, by: dict[str, str | None]) -> list[dict[str, Any]] | None:
    """The agent's answer cut at its marks, each part with who answered it in this turn.

    `by`: {"description": the model that described the picture in this turn, "detection": the perception module's
    label in this turn}, each None when that tool gave no answer in the turn. A part whose tool gave no answer keeps
    no name (the page then says only what kind of answer it is): nothing is made up. None when the text has no mark."""
    found = list(_MARK.finditer(text or ""))
    if not found:
        return None
    parts: list[dict[str, Any]] = []
    lead = text[: found[0].start()].strip()
    if lead:
        parts.append({"kind": "text", "by": None, "text": lead})
    for k, mark in enumerate(found):
        end = found[k + 1].start() if k + 1 < len(found) else len(text)
        kind = MARKS[mark.group(1).lower()]
        parts.append({"kind": kind, "by": by.get(kind), "text": text[mark.end(): end].strip()})
    return parts
