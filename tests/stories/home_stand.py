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

SAYS = {"running": "", "slow_ms": 0, "mode": "sim", "since_s": 754}
#: Every request that would start, stop or change something on a real Desktop, as it arrived (GET /__stand/acts).
ACTS: list[dict] = []
#: A running project's modules as the gateway lists them, and what their RPCs answer: set by the check
#: (POST /__stand/modules [...], POST /__stand/rpc {"module", "name", "result" | "results": [...]}).
MODULES: list[dict] = []
RPCS: dict[tuple[str, str], list] = {}
CALLS: list[dict] = []


class Stand(main.Handler):
    def _handle(self) -> None:
        url = urlparse(self.path)
        if url.path == "/__stand":
            for key, values in parse_qs(url.query, keep_blank_values=True).items():
                if key in SAYS:
                    SAYS[key] = int(values[-1] or 0) if key in ("slow_ms", "since_s") else values[-1]
            return self._json(200, SAYS)
        if self.command != "GET" and (url.path.startswith("/apps/@launcher/") or url.path == "/gateways/dimos/active/stop" or url.path.endswith("/activate")):
            ACTS.append({"method": self.command, "path": url.path})
            if url.path == "/gateways/dimos/active/stop" or url.path.startswith("/apps/@launcher/"):
                # the request's body is read before answering: left on the connection it becomes the start of the
                # browser's next request on it ("{}GET /": the page that is loaded next gets a 501 and stays empty)
                self.rfile.read(int(self.headers.get("content-length") or 0))
            if url.path == "/gateways/dimos/active/stop":
                SAYS["running"] = ""
                return self._json(200, {"output": "stopped (stand-in)"})
            if url.path.startswith("/apps/@launcher/"):
                return self._json(200, {"phase": "starting"})
        if url.path.startswith("/__stand/"):
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length)) if length else {}
            if url.path == "/__stand/modules":
                MODULES[:] = body
            elif url.path == "/__stand/rpc":
                RPCS[(body["module"], body["name"])] = list(body["results"]) if "results" in body else [body.get("result")]
            elif url.path == "/__stand/calls":
                return self._json(200, CALLS)
            elif url.path == "/__stand/acts":
                acts = list(ACTS)
                if body.get("clear"):
                    ACTS.clear()
                return self._json(200, acts)
            return self._json(200, {"ok": True})
        if "/rpcs/" in url.path and url.path.startswith("/gateways/dimos/active/modules/"):
            module, _, name = url.path[len("/gateways/dimos/active/modules/"):].partition("/rpcs/")
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length)) if length else {}
            CALLS.append({"module": module, "name": name, **body})
            answers = RPCS.get((module, name))
            if answers is None:
                return self._json(200, {"ok": False, "error": f"the stand-in has no answer for {module}.{name}"})
            return self._json(200, {"ok": True, "result": answers.pop(0) if len(answers) > 1 else answers[0]})
        if url.path.startswith("/gateways/dimos/active"):
            if url.path.rstrip("/").endswith("/active") and self.command == "GET":
                if SAYS["running"]:
                    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - SAYS["since_s"]))
                    return self._json(200, {"running": True, "runId": "stand-run", "blueprint": api.BLUEPRINT, "pid": 1, "startedAt": since, "launch": {"phase": "running", "blueprint": api.BLUEPRINT, "output": "", "startedAt": since}})
                return self._json(200, {"running": False, "runId": None, "launch": None})
            if url.path.endswith("/modules"):
                return self._json(200, {"modules": MODULES})
            return self._json(404, {"error": "the stand-in has no such gateway route"})
        if url.path.startswith("/gateways/") or url.path.startswith("/apps/"):
            return self._json(404, {"error": "the stand-in is not a Desktop"})
        if url.path == "/api/run" and self.command == "GET":
            # whose run it is: the server's own rule (owner.py) on the stand-in's run, with the server's own note
            if SAYS["running"]:
                since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - SAYS["since_s"]))
                active = {"running": True, "runId": "stand-run", "blueprint": api.BLUEPRINT, "startedAt": since, "launch": {"phase": "running", "blueprint": api.BLUEPRINT, "startedAt": since}}
            else:
                active = {"running": False, "runId": None, "launch": None}
            with api._lock:
                before = api._owner_note()
                said, record = api.owner.describe(active, before, api.BLUEPRINT)
                if record is not None and record != before:
                    api._write_owner(record)
            return self._json(200, said)
        if url.path == "/api/active" and SAYS["running"]:
            real = {"real": {"connection": "b601_dm", "can_port": "/dev/ttyACM0"}, "camera": {"connection": "mock", "can_port": None, "camera_only": True, "camera": "oak"}}.get(SAYS["mode"])
            return self._json(200, {"id": SAYS["running"], **({"real": real} if real else {})})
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
