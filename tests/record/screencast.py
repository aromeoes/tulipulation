"""Record the app's page while the story checks drive it: one video per story id.

A second DevTools connection to the same page runs Page.startScreencast and keeps the frames
(at most ten a second) with the time they arrived and the story ids that were current. The
checks say which story is on screen with `story("P1")` (tests/stories/conftest.py) and cut
dead waiting with `pause()` / `resume()`. `encode()` then writes <id>.mp4 per story: real
time (each frame is held for as long as it was on screen; a still screen is held for at
most HOLD seconds), 10 frames a second, 1280 wide, H.264, with a caption.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import re
import subprocess
import threading
import time
import urllib.request

from websockets.sync.client import connect

FONT = "/usr/share/fonts/liberation/LiberationSans-Bold.ttf"
HOLD = 2.5  # a screen that does not change is shown for at most this long
MIN_SECONDS = 5.0  # a story that is one still screen is still shown this long
STORIES_HTML = Path("/home/tule/dimos/dim-playground/stories/user-stories.html")


def titles() -> dict[str, str]:
    """Story id -> its one-line title, from the stories page."""
    text = STORIES_HTML.read_text()
    out = {}
    for ident, title in re.findall(r"\['([A-Z]\d)',\s*'((?:[^'\\]|\\.)*)'", text):
        out[ident] = title.replace("\\'", "'")
    # a story whose text is not on the page yet
    out.setdefault("A8", "A new simulated project sees at once, without calibrating.")
    return out


class Screencast:
    def __init__(self, port: int, folder: Path) -> None:
        self.folder = Path(folder)
        (self.folder / "frames").mkdir(parents=True, exist_ok=True)
        self.index_file = self.folder / "frames.jsonl"
        self.port = port
        self.current: tuple[str, ...] = ()
        self.paused = False
        self.keep_still: set[str] = set()   # stories whose still screens are not shortened
        self.count = 0
        self._last = 0.0
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def story(self, *ids: str) -> None:
        with self._lock:
            self.current = tuple(ids)
            self._note("story")

    def pause(self) -> None:
        with self._lock:
            self.paused = True
            self._note("pause")

    def resume(self) -> None:
        with self._lock:
            self.paused = False
            self._note("resume")

    def _note(self, kind: str) -> None:
        with self.index_file.open("a") as handle:
            handle.write(json.dumps({"t": time.time(), "kind": kind, "ids": list(self.current)}) + "\n")

    def _run(self) -> None:
        pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json"))
        target = next(p for p in pages if p["type"] == "page")
        ws = connect(target["webSocketDebuggerUrl"], max_size=50_000_000, ping_interval=None)
        ws.send(json.dumps({"id": 1, "method": "Page.enable"}))
        ws.send(json.dumps({"id": 2, "method": "Page.startScreencast", "params": {"format": "jpeg", "quality": 70, "maxWidth": 1440, "maxHeight": 900, "everyNthFrame": 1}}))
        ident = 10
        while not self._stop.is_set():
            try:
                message = json.loads(ws.recv(timeout=0.5))
            except TimeoutError:
                continue
            except Exception:
                break
            if message.get("method") != "Page.screencastFrame":
                continue
            params = message["params"]
            ident += 1
            ws.send(json.dumps({"id": ident, "method": "Page.screencastFrameAck", "params": {"sessionId": params["sessionId"]}}))
            now = time.time()
            with self._lock:
                if self.paused or not self.current or now - self._last < 0.095:
                    continue
                self._last = now
                self.count += 1
                name = f"{self.count:07d}.jpg"
                (self.folder / "frames" / name).write_bytes(base64.b64decode(params["data"]))
                with self.index_file.open("a") as handle:
                    handle.write(json.dumps({"t": now, "kind": "frame", "file": name, "ids": list(self.current)}) + "\n")
        try:
            ws.close()
        except Exception:
            pass

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)


def segments(folder: Path) -> dict[str, list[tuple[str, float]]]:
    """Per story id: its frames in order, each with how long it was on screen (seconds)."""
    import hashlib

    events = [json.loads(line) for line in (Path(folder) / "frames.jsonl").read_text().splitlines()]
    out: dict[str, list[tuple[str, float]]] = {}
    last: dict[str, tuple[str, float, str]] = {}   # id -> (file, time shown, hash)
    still: dict[str, float] = {}

    def close(ident: str, until: float) -> None:
        if ident in last:
            file, since, _ = last.pop(ident)
            out.setdefault(ident, []).append((file, max(0.1, min(until - since, HOLD))))

    for event in events:
        if event["kind"] in ("pause", "story"):
            for ident in list(last):
                close(ident, event["t"])
            continue
        if event["kind"] != "frame":
            continue
        digest = hashlib.md5((Path(folder) / "frames" / event["file"]).read_bytes()).hexdigest()
        for ident in event["ids"]:
            if ident in last and last[ident][2] == digest:
                continue   # the same picture: keep showing the one that is up
            close(ident, event["t"])
            last[ident] = (event["file"], event["t"], digest)
    for ident in list(last):
        close(ident, last[ident][1] + 1.0)
    return out


def encode(folder: Path, out_dir: Path, only: set[str] | None = None, crf: int = 30) -> dict[str, dict]:
    """Write <id>.mp4 for every recorded story; returns {id: {"seconds", "bytes", "path"}}."""
    names = titles()
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    for ident, frames in sorted(segments(folder).items()):
        if only and ident not in only:
            continue
        if not frames:
            continue
        short = MIN_SECONDS - sum(seconds for _, seconds in frames)
        if short > 0:
            frames = [*frames[:-1], (frames[-1][0], frames[-1][1] + short)]
        listing = Path(folder) / f"{ident}.txt"
        lines = []
        for file, seconds in frames:
            lines += [f"file '{Path(folder) / 'frames' / file}'", f"duration {seconds:.3f}"]
        lines.append(f"file '{Path(folder) / 'frames' / frames[-1][0]}'")
        listing.write_text("\n".join(lines) + "\n")
        caption = f"{ident}  {names.get(ident, '')}".replace("\\", "").replace(":", "\\:").replace("'", "’").replace("%", "\\%").replace(",", "\\,")
        target = out_dir / f"{ident}.mp4"
        chosen = crf
        while True:
            draw = f"fps=10,scale=1280:-2:flags=lanczos:out_range=tv,format=yuv420p,drawtext=fontfile={FONT}:text='{caption}':x=14:y=h-th-14:fontsize=17:fontcolor=white:box=1:boxcolor=0x1A1A1Acc:boxborderw=7"
            done = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-vf", draw, "-an", "-c:v", "libx264", "-preset", "slow", "-crf", str(chosen), "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)], capture_output=True, text=True)
            if done.returncode != 0:
                raise RuntimeError(f"ffmpeg failed for {ident}: {done.stderr[-600:]}")
            size = target.stat().st_size
            if size <= 1_500_000 or chosen >= 40:
                break
            chosen += 3
        seconds = sum(s for _, s in frames)
        result[ident] = {"seconds": round(seconds, 1), "bytes": size, "path": str(target), "crf": chosen}
    return result
