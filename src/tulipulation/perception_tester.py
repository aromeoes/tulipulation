"""A perception tester: try a word against the camera's picture and see what the detector makes of it.

DimOS has the pieces and no tool that puts them together (checked at desktop-gateway-v8.5.1 and on upstream main):
scene registration takes words per call but answers 3D boxes only, keeps its detector and thresholds for as long as
it runs, and remembers what it scanned in the pick skills' object list. A debugging tool wants the opposite: the
boxes and masks on the very picture, how long it took, another detector or threshold for one try, and no trace
left in the run.

So this module runs DimOS's own classes by itself, one try at a time:

- the detectors scene registration uses (Owlv2Detector, MoondreamVlModel, Yoloe2DDetector), asked the same way;
- its segmenters (YoloeBoxSegmenter, EdgeTAMImageSegmenter);
- for "describe the picture", DimOS's local vision-language model (MoondreamVlModel.query), or, when that cannot
  run (no GPU, or not enough GPU memory) and the project has an OpenAI key, the way DimOS's VLMAgent asks a chat
  model about an image (its default model, DimOS's Image.agent_encode()).

A model is loaded when a try first needs it and let go after a while without tries, and only one is held at a
time: unused, the tester takes no GPU memory. Nothing is published and nothing is written to the scene
registration's memory.

The page calls `try_words` or `describe`, gets a job number, and asks `tried(job)` until the answer is there (a
first load can take longer than a request may wait).
"""

from __future__ import annotations

import base64
import itertools
import threading
import time
from typing import Any

import numpy as np
from reactivex.disposable import Disposable

from dimos.agents.annotation import skill
from dimos.core.core import rpc
from dimos.core.module import Module, ModuleConfig
from dimos.core.stream import In
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat
from dimos.msgs.tf2_msgs.TFMessage import TFMessage
from tulipulation import seeing

#: What the local model is asked for a free description, and for words to put on the list.
DESCRIBE = "Describe what is in this picture in two or three sentences: the things on the table or desk, their colours, and where they are."
NAME_THINGS = "List the separate things lying or standing on the table or desk in this picture, as one comma-separated list and nothing else. Give each thing two or three plain words, its colour first."
#: Words a description offers for the list are short; anything longer is a sentence, not a thing.
LONGEST_OFFER = 4


