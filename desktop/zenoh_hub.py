#!/usr/bin/env python3
"""The Tulipulation bus hub: a zenoh router that joins this app's private bus to its Desktop.

Why: DimOS RPC keys are `dimos/rpc/<Module>/<method>` for every run, and DimOS sessions find
each other by multicast scouting on the loopback. Two DimOS runs on one machine therefore
answer each other's RPCs (a simulation would answer, and send, the RPCs of a real stack).
Tulipulation's DimOS processes (its Desktop's dimos gateway and every blueprint it launches)
scout on a private multicast group instead (ZENOH_SCOUT_ADDR), so no other run sees them.

Desktop's own zenoh session (the zenoh-gateway app pages use) cannot be moved to another
scouting group, so it dials this router (config.yaml `zenoh.connect`), which listens on a
TCP port on the loopback and scouts only on the private group.

  zenoh_hub.py <listen tcp port> <scout group ip:port>
"""

from __future__ import annotations

import json
import signal
import sys
import time

import zenoh


def main() -> int:
    port, scout = sys.argv[1], sys.argv[2]
    config = zenoh.Config()
    config.insert_json5("mode", '"router"')
    config.insert_json5("listen/endpoints", json.dumps([f"tcp/127.0.0.1:{port}"]))
    config.insert_json5("scouting/multicast/enabled", "true")
    config.insert_json5("scouting/multicast/address", json.dumps(scout))
    config.insert_json5("scouting/multicast/interface", '"lo"')
    config.insert_json5("scouting/gossip/enabled", "true")
    session = zenoh.open(config)
    print(f"tulipulation zenoh hub: router on tcp/127.0.0.1:{port}, scouting {scout} (lo), zid {session.zid()}", flush=True)
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    while not stop:
        time.sleep(0.5)
    session.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
