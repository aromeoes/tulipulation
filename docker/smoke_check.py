#!/usr/bin/env python3
"""A short end-to-end check of a running Tulipulation container, through its page.

The story checks (tests/stories) expect the simulation to run in real time. Without a GPU the
cameras are drawn in software and the simulation runs several times slower, so their time limits
fail. This check asks the same questions with no clock: does the page load, does a simulated
project start, do joint states and camera pictures arrive in the page, does holding a key move
the arm (read back from DimOS, not from the page), and does stopping stop everything.

Run it with the checks image, in the app container's network namespace (docs/docker.md):

  docker run --rm --network container:<app container> --shm-size 1g \
      --entrypoint /opt/dimos/.venv/bin/python tulipulation-tests docker/smoke_check.py

Prints one line per step and a JSON summary; exit code 0 when every step passed.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "stories"))
from browser import Browser  # noqa: E402
import conftest as c  # noqa: E402

RESULTS: list[dict] = []


def step(name: str, ok: bool, evidence: str) -> bool:
    RESULTS.append({"step": name, "passed": bool(ok), "evidence": evidence})
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {evidence}", flush=True)
    return bool(ok)


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else c.OUT
    out.mkdir(parents=True, exist_ok=True)
    dimos = c.Dimos()
    step("Desktop answers", c.call("GET", "healthz", timeout=5) is not None, f"GET {c.DESKTOP}/healthz")
    info = c.call("GET", "gateways/dimos/info")
    step("dimos gateway", bool(info.get("installed")), f"DimOS {info.get('version')} at tag {info.get('tag')}, gateway API {info.get('api')}")
    if dimos.active().get("running"):
        dimos.stop()
        time.sleep(3)
    project = c.story_project()
    with Browser.launch() as browser:
        page = browser.open(c.APP, 1500, 950)
        page.wait_js("!!window.tulip", 60, "the app page")
        step("app page served", True, f"{c.APP} loaded, window.tulip present")
        started = time.time()
        c.open_project(page, dimos, project, timeout=600)
        active = dimos.active()
        step("simulated project launches", bool(active.get("running")), f"blueprint {active.get('blueprint')} running after {time.time() - started:.0f} s (run {active.get('runId')})")

        zenoh = page.js("(() => { const z = tulipBus.app.zenoh; return String(z && (z.state || (z.client && z.client.state)) || '') })()")
        names = page.js("Object.keys(tulip.live.joints)")
        before = dimos.joints()
        page.pump(3.0)
        fresh = page.js("performance.now() - tulip.live.jointsAt")
        step("joint states stream to the page", len(names) >= 6 and fresh < 1500, f"{len(names)} joints in the page, last message {fresh:.0f} ms ago (gateway link: {zenoh or 'n/a'})")

        first = page.js("tulip.live.images[0]")
        t0 = time.time()
        try:
            page.wait_js(f"tulip.live.images[0] - {first} >= 5", 90, "five new camera pictures")
            rate = 5 / (time.time() - t0)
            stats = page.js("(() => { const cv = document.getElementById('camcv0'); const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data; let s = 0, s2 = 0, n = 0; for (let i = 0; i < d.length; i += 40) { s += d[i]; s2 += d[i] * d[i]; n++ } return {w: cv.width, h: cv.height, sd: Math.sqrt(s2 / n - (s / n) ** 2)} })()")
            step("camera picture arrives", stats["w"] == 640 and stats["sd"] > 10, f"{stats['w']}x{stats['h']} picture, pixel spread {stats['sd']:.0f}, about {rate:.1f} pictures a second in the page")
        except TimeoutError as error:
            step("camera picture arrives", False, str(error)[:200])
        page.shot(out / "smoke-workbench.png")

        # keyboard jog: hold Q ("up") and read the arm back from DimOS
        hold = dimos.hold()
        if hold.get("estopped") or hold.get("on"):
            dimos.clear_estop()
        page.js("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
        tip0, joints0, sent0 = page.js("tulip.live.tcp"), dimos.joints(), page.js("tulip.jogs || 0")
        page.key_hold("q", 12.0)
        page.pump(4.0)
        tip1, joints1, sent1 = page.js("tulip.live.tcp"), dimos.joints(), page.js("tulip.jogs || 0")
        turned = max(abs(joints1[k] - joints0[k]) for k in joints0)
        rise = (tip1["z"] - tip0["z"]) * 1000
        step("keyboard jog moves the arm", turned > 0.01 and rise > 2.0, f"Q held 12 s: {sent1 - sent0} twists sent, DimOS joints moved up to {turned:.3f} rad, tip rose {rise:.1f} mm")
        page.shot(out / "smoke-after-jog.png")

        # stop, as the page's own "leave the project" does through the gateway
        dimos.stop()
        end = time.time() + 60
        while time.time() < end and dimos.active().get("running"):
            time.sleep(1)
        step("stop works", not dimos.active().get("running"), "POST gateways/dimos/active/stop, then active.running is false")
        del before
    (out / "smoke.json").write_text(json.dumps(RESULTS, indent=1))
    print(json.dumps(RESULTS, indent=1))
    return 0 if all(r["passed"] for r in RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
