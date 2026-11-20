"""A stand-in Desktop for checks of pages that need no DimOS (the home screen).

    <python> tests/stories/home_stand.py PORT

Serves this repository's own app server (server/, frontend/) on 127.0.0.1:PORT with the data and state folders
given in TULIP_DATA and TULIPULATION_STATE, and answers the dimos gateway's `active` itself: nothing running,
or a project of this app running. Nothing here talks to a real Desktop or to DimOS.

  GET /__stand?running=<project id or empty>&slow_ms=<n>   set what the gateway says and how slow the app's state is
"""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "server"))
os.environ.setdefault("TULIP_DESKTOP", "http://127.0.0.1:1")   # no Desktop: the app's server finds nobody there

import api  # noqa: E402
import main  # noqa: E402

SAYS = {"running": "", "slow_ms": 0}


class Stand(main.Handler):
    def _handle(self) -> None:
        url = urlparse(self.path)
        if url.path == "/__stand":
            for key, values in parse_qs(url.query, keep_blank_values=True).items():
                if key in SAYS:
                    SAYS[key] = int(values[-1] or 0) if key == "slow_ms" else values[-1]
            return self._json(200, SAYS)
        if url.path.startswith("/gateways/dimos/active"):
            if url.path.rstrip("/").endswith("/active") and self.command == "GET":
                if SAYS["running"]:
                    return self._json(200, {"running": True, "runId": "stand-run", "blueprint": api.BLUEPRINT, "pid": 1, "launch": {"phase": "running", "blueprint": api.BLUEPRINT, "output": ""}})
                return self._json(200, {"running": False, "runId": None, "launch": None})
            if url.path.endswith("/modules"):
                return self._json(200, {"modules": []})
            return self._json(404, {"error": "the stand-in has no such gateway route"})
        if url.path.startswith("/gateways/") or url.path.startswith("/apps/"):
            return self._json(404, {"error": "the stand-in is not a Desktop"})
        if url.path == "/api/active" and SAYS["running"]:
            return self._json(200, {"id": SAYS["running"]})
        if SAYS["slow_ms"] and url.path == "/api/state":
            time.sleep(SAYS["slow_ms"] / 1000.0)
        return super()._handle()

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _handle


def serve(port: int) -> None:
    api.configure(data_dir=Path(os.environ["TULIP_DATA"]), desktop_url=os.environ["TULIP_DESKTOP"], dimos_dir=None, dimos_python=None)
    server = ThreadingHTTPServer(("127.0.0.1", port), Stand)
    print(f"stand-in on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    assert os.environ.get("TULIP_DATA") and os.environ.get("TULIPULATION_STATE"), "give the stand-in folders of its own"
    serve(int(sys.argv[1]))
