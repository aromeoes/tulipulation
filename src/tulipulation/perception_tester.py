"""A perception tester inside DimOS's scene registration: try a word against the camera's picture and see what
the detector makes of it, with the models the project already holds.

DimOS has the pieces and no tool that puts them together (checked at desktop-gateway-v8.5.1 and on upstream main):
scene registration takes words per call but answers 3D boxes only, keeps its detector and thresholds for as long as
it runs, and remembers what it scanned in the pick skills' object list. A debugging tool wants the opposite: the
boxes and masks on the very picture, how long it took, another detector or threshold for one try, and no trace
left in the run.

The `ObjectSceneRegistrationModule` here is DimOS's own with those tries added (and under its name: see the class). It is the same module the pick
skills use, so a try with the project's own detector runs on the model that is already in memory: nothing is loaded
a second time (in Camera only the project's detector is Moondream with EdgeTAM, about 5 GB of an 8 GB card: a
second copy could never fit). A try asks the detector and the segmenter exactly as the module's own pass does and
stops there: nothing is published, nothing goes into the object list.

- A try with another detector (or another threshold where the model fixes it when it is made, or other masks)
  loads that one model beside the project's, one at a time, and lets it go after a while. When it does not fit,
  the answer says which model is in the way and that the project's own detector can be tried instead.
- "Describe the picture" uses the project's Moondream when that is the project's detector (the same model answers
  questions), else DimOS's local Moondream if it fits, else, with a key, the way DimOS's VLMAgent asks a chat model
  (its default model, DimOS's Image.agent_encode()). The answer says which.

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
from dimos.core.core import rpc
from dimos.core.stream import Out
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat
from dimos.perception.experimental.object_scene_registration import ObjectSceneRegistrationConfig
from dimos.perception.experimental.object_scene_registration import ObjectSceneRegistrationModule as StockSceneRegistration
from tulipulation import answered, seeing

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
WAIT_S = {"detect": 60.0, "scan": 75.0, "describe": 90.0}
#: A job that has run this long is stuck: new asks are refused at once with the reason.
STUCK_S = 150.0

#: What each model is called in a sentence.
NAMES = {"owlv2": "OWLv2", "moondream": "Moondream", "yoloe": "YOLO-E", "yolo": "the YOLO-E masks", "edgetam": "the EdgeTAM masks"}


class SceneRegistrationConfig(ObjectSceneRegistrationConfig):
    #: the run is on real hardware (or Camera only)
    real: bool = False
    #: the camera's place is known: `target_frame` is the world, and a try also says where a thing is
    knows_pose: bool = False
    #: who describes the picture: "auto", "local" or "openai" (the project's setting)
    describe_with: str = "auto"
    #: a model loaded for a try with another detector is let go after this long without a try
    idle_unload_s: float = 90.0
    #: the newest results kept for `tried`
    keep_jobs: int = 12
    #: the camera has no depth (a USB camera such as the OpenYAM's own wrist camera): the panel's tries and the
    #: description use the newest colour picture alone, with no positions. DimOS's own pass, which registers things in
    #: 3D, waits for colour and depth together and so never runs.
    color_only: bool = False


class ObjectSceneRegistrationModule(StockSceneRegistration):
    """DimOS's scene registration, with tries that use its own models and leave no trace in it.

    It carries the stock module's own name on purpose. DimOS's MCP server calls a skill at "<class name>/<skill>"
    while a module answers at its instance name: a subclass under another class name, deployed with the stock
    name as its instance name, serves its RPCs (the page reaches them) and none of its skills (the agent's detect
    and describe_picture timed out after 120 s, 2026-11-20). With the same class name the two agree, and whatever
    refers to scene registration by name finds this module."""

    config: SceneRegistrationConfig

    #: Who answered each look of this module, as it ran ("Perception module · OWLv2 + YOLOE"): the chat labels the
    #: detection with it also when the look came through DimOS's own pick skills (scan_objects), whose result this
    #: module does not write.
    answered_by: Out[str]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._init_tries()

    def _init_tries(self) -> None:
        self._camera = OneAtATime()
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

    @rpc
    def start(self) -> None:
        super().start()
        # start keeping transforms now: the buffer starts at its first use, and a try's first lookup of the camera's
        # place then found nothing ("no transform ... yet", seen live with the table depth on 2026-11-26)
        self.tfbuffer
        if self.config.color_only:
            self.color_image.subscribe(lambda image: setattr(self, "_latest_color", image))
        self._camera.start()
        threading.Thread(target=self._let_go_when_idle, name="perception-tester-idle", daemon=True).start()

    @rpc
    def stop(self) -> None:
        self._idle_stop.set()
        self._camera.stop()
        self._unload()
        super().stop()

    # ───────── the module's own looks, in the same queue ─────────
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
        try:
            # the answer says who gave it, read from the models as they run now (answered.py)
            return self._camera.ask("detect", lambda: answered.signed(self._by(), self._stock_detect(prompts)), WAIT_S["detect"])
        except CameraBusy as busy:
            return f"No detection: {busy}"

    def _by(self, detector: Any = None, segmenter: Any = "project") -> str:
        """The label of a detection made now: the perception module and the models it runs."""
        return answered.detected_by(detector if detector is not None else (self._detector if self._detector is not None else self._detector_backend),
                                    self._segmenter if segmenter == "project" else segmenter)

    def _stock_detect(self, prompts: list[str]) -> str:
        said = StockSceneRegistration.detect(self, prompts)
        self._say_who()
        return said

    @rpc
    def scan_scene(self, text: list[str] | None = None) -> Any:
        """DimOS's own scan (the pick skills call it), in its turn in the queue."""
        try:
            return self._camera.ask("scan", lambda: self._stock_scan(text), WAIT_S["scan"])
        except CameraBusy as busy:
            raise RuntimeError(str(busy)) from None

    def _stock_scan(self, text: list[str] | None) -> Any:
        found = StockSceneRegistration.scan_scene(self, text)
        self._say_who()
        return found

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
        return self._camera.give_up()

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
            said = self._camera.ask("describe", lambda: self._describe(None, self.config.describe_with, ""), WAIT_S["describe"])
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
            "camera": self._camera.state(), "wait_s": dict(WAIT_S),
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
        now = self._camera.state()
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

        self._camera.submit(kind, run)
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
        """As this module's own pass asks each of its detectors (_process_images), and no further."""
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
        # YOLO-E keeps its words: the module's next scan sets its own again (every scan names them)
        detector.set_prompts(text=words)
        return detector.process_image(color)

    def _camera_to_world(self, color: Image) -> np.ndarray | None:
        if self._target_frame == (color.frame_id or ""):
            return np.eye(4)
        try:
            found = self.tfbuffer.get(self._target_frame, color.frame_id, color.ts, 0.5)
            if found is None:
                found = self.tfbuffer.get(self._target_frame, color.frame_id)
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
            if backend == "owlv2":
                from dimos.perception.detection.detectors.owlv2 import Owlv2Detector

                held["detector"] = Owlv2Detector()
                held["detector"].start()
            elif backend == "moondream":
                from dimos.models.vl.moondream import MoondreamVlModel

                held["detector"] = MoondreamVlModel()
                held["detector"].start()
            elif backend == "yoloe":
                from dimos.perception.detection.detectors.yoloe import Yoloe2DDetector, YoloePromptMode

                # asked by text here, whatever the project's mode: a try is a word
                held["detector"] = Yoloe2DDetector(model_name="yoloe-11l-seg.pt", prompt_mode=YoloePromptMode.PROMPT, conf=float(settings.get("detector_confidence") or 0.25))
            if masks == "yolo":
                from dimos.models.segmentation.yoloe import YoloeBoxSegmenter

                held["segmenter"] = YoloeBoxSegmenter(confidence=float(settings.get("segmentation_confidence") or 0.05))
            elif masks == "edgetam":
                from dimos.models.segmentation.edge_tam import EdgeTAMImageSegmenter

                held["segmenter"] = EdgeTAMImageSegmenter()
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
            if self._extra and time.time() - self._last_use > self.config.idle_unload_s and not self._camera.state()["doing"]:
                self._camera.submit("letting a model go", self._unload)   # in the queue too: models are only touched there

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
