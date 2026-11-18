"""Write the Desktop home's config.yaml from the container's environment (run by the entrypoint).

  python -I tulip-configure.py <desktop home>

Keeps whatever Desktop or the user put in an existing config.yaml and sets only the keys the
container owns: where Desktop listens, the zenoh hub it dials, the DimOS checkout, the
recordings folder and the WebRTC (ICE) settings of Desktop's zenoh-gateway. Prints nothing
secret: ICE credentials go to the file (mode 0600), never to the log.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

import yaml


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def flag(name: str) -> bool:
    return env(name).lower() in ("1", "true", "yes", "on")


def main() -> int:
    home = Path(sys.argv[1])
    path = home / "config.yaml"
    config: dict = {}
    if path.exists():
        config = yaml.safe_load(path.read_text()) or {}

    port = int(env("TULIP_PORT", "5575"))
    shell_port = int(env("TULIP_SHELL_PORT") or port + 1)

    desktop = config.setdefault("desktop", {})
    # Desktop listens beyond the loopback only with its own password. With TULIP_PASSWORD the
    # entrypoint sets it through Desktop's API, and Desktop itself then writes `host` (and keeps
    # the salted hash in secrets.yaml). Without it Desktop is put back on the loopback here, and
    # the entrypoint's forwarder is the way in.
    if not flag("TULIP_LOGIN"):
        desktop["host"] = "127.0.0.1"
    desktop["port"] = port
    desktop["shell_port"] = shell_port
    desktop["start_on_boot"] = False
    desktop.setdefault("catalog", "builtin")

    zenoh = config.setdefault("zenoh", {})
    zenoh["connect"] = f"tcp/127.0.0.1:{env('TULIP_HUB_PORT', '7477')}"
    zenoh["gossip"] = False

    config.setdefault("dimos", {})["dir"] = env("TULIP_DIMOS_DIR", "/opt/dimos")

    recordings = config.setdefault("recordings", {})
    recordings["dir"] = str(home / "recordings")
    recordings.setdefault("extra_dirs", [])

    gateway = config.setdefault("zenoh_gateway", {})
    gateway["enabled"] = True
    # 0: never hand the pages to another zenoh-gateway that happens to listen in this namespace
    gateway["external_port"] = 0
    servers = env("TULIP_ICE_SERVERS")
    if servers:
        parsed = json.loads(servers)
        if not isinstance(parsed, list):
            raise SystemExit("TULIP_ICE_SERVERS must be a JSON list, e.g. [{\"urls\": [\"stun:stun.cloudflare.com:3478\"]}]")
        gateway["ice_servers"] = parsed
    else:
        gateway["ice_servers"] = []
    gateway["relay_only"] = flag("TULIP_ICE_RELAY_ONLY")
    turn = gateway.setdefault("cloudflare_turn", {})
    turn["key_id"] = env("TULIP_CF_TURN_KEY_ID")
    turn["api_token_file"] = env("TULIP_CF_TURN_TOKEN_FILE")

    ui = config.setdefault("ui", {})
    ui.setdefault("telemetry", False)
    ui.setdefault("sounds", False)

    home.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(config, sort_keys=False))
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    print(f"config: Desktop on port {port} (shell tool {shell_port}), {len(gateway['ice_servers'])} ICE server(s)"
          f"{', Cloudflare TURN' if turn['key_id'] else ''}{', relay only' if gateway['relay_only'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
