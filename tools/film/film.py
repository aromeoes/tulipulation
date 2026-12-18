"""Film capture for the Tulipulation demo: the live page in headless Chromium (GPU through ANGLE/EGL), laid out at
1920x1080 and drawn at 2x, recorded frame by frame on Chrome's virtual clock so every clip is a true 60 fps whatever
the draw speed. Nothing here moves the arm: no Execute, no jog, no Home; the page's own buttons that would are never
pressed.

    rec = Film.launch(); page = rec.open()
    page.until("tulip.ready")
    with page.clip("out/02a") as c:      # frames to out/02a/frames/000000.png ...
        c.hold(2.0)                      # two seconds of the page as it is
        page.js("...")                   # a change between frames
        c.hold(1.0)
    encode("out/02a")                    # ProRes 422 HQ + MP4 + a poster PNG
"""

from __future__ import annotations

import base64
import collections
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

URL = "http://127.0.0.1:5575/apps/tulipulation/"
W, H, SCALE, FPS = 1920, 1080, 2, 60
FLAGS = ["--use-gl=angle", "--use-angle=gl-egl", "--ignore-gpu-blocklist", "--enable-gpu-rasterization",
         "--no-first-run", "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
         "--disable-backgrounding-occluded-windows", "--hide-scrollbars", "--mute-audio"]


#: one animation tick per film frame: while filming, requestAnimationFrame callbacks wait for the recorder's step
#: (Chrome's virtual clock moves timers, performance.now and CSS, but the compositor still ticks in real time)
RAF_SHIM = """(function(){
  var real = window.requestAnimationFrame.bind(window), realCancel = window.cancelAnimationFrame.bind(window);
  var q = new Map(), next = 1e7, filming = false;
  window.requestAnimationFrame = function (cb) { if (!filming) return real(cb); var id = next++; q.set(id, cb); return id; };
  window.cancelAnimationFrame = function (id) { if (q.has(id)) q.delete(id); else realCancel(id); };
  window.__film = {
    on: function () { filming = true; },
    off: function () { filming = false; var cbs = Array.from(q.values()); q.clear(); cbs.forEach(function (cb) { real(cb); }); },
    step: function () { var cbs = Array.from(q.values()); q.clear(); var t = performance.now();
      cbs.forEach(function (cb) { try { cb(t); } catch (e) { console.error(e); } }); return cbs.length; }
  };
})();"""

#: never pressed by a film script: what would move the arm, record, talk to the agent or stop the run
REFUSED = ("execute", "go", "home", "record episode", "send", "restart", "e-stop", "[ open", "] close", "finish episode")


class Page:
    def __init__(self, ws_url: str) -> None:
        self.ws = connect(ws_url, max_size=500_000_000, ping_interval=None)
        self.n = 0
        self.events: collections.deque = collections.deque(maxlen=2000)
        self.console: list[str] = []
        for m in ("Runtime.enable", "Page.enable"):
            self.call(m)

    def _note(self, message: dict) -> None:
        kind = message.get("method")
        if kind == "Runtime.exceptionThrown":
            d = message["params"]["exceptionDetails"]
            self.console.append("EXCEPTION " + str(d.get("exception", {}).get("description") or d.get("text"))[:400])
        elif kind == "Runtime.consoleAPICalled" and message["params"].get("type") in ("error", "warning"):
            self.console.append(" ".join(str(a.get("value", a.get("description", ""))) for a in message["params"].get("args", []))[:400])
        if kind:
            self.events.append(message)

    def call(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        self.n += 1
        ident = self.n
        self.ws.send(json.dumps({"id": ident, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            message = json.loads(self.ws.recv(timeout=timeout))
            if message.get("id") == ident:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})
            self._note(message)
        raise TimeoutError(method)

    def wait_event(self, name: str, timeout: float = 30) -> dict:
        for i, e in enumerate(self.events):
            if e.get("method") == name:
                del self.events[i]
                return e
        end = time.time() + timeout
        while time.time() < end:
            message = json.loads(self.ws.recv(timeout=timeout))
            if message.get("method") == name:
                return message
            self._note(message)
        raise TimeoutError(name)

    def js(self, expression: str, timeout: float = 60):
        r = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True}, timeout)
        if "exceptionDetails" in r:
            raise RuntimeError(f"page: {r['exceptionDetails'].get('exception', {}).get('description') or r['exceptionDetails'].get('text')}")
        return r.get("result", {}).get("value")

    def until(self, expression: str, seconds: float = 60, what: str = "") -> object:
        end = time.time() + seconds
        while time.time() < end:
            v = self.js(f"(function(){{try{{return !!({expression})}}catch(e){{return null}}}})()")
            if v:
                return v
            time.sleep(0.25)
        raise TimeoutError(f"waited {seconds} s for {what or expression}")

    def sleep(self, seconds: float) -> None:
        """Real time passing (only before a clip: inside one, time is the clip's)."""
        end = time.time() + seconds
        while time.time() < end:
            self.js("0")
            time.sleep(0.1)

    def mouse(self, kind: str, x: float, y: float, **extra) -> None:
        self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, **extra})

    def click(self, selector: str) -> None:
        """A real click at the middle of the element, refused on anything that would move the arm or record."""
        said = self.js(f"(function(){{var e=document.querySelector({json.dumps(selector)});if(!e)return null;return (e.textContent||'')+'|'+(e.getAttribute('aria-label')||'')+'|'+e.id}})()")
        if said is None:
            raise LookupError(selector)
        words = said.strip().lower()
        if any(words.split("|")[0].strip() == r or words.startswith(r) for r in REFUSED) or "pl-exec" in words:
            raise PermissionError(f"refused to press {said!r}: it would act on the arm")
        # in view, and the element under the click point must be this one: a click that would land on something else
        # (a panel's Go button under a clipped one) is refused, not made
        hit = self.js(f"""(function(){{var e=document.querySelector({json.dumps(selector)});e.scrollIntoView({{block:'nearest',inline:'nearest'}});
            var b=e.getBoundingClientRect(),x=b.x+b.width/2,y=b.y+b.height/2,u=document.elementFromPoint(x,y);
            return {{x:x,y:y,ok:!!u&&(u===e||e.contains(u)),under:u?(u.tagName+'#'+u.id+' '+(u.textContent||'').trim().slice(0,30)):null}}}})()""")
        if not hit["ok"]:
            raise PermissionError(f"refused to click {selector}: the point is over {hit['under']!r}, not it")
        x, y = hit["x"], hit["y"]
        self.mouse("mouseMoved", x, y)
        self.mouse("mousePressed", x, y, button="left", clickCount=1)
        self.mouse("mouseReleased", x, y, button="left", clickCount=1)

    def rect(self, selector: str) -> dict:
        r = self.js(f"(function(){{var e=document.querySelector({json.dumps(selector)});if(!e)return null;var b=e.getBoundingClientRect();return {{x:b.x,y:b.y,w:b.width,h:b.height}}}})()")
        if not r:
            raise LookupError(selector)
        return r

    def shot(self, path: Path, clip: dict | None = None) -> None:
        params: dict = {"format": "png", "captureBeyondViewport": False}
        if clip:
            params["clip"] = {**clip, "scale": 1}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(self.call("Page.captureScreenshot", params, 120)["data"]))

    def clip(self, out: str | Path, fps: int = FPS) -> "Clip":
        return Clip(self, Path(out), fps)


