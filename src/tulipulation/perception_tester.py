"""How a project sees: DimOS's localize with this app's looks on top.

Since DimOS #5204 its pick and place reads the scene from `ManipulationLocalize` (dimos/manipulation): a module that
remembers the wrist camera's pictures with the depth and the camera's place of each, and answers "where is the cup"
from that memory with a detector, masks and the depth. The scene registration module this app used until then is gone
from DimOS. The module here is DimOS's `ManipulationLocalize` with what this app had on the old one:

- `scan_objects` (DimOS's pick skills no longer have it) and `detect`: one look from where the arm is. A scan asks
  localize for the last moments of its memory and takes what was seen once (DimOS's own flow looks from two arm
  poses), tells the planner and the agent's position tool (`objects`), and answers with names and ids; `pick_object`
  takes such an id.
- The Perception panel's tries: a word against the camera's picture as it is now, with the boxes and masks on that
  very picture, how long it took, another detector or threshold for one try, and no trace left in the run. A try with
  the project's own detector runs on the models localize already holds: nothing is loaded a second time (in Camera
  only the project's detector is Moondream with EdgeTAM, about 5 GB of an 8 GB card: a second copy could never fit).
- A try with another detector (or another threshold where the model fixes it when it is made, or other masks) loads
  that one model beside the project's, one at a time, and lets it go after a while. When it does not fit, the answer
  says which model is in the way and that the project's own detector can be tried instead.
- "Describe the picture" uses the project's Moondream when that is the project's detector (the same model answers
  questions), else DimOS's local Moondream if it fits, else, with a key, the way DimOS's VLMAgent asks a chat model
  (its default model, DimOS's Image.agent_encode()). The answer says which.
- A camera whose place in the world is not known (not calibrated, or a camera without depth) has nothing localize
  could remember: the module then only looks at single pictures, and loads no embedding model.

The page calls `try_words` or `describe`, gets a job number, and asks `tried(job)` until the answer is there (a
first load can take longer than a request may wait).
"""

from __future__ import annotations

import base64
from concurrent.futures import Future
import itertools
import queue
import threading
import time
from typing import Any

import numpy as np

from dimos.agents.annotation import skill
from dimos.agents.skill_result import SkillResult
from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.core.stream import Out
from dimos.manipulation.manipulation_localize import ManipulationLocalize, ManipulationLocalizeConfig
from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
from dimos.msgs.geometry_msgs.Quaternion import Quaternion
from dimos.msgs.geometry_msgs.Vector3 import Vector3
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat
from dimos.perception.experimental.object import Object as DetObject
from dimos.utils.logging_config import setup_logger
from tulipulation import answered, localize_models, seeing

logger = setup_logger()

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




def sharing(wanted: dict[str, Any], project: dict[str, Any]) -> dict[str, str]:
    """Which models a try runs on: the project's own (already in memory) wherever they are the same, another one
    only where the try asks for something the project's cannot do.

    `wanted` and `project` are scene registration settings. Returns {"detector": "project" | "extra", "segmenter":
    "project" | "extra" | "none"}. owlv2 takes its threshold with each call and Moondream has none, so another
    threshold needs no other model; YOLO-E fixes its threshold when it is made."""
    same = wanted.get("detector_backend") == project.get("detector_backend")
    if same and wanted["detector_backend"] == "yoloe":
        same = float(wanted.get("detector_confidence") or 0) == float(project.get("detector_confidence") or 0) and str(_plain_value(wanted.get("prompt_mode"))) == str(_plain_value(project.get("prompt_mode")))
    masks = wanted.get("segmentation_backend") or "none"
    if masks == "none" or (wanted.get("detector_backend") == "yoloe" and masks == "yolo"):
        segmenter = "none"   # no masks asked for, or YOLO-E's own
    elif masks == project.get("segmentation_backend") and project.get("has_segmenter"):
        segmenter = "project"
    else:
        segmenter = "extra"
    return {"detector": "project" if same else "extra", "segmenter": segmenter}


