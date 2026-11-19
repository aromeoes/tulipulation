#!/usr/bin/env python3
"""Tulipulation's app server (what Desktop starts as `dimos-app-server`).

Standard library only. Reads DIMOS_APP (Desktop's one JSON variable), serves the page from
frontend/ and the app's own API under api/ on the unix socket Desktop gives it. Without
DIMOS_APP (development) it serves on 127.0.0.1:$TULIP_PORT with a data folder beside the repo.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import socket
import socketserver
import sys
import traceback
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import api  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
FRONTEND = Path(os.environ.get("TULIP_FRONTEND") or REPO / "frontend")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "tulipulation"

    def log_message(self, *args) -> None:  # quiet: Desktop keeps the output in a small buffer
        pass

    def address_string(self) -> str:  # a unix socket has no client address
        return "desktop"

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, value) -> None:
        self._send(status, json.dumps(value).encode(), "application/json")

    def _static(self, path: str) -> None:
        relative = unquote(path).lstrip("/") or "index.html"
        target = (FRONTEND / relative).resolve()
        if FRONTEND.resolve() not in target.parents and target != FRONTEND.resolve():
            return self._json(404, {"error": "not found"})
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file() or any(part.startswith(".") for part in Path(relative).parts):
            return self._json(404, {"error": f"no file {relative}"})
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self._send(200, target.read_bytes(), kind)

    def _handle(self) -> None:
        url = urlparse(self.path)
        path = url.path
        if not path.startswith("/api/"):
            if self.command in ("GET", "HEAD"):
                return self._static(path)
            return self._json(405, {"error": "method not allowed"})
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            return self._json(400, {"error": "the body is not JSON"})
        query = {key: values[-1] for key, values in parse_qs(url.query).items()}
        try:
            result = api.route(self.command, path[len("/api/"):].strip("/"), query, body)
        except api.ApiError as error:
            return self._json(error.status, {"error": error.message})
        except Exception as error:  # a bug: say so, keep serving
            traceback.print_exc()
            return self._json(500, {"error": f"{type(error).__name__}: {error}"})
        if isinstance(result, api.Raw):
            return self._send(200, result.body, result.content_type)
        self._json(200, result)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _handle


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 64


def main() -> int:
    raw = os.environ.get("DIMOS_APP")
    if raw:
        app = json.loads(raw)  # never printed: it holds the app's secrets
        api.configure(
            data_dir=Path(app["dataDir"]),
            desktop_url=app.get("desktopUrl") or "",
            dimos_dir=app.get("dimosDir"),
            dimos_python=app.get("dimosPython") or app.get("python"),
        )
        path = app["socket"]
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        server = UnixServer(path, Handler)
        print(f"tulipulation: serving on the Desktop socket, data in {app['dataDir']}", flush=True)
    else:
        port = int(os.environ.get("TULIP_PORT") or 5585)
        api.configure(
            data_dir=Path(os.environ.get("TULIP_DATA") or REPO / ".state" / "data"),
            desktop_url=os.environ.get("TULIP_DESKTOP") or "http://127.0.0.1:5575",
            dimos_dir=os.environ.get("TULIP_DIMOS_DIR"),
            dimos_python=os.environ.get("TULIP_DIMOS_PYTHON"),
        )
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        print(f"tulipulation: development server on http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