# ───────── plain functions (no model, no DimOS run: checked without either) ─────────
def outline(mask: np.ndarray, most_points: int = 120) -> list[list[list[int]]]:
    """A mask (H x W, non-zero inside) as polygons the page can draw: [[[x, y], ...], ...], largest first."""
    import cv2

    found, _ = cv2.findContours((np.asarray(mask) > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for contour in sorted(found, key=cv2.contourArea, reverse=True)[:4]:
        if cv2.contourArea(contour) < 12:
            continue
        epsilon = 0.0
        points = contour
        while len(points) > most_points:   # fewer points, the same shape
            epsilon += 0.75
            points = cv2.approxPolyDP(contour, epsilon, True)
        out.append([[int(x), int(y)] for x, y in points.reshape(-1, 2)])
    return out


def point_in_camera(box: list[float], mask: np.ndarray | None, depth_m: np.ndarray, K: list[float]) -> list[float] | None:
    """Where the found thing is in the camera's own frame (x right, y down, z forward, metres): the middle of its
    mask (or of the inner half of its box) at the median of the depths measured there. None without a depth."""
    height, width = depth_m.shape[:2]
    if mask is not None and np.asarray(mask).shape[:2] == (height, width) and np.any(mask):
        inside = np.asarray(mask) > 0
    else:
        x0, y0, x1, y1 = box
        cx, cy, w, h = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 4, (y1 - y0) / 4
        inside = np.zeros((height, width), dtype=bool)
        inside[max(0, int(cy - h)) : min(height, int(cy + h) + 1), max(0, int(cx - w)) : min(width, int(cx + w) + 1)] = True
    depths = depth_m[inside]
    depths = depths[np.isfinite(depths) & (depths > 0.02) & (depths < 20.0)]
    if depths.size < 5:
        return None
    z = float(np.median(depths))
    rows, cols = np.nonzero(inside)
    u, v = float(cols.mean()), float(rows.mean())
    fx, fy, cx, cy = K[0], K[4], K[2], K[5]
    if not fx or not fy:
        return None
    return [round((u - cx) / fx * z, 4), round((v - cy) / fy * z, 4), round(z, 4)]


def words_from(answer: str) -> list[str]:
    """The things a model named, as words that can go on the list: short, lower case, no doubles."""
    out: list[str] = []
    for part in str(answer).replace("\n", ",").replace(";", ",").replace(" and ", ", ").split(","):
        word = " ".join(part.strip(" .:-*•\"'").lower().split())
        for lead in ("a ", "an ", "the ", "one ", "two ", "some "):
            if word.startswith(lead):
                word = word[len(lead) :]
        if word and len(word.split()) <= LONGEST_OFFER and len(word) <= 40 and word not in out:
            out.append(word)
    return out[: seeing.MOST_WORDS]


def who_describes(asked: str, local_can: bool, has_key: bool) -> tuple[str | None, str]:
    """Which of the two answers a description, and why: ("local" | "openai" | None, reason in plain words).

    `asked` is the panel's setting: "auto" (the local model, else the key), or one of the two forced."""
    if asked == "local":
        return ("local", "the local model, as set") if local_can else (None, "The local model cannot run here (no GPU, or not enough GPU memory), and the setting says to use only it.")
    if asked == "openai":
        return ("openai", "the OpenAI model, as set") if has_key else (None, "The setting says to use the OpenAI model, and this project has no API key.")
    if local_can:
        return "local", "the local model"
    if has_key:
        return "openai", "the OpenAI model, because the local one cannot run here (no GPU, or not enough GPU memory)"
    return None, "Neither can answer: the local model cannot run here (no GPU, or not enough GPU memory) and this project has no API key."


def settings_for(detector: str, as_the_project: bool, real: bool, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """The scene registration settings a try uses, with this try's threshold or segmenter on top.

    `as_the_project`: no detector was chosen for the try, so it runs what the project's own scene registration
    runs (on real hardware a project on the default detector runs DimOS's default for real hardware). A detector
    chosen for the try runs with DimOS's preset for that detector."""
    perception: dict[str, Any] = {"detector": detector}
    settings = seeing.module_settings(perception, real=real and as_the_project)
    for key, value in (overrides or {}).items():
        if value not in (None, ""):
            settings[key] = value
    return settings


class PerceptionTesterConfig(ModuleConfig):
    #: the project's detector (seeing.PRESETS key) and whether the run is on real hardware
    detector: str = seeing.DEFAULT_DETECTOR
    real: bool = False
    #: the frame 3D positions are given in when the camera's place is known ("" when it is not)
    target_frame: str = ""
    #: who describes the picture: "auto", "local" or "openai" (the project's setting)
    describe_with: str = "auto"
    #: a model is let go after this long without a try
    idle_unload_s: float = 90.0
    #: the newest results kept for `tried`
    keep_jobs: int = 12


class PerceptionTester(Module):
    config: PerceptionTesterConfig

    color_image: In[Image]
    depth_image: In[Image]
    camera_info: In[CameraInfo]
    #: for the camera's place, when the run knows it (DimOS's tfbuffer wants this port)
    tf: In[TFMessage]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._lock = threading.Lock()
        self._busy = threading.Lock()
        self._color: Image | None = None
        self._depth: Image | None = None
        self._info: CameraInfo | None = None
        self._jobs: dict[int, dict[str, Any]] = {}
        self._numbers = itertools.count(1)
        self._held: dict[str, Any] = {}        # the one loaded model: {"key": ..., "detector": ..., "segmenter": ...}
        self._last_use = 0.0
        self._no_place: str | None = None
        self._local_failed: str | None = None
        self._local_failed_at = 0.0  # why the local describer could not run, once it could not
        self._watch: threading.Thread | None = None
        self._stopping = threading.Event()

    @rpc
    def start(self) -> None:
        super().start()
        self.register_disposable(Disposable(self.color_image.subscribe(lambda m: setattr(self, "_color", m))))
        if self.depth_image.transport is not None:
            self.register_disposable(Disposable(self.depth_image.subscribe(lambda m: setattr(self, "_depth", m))))
        if self.camera_info.transport is not None:
            self.register_disposable(Disposable(self.camera_info.subscribe(lambda m: setattr(self, "_info", m))))
        if self.config.target_frame:
            try:
                self.tfbuffer   # listens from now on: a first try already finds the camera's place
            except Exception:
                pass
        self._watch = threading.Thread(target=self._let_go_when_idle, name="perception-tester-idle", daemon=True)
        self._watch.start()

    @rpc
    def stop(self) -> None:
        self._stopping.set()
        with self._busy:
            self._unload()
        super().stop()

    # ───────── what the page calls ─────────
    @rpc
    def try_words(self, words: list[str], detector: str = "", threshold: float | None = None, segmenter: str = "") -> dict[str, Any]:
        """Look for these words in the camera's picture as it is now. Returns {"job": n}; ask `tried(n)`.

        `detector`: one of DimOS's (seeing.PRESETS), default the project's. `threshold`: the detector's confidence
        for this try. `segmenter`: "yolo", "edgetam" or "none". Nothing of the project's settings changes."""
        words = seeing.clean(words)
        if not words:
            return {"error": "Type a word to look for."}
        explicit = detector in seeing.PRESETS
        chosen = detector if explicit else self.config.detector
        overrides = {"detector_confidence": float(threshold) if threshold is not None else None, "segmentation_backend": segmenter or None}
        return self._begin("words", lambda job: self._look(job, words, chosen, not explicit, overrides))

    @rpc
    def describe(self, how: str = "", question: str = "") -> dict[str, Any]:
        """A free description of the camera's picture, and the things it names as words for the list.

        `how`: "auto", "local" or "openai" for this one call; default the project's setting."""
        asked = how if how in ("auto", "local", "openai") else self.config.describe_with
        return self._begin("describe", lambda job: self._describe(job, asked, question.strip()))

    @skill
    def describe_picture(self) -> str:
        """Describe what the camera sees right now, in free words, with a vision-language model.

        Needs no list of things to look for. Use it when asked what you see, together with the detector's answer:
        this says what the picture shows, the detector says which of the listed things it found.
        """
        began = self.describe()
        if began.get("error"):
            return f"No description: {began['error']}"
        end = time.time() + 120.0
        while time.time() < end:
            said = self.tried(began["job"])
            if said.get("done"):
                if said.get("error"):
                    return f"No description: {said['error']}"
                return f"{said.get('answer', '')} (described by {said.get('by')})"
            time.sleep(0.5)
        return "No description: the model did not answer within two minutes."

    @rpc
    def tried(self, job: int) -> dict[str, Any]:
        """The state of a try: {"done": False, "step": ...} while it runs, then its whole result."""
        with self._lock:
            found = self._jobs.get(int(job))
            return dict(found) if found is not None else {"done": True, "error": "That try is no longer kept."}

    @rpc
    def tester_status(self) -> dict[str, Any]:
        """What the tester holds and can do right now."""
        import os

        with self._lock:
            held = self._held.get("key")
        return {
            "detectors": list(seeing.PRESETS), "detector": self.config.detector, "describe_with": self.config.describe_with,
            "holds": held, "gpu": self._gpu(), "has_key": bool(os.environ.get("OPENAI_API_KEY")), "local_failed": self._local_failed,
            "has_picture": self._color is not None, "has_depth": self._depth is not None, "knows_pose": bool(self.config.target_frame),
            "idle_unload_s": self.config.idle_unload_s,
        }

    # ───────── jobs ─────────
    def _begin(self, kind: str, work: Any) -> dict[str, Any]:
        if self._color is None:
            return {"error": "No picture from the camera yet."}
        if not self._busy.acquire(blocking=False):
            return {"error": "The tester is still on the last try."}
        number = next(self._numbers)
        with self._lock:
            self._jobs[number] = {"job": number, "kind": kind, "done": False, "step": "Starting", "asked_at": time.time()}
            for old in sorted(self._jobs)[: -self.config.keep_jobs]:
                del self._jobs[old]

        def run() -> None:
            began = time.time()
            try:
                result = work(number)
            except Exception as error:  # a try never takes the module down: its failure is its answer
                result = {"error": self._plain(error)}
            finally:
                self._last_use = time.time()
                self._busy.release()
            with self._lock:
                self._jobs[number] = {**self._jobs.get(number, {}), **result, "done": True, "step": "Done", "total_ms": round((time.time() - began) * 1000)}

        threading.Thread(target=run, name=f"perception-try-{number}", daemon=True).start()
        return {"job": number}

    def _step(self, job: int, words: str) -> None:
        with self._lock:
            if job in self._jobs:
                self._jobs[job]["step"] = words

    @staticmethod
    def _plain(error: BaseException) -> str:
        text = f"{type(error).__name__}: {error}"
        if "out of memory" in text.lower():
            return "Not enough GPU memory for this model beside what the project already runs."
        return text[:400]

    # ───────── one look ─────────
    def _picture(self) -> tuple[Image, np.ndarray | None, dict[str, Any]]:
        color = self._color
        assert color is not None
        import cv2

        bgr = color.to_bgr().to_opencv() if hasattr(color, "to_bgr") else color.to_opencv()
        ok, jpeg = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 82])
        depth_m = None
        depth = self._depth
        if depth is not None and abs(float(depth.ts) - float(color.ts)) < 0.5:
            raw = depth.to_opencv()
            depth_m = raw.astype(np.float32) / 1000.0 if depth.format == ImageFormat.DEPTH16 else raw.astype(np.float32)
            if depth_m.shape[:2] != bgr.shape[:2]:
                depth_m = None   # not aligned with the colour picture: no position from it
        said = {"ts": float(color.ts), "width": int(bgr.shape[1]), "height": int(bgr.shape[0]), "frame": color.frame_id or "",
                "jpeg": "data:image/jpeg;base64," + base64.b64encode(jpeg.tobytes()).decode() if ok else None}
        return color, depth_m, said

    def _look(self, job: int, words: list[str], detector: str, as_the_project: bool, overrides: dict[str, Any]) -> dict[str, Any]:
        settings = settings_for(detector, as_the_project, self.config.real, overrides)
        backend = settings["detector_backend"]
        segmentation = settings.get("segmentation_backend") or "none"
        threshold = settings.get("detector_confidence")
        color, depth_m, picture = self._picture()
        times: dict[str, int] = {}
        t0 = time.time()
        self._step(job, f"Loading {backend}")
        held = self._load(backend, segmentation, settings)
        times["load_ms"] = round((time.time() - t0) * 1000)
        self._step(job, f"Looking with {backend}")
        t1 = time.time()
        found = self._detect(held["detector"], backend, color, words, settings)
        times["detect_ms"] = round((time.time() - t1) * 1000)
        segmented = False
        if held.get("segmenter") is not None and found.detections:
            self._step(job, f"Outlining with {segmentation}")
            t2 = time.time()
            found = held["segmenter"].segment(found)
            times["segment_ms"] = round((time.time() - t2) * 1000)
            segmented = True
        to_target = self._camera_to_target(color) if depth_m is not None else None
        K = list(self._info.K) if self._info is not None else None
        out = []
        for detection in found.detections:
            box = [round(float(v), 1) for v in detection.bbox]
            mask = getattr(detection, "mask", None)
            entry: dict[str, Any] = {
                "word": str(detection.name), "confidence": round(float(detection.confidence), 3), "box": box,
                "outline": outline(mask) if mask is not None else None, "in_camera": None, "position": None,
            }
            if depth_m is not None and K:
                entry["in_camera"] = point_in_camera(box, mask, depth_m, K)
                if entry["in_camera"] is not None and to_target is not None:
                    at = to_target @ np.array([*entry["in_camera"], 1.0])
                    entry["position"] = [round(float(v), 4) for v in at[:3]]
            out.append(entry)
        out.sort(key=lambda e: -e["confidence"])
        return {
            "words": words, "found": out, "nothing": not out, "picture": picture, **times,
            "detector": backend, "segmenter": segmentation if segmented or held.get("segmenter") is not None else "none",
            "threshold": threshold, "fixed_confidence": backend == "moondream",   # moondream gives no score: every box says 1.0
            "settings": {k: (v.value if hasattr(v, "value") else v) for k, v in settings.items()},
            "position_frame": self.config.target_frame if to_target is not None else None,
            "no_position_because": self._no_place if (self.config.target_frame and to_target is None) else None,
            "gpu": self._gpu(),
        }

    def _detect(self, detector: Any, backend: str, color: Image, words: list[str], settings: dict[str, Any]) -> Any:
        """As DimOS's scene registration asks each of its detectors (object_scene_registration.py, _process_images)."""
        from dimos.perception.detection.type.detection2d.imageDetections2D import ImageDetections2D

        if backend == "owlv2":
            return detector.query_detections(color, words, threshold=float(settings.get("detector_confidence") or 0.1))
        if backend == "moondream":
            found = ImageDetections2D(color, [])
            for class_id, word in enumerate(words):
                asked = detector.query_detections(color, word)
                for detection in asked.detections:
                    detection.track_id = -1
                    detection.class_id = class_id
                found.detections.extend(asked.detections)
            return found
        detector.set_prompts(text=words)
        return detector.process_image(color)

    def _camera_to_target(self, color: Image) -> np.ndarray | None:
        """The camera's pose in the target frame as a 4x4 matrix, when the run knows it."""
        if not self.config.target_frame:
            return None
        if self.config.target_frame == (color.frame_id or ""):
            return np.eye(4)
        try:
            # the picture's own moment, as scene registration asks; a picture a little newer than the last transform
            # is given the latest one (the camera's place does not change between two tries by more than the arm moved)
            found = self.tfbuffer.get(self.config.target_frame, color.frame_id, color.ts, 0.5)
            if found is None:
                found = self.tfbuffer.get(self.config.target_frame, color.frame_id)
        except Exception as error:
            self._no_place = f"{type(error).__name__}: {error}"[:200]
            return None
        if found is None:
            self._no_place = f"no transform from {color.frame_id} to {self.config.target_frame} yet"
            return None
        self._no_place = None
        return found.to_matrix()

    # ───────── the one model held ─────────
    def _load(self, backend: str, segmentation: str, settings: dict[str, Any]) -> dict[str, Any]:
        key = f"{backend}+{segmentation}" + (f"@{settings.get('detector_confidence')}" if backend == "yoloe" else "")
        with self._lock:
            if self._held.get("key") == key:
                return self._held
        self._unload()
        held: dict[str, Any] = {"key": key, "detector": None, "segmenter": None}
        try:
            if backend == "owlv2":
                from dimos.perception.detection.detectors.owlv2 import Owlv2Detector

                held["detector"] = Owlv2Detector()
                held["detector"].start()
            elif backend == "moondream":
                from dimos.models.vl.moondream import MoondreamVlModel

                held["detector"] = MoondreamVlModel()
                held["detector"].start()
            else:
                from dimos.perception.detection.detectors.yoloe import Yoloe2DDetector, YoloePromptMode

                # asked by text here, whatever the project's mode: a try is a word
                held["detector"] = Yoloe2DDetector(model_name="yoloe-11l-seg.pt", prompt_mode=YoloePromptMode.PROMPT, conf=float(settings.get("detector_confidence") or 0.25))
            if segmentation == "yolo" and backend != "yoloe":
                from dimos.models.segmentation.yoloe import YoloeBoxSegmenter

                held["segmenter"] = YoloeBoxSegmenter(confidence=float(settings.get("segmentation_confidence") or 0.05))
            elif segmentation == "edgetam":
                from dimos.models.segmentation.edge_tam import EdgeTAMImageSegmenter

                held["segmenter"] = EdgeTAMImageSegmenter()
        except BaseException:
            # a model that did not fit (or did not load) leaves nothing behind: its half is let go before the error goes on
            with self._lock:
                self._held = held
            self._unload()
            raise
        with self._lock:
            self._held = held
        return held

    def _unload(self) -> None:
        with self._lock:
            held, self._held = self._held, {}
        for part in ("segmenter", "detector"):
            thing = held.get(part)
            if thing is not None and hasattr(thing, "stop"):
                try:
                    thing.stop()
                except Exception:
                    pass
        held.clear()
        try:
            import gc

            import torch

            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def _let_go_when_idle(self) -> None:
        while not self._stopping.wait(5.0):
            if self._held and time.time() - self._last_use > self.config.idle_unload_s and self._busy.acquire(blocking=False):
                try:
                    self._unload()
                finally:
                    self._busy.release()

    @staticmethod
    def _gpu() -> dict[str, Any] | None:
        try:
            import torch

            if not torch.cuda.is_available():
                return None
            free, total = torch.cuda.mem_get_info()
            return {"free_mb": round(free / 1e6), "total_mb": round(total / 1e6)}
        except Exception:
            return None

    # ───────── describe ─────────
    def _describe(self, job: int, asked: str, question: str) -> dict[str, Any]:
        import os

        color, _, picture = self._picture()
        # one model at a time: a detector held from a try makes room first
        if self._held and not str(self._held.get("key", "")).startswith("moondream"):
            self._unload()
        gpu = self._gpu()
        # The local model is tried whenever there is a GPU: whether it fits beside what the project runs is found out
        # by loading it (an out-of-memory is caught and said). After a failure it is not tried again for five
        # minutes, unless the setting asks for it alone.
        failed_lately = self._local_failed is not None and time.time() - self._local_failed_at < 300.0
        local_can = gpu is not None and (asked == "local" or not failed_lately)
        who, why = who_describes(asked, local_can, bool(os.environ.get("OPENAI_API_KEY")))
        if who == "local":
            try:
                answer, names, took = self._describe_local(job, color, question)
                return {"answer": answer, "offers": words_from(names), "by": "moondream2, DimOS's local model", "who": "local", "why": why, "picture": picture, "describe_ms": took, "gpu": self._gpu()}
            except Exception as error:
                self._local_failed, self._local_failed_at = self._plain(error), time.time()
                who = "failed"
            if who == "failed":   # outside the handler: the error no longer holds the half-loaded model
                self._unload()
                if asked == "local":
                    return {"error": f"The local model could not run: {self._local_failed}", "who": None, "picture": picture, "gpu": self._gpu()}
                who, why = who_describes(asked, False, bool(os.environ.get("OPENAI_API_KEY")))
                if who == "openai":
                    why = f"the OpenAI model, because the local one could not run: {self._local_failed[:1].lower()}{self._local_failed[1:]}"
                else:
                    why = f"Neither can answer. The local model could not run: {self._local_failed} And this project has no API key."
        if who == "openai":
            answer, names, took, model = self._describe_openai(job, color, question)
            return {"answer": answer, "offers": words_from(names), "by": f"{model} through the project's OpenAI key", "who": "openai", "why": why, "picture": picture, "describe_ms": took, "gpu": self._gpu()}
        return {"error": why, "who": None, "picture": picture, "gpu": gpu}

    def _describe_local(self, job: int, color: Image, question: str) -> tuple[str, str, int]:
        self._step(job, "Loading the local model")
        held = self._load("moondream", "none", {})
        self._step(job, "Describing the picture")
        began = time.time()
        answer = str(held["detector"].query(color, question or DESCRIBE)).strip()
        names = str(held["detector"].query(color, NAME_THINGS)).strip()
        return answer, names, round((time.time() - began) * 1000)

    def _describe_openai(self, job: int, color: Image, question: str) -> tuple[str, str, int, str]:
        """As DimOS's VLMAgent asks a chat model about an image: its default model, the image as DimOS encodes it."""
        from langchain.chat_models import init_chat_model
        from langchain_core.messages import HumanMessage

        from dimos.agents.vlm_agent import VLMAgentConfig

        model = VLMAgentConfig().model
        self._step(job, f"Asking {model}")
        began = time.time()
        llm = init_chat_model(model)
        ask = (question or DESCRIBE) + "\n\nThen, on a last line that begins with THINGS:, " + NAME_THINGS[0].lower() + NAME_THINGS[1:]
        reply = llm.invoke([HumanMessage(content=[{"type": "text", "text": ask}, *color.agent_encode()])])
        text = reply.content if isinstance(reply.content, str) else str(reply.content)
        answer, _, names = text.partition("THINGS:")
        return answer.strip(), names.strip(), round((time.time() - began) * 1000), model
