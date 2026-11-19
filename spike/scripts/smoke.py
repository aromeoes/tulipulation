"""Smoke test: the blueprint starts, the camera publishes, the objects are where they should be.

    python scripts/smoke.py
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)

from tulip_spike.blueprint import b601_bench  # noqa: E402
from tulip_spike.probe import BenchProbe  # noqa: E402


def main() -> None:
    with session.running(b601_bench()) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        session.wait_for(lambda: probe.counts()["color_image"] > 5, 60, "camera frames")
        session.wait_for(lambda: len(probe.joints()) >= 7, 30, "joint state")
        print("counts", probe.counts())
        print("joints", json.dumps({k: round(v, 4) for k, v in probe.joints().items()}))
        print("truth", json.dumps({k: [round(x, 4) for x in v[:3]] for k, v in probe.truth().items()}))
        print("frame", probe.save_frame(str(session.SPIKE_DIR / "images" / "smoke_wrist")))


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