def _plain_value(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def peeked(name: str, confidence: float, box: list[float], mask: np.ndarray | None, depth_m: np.ndarray, K: list[float],
           to_world: np.ndarray, table_z: float | None, max_distance: float = 0.0) -> dict[str, Any] | None:
    """One detection placed in the world, for the 3D view's live layer: with the project's table height, the shape its
    whole outline fits standing on the table (standing_shape.py, as a scan stands things up): where it stands, its
    width and height; else the median depth inside its mask (as the panel's tries). None when it has no depth, or
    stands further than `max_distance` from the world's origin (0: no limit)."""
    from tulipulation import standing_shape

    thing: dict[str, Any] = {"name": name, "score": round(float(confidence), 3), "foot": None, "width": None, "height": None, "fitted": False}
    if table_z is not None and mask is not None:
        flat = standing_shape.outline_points(mask, depth_m, K, to_world)
        shape = standing_shape.standing(flat, to_world[:3, 3], table_z) if flat is not None else None
        if shape is not None:
            x, y = (float(v) for v in shape["foot_xy"])
            height = float(shape["height"])
            thing.update(position=[x, y, table_z + height / 2.0], foot=[x, y, float(table_z)], width=2.0 * float(shape["foot_r"]),
                         height=height, fitted=True)
    if not thing["fitted"]:
        at = point_in_camera(box, mask, depth_m, K)
        if at is None:
            return None
        thing["position"] = [float(v) for v in (to_world @ np.array([*at, 1.0]))[:3]]
    if max_distance and float(np.linalg.norm(thing["position"])) > max_distance:
        return None
    for key in ("position", "foot"):
        if thing[key] is not None:
            thing[key] = [round(v, 4) for v in thing[key]]
    for key in ("width", "height"):
        if thing[key] is not None:
            thing[key] = round(thing[key], 4)
    return thing


class CameraBusy(Exception):
    """A look that got no answer in its time, or was given up: the message is for the person or the agent."""


class OneAtATime:
    """Everything that uses the camera's models runs here, on one thread, one after the other.

    The module's own scans (the agent's detect, the pick skills' scan), the panel's tries and the descriptions are
    all jobs of this one queue: nothing is entered twice, no call waits on a lock another call holds, and no two
    threads of the module are ever inside the models (or the picture conversions around them) at the same moment.
    Whoever asks waits for its job's answer for a time of its own and no longer."""

    def __init__(self) -> None:
        self._jobs: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._doing: tuple[str, float] | None = None
        self._waiting: list[str] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.gave_up_at = 0.0

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="camera-one-at-a-time", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._jobs.put(None)

    def _run(self) -> None:
        while not self._stop.is_set():
            job = self._jobs.get()
            if job is None:
                continue
            name, work, answer = job
            with self._lock:
                if name in self._waiting:
                    self._waiting.remove(name)
            if not answer.set_running_or_notify_cancel():
                continue   # nobody waits for it any more
            with self._lock:
                self._doing = (name, time.time())
            try:
                answer.set_result(work())
            except BaseException as error:  # the job's failure is its answer; the worker goes on
                answer.set_exception(error)
            finally:
                with self._lock:
                    self._doing = None

    def submit(self, name: str, work: Any) -> Future:
        answer: Future = Future()
        with self._lock:
            self._waiting.append(name)
        self._jobs.put((name, work, answer))
        return answer

    def state(self) -> dict[str, Any]:
        with self._lock:
            doing = self._doing
            return {"doing": doing[0] if doing else None, "for_s": round(time.time() - doing[1], 1) if doing else 0.0, "waiting": list(self._waiting)}

    def ask(self, name: str, work: Any, seconds: float) -> Any:
        """Run `work` in its turn and wait for it at most `seconds`. Raises CameraBusy with words for whoever asked
        when there is no answer in time, when the person gave up, or when the worker has been on one job far too long."""
        now = self.state()
        if now["doing"] and now["for_s"] > STUCK_S:
            raise CameraBusy(f"The camera's models have not answered for {now['for_s']:.0f} seconds (they are stuck on '{now['doing']}'). Nothing more can be looked at until the project is restarted.")
        asked_at = time.time()
        answer = self.submit(name, work)
        while True:
            try:
                return answer.result(timeout=0.2)
            except TimeoutError:
                pass
            if self.gave_up_at > asked_at:
                answer.cancel()
                raise CameraBusy("Stopped by the person before the camera answered.")
            if time.time() - asked_at > seconds:
                answer.cancel()
                now = self.state()
                on = f" (it is still on '{now['doing']}', for {now['for_s']:.0f} s)" if now["doing"] else ""
                raise CameraBusy(f"The camera did not answer in {seconds:g} seconds{on}.")

    def give_up(self) -> dict[str, Any]:
        """Whoever waits for an answer stops waiting now (the person pressed Stop, or sent a new message)."""
        self.gave_up_at = time.time()
        return self.state()


#: How long each kind of asker waits for its answer, seconds. The agent's tools answer well before the MCP
#: server's own limit (120 s), so the agent always gets words back, never silence.
WAIT_S = {"detect": 60.0, "scan": 75.0, "describe": 90.0, "peek": 8.0}
#: how long a look waits for localize's memory while it starts (its models load once, at the start: 5 to 40 s here)
READY_WAIT_S = 45.0
#: how long a scan waits for a picture newer than its asking to reach localize's memory
FRESH_WAIT_S = 3.0
#: A job that has run this long is stuck: new asks are refused at once with the reason.
STUCK_S = 150.0

#: What each model is called in a sentence.
NAMES = {"owlv2": "OWLv2", "moondream": "Moondream", "yoloe": "YOLO-E", "yolo": "the YOLO-E masks", "edgetam": "the EdgeTAM masks"}


class SceneRegistrationConfig(ManipulationLocalizeConfig):
    #: the run is on real hardware (or Camera only)
    real: bool = False
    #: the camera's place is known: `target_frame` is the world, the module remembers what the camera saw (DimOS's
    #: localize), and a try also says where a thing is
    knows_pose: bool = False
    #: who describes the picture: "auto", "local" or "openai" (the project's setting)
    describe_with: str = "auto"
    #: a model loaded for a try with another detector is let go after this long without a try
    idle_unload_s: float = 90.0
    #: the newest results kept for `tried`
    keep_jobs: int = 12
    #: the camera has no depth (a USB camera such as the OpenYAM's own wrist camera): the panel's tries and the
    #: description use the newest colour picture alone, with no positions, and nothing is remembered.
    color_only: bool = False
    #: the project's detector and masks, under this app's names (seeing.PRESETS, seeing.REAL_DEFAULT)
    detector_backend: str = "owlv2"
    segmentation_backend: str = "yolo"
    detector_confidence: float | None = None
    segmentation_confidence: float | None = None
    prompt_mode: str | None = None
    #: the frame a look answers in: the world when the camera's place is known, else the camera's own
    target_frame: str = "world"
    #: nothing whose centre is further than this from the frame's origin is an object, metres (0: no limit)
    max_distance: float = 0.8
    #: how far back in the camera's memory a scan reads at most, seconds. A scan reads the pictures taken since it
    #: was asked (`_fresh_window`); this is what it reads when no such picture reaches the memory in time
    scan_window_s: float = 2.0
    #: the table's height when the depth is the table's (table_depth.py): a round thing standing on it gets its own
    #: shape from its whole outline (standing_shape.py) in place of the flat points. None: the points as they are
    standing_table_z: float | None = None


class ObjectSceneRegistrationModule(ManipulationLocalize):
    """DimOS's localize for manipulation, with this app's scans, tries and descriptions.

    It keeps the name of the DimOS module this app extended until DimOS #5204 removed it, so that what refers to the
    project's perception by name still finds it: the page and the checks call `objectsceneregistrationmodule`, and
    DimOS's MCP server calls a skill at "<class name>/<skill>" while a module answers at its instance name (a class
    and an instance of different names served the RPCs and none of the skills: the agent's detect and
    describe_picture timed out after 120 s, 2026-11-20)."""

    config: SceneRegistrationConfig

    #: What the last look found, for the planner (its obstacles) and the agent's position tools (scene_facts.py).
    objects: Out[list[DetObject]]
    #: Who answered each look of this module, as it ran ("Perception module · OWLv2 + YOLOE"): the chat labels the
    #: detection with it.
    answered_by: Out[str]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._init_tries()

    def _init_tries(self) -> None:
        self._turns = OneAtATime()
        self._jobs_lock = threading.Lock()
        self._jobs: dict[int, dict[str, Any]] = {}
        self._numbers = itertools.count(1)
        self._extra: dict[str, Any] = {}       # the one model loaded beside the project's: {"key", "detector", "segmenter"}
        self._last_use = 0.0
        self._no_place: str | None = None
        self._local_failed: str | None = None
        self._local_failed_at = 0.0
        self._idle_stop = threading.Event()
        self._latest_color: Image | None = None
        self._latest_depth: Image | None = None
        self._latest_aligned_frames: tuple[Image, Image] | None = None
        self._camera_info: CameraInfo | None = None
        self._processing_lock = threading.Lock()
        self._found: list[dict[str, Any]] = []   # the last look's objects, as plain data

    # ───────── the project's models: localize holds them ─────────
    def _remembers(self) -> bool:
        """The camera has a place in the world and depth: DimOS's localize runs, and scans read its memory."""
        return bool(self.config.knows_pose and not self.config.color_only)

    def _held(self, part: str) -> Any:
        return getattr(getattr(self, "detector", None), part, None) if self._loaded.is_set() else None

    @property
    def _detector(self) -> Any:
        return self._held("detector")

    @property
    def _segmenter(self) -> Any:
        held = self._held("segmenter")
        return None if held is None or type(held).__name__ == "NoSegmenter" else held

    @property
    def _detector_backend(self) -> str:
        return self.config.detector_backend

    @property
    def _segmentation_backend(self) -> str:
        return self.config.segmentation_backend

    @property
    def _detector_confidence(self) -> float | None:
        return self.config.detector_confidence

    @property
    def _segmentation_confidence(self) -> float | None:
        return self.config.segmentation_confidence

    @property
    def _prompt_mode(self) -> str | None:
        return self.config.prompt_mode

    @property
    def _target_frame(self) -> str:
        return self.config.target_frame

    def _register_models(self) -> None:
        """The project's detector and masks, by the names localize's config carries (seeing.localize_settings): made
        here with the project's own settings when localize asks for them."""
        from dimos.perception.localize import dandetect

        config = self.config
        dandetect.DETECTORS[seeing.PROJECT_MODEL] = dandetect.Option(lambda: localize_models.detector(config.detector_backend, config.detector_confidence))
        dandetect.SEGMENTERS[seeing.PROJECT_MODEL] = dandetect.Option(lambda: localize_models.segmenter(config.segmentation_backend, config.segmentation_confidence))

    @rpc
    def start(self) -> None:
        self._register_models()
        if self._remembers():
            super().start()   # DimOS's localize: its memory of the camera, its models, its transforms
        else:
            # Nothing to remember without a place in the world: DimOS's localize is not started (it would wait for
            # depth and for transforms that never come). Only the models are loaded, for looks at single pictures;
            # localize's own skills answer that they cannot.
            Module.start(self)
            self._stop, self._ready, self._loaded = threading.Event(), threading.Event(), threading.Event()
            self._recording_lock = threading.Lock()
            self._stage = "loading the models"
            self._thread = threading.Thread(target=self._warm_for_pictures, name="perception-models", daemon=True)
            self._thread.start()
        self.color_image.subscribe(self._on_color)
        self.camera_info.subscribe(self._on_info)
        if not self.config.color_only and self.depth_image.transport is not None:
            self.depth_image.subscribe(self._on_depth)
        self._turns.start()
        threading.Thread(target=self._let_go_when_idle, name="perception-tester-idle", daemon=True).start()

    def _warm_for_pictures(self) -> None:
        from dimos.perception.localize.dandetect import DanDetector

        try:
            self.detector = self.register_disposable(DanDetector(localize_models.NoMemory(), self.config.detector, self.config.segmenter))
            self.detector.start()
            # as the stock module did when it started: the models in memory before the first look
            getattr(getattr(self.detector.detector, "model", self.detector.detector), "_model", None)
        except Exception as error:
            self._stage = f"the models did not load: {type(error).__name__}: {error}"[:300]
            logger.error("Perception models did not load", error=str(error))
            return
        self._loaded.set()
        self._stage = "the camera's place in the world is not known: single pictures only, nothing is remembered"
        logger.info("Perception module started: detector loaded", detector=self.config.detector_backend, masks=self.config.segmentation_backend)

    def _warm(self) -> None:
        try:
            super()._warm()
        except Exception as error:
            # localize's warm-up runs on a thread of its own: without this, a model that cannot be made (a missing
            # package, no memory left on the GPU) leaves the module "loading" for ever and every look waiting
            self._stage = f"the models did not load: {type(error).__name__}: {error}"[:300]
            logger.error("Perception models did not load", error=str(error))
            return
        if self._loaded.is_set() and not self._stop.is_set():
            try:   # the detector in memory before the first scan asks for it (DimOS's models load at their first use)
                getattr(getattr(self.detector.detector, "model", self.detector.detector), "_model", None)
            except Exception as error:
                logger.warning("Detector not loaded ahead of the first scan", error=str(error))
        if self._ready.is_set():
            logger.info("Perception module started: detector loaded", detector=self.config.detector_backend, masks=self.config.segmentation_backend)

    def _on_color(self, image: Image) -> None:
        self._latest_color = image
        depth = self._latest_depth
        if depth is not None and abs(float(depth.ts) - float(image.ts)) < 0.2:
            self._latest_aligned_frames = (image, depth)

    def _on_depth(self, image: Image) -> None:
        self._latest_depth = image

    def _on_info(self, info: CameraInfo) -> None:
        self._camera_info = info

    @rpc
    def stop(self) -> None:
        self._idle_stop.set()
        self._turns.stop()
        self._unload()
        if self._remembers():
            super().stop()
        else:
            self._stop.set()
            Module.stop(self)

    # ───────── the module's own looks, in the same queue ─────────
    def _localize(self, queries: list[str], start: float, duration: float, overrides: dict[str, Any] | None) -> Any:
        """DimOS's localize call (its `scan` and its `localize` skill both come here), in its turn in the queue, and
        told on: to the planner and the position tools what it found, to the chat who answered."""
        if threading.current_thread() is self._turns._thread:
            return self._localize_now(queries, start, duration, overrides)
        try:
            return self._turns.ask("scan", lambda: self._localize_now(queries, start, duration, overrides), WAIT_S["scan"])
        except CameraBusy as busy:
            raise RuntimeError(str(busy)) from None

    def _localize_now(self, queries: list[str], start: float, duration: float, overrides: dict[str, Any] | None) -> Any:
        results, window = ManipulationLocalize._localize(self, queries, start, duration, overrides)
        far = float(self.config.max_distance)
        if far > 0:
            # DimOS's old filter, kept: at a low threshold the detector sometimes boxes a part of the whole picture
            kept = [[hit for hit in hits if float(np.linalg.norm(hit.position_world_xyz)) <= far] for hits in results]
            near = {hit.instance_id for hits in kept for hit in hits}
            for hits in results:
                for hit in hits:
                    if hit.instance_id not in near:
                        self._objects.pop(hit.instance_id, None)   # not an object: not kept for a pick either
            results = kept
        if self.config.standing_table_z is not None:
            results = self._stand_up(queries, results)
        self._tell([(label, hit.instance_id, float(hit.semantic_score), hit.point_cloud) for label, hits in zip(queries, results, strict=True) for hit in hits], queries)
        return results, window

    _shapes: dict[str, dict[str, Any]] = {}

    def _stand_up(self, queries: list[str], results: Any) -> Any:
        """Each round thing standing on the table with its own shape in place of its flat points (standing_shape.py):
        its outlines in the newest picture, from the project's detector and masks, each cast whole onto the table
        depth's plane and fitted; a scanned thing takes the fitted shape whose outline holds its points. A thing
        nothing fits keeps its points; and when the picture, the camera's place or the models are missing, all do."""
        import dataclasses

        from dimos.msgs.sensor_msgs.PointCloud2 import PointCloud2

        from tulipulation import standing_shape

        self._shapes = {}
        table_z = float(self.config.standing_table_z or 0.0)
        try:
            shapes = self._outline_shapes(queries, table_z)
        except Exception as error:   # the flat points stand
            logger.warning("Standing shapes not fitted", error=f"{type(error).__name__}: {error}")
            return results
        if not shapes:
            return results
        out = []
        for query, hits in zip(queries, results, strict=True):
            mine = [s for s in shapes if s["label"].lower() == query.lower()]
            kept = []
            for hit in hits:
                flat = hit.point_cloud.points_f32()
                shape = standing_shape.match(flat, mine) if len(flat) else None
                if shape is None:
                    kept.append(hit)
                    continue
                points = standing_shape.points(shape, table_z)
                x, y = shape["foot_xy"]
                stood = dataclasses.replace(
                    hit, point_cloud=PointCloud2.from_numpy(points, frame_id=hit.point_cloud.frame_id or self.config.target_frame, timestamp=hit.point_cloud.ts),
                    position_world_xyz=(float(x), float(y), table_z + shape["height"] / 2.0),
                )
                self._objects[hit.instance_id] = (query, stood)   # what a pick reads (get_pointcloud)
                self._shapes[hit.instance_id] = standing_shape.told(shape)
                logger.info("Standing shape", thing=query, **self._shapes[hit.instance_id])
                kept.append(stood)
            out.append(kept)
        return out

    def _outline_shapes(self, queries: list[str], table_z: float) -> list[dict[str, Any]]:
        """The fitted shapes of the outlines the project's models find for these words in the newest picture."""
        from tulipulation import standing_shape

        frames = self._frames()
        if frames is None or frames[1] is None or self._camera_info is None or self._detector is None:
            return []
        color, depth = frames
        to_world = self._camera_to_world(color)
        if to_world is None:
            return []
        raw = depth.to_opencv()
        depth_m = raw.astype(np.float32) / 1000.0 if depth.format == ImageFormat.DEPTH16 else raw.astype(np.float32)
        with self._processing_lock:
            found = localize_models.look(self._detector, color, queries, self.config.detector_confidence)
            if self._segmenter is None or not found.detections:
                return []
            found = self._segmenter.segment(found)
        shapes = []
        for detection in found.detections:
            mask = getattr(detection, "mask", None)
            flat = standing_shape.outline_points(mask, depth_m, list(self._camera_info.K), to_world) if mask is not None else None
            if flat is None:
                continue
            shape = standing_shape.standing(flat, to_world[:3, 3], table_z)
            if shape is not None:
                shape["label"] = str(detection.name)
                shapes.append(shape)
        return shapes

    def _tell(self, found: list[tuple[str, str, float, Any]], asked: list[str]) -> None:
        """What a look found, onto `objects` and kept for `get_detected_objects`: each with its points' box. As with
        the module this replaces, the list is the newest look's: what an earlier look found is not carried over."""
        now = time.time()
        lowered = [word.lower() for word in asked]
        things: list[dict[str, Any]] = []
        out: list[DetObject] = []
        picture = self._latest_color if self._latest_color is not None else Image(data=np.zeros((2, 2, 3), dtype=np.uint8))
        for label, object_id, score, cloud in found:
            points = cloud.points_f32()
            if not len(points):
                continue
            low, high = points.min(axis=0).astype(float), points.max(axis=0).astype(float)
            centre, size = Vector3(*((low + high) / 2.0)), Vector3(*(high - low))
            frame = cloud.frame_id or self.config.target_frame
            obj = DetObject(
                bbox=(0.0, 0.0, 1.0, 1.0), track_id=len(out), class_id=lowered.index(label.lower()) if label.lower() in lowered else 0, confidence=score, name=label,
                ts=now, image=picture, frame_id=frame, pointcloud=cloud, center=centre, size=size,
                pose=PoseStamped(ts=now, frame_id=frame, position=centre, orientation=Quaternion(0.0, 0.0, 0.0, 1.0)),
                object_id=object_id, last_seen_ts=now,
            )
            out.append(obj)
            things.append({"object_id": object_id, "name": label, "score": round(score, 3), "frame": frame,
                           "position": [round(float(v), 4) for v in (low + high) / 2.0], "size": [round(float(v), 4) for v in high - low], "object": obj,
                           **({"standing": self._shapes[object_id]} if object_id in self._shapes else {})})
        self._found = things
        try:
            if self.objects.transport is not None:
                self.objects.publish(out)
        except Exception as error:   # telling on never fails a look
            logger.warning("Scanned objects not published", error=str(error))
        self._say_who()

    def _stage_said(self) -> str:
        """Where localize's start is, with the project's models by their names (DimOS names them as it was given them)."""
        stage = str(self._stage)
        both = f"{seeing.PROJECT_MODEL}, {seeing.PROJECT_MODEL}"
        return stage.replace(both, f"{self._detector_backend}, {self._segmentation_backend}") if both in stage else stage

    def _wait_ready(self, seconds: float = READY_WAIT_S) -> bool:
        """A look that comes while the memory starts waits for it, as the first scan after a start always waited for
        its models; it does not wait for models that failed to load, nor past `seconds`."""
        end = time.monotonic() + seconds
        while not self._ready.is_set() and time.monotonic() < end:
            if self._stop.is_set() or str(self._stage).startswith("the models did not load"):
                break
            self._ready.wait(0.5)
        return self._ready.is_set()

    def _fresh_window(self) -> tuple[float, float]:
        """The part of the camera's memory a scan reads, as localize's `start` and `duration`: the pictures taken
        from the moment the scan was asked. Localize answers from its memory, where a thing moved a second ago is
        still at its old place (seen 2026-12-10: a can moved 1 s before a scan was reported where it had stood). So a
        scan waits for the memory's next picture (half a second apart, `embed_hz`) and reads from there. If none
        comes in time it reads the last `scan_window_s` seconds."""
        wide = float(self.config.scan_window_s)
        newest = self._latest_color
        asked = float(newest.ts) if newest is not None and newest.ts else None
        if asked is None:
            return -wide, wide
        end = time.monotonic() + FRESH_WAIT_S
        head = float(self.index.get_time_range()[1])
        while head < asked and time.monotonic() < end and not self._stop.is_set():
            time.sleep(0.05)
            head = float(self.index.get_time_range()[1])
        if head < asked:
            return -wide, wide
        back = min(wide, head - asked + 0.01)
        return -back, back + 1.0

    def _look_now(self, words: list[str]) -> list[dict[str, Any]]:
        """One look for these words from where the arm is: the things found, each {"object_id", "name", ...}."""
        if self._remembers():
            if not self._wait_ready():
                raise CameraBusy(f"The camera's memory is not ready yet ({self._stage_said()}). Look again in a few seconds.")
            asked = {word.lower() for word in words}
            start, duration = self._fresh_window()
            self._localize_now(words, start, duration, None)
            return [thing for thing in self._found if thing["name"].lower() in asked]
        return self._picture_look(words)

    def _picture_look(self, words: list[str]) -> list[dict[str, Any]]:
        """A camera without a place in the world: what is in its newest picture, in the camera's own frame (with
        depth), or by name alone (without)."""
        if self._detector is None:
            raise CameraBusy(f"The camera's models are not loaded yet ({self._stage}).")
        frames = self._frames()
        if frames is None:
            raise CameraBusy("No picture from the camera yet.")
        color, depth = frames
        with self._processing_lock:
            found = localize_models.look(self._detector, color, words, self.config.detector_confidence)
            if self._segmenter is not None and found.detections:
                found = self._segmenter.segment(found)
        if depth is None or self._camera_info is None:
            # no depth: names only; nothing goes to the planner or the position tools
            self._found = [{"object_id": f"picture-{n}", "name": str(d.name), "score": round(float(d.confidence), 3), "frame": color.frame_id or "", "position": None, "size": None, "object": None}
                           for n, d in enumerate(found.detections, 1)]
            self._say_who()
            return list(self._found)
        # as the module this replaces lifted a picture's detections: DimOS's own Object.from_2d_to_list (boxes along the
        # axes: this module keeps the points and their extent only, and a flat patch of points has no oriented box)
        objects = DetObject.from_2d_to_list(found, color, depth, self._camera_info, camera_transform=None, max_distance=float(self.config.max_distance), use_aabb=True)
        self._tell([(str(obj.name), str(obj.object_id), float(obj.confidence), obj.pointcloud) for obj in objects], words)
        return list(self._found)

    @skill
    def scan_objects(self, prompts: list[str]) -> SkillResult:
        """Scan what the camera sees now for prompted objects.

        Args:
            prompts: Object labels to detect. Use an ID from this scan with pick_object.
        """
        prompts = [prompt.strip() for prompt in prompts if prompt.strip()]
        if not prompts:
            raise ValueError("At least one object prompt is required")
        try:
            found = self._turns.ask("scan", lambda: self._look_now(prompts), WAIT_S["scan"])
        except CameraBusy as busy:
            return SkillResult(f"Detected 0 object(s): {busy}", metadata={"prompts": prompts, "objects": []})
        return SkillResult(
            f"Detected {len(found)} object(s)",
            metadata={"prompts": prompts, "objects": [{"object_id": thing["object_id"], "name": thing["name"]} for thing in found]},
        )

    @skill
    def detect(self, prompts: list[str]) -> str:
        """Detect objects matching the given text prompts.

        Do NOT call this tool multiple times for one query. Pass all objects in a single call.
        For example, to detect a cup and mouse, pass ["cup", "mouse"] in one call.

        Args:
            prompts: Text descriptions of concrete object categories to detect.

        Returns:
            str: Detected objects with their object_id (stable UUID) and name.

        Example:
            detect(["person", "car", "dog"])
            detect(["cup"])
        """
        prompts = [prompt.strip() for prompt in prompts if prompt.strip()]
        if not prompts:
            return "No prompts provided."
        try:
            # the answer says who gave it, read from the models as they run now (answered.py)
            return self._turns.ask("detect", lambda: answered.signed(self._by(), self._listed(self._look_now(prompts))), WAIT_S["detect"])
        except CameraBusy as busy:
            return f"No detection: {busy}"

    @staticmethod
    def _listed(found: list[dict[str, Any]]) -> str:
        if not found:
            return "No objects detected."
        return f"Detected {len(found)} object(s):\n" + "\n".join(f"  - {thing['name']} (object_id='{thing['object_id']}')" for thing in found)

    def _by(self, detector: Any = None, segmenter: Any = "project") -> str:
        """The label of a detection made now: the perception module and the models it runs."""
        return answered.detected_by(detector if detector is not None else (self._detector if self._detector is not None else self._detector_backend),
                                    self._segmenter if segmenter == "project" else segmenter)

    @rpc
    def scan_scene(self, text: list[str] | None = None) -> list[dict[str, Any]]:
        """One look for these words, in its turn in the queue: the things found as plain data."""
        try:
            return [{k: v for k, v in thing.items() if k != "object"} for thing in self._turns.ask("scan", lambda: self._look_now(seeing.clean(text or [])), WAIT_S["scan"])]
        except CameraBusy as busy:
            raise RuntimeError(str(busy)) from None

    @rpc
    def get_detected_objects(self) -> list[dict[str, Any]]:
        """The things of the last look: id, name, score, and (with depth) the centre and size of their points."""
        return [{k: v for k, v in thing.items() if k != "object"} for thing in self._found]

    @rpc
    def peek(self, words: list[str]) -> dict[str, Any]:
        """Where the things of these words are now, for the 3D view's live layer (asked about once a second while it
        is on): the project's detector and masks on the newest picture, each thing placed in the world (`peeked`).
        Read only: nothing is remembered, nothing goes to the planner or the agent, no id is made for a pick. In its
        turn with every other look, so it never runs beside the agent's; a look that waits too long says so."""
        words = seeing.clean(words or [])
        if not words:
            return {"ok": True, "things": [], "words": []}
        try:
            return self._turns.ask("peek", lambda: self._peek(words), WAIT_S["peek"])
        except CameraBusy as busy:
            return {"ok": False, "busy": True, "why": str(busy), "things": [], "words": words}

    def _peek(self, words: list[str]) -> dict[str, Any]:
        began = time.time()
        frames = self._frames()
        if frames is None or self._detector is None:
            why = "no picture from the camera yet" if frames is None else f"the camera's models are not loaded yet ({self._stage})"
            return {"ok": False, "why": why, "things": [], "words": words}
        color, depth = frames
        if depth is None or getattr(self, "_camera_info", None) is None or not self.config.knows_pose:
            return {"ok": False, "why": "this camera gives no positions (no depth, or its place on the arm is not known)", "things": [], "words": words}
        to_world = self._camera_to_world(color)
        if to_world is None:
            return {"ok": False, "why": f"the camera's place in the world is not known yet ({self._no_place})", "things": [], "words": words}
        raw = depth.to_opencv()
        depth_m = raw.astype(np.float32) / 1000.0 if depth.format == ImageFormat.DEPTH16 else raw.astype(np.float32)
        K = list(self._camera_info.K)
        with self._processing_lock:
            found = localize_models.look(self._detector, color, words, self.config.detector_confidence)
            if self._segmenter is not None and found.detections:
                found = self._segmenter.segment(found)
        table_z = self.config.standing_table_z
        things = []
        for detection in found.detections:
            thing = peeked(str(detection.name), float(detection.confidence), [float(v) for v in detection.bbox], getattr(detection, "mask", None),
                           depth_m, K, to_world, table_z, float(self.config.max_distance))
            if thing is not None:
                things.append(thing)
        things.sort(key=lambda t: -t["score"])
        return {"ok": True, "words": words, "things": things, "frame": self._target_frame, "ts": float(color.ts),
                "ms": round((time.time() - began) * 1000), "by": self._by()}

    def _say_who(self) -> None:
        """Tell who answered the look that was just made (never a reason for a look to fail)."""
        try:
            if self.answered_by.transport is not None:
                self.answered_by.publish(self._by())
        except Exception:
            pass

    @rpc
    def give_up(self) -> dict[str, Any]:
        """Stop waiting for the camera: every look that is waiting for an answer answers "stopped" now. For the
        chat's Stop, and for a new message sent while a turn hangs on a tool."""
        return self._turns.give_up()

    # ───────── what the page calls ─────────
    @rpc
    def try_words(self, words: list[str], detector: str = "", threshold: float | None = None, segmenter: str = "") -> dict[str, Any]:
        """Look for these words in the camera's picture as it is now. Returns {"job": n}; ask `tried(n)`.

        With no `detector` the try runs on the project's own detector and masks, on the models already in memory.
        `detector` (seeing.PRESETS), `threshold` and `segmenter` ("yolo", "edgetam", "none") change it for this try
        only. Nothing of the project's settings changes and nothing is remembered by the pick skills."""
        words = seeing.clean(words)
        if not words:
            return {"error": "Type a word to look for."}
        overrides = {"detector_confidence": float(threshold) if threshold is not None else None, "segmentation_backend": segmenter or None}
        if detector in seeing.PRESETS:
            wanted = settings_for(detector, False, False, overrides)
        else:
            wanted = {**self._project(), **{k: v for k, v in overrides.items() if v not in (None, "")}}
            wanted.pop("has_segmenter", None)
        return self._begin("words", lambda job: self._look(job, words, wanted))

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
        try:
            said = self._turns.ask("describe", lambda: self._describe(None, self.config.describe_with, ""), WAIT_S["describe"])
        except CameraBusy as busy:
            return f"No description: {busy}"
        if said.get("error"):
            return f"No description: {said['error']}"
        # a description that cost tokens of its own (the OpenAI path) says how many: the chat adds them to the turn
        tokens = said.get("tokens")
        return answered.signed(said.get("by"), str(said.get("answer", ""))) + (f" [tokens in={tokens['in']} out={tokens['out']}]" if tokens else "")

    @rpc
    def tried(self, job: int) -> dict[str, Any]:
        """The state of a try: {"done": False, "step": ...} while it runs, then its whole result."""
        with self._jobs_lock:
            found = self._jobs.get(int(job))
            return dict(found) if found is not None else {"done": True, "error": "That try is no longer kept."}

    @rpc
    def tester_status(self) -> dict[str, Any]:
        """What the tester can do right now and what is in memory."""
        import os

        project = self._project()
        return {
            "detectors": list(seeing.PRESETS), "project": {k: _plain_value(v) for k, v in project.items()}, "describe_with": self.config.describe_with,
            "describes_with_its_own": project["detector_backend"] == "moondream",
            "by": self._by(), "extra": self._extra.get("key"), "gpu": self._gpu(), "has_key": bool(os.environ.get("OPENAI_API_KEY")), "local_failed": self._local_failed,
            "has_picture": self._frames() is not None, "color_only": bool(self.config.color_only), "knows_pose": bool(self.config.knows_pose), "idle_unload_s": self.config.idle_unload_s,
            "camera": self._turns.state(), "wait_s": dict(WAIT_S),
            # DimOS's localize under it: whether it remembers what the camera saw, and whether it can answer yet
            "remembers": self._remembers(), "memory": "ready" if self._ready.is_set() else self._stage_said(), "models_loaded": self._loaded.is_set(),
        }

    def _project(self) -> dict[str, Any]:
        """What this module itself looks with: the project's detector and masks, as they run."""
        return {
            "detector_backend": self._detector_backend, "segmentation_backend": self._segmentation_backend if self._segmenter is not None else "none",
            "detector_confidence": self._detector_confidence, "segmentation_confidence": self._segmentation_confidence, "prompt_mode": self._prompt_mode,
            "has_segmenter": self._segmenter is not None,
        }

    # ───────── jobs ─────────
    def _begin(self, kind: str, work: Any) -> dict[str, Any]:
        """A try of the panel: it takes its turn in the queue and is asked for with `tried`."""
        if self._frames() is None:
            return {"error": "No picture from the camera yet."}
        now = self._turns.state()
        if now["doing"] and now["for_s"] > STUCK_S:
            return {"error": f"The camera's models have not answered for {now['for_s']:.0f} seconds (they are stuck on '{now['doing']}'). Restart the project."}
        number = next(self._numbers)
        waits = f"Waiting: the camera is on '{now['doing']}'" if now["doing"] else "Starting"
        with self._jobs_lock:
            self._jobs[number] = {"job": number, "kind": kind, "done": False, "step": waits, "asked_at": time.time()}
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
            with self._jobs_lock:
                self._jobs[number] = {**self._jobs.get(number, {}), **result, "done": True, "step": "Done", "total_ms": round((time.time() - began) * 1000)}

        self._turns.submit(kind, run)
        return {"job": number}

    def _step(self, job: int | None, words: str) -> None:
        with self._jobs_lock:
            if job is not None and job in self._jobs:
                self._jobs[job]["step"] = words

    @staticmethod
    def _plain(error: BaseException) -> str:
        text = f"{type(error).__name__}: {error}"
        if "out of memory" in text.lower():
            return "Not enough GPU memory."
        return text[:400]

    # ───────── one look ─────────
    def _frames(self) -> tuple[Image, Image | None] | None:
        """The newest colour picture and its depth: DimOS's aligned pair, or with `color_only` the colour alone."""
        if self._latest_aligned_frames is not None:
            return self._latest_aligned_frames
        if self.config.color_only and self._latest_color is not None:
            return self._latest_color, None
        return None

    def _picture(self) -> tuple[Image, np.ndarray | None, dict[str, Any]]:
        import cv2

        frames = self._frames()
        assert frames is not None
        color, depth = frames
        bgr = color.to_bgr().to_opencv()
        ok, jpeg = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 82])
        depth_m = None   # no depth (a colour-only camera): names and boxes, no positions
        if depth is not None:
            raw = depth.to_opencv()
            depth_m = raw.astype(np.float32) / 1000.0 if depth.format == ImageFormat.DEPTH16 else raw.astype(np.float32)
            if depth_m.shape[:2] != bgr.shape[:2]:
                depth_m = None   # not aligned with the colour picture: no position from it
        said = {"ts": float(color.ts), "width": int(bgr.shape[1]), "height": int(bgr.shape[0]), "frame": color.frame_id or "",
                "jpeg": "data:image/jpeg;base64," + base64.b64encode(jpeg.tobytes()).decode() if ok else None}
        return color, depth_m, said

    def _look(self, job: int, words: list[str], wanted: dict[str, Any]) -> dict[str, Any]:
        project = self._project()
        plan = sharing(wanted, project)
        backend = wanted["detector_backend"]
        masks = wanted.get("segmentation_backend") or "none"
        color, depth_m, picture = self._picture()
        times: dict[str, int] = {}
        detector, segmenter = self._detector, (self._segmenter if plan["segmenter"] == "project" else None)
        if plan["detector"] == "extra" or plan["segmenter"] == "extra":
            t0 = time.time()
            self._step(job, f"Loading {NAMES.get(backend, backend) if plan['detector'] == 'extra' else NAMES.get(masks, masks)}")
            try:
                extra = self._load(backend if plan["detector"] == "extra" else None, masks if plan["segmenter"] == "extra" else None, wanted)
            except Exception as error:
                if "out of memory" not in f"{error}".lower():
                    raise
                gpu = self._gpu() or {}
                what = NAMES.get(backend, backend) if plan["detector"] == "extra" else NAMES.get(masks, masks)
                used = f" ({(gpu['total_mb'] - gpu['free_mb']) / 1000:.1f} of {gpu['total_mb'] / 1000:.1f} GB are in use)" if gpu else ""
                return {"words": words, "picture": picture, "detector": backend, "gpu": gpu or None, "instead": "project",
                        "error": f"Not enough GPU memory to load {what} beside the project's own {NAMES.get(project['detector_backend'], project['detector_backend'])}{used}. The project's detector is already in memory: try with it instead."}
            times["load_ms"] = round((time.time() - t0) * 1000)
            detector = extra["detector"] if plan["detector"] == "extra" else detector
            segmenter = extra["segmenter"] if plan["segmenter"] == "extra" else segmenter
        self._step(job, f"Looking with {NAMES.get(backend, backend)}")
        with self._processing_lock:   # the module's own pass and a try never use a model at the same moment
            t1 = time.time()
            found = self._ask(detector, backend, color, words, wanted, own=plan["detector"] == "project")
            times["detect_ms"] = round((time.time() - t1) * 1000)
            if segmenter is not None and found.detections:
                self._step(job, f"Outlining with {NAMES.get(masks, masks)}")
                t2 = time.time()
                found = segmenter.segment(found)
                times["segment_ms"] = round((time.time() - t2) * 1000)
        to_world = self._camera_to_world(color) if (depth_m is not None and self.config.knows_pose) else None
        K = list(self._camera_info.K) if getattr(self, "_camera_info", None) is not None else None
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
                if entry["in_camera"] is not None and to_world is not None:
                    at = to_world @ np.array([*entry["in_camera"], 1.0])
                    entry["position"] = [round(float(v), 4) for v in at[:3]]
            out.append(entry)
        out.sort(key=lambda e: -e["confidence"])
        return {
            "words": words, "found": out, "nothing": not out, "picture": picture, **times,
            "by": self._by(detector, segmenter),   # who answered: the module and the models this try ran
            "detector": backend, "segmenter": masks if (segmenter is not None or (backend == "yoloe" and masks == "yolo")) else "none",
            "threshold": None if backend == "moondream" else wanted.get("detector_confidence"),
            "fixed_confidence": backend == "moondream",   # Moondream gives no score: every box says 1.0
            "shared": plan,   # which of the two ran on the project's own models
            "position_frame": self._target_frame if to_world is not None else None,
            "no_position_because": (self._no_place if self.config.knows_pose and to_world is None else None) if self.config.knows_pose else "the camera's place on the arm is not known",
            "gpu": self._gpu(),
        }

    def _ask(self, detector: Any, backend: str, color: Image, words: list[str], settings: dict[str, Any], own: bool) -> Any:
        """One picture asked for these words, as each detector is asked (localize_models.py), and no further."""
        if detector is None:
            raise RuntimeError(f"The project's models are not loaded yet ({self._stage}).")
        return localize_models.look(detector, color, words, float(settings.get("detector_confidence") or 0.1) if backend == "owlv2" else None)

    def _camera_to_world(self, color: Image) -> np.ndarray | None:
        if self._target_frame == (color.frame_id or ""):
            return np.eye(4)
        buffer = getattr(self, "_tf_buffer", None)   # localize's transforms; none when nothing is remembered
        if buffer is None:
            self._no_place = "the camera's place in the world is not known in this run"
            return None
        try:
            found = buffer.get(self._target_frame, color.frame_id, color.ts, 0.5)
            if found is None:
                found = buffer.get(self._target_frame, color.frame_id)
        except Exception as error:
            self._no_place = f"{type(error).__name__}: {error}"[:200]
            return None
        if found is None:
            self._no_place = f"no transform from {color.frame_id} to {self._target_frame} yet"
            return None
        self._no_place = None
        return found.to_matrix()

    # ───────── the one model held beside the project's ─────────
    def _load(self, backend: str | None, masks: str | None, settings: dict[str, Any]) -> dict[str, Any]:
        key = f"{backend or '-'}+{masks or '-'}" + (f"@{settings.get('detector_confidence')}" if backend == "yoloe" else "")
        if self._extra.get("key") == key:
            return self._extra
        self._unload()
        held: dict[str, Any] = {"key": key, "detector": None, "segmenter": None}
        try:
            if backend:
                # asked by text here, whatever the project's mode: a try is a word
                held["detector"] = localize_models.detector(backend, float(settings.get("detector_confidence") or 0.25))
            if masks in ("yolo", "edgetam"):
                held["segmenter"] = localize_models.segmenter(masks, float(settings.get("segmentation_confidence") or 0.05))
        except BaseException:
            # a model that did not fit (or did not load) leaves nothing behind: its half is let go before the error goes on
            self._extra = held
            self._unload()
            raise
        self._extra = held
        return held

    def _unload(self) -> None:
        held, self._extra = self._extra, {}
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
        while not self._idle_stop.wait(5.0):
            if self._extra and time.time() - self._last_use > self.config.idle_unload_s and not self._turns.state()["doing"]:
                self._turns.submit("letting a model go", self._unload)   # in the queue too: models are only touched there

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
        has_key = bool(os.environ.get("OPENAI_API_KEY"))
        own = self._detector_backend == "moondream" and self._detector is not None
        if own and asked != "openai":
            # the project's detector is the vision-language model itself: the same model in memory answers
            self._step(job, "Describing the picture")
            began = time.time()
            with self._processing_lock:
                answer = str(self._detector.query(color, question or DESCRIBE)).strip()
                names = str(self._detector.query(color, NAME_THINGS)).strip()
            return {"answer": answer, "offers": words_from(names), "by": answered.described_by(self._detector), "model": answered.model_id(self._detector),
                    "how": "the project's own detector, already in memory", "who": "local", "why": "the project's own model", "picture": picture, "describe_ms": round((time.time() - began) * 1000), "gpu": self._gpu()}
        # one extra model at a time: a detector held from a try makes room first
        if self._extra and not str(self._extra.get("key", "")).startswith("moondream"):
            self._unload()
        gpu = self._gpu()
        failed_lately = self._local_failed is not None and time.time() - self._local_failed_at < 300.0
        local_can = gpu is not None and (asked == "local" or not failed_lately)
        who, why = who_describes(asked, local_can, has_key)
        if who == "local":
            try:
                self._step(job, "Loading the local model")
                held = self._load("moondream", None, {})
                self._step(job, "Describing the picture")
                began = time.time()
                answer = str(held["detector"].query(color, question or DESCRIBE)).strip()
                names = str(held["detector"].query(color, NAME_THINGS)).strip()
                return {"answer": answer, "offers": words_from(names), "by": answered.described_by(held["detector"]), "model": answered.model_id(held["detector"]),
                        "how": "DimOS's local model", "who": "local", "why": why, "picture": picture,
                        "describe_ms": round((time.time() - began) * 1000), "gpu": self._gpu()}
            except Exception as error:
                self._local_failed, self._local_failed_at = self._plain(error), time.time()
                who = "failed"
            if who == "failed":   # outside the handler: the error no longer holds the half-loaded model
                self._unload()
                beside = f" beside the project's own {NAMES.get(self._detector_backend, self._detector_backend)}"
                reason = f"{self._local_failed.rstrip('.')}{beside if 'memory' in self._local_failed else ''}."
                if asked == "local":
                    return {"error": f"The local model could not run: {reason}", "who": None, "picture": picture, "gpu": self._gpu(), "instead": "openai" if has_key else None}
                who, why = who_describes(asked, False, has_key)
                if who == "openai":
                    why = f"the OpenAI model, because the local one could not run: {reason[:1].lower()}{reason[1:]}"
                else:
                    why = f"Neither can answer. The local model could not run: {reason} And this project has no API key."
        if who == "openai":
            answer, names, took, model, tokens = self._describe_openai(job, color, question)
            return {"answer": answer, "offers": words_from(names), "by": answered.described_by(model), "model": model, "how": "through the project's OpenAI key", "who": "openai", "why": why, "picture": picture, "describe_ms": took, "gpu": self._gpu(), "tokens": tokens}
        return {"error": why, "who": None, "picture": picture, "gpu": gpu}

    def _describe_openai(self, job: int | None, color: Image, question: str) -> tuple[str, str, int, str, dict[str, int] | None]:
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
        from tulipulation.turns import usage_of

        return answer.strip(), names.strip(), round((time.time() - began) * 1000), model, usage_of(reply)   # the provider's count of this one call


#: The app's scene registration under a name of its own, for code that wants to say which one it means.
SceneRegistration = ObjectSceneRegistrationModule
