"""Does a private zenoh scouting group keep DimOS RPC inside one run? A harmless test.

    ./run.sh scripts/check_isolation.py

Serves one RPC under a name nothing else uses (`tulip_isolation_test/ping`) in three child
processes: one with DimOS's default zenoh settings and this run's ZENOH_DOMAIN, one on this
process's private scouting group, one on another private group. Then calls it from this
process (private group, via tulip_spike.session) and prints who answered. Expected: only the
server on the same group. It never calls an RPC that a real module serves.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SERVER = """
import os, sys, time
from dimos.protocol.rpc.zenohrpc import ZenohRPC
rpc = ZenohRPC(); rpc.start()
rpc.serve_rpc(lambda: os.environ["WHO"], "tulip_isolation_test/ping")
print("serving", os.environ["WHO"], flush=True)
time.sleep(float(sys.argv[1]))
rpc.stop()
"""


CLIENT = """
import time
from dimos.protocol.rpc.zenohrpc import ZenohRPC
rpc = ZenohRPC(); rpc.start(); time.sleep(3.0)
answers = []
for _ in range(5):
    try:
        answers.append(rpc.call_sync("tulip_isolation_test/ping", ([], {}), rpc_timeout=3.0)[0])
    except Exception as error:
        answers.append(f"no answer ({type(error).__name__})")
    time.sleep(0.3)
print("a client with default zenoh settings and its own ZENOH_DOMAIN gets:", answers, flush=True)
rpc.stop()
"""


def main() -> None:
    from tulip_spike import session  # noqa: F401  (private group for this process)

    mine = os.environ["ZENOH_SCOUT_ADDR"]
    base = {k: v for k, v in os.environ.items() if k != "ZENOH_SCOUT_ADDR"}
    servers = {
        "default-group": base,
        "same-private-group": {**base, "ZENOH_SCOUT_ADDR": mine},
        "other-private-group": {**base, "ZENOH_SCOUT_ADDR": "239.255.251.251:39999"},
    }
    children = [
        subprocess.Popen([sys.executable, "-c", SERVER, "40"], env={**env, "WHO": who})
        for who, env in servers.items()
    ]
    print("server pids", [child.pid for child in children], "this process on", mine, "domain", os.environ["ZENOH_DOMAIN"])
    try:
        time.sleep(8.0)
        from dimos.protocol.rpc.zenohrpc import ZenohRPC

        rpc = ZenohRPC()
        rpc.start()
        time.sleep(3.0)
        answers = []
        for _ in range(5):
            try:
                answers.append(rpc.call_sync("tulip_isolation_test/ping", ([], {}), rpc_timeout=3.0)[0])
            except Exception as error:
                answers.append(f"no answer ({type(error).__name__})")
            time.sleep(0.3)
        print("answers:", answers)
        ok = set(answers) == {"same-private-group"}
        print("RESULT:", "isolated: only the server on this run's group answered" if ok else "NOT ISOLATED")
        rpc.stop()
        # What the spike did before: ZENOH_DOMAIN only. It reaches a server in another domain.
        subprocess.run([sys.executable, "-c", CLIENT], env={**base, "ZENOH_DOMAIN": "tulipspike-other"}, timeout=40)
    finally:
        for child in children:
            child.wait(timeout=60)


if __name__ == "__main__":
    main()
