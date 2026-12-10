"""The project's detectors as DimOS's localize takes them, and as the Perception panel's tries ask them.

DimOS's localize (dimos/perception/localize) asks its detector for the boxes of every word in one call
(`query_score_rows`), and ships OWLv2, OmDet and Grounding DINO that way. This app's projects also choose Moondream
(DimOS's default on real hardware until localize) and YOLO-E asked by text (seeing.py). Both are DimOS's own model
classes; here each gets the one method localize needs, and `look`, the single-picture question the panel's tries and
the picture-only `detect` ask. Nothing here changes what a model answers.
"""

from __future__ import annotations

from typing import Any

import numpy as np


def _rows(found: Any, words: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """Detections as localize reads them: pixel boxes, and one row of scores per box with a column per word."""
    lowered = [word.lower() for word in words]
    boxes, rows = [], []
    for detection in found.detections:
        column = detection.class_id if 0 <= int(detection.class_id) < len(words) and str(detection.name).lower() == lowered[int(detection.class_id)] else None
        if column is None and str(detection.name).lower() in lowered:
            column = lowered.index(str(detection.name).lower())
        if column is None:
            continue
        row = [0.0] * len(words)
        row[int(column)] = float(detection.confidence)
        boxes.append([float(v) for v in detection.bbox])
        rows.append(row)
    return np.asarray(boxes, dtype=np.float32).reshape(-1, 4), np.asarray(rows, dtype=np.float32).reshape(-1, len(words))


class Owlv2:
    """DimOS's OWLv2 detector with one name a box, as its own `query_detections` answers.

    Asked for the scores of every word (`query_score_rows`, what localize calls), OWLv2 gives each box a score for
    each word, and localize keeps a box under every word that reaches the threshold: a brown box that scores 0.3
    as "brown box" and 0.09 as "blue cube" comes back as both. A look through `query_detections` names each box by
    its best word only, which is what this app's scans have always shown. Here the rows keep the best word of each
    box, so both ways of asking say the same."""

    def __init__(self, model: Any) -> None:
        self.model = model

    @property
    def config(self) -> Any:   # who answered is read from the model's own id (answered.py)
        return self.model.config

    def look(self, image: Any, words: list[str], threshold: float | None = None) -> Any:
        # DimOS's OWLv2 takes its threshold with each call
        return self.model.query_detections(image, words, threshold=float(threshold if threshold is not None else 0.1))

    def query_score_rows(self, image: Any, queries: list[str], threshold: float) -> tuple[np.ndarray, np.ndarray]:
        boxes, rows = self.model.query_score_rows(image, queries, threshold=threshold)
        rows = np.asarray(rows, dtype=np.float32)
        if rows.size:
            rows = np.where(rows >= rows.max(axis=1, keepdims=True), rows, 0.0).astype(np.float32)
        return boxes, rows

    def stop(self) -> None:
        self.model.stop()


class Moondream:
    """DimOS's Moondream (MoondreamVlModel): asked one word at a time, it gives boxes and no score (every box 1.0).
    The same model answers questions about the picture (`query`), which is how a project on it describes."""

    def __init__(self) -> None:
        from dimos.models.vl.moondream import MoondreamVlModel

        self.model = MoondreamVlModel()
        self.model.start()

    @property
    def config(self) -> Any:   # who answered is read from the model's own id (answered.py)
        return self.model.config

    def look(self, image: Any, words: list[str], threshold: float | None = None) -> Any:
        from dimos.perception.detection.type.detection2d.imageDetections2D import ImageDetections2D

        found = ImageDetections2D(image, [])
        for class_id, word in enumerate(words):
            asked = self.model.query_detections(image, word)
            for detection in asked.detections:
                detection.track_id = len(found.detections)
                detection.class_id = class_id
                detection.name = word
                found.detections.append(detection)
        return found

    def query_score_rows(self, image: Any, queries: list[str], threshold: float) -> tuple[np.ndarray, np.ndarray]:
        return _rows(self.look(image, queries), queries)

    def query(self, image: Any, question: str) -> str:
        return self.model.query(image, question)

    def stop(self) -> None:
        self.model.stop()


class Yoloe:
    """DimOS's YOLO-E detector asked by text. Its confidence is fixed when it is made."""

    model_name = "yoloe-11l-seg.pt"

    def __init__(self, confidence: float = 0.25) -> None:
        from dimos.perception.detection.detectors.yoloe import Yoloe2DDetector, YoloePromptMode

        self.confidence = float(confidence)
        self.model = Yoloe2DDetector(model_name=self.model_name, prompt_mode=YoloePromptMode.PROMPT, conf=self.confidence)

    def look(self, image: Any, words: list[str], threshold: float | None = None) -> Any:
        self.model.set_prompts(text=list(words))
        return self.model.process_image(image)

    def query_score_rows(self, image: Any, queries: list[str], threshold: float) -> tuple[np.ndarray, np.ndarray]:
        return _rows(self.look(image, queries), queries)

    def stop(self) -> None:
        self.model.stop()


class NoMemory:
    """In place of localize's embedder in a run whose camera has no place in the world: nothing is remembered there
    (every look is of one picture), so no embedding model is loaded."""

    def stop(self) -> None:
        pass


def look(detector: Any, image: Any, words: list[str], threshold: float | None) -> Any:
    """One picture asked for these words: the detections (DimOS's ImageDetections2D), each named by its word."""
    if hasattr(detector, "look"):
        return detector.look(image, words, threshold)
    # DimOS's own OWLv2, unwrapped: it takes its threshold with each call
    return detector.query_detections(image, words, threshold=float(threshold if threshold is not None else 0.1))


def detector(backend: str, confidence: float | None = None) -> Any:
    """A detector of this app's name (seeing.PRESETS), made and started."""
    if backend == "owlv2":
        import torch

        from dimos.perception.detection.detectors.owlv2 import Owlv2Detector

        # half precision on a GPU, as DimOS's localize loads it (half the memory); a CPU cannot run it so
        made = Owlv2Detector(dtype=torch.float16) if torch.cuda.is_available() else Owlv2Detector()
        made.start()
        return Owlv2(made)
    if backend == "moondream":
        return Moondream()
    if backend == "yoloe":
        return Yoloe(confidence if confidence is not None else 0.25)
    raise ValueError(f"no detector named {backend!r} (have: owlv2, moondream, yoloe)")


def segmenter(masks: str, confidence: float | None = None) -> Any:
    """The masks of this app's name: DimOS's YOLO-E box segmenter ("yolo"), EdgeTAM, or none (boxes as they are)."""
    if masks == "yolo":
        from dimos.models.segmentation.yoloe import YoloeBoxSegmenter

        return YoloeBoxSegmenter(confidence=float(confidence if confidence is not None else 0.05))
    if masks == "edgetam":
        from dimos.models.segmentation.edge_tam import EdgeTAMImageSegmenter

        return EdgeTAMImageSegmenter()
    from dimos.perception.localize.dandetect import NoSegmenter

    return NoSegmenter()
