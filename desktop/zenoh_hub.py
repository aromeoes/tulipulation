#!/usr/bin/env python3
"""The Tulipulation bus hub: relays topics between this app's private DimOS bus and its Desktop.

Why: DimOS RPC keys are `dimos/rpc/<Module>/<method>` for every run, and DimOS sessions find
each other by multicast scouting on the loopback. Two DimOS runs on one machine therefore
answer each other's RPCs (a simulation would answer, and send, the RPCs of a real stack).
Tulipulation's DimOS processes (its Desktop's dimos gateway and every blueprint it launches)
scout on a private multicast group instead (ZENOH_SCOUT_ADDR), so no other run sees them.

Desktop's own zenoh session (the zenoh-gateway its app pages use) cannot be moved to another
scouting group. So this process holds two sessions that are not linked to each other:

  inside:  a peer on the private scouting group, with direct links to the DimOS processes
  outside: a router on a loopback TCP port that only Desktop dials (config.yaml `zenoh.connect`)

and copies publications between them: the app's zenoh domains (dimos-domains/tulipulation-*)
both ways, and the dimos gateway's events (<namespace>/dimos/**) toward Desktop. Queries are
never copied, so no RPC crosses: nothing outside the private group can call a module.

  zenoh_hub.py <listen tcp port> <scout group ip:port> [zenoh namespace]
"""

from __future__ import annotations

import json
import signal
import sys
import time

import zenoh

#: Topic types that are not copied toward Desktop: large, and no page shows them.
SKIP_OUT = ("/sensor_msgs.PointCloud2",)
SKIP_TOPICS = ("/depth_image/", "/imu/", "/odom/")
DOMAINS = "dimos-domains/tulipulation-$*/**"


def main() -> int:
    port, scout = sys.argv[1], sys.argv[2]
    namespace = sys.argv[3] if len(sys.argv) > 3 else ""

    inside_config = zenoh.Config()
    inside_config.insert_json5("mode", '"peer"')
    inside_config.insert_json5("scouting/multicast/enabled", "true")
    inside_config.insert_json5("scouting/multicast/address", json.dumps(scout))
    inside_config.insert_json5("scouting/multicast/interface", '"lo"')
    inside_config.insert_json5("scouting/gossip/enabled", "false")
    inside_config.insert_json5("listen/endpoints", json.dumps(["tcp/127.0.0.1:0"]))
    inside = zenoh.open(inside_config)

    outside_config = zenoh.Config()
    outside_config.insert_json5("mode", '"router"')
    outside_config.insert_json5("listen/endpoints", json.dumps([f"tcp/127.0.0.1:{port}"]))
    outside_config.insert_json5("scouting/multicast/enabled", "false")
    outside_config.insert_json5("scouting/gossip/enabled", "false")
    outside = zenoh.open(outside_config)

    counts = {"out": 0, "in": 0}
    remote = zenoh.Locality.REMOTE  # never copy what this process itself published

    def to_desktop(sample: zenoh.Sample) -> None:
        key = str(sample.key_expr)
        if key.endswith(SKIP_OUT) or any(topic in key for topic in SKIP_TOPICS):
            return
        outside.put(key, sample.payload, encoding=sample.encoding, attachment=sample.attachment, congestion_control=zenoh.CongestionControl.DROP)
        counts["out"] += 1

    def to_dimos(sample: zenoh.Sample) -> None:
        inside.put(str(sample.key_expr), sample.payload, encoding=sample.encoding, attachment=sample.attachment)
        counts["in"] += 1

    keep = [
        inside.declare_subscriber(DOMAINS, to_desktop, allowed_origin=remote),
        outside.declare_subscriber(DOMAINS, to_dimos, allowed_origin=remote),
    ]
    if namespace:
        keep.append(inside.declare_subscriber(f"{namespace}/dimos/**", to_desktop, allowed_origin=remote))
    print(f"tulipulation zenoh hub: Desktop side tcp/127.0.0.1:{port}, DimOS side scouting {scout} (lo)", flush=True)
    stop: list[int] = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    last = time.time()
    while not stop:
        time.sleep(0.5)
        if time.time() - last > 300:
            last = time.time()
            print(f"copied {counts['out']} toward Desktop, {counts['in']} toward DimOS", flush=True)
    for subscriber in keep:
        subscriber.undeclare()
    inside.close()
    outside.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
