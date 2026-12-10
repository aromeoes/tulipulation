"""One camera, one thing at a time: the agent's detect, its describe_picture, the pick skills' scan and the panel's
tries all take their turn on one worker of the scene registration module, each asker waits for a time of its own,
and a person can make the waiting stop.

Found on 2026-11-20: the agent called detect and describe_picture in the same step, right after a start, and
neither came back (the MCP server gave up on both after 120 s, twice). Here the module is built without DimOS
around it and its models are stand-ins, so the two are called at the same time for nothing."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

pt = pytest.importorskip("tulipulation.perception_tester")
from tulipulation import answered  # noqa: E402
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat  # noqa: E402


class Model:
    """Stands in for Moondream: answers after `takes` seconds and notices when it is entered twice at once."""

    def __init__(self, takes: float = 0.15) -> None:
        self.takes, self.inside, self.most_inside, self.calls, self.threads, self.hang = takes, 0, 0, [], set(), threading.Event()
        self._count = threading.Lock()
        self.config = SimpleNamespace(model_name="vikhyatk/moondream2")     # as DimOS's Moondream keeps its model id

    def _enter(self, what: str) -> None:
        with self._count:
            self.inside += 1
            self.most_inside = max(self.most_inside, self.inside)
            self.calls.append(what)
            self.threads.add(threading.current_thread().name)
        end = time.time() + self.takes
        while time.time() < end or self.hang.is_set():
            time.sleep(0.01)
        with self._count:
            self.inside -= 1

    def query(self, image, question: str, **_) -> str:
        self._enter("query")
        return "a red box and a power bank on a white desk" if "Describe" in question else "red box, power bank"

    def query_detections(self, image, word: str, **_):
        self._enter(f"detect {word}")
        from dimos.perception.detection.type.detection2d.bbox import Detection2DBBox

        return SimpleNamespace(detections=[Detection2DBBox(bbox=(10.0, 10.0, 60.0, 50.0), track_id=0, class_id=0, confidence=1.0, name=word, ts=image.ts, image=image)])


def module(model: Model):
    """The app's scene registration with stand-in models and one picture, without a DimOS run around it: a camera
    whose place in the world is not known (every look is of its newest picture), with Moondream as the project's
    detector (localize_models.Moondream around the stand-in) and no masks."""
    from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo

    from tulipulation import localize_models

    m = object.__new__(pt.SceneRegistration)
    m._init_tries()
    m.config = pt.SceneRegistrationConfig.model_construct(
        real=True, knows_pose=False, color_only=False, describe_with="local", idle_unload_s=90.0, keep_jobs=12,
        detector_backend="moondream", segmentation_backend="edgetam", detector_confidence=0.6, segmentation_confidence=0.05,
        prompt_mode="lrpc", target_frame="cam", max_distance=0.0, scan_window_s=2.0,
    )
    project = object.__new__(localize_models.Moondream)
    project.model = model
    # what DimOS's localize holds once its models are loaded: the detector and the masks ("none" here)
    m._stop, m._ready, m._loaded, m._stage = threading.Event(), threading.Event(), threading.Event(), ""
    m.detector = SimpleNamespace(detector=project, segmenter=None)
    m._loaded.set()
    m._camera_info = CameraInfo(K=[600.0, 0.0, 320.0, 0.0, 600.0, 240.0, 0.0, 0.0, 1.0], width=640, height=480, frame_id="cam")
    color = Image(data=np.zeros((480, 640, 3), np.uint8), format=ImageFormat.RGB, frame_id="cam", ts=time.time())
    depth = Image(data=np.full((480, 640), 0.5, np.float32), format=ImageFormat.DEPTH, frame_id="cam", ts=color.ts)
    m._latest_color, m._latest_depth, m._latest_aligned_frames = color, depth, (color, depth)
    m._turns.start()
    return m


def together(*calls, seconds: float = 20.0) -> list:
    """Run the calls at the same moment, each on a thread of its own as the RPC pool does; their answers, in order."""
    answers: list = [None] * len(calls)
    gate = threading.Barrier(len(calls))

    def run(i: int, call) -> None:
        gate.wait()
        try:
            answers[i] = call()
        except Exception as error:
            answers[i] = error

    threads = [threading.Thread(target=run, args=(i, c), daemon=True) for i, c in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(seconds)
    assert not any(t.is_alive() for t in threads), f"a call did not come back in {seconds:g} s: {answers}"
    return answers


def wait_job(m, began: dict, seconds: float = 10.0) -> dict:
    assert "job" in began, began
    end = time.time() + seconds
    while time.time() < end:
        said = m.tried(began["job"])
        if said.get("done"):
            return said
        time.sleep(0.02)
    raise AssertionError(f"the try did not finish: {m.tried(began['job'])}")


def test_detect_and_describe_picture_called_at_the_same_time_both_answer():
    model = Model()
    m = module(model)
    try:
        detected, described = together(lambda: m.detect(["power bank", "red box"]), lambda: m.describe_picture())
        # each answer says who gave it, read from the model that ran: the module with its detector (no masks here), and
        # the model that described
        assert answered.unsigned(detected)[0] == "Perception module · Moondream" and answered.unsigned(described)[0] == "Moondream", (detected, described)
        detected, described = answered.unsigned(detected)[1], answered.unsigned(described)[1]
        assert detected.startswith("Detected 2 object(s)") and "power bank" in detected and "red box" in detected, detected
        assert described == "a red box and a power bank on a white desk", described
        # one at a time, on one thread: the model was never entered twice, and never from two threads
        assert model.most_inside == 1 and model.threads == {"camera-one-at-a-time"}, (model.most_inside, model.threads)
        assert sorted(model.calls) == ["detect power bank", "detect red box", "query", "query"]
    finally:
        m._turns.stop()


def test_detect_twice_at_once_and_a_panel_try_while_the_agent_looks():
    model = Model()
    m = module(model)
    try:
        first, second = together(lambda: m.detect(["mug"]), lambda: m.detect(["tape"]))
        assert answered.unsigned(first)[1].startswith("Detected 1") and answered.unsigned(second)[1].startswith("Detected 1"), (first, second)
        # the panel's try while the agent's detect runs: it waits its turn, says what it waits for, and answers
        model.takes = 0.4
        agent = threading.Thread(target=lambda: m.detect(["mug"]), daemon=True)
        agent.start()
        time.sleep(0.1)
        began = m.try_words(["red box"])
        assert m.tried(began["job"])["step"] == "Waiting: the camera is on 'detect'", m.tried(began["job"])
        tried = wait_job(m, began)
        agent.join(5)
        assert not tried.get("error") and [f["word"] for f in tried["found"]] == ["red box"] and tried["shared"] == {"detector": "project", "segmenter": "none"}, tried
        assert tried["found"][0]["in_camera"] == pytest.approx([-0.2379, -0.175, 0.5], abs=0.01)
        assert model.most_inside == 1 and model.threads == {"camera-one-at-a-time"}
        # the pick skills' scan goes through the same queue
        scanned = m.scan_scene(["mug"])
        assert [thing["name"] for thing in scanned] == ["mug"] and scanned[0]["frame"] == "cam" and scanned[0]["position"][2] == pytest.approx(0.5, abs=0.01), scanned
        assert m.get_detected_objects() == scanned
        status = m.tester_status()
        assert status["camera"] == {"doing": None, "for_s": 0.0, "waiting": []} and status["wait_s"]["detect"] < 120
    finally:
        m._turns.stop()


def test_a_look_that_gets_no_answer_says_so_in_its_time_instead_of_hanging(monkeypatch):
    monkeypatch.setitem(pt.WAIT_S, "detect", 0.6)
    monkeypatch.setitem(pt.WAIT_S, "describe", 0.6)
    monkeypatch.setitem(pt.WAIT_S, "scan", 0.6)
    model = Model()
    m = module(model)
    try:
        model.hang.set()   # the model never comes back
        began = time.time()
        said = m.detect(["mug"])
        assert 0.5 < time.time() - began < 2.0 and said == "No detection: The camera did not answer in 0.6 seconds (it is still on 'detect', for 1 s).".replace("for 1 s", f"for {m._turns.state()['for_s']:.0f} s") or said.startswith("No detection: The camera did not answer in 0.6 seconds"), said
        # whoever asks next is told at once what the camera is on; nobody waits forever
        began = time.time()
        described = m.describe_picture()
        assert time.time() - began < 2.0 and described.startswith("No description: The camera did not answer in 0.6 seconds (it is still on 'detect'"), described
        with pytest.raises(RuntimeError, match="did not answer in 0.6 seconds"):
            m.scan_scene(["mug"])
        # a job stuck for very long: asks are refused at once, with the reason
        monkeypatch.setattr(pt, "STUCK_S", 0.5)
        began = time.time()
        said = m.detect(["mug"])
        assert time.time() - began < 0.3 and "stuck on 'detect'" in said and "restarted" in said, said
        assert "stuck on 'detect'" in m.try_words(["mug"])["error"]
        # when the model comes back after all, the camera works again without a restart
        model.hang.clear()
        time.sleep(0.5)
        monkeypatch.setitem(pt.WAIT_S, "detect", 5.0)
        assert answered.unsigned(m.detect(["mug"]))[1].startswith("Detected 1"), "the camera did not recover"
    finally:
        model.hang.clear()
        m._turns.stop()


def test_the_person_can_make_a_waiting_turn_stop():
    model = Model()
    m = module(model)
    try:
        model.hang.set()
        answers: list = []
        waiting = [threading.Thread(target=lambda: answers.append(m.detect(["mug"])), daemon=True), threading.Thread(target=lambda: answers.append(m.describe_picture()), daemon=True)]
        for t in waiting:
            t.start()
        time.sleep(0.5)
        assert not answers, "they answered before anything happened"
        m.give_up()   # the chat's Stop, or a new message
        for t in waiting:
            t.join(3)
        assert sorted(answers) == ["No description: Stopped by the person before the camera answered.", "No detection: Stopped by the person before the camera answered."], answers
        model.hang.clear()
        time.sleep(0.3)
        assert answered.unsigned(m.detect(["mug"]))[1].startswith("Detected 1"), "after a stop the next look works"
    finally:
        model.hang.clear()
        m._turns.stop()
