#!/usr/bin/env python3
"""Talk to the Tulipulation Desktop's gateways from a shell (development helper).

  tools/gw.py status                 what runs, launch phase, tail of the launch output
  tools/gw.py launch [json-config]   launch tulipulation.project through the Launcher and wait
  tools/gw.py wait [seconds]         wait until the blueprint runs (or the launch fails)
  tools/gw.py stop                   stop the running blueprint
  tools/gw.py modules                ids and classes of the running modules
  tools/gw.py rpc <module> <rpc> [json body {"args": [...], "kwargs": {...}}]
  tools/gw.py app-restart            restart the app's server (after editing server/)
  tools/gw.py get <path>             GET under the Desktop root, e.g. gateways/dimos/active/streams

launch, stop, rpc and app-restart act only when no project runs or the running one was launched with this
shell's token (TULIP_CHECKS_TOKEN, any word you choose; export the same one for the checks that follow). A run
launched from the page has no token: it is a person's and is left alone, whatever its kind.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("TULIP_DESKTOP", "http://127.0.0.1:5575")


def call(method: str, path: str, body=None, timeout: float = 120):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        f"{BASE}/{path.lstrip('/')}", data=data, method=method,
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode()
    except urllib.error.HTTPError as error:
        text = error.read().decode()
        return {"_status": error.code, "_body": text}
    try:
        return json.loads(text)
    except ValueError:
        return text


TOKEN = os.environ.get("TULIP_CHECKS_TOKEN") or ""


def someone_elses() -> str | None:
    """Why the run that is up is not this shell's, or None (nothing runs, or it carries this shell's token)."""
    try:
        said = call("GET", "apps/tulipulation/api/run")
        if not isinstance(said, dict) or "running" not in said:
            raise ValueError
    except Exception:
        state = call("GET", "gateways/dimos/active")
        up = isinstance(state, dict) and (state.get("running") or (state.get("launch") or {}).get("phase") == "starting")
        return "a project is up and the app's server does not say whose it is" if up else None
    if TOKEN and said.get("taken_from") == TOKEN and 0 <= time.time() - float(said.get("taken_at") or 0.0) < 600.0:
        return "a person took over this shell's run a moment ago: the bench is theirs"
    if not (said.get("running") or said.get("starting")):
        return None
    if TOKEN and said.get("launched_by") == TOKEN:
        return None
    return f"run {said.get('run_id') or '(starting)'} was not launched with this shell's token" + ("" if TOKEN else " (TULIP_CHECKS_TOKEN is not set)")


def refused() -> bool:
    found = someone_elses()
    if found:
        print(f"refused: the app is in use by someone else: {found}. Nothing was started, stopped or changed.")
    return bool(found)


def clean(output: str) -> str:
    """Launch output without download progress lines."""
    lines = [line for line in output.replace("\r", "\n").split("\n") if "Downloading" not in line and "\x1b[K" not in line]
    return "\n".join(line[:300] for line in lines)


def active():
    return call("GET", "gateways/dimos/active")


def wait_running(seconds: float = 240) -> bool:
    end = time.time() + seconds
    last = ""
    while time.time() < end:
        state = active()
        launch = state.get("launch") or {}
        phase = launch.get("phase")
        if phase != last:
            print(f"[{time.strftime('%H:%M:%S')}] phase {phase} running {state.get('running')}", flush=True)
            last = phase
        if state.get("running") and phase in ("running", None):
            return True
        if phase in ("failed", "stopped", "exited") or launch.get("error"):
            print("launch error:", launch.get("error"))
            print(clean(launch.get("output") or "")[-3000:])
            return False
        time.sleep(1.5)
    print("timed out")
    return False


def main() -> int:
    cmd, args = (sys.argv[1] if len(sys.argv) > 1 else "status"), sys.argv[2:]
    if cmd == "status":
        state = active()
        launch = state.pop("launch", None) or {}
        print(json.dumps(state)[:600])
        print("phase", launch.get("phase"), "error", launch.get("error"))
        print(clean(launch.get("output") or "")[-int(args[0]) if args else -2000:])
    elif cmd == "launch":
        if refused():
            return 3
        if not TOKEN:
            print("refused: set TULIP_CHECKS_TOKEN (any word) so that the run is known as yours afterwards.")
            return 3
        real = [m["class"] for m in call("GET", "gateways/dimos/active/modules").get("modules", []) if m.get("class") in ("B601DMConnection", "OpenYamConnection")]
        if real:
            print(f"refused: the running project is connected to a real arm ({real[0]}).")
            return 3
        config = json.loads(args[0]) if args else {"global": {"viewer": "none", "simulation": "mujoco", "zenoh_connect": ""}}   # zenoh_connect: the run stays on the private bus (server/api.py PRIVATE_BUS)
        call("POST", "apps/tulipulation/api/run", {"launched_by": TOKEN})   # the run that starts now is this shell's
        print(json.dumps(call("POST", "apps/@launcher/launch", {"blueprint": "tulipulation.project", "config": config}))[:400])
        return 0 if wait_running() else 1
    elif cmd == "wait":
        return 0 if wait_running(float(args[0]) if args else 240) else 1
    elif cmd == "stop":
        if refused():
            return 3
        # never from here when a real arm is connected: stopping switches its motors off and the arm drops
        real = [m["class"] for m in call("GET", "gateways/dimos/active/modules").get("modules", []) if m.get("class") in ("B601DMConnection", "OpenYamConnection")]
        if real:
            print(f"refused: the running project is connected to a real arm ({real[0]}). Stop it from the page, at the arm.")
            return 3
        print(call("POST", "gateways/dimos/active/stop", {}))
    elif cmd == "modules":
        for module in call("GET", "gateways/dimos/active/modules").get("modules", []):
            print(module.get("id"), module.get("class"), [r.get("name") for r in module.get("rpcs", [])][:40])
    elif cmd == "rpc":
        if refused():
            return 3
        body = json.loads(args[2]) if len(args) > 2 else {}
        print(json.dumps(call("POST", f"gateways/dimos/active/modules/{args[0]}/rpcs/{args[1]}", body))[:6000])
    elif cmd == "app-restart":  # the app's server runs the working tree: restart it after a server change
        if refused():
            return 3
        print(call("POST", "gateways/desktop/management/apps/tulipulation/stop", {}), call("POST", "gateways/desktop/management/apps/tulipulation/start", {}))
    elif cmd == "get":
        out = call("GET", args[0])
        print(out if isinstance(out, str) else json.dumps(out)[: int(args[1]) if len(args) > 1 else 6000])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