class Clip:
    """Frames on Chrome's virtual clock: each frame lets exactly 1/fps s of page time pass, then grabs the window."""

    def __init__(self, page: Page, out: Path, fps: int) -> None:
        self.page, self.out, self.fps, self.k = page, out, fps, 0
        self.frames = out / "frames"

    def __enter__(self) -> "Clip":
        if self.frames.exists():
            shutil.rmtree(self.frames)
        self.frames.mkdir(parents=True)
        self.page.call("Emulation.setVirtualTimePolicy", {"policy": "pause"})
        self.page.js("__film.on()")
        return self

    def frame(self) -> None:
        self.page.call("Emulation.setVirtualTimePolicy", {"policy": "advance", "budget": 1000.0 / self.fps})
        self.page.wait_event("Emulation.virtualTimeBudgetExpired", 60)
        self.page.js("__film.step()")
        self.page.shot(self.frames / f"{self.k:06d}.png")
        self.k += 1

    def hold(self, seconds: float, each=None) -> None:
        """`seconds` of page time; `each(i, n)` runs before each frame (a drag step, an orbit step)."""
        n = round(seconds * self.fps)
        for i in range(n):
            if each:
                each(i, n)
            self.frame()

    def __exit__(self, *_exc) -> None:
        self.page.js("__film.off()")
        self.page.call("Emulation.setVirtualTimePolicy", {"policy": "advance"})   # real time again


def encode(out: str | Path, fps: int = FPS) -> dict:
    """ProRes 422 HQ (for the edit), an MP4 (for previews) and the first frame as a PNG poster."""
    out = Path(out)
    frames = out / "frames" / "%06d.png"
    name = out.name
    prores, mp4 = out / f"{name}.mov", out / f"{name}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(frames), "-c:v", "prores_ks",
                    "-profile:v", "3", "-pix_fmt", "yuv422p10le", "-vendor", "apl0", str(prores)], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(frames), "-c:v", "libx264",
                    "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)], check=True)
    first = sorted((out / "frames").glob("*.png"))
    if first:
        shutil.copy(first[len(first) // 2], out / f"{name}-poster.png")
    return {"prores": str(prores), "mp4": str(mp4), "frames": len(first)}


class Film:
    def __init__(self, process: subprocess.Popen, profile: str, port: int) -> None:
        self.process, self.profile, self.port = process, profile, port

    @classmethod
    def launch(cls, port: int = 9433) -> "Film":
        profile = tempfile.mkdtemp(prefix="film-chromium-")
        process = subprocess.Popen([shutil.which("chromium"), "--headless=new", f"--remote-debugging-port={port}", *FLAGS,
                                    f"--user-data-dir={profile}", f"--window-size={W},{H}", "about:blank"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1)
                return cls(process, profile, port)
            except OSError:
                time.sleep(0.2)
        process.kill()
        raise RuntimeError("chromium did not start")

    def open(self, url: str = URL) -> Page:
        target = next(t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json")) if t["type"] == "page")
        page = Page(target["webSocketDebuggerUrl"])
        page.call("Emulation.setDeviceMetricsOverride", {"width": W, "height": H, "deviceScaleFactor": SCALE, "mobile": False})
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": RAF_SHIM})
        page.call("Page.navigate", {"url": url})
        return page

    def close(self) -> None:
        self.process.terminate()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
        shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self) -> "Film":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
