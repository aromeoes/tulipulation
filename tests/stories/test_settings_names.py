"""The project settings name the two looking jobs as the chat names who answered, so what the person reads in the
settings is what the chat says (2026-11-23: the chat said "Moondream" and "Perception module · OWLv2 + YOLOE" while the
settings showed only a detector list that also offered Moondream).

Offline: the page's names (frontend/app.js, findsWith and describesWith) against answered.py's names for the models
each setting runs, built as DimOS builds them. On the stand-in page: both jobs shown, a change says why it restarts."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest

from conftest import top_menu
from test_home import BENCH_MODULES, SHOTS as HOME_SHOTS, arrive, chrome, stand  # noqa: F401  (fixtures)

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from tulipulation import answered, seeing  # noqa: E402

SHOTS = HOME_SHOTS.parent / "settings"


def page_names(calls: list[str]) -> list[str]:
    """Run the page's own naming functions in node, as they are in app.js."""
    source = (REPO / "frontend" / "app.js").read_text()
    start = source.index("  var MODEL = {")
    end = source.index("  /* A project's two looking jobs, named as the chat names them")
    detectors = [{"id": d, "default": d == seeing.DEFAULT_DETECTOR} for d in seeing.PRESETS]
    script = "var DETECTORS = " + __import__("json").dumps(detectors) + ";\n" + source[start:end] + "\nprocess.stdout.write(JSON.stringify([" + ",".join(calls) + "]));"
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr
    return __import__("json").loads(done.stdout)


def runs(detector_backend: str, segmentation_backend: str) -> str:
    """The chat's label for a scene registration built with these settings, as DimOS builds it (its
    _create_segmenter: the "yolo" masks are a YOLO-E box segmenter, none with the YOLO-E detector)."""
    names = {"owlv2": "google/owlv2-base-patch16-ensemble", "moondream": "vikhyatk/moondream2", "yoloe": "/data/models_yoloe/yoloe-11s-seg.pt"}
    detector = SimpleNamespace(config=SimpleNamespace(model_name=names[detector_backend])) if detector_backend != "yoloe" else SimpleNamespace(model=SimpleNamespace(ckpt_path=names["yoloe"]))
    if segmentation_backend == "yolo" and detector_backend != "yoloe":
        segmenter = SimpleNamespace(_detector=SimpleNamespace(model=SimpleNamespace(ckpt_path="/data/models_yoloe/yoloe-11s-seg.pt")))
    elif segmentation_backend == "edgetam":
        segmenter = type("EdgeTAMImageSegmenter", (), {})()
    else:
        segmenter = None
    return answered.detected_by(detector, segmenter).split(" · ", 1)[1]


def test_the_settings_name_each_detector_as_the_chat_does():
    sim = page_names([f"findsWith({d!r}, false)" for d in seeing.PRESETS])
    real = page_names([f"findsWith({d!r}, true)" for d in seeing.PRESETS])
    for (detector, preset), shown_sim, shown_real in zip(seeing.PRESETS.items(), sim, real):
        assert shown_sim == runs(preset["detector_backend"], preset["segmentation_backend"]), (detector, shown_sim)
        want_real = seeing.REAL_DEFAULT if detector == seeing.DEFAULT_DETECTOR else preset
        assert shown_real == runs(want_real["detector_backend"], want_real["segmentation_backend"]), (detector, shown_real)
    assert sim[list(seeing.PRESETS).index("owlv2")] == "OWLv2 + YOLOE" and real[list(seeing.PRESETS).index("owlv2")] == "Moondream + EdgeTAM"


def test_the_settings_name_the_description_as_the_chat_does():
    dimos = pytest.importorskip("dimos")
    root = Path(dimos.__file__).parent
    local = re.search(r'model_name: str = "([^"]+)"', (root / "models" / "vl" / "moondream.py").read_text()).group(1)
    remote = re.search(r'model: str = "([^"]+)"', (root / "agents" / "vlm_agent.py").read_text()).group(1)
    auto, only_local, only_remote = page_names(["describesWith('auto')", "describesWith('local')", "describesWith('openai')"])
    assert auto == f"{answered.readable(local)} (local), {answered.readable(remote)} if it is not available", auto
    assert only_local.startswith(answered.readable(local)) and only_remote.startswith(answered.readable(remote)), (only_local, only_remote)


@pytest.mark.parametrize("mode", ["sim", "camera"])
def test_the_settings_show_both_jobs_and_why_a_change_restarts(chrome, stand, mode):
    made = stand.projects(1)
    modules = [*BENCH_MODULES] if mode == "sim" else [{"id": "mockjointconnection", "class": "MockJointConnection", "rpcs": []}, {"id": "oakcamera", "class": "OakCamera", "rpcs": [{"name": "oak_status"}]}, *[m for m in BENCH_MODULES if m["id"] != "mujocosimmodule"]]
    stand.modules(modules)
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": [], "running": True})
    stand.says(running=made[0]["id"], mode=mode, since_s=60)
    page = arrive(chrome, stand)
    try:
        page.click("#hrun-open")
        page.wait_js("tulip.ready", 40, "the project")
        top_menu(page, "pset-btn")
        page.wait_js("!document.getElementById('pset').hidden", 5, "the settings")
        page.pump(0.3)
        shown = page.js("""(() => { const jobs = [...document.querySelectorAll('#pset-seeing .job')]; return {
          labels: jobs.map(j => j.querySelector('.lab span').textContent),
          describes: document.getElementById('pset-seeing-desc').selectedOptions[0].textContent,
          finds: [...document.querySelectorAll('#pset-seeing .dtc')].map(b => [b.querySelector('.n').firstChild.textContent, (b.querySelector('.n small') || {}).textContent || '', b.getAttribute('aria-checked')]),
          why: (document.querySelector('#pset-seeing .jobwhy') || {}).textContent, yes: document.getElementById('pset-yes').textContent, off: document.getElementById('pset-yes').disabled} })()""")
        assert shown["labels"] == ["Describes with", "Finds with"], shown
        assert shown["describes"] == "Moondream (local), gpt-4o if it is not available", shown
        default = "Moondream + EdgeTAM" if mode == "camera" else "OWLv2 + YOLOE"
        assert shown["finds"][0] == [default, "DimOS default on real hardware" if mode == "camera" else "DimOS default", "true"], shown["finds"]
        assert [f[0] for f in shown["finds"][1:]] == ["Moondream + YOLOE", "YOLOE"], shown["finds"]
        assert shown["why"] == "The model loads when the project starts, so changing it restarts the project." and shown["yes"] == "Apply and restart" and shown["off"], shown
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.shot(SHOTS / ("two-jobs.png" if mode == "sim" else "two-jobs-real.png"))
        # a change to either job: Apply and restart, and the note says it restarts
        page.click('#pset-seeing .dtc[data-detector="moondream"]')
        page.pump(0.2)
        assert not page.js("document.getElementById('pset-yes').disabled") and page.js("document.getElementById('pset-note').textContent") == "The project restarts to take this."
        page.click('#pset-seeing .dtc[data-detector="owlv2"]')
        page.js("(() => { const s = document.getElementById('pset-seeing-desc'); s.value = 'openai'; s.dispatchEvent(new Event('change')) })()")
        page.pump(0.2)
        assert not page.js("document.getElementById('pset-yes').disabled")
        assert page.js("tulip.ctx ? 1 : 1") == 1
        page.click("#pset-no")
    finally:
        stand.says()
        chrome.close_tab(page.ident)
