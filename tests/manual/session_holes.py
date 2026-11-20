"""Holes in the running session: the longest times between two messages of the fast streams, while it is recorded.

    <venv python> tests/manual/session_holes.py SECONDS [stream ...]

Reads the live session (read only) every 5 s and reports every time a stream was silent for more than 0.25 s, with
how late its rows reached the recorder. Used to compare a run with the session keeper deleting and one without.
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import time


def main() -> int:
    seconds = float(sys.argv[1])
    names = sys.argv[2:] or ["coordinator_joint_state", "color_image", "depth_image"]
    active = json.loads((Path.home() / ".local/state/tulipulation/active-project.json").read_text())
    path = Path(active["session_dir"]) / "recording.db"
    last: dict[str, tuple[int, float]] = {}
    holes: dict[str, list[tuple[float, float]]] = {name: [] for name in names}
    rows_seen = dict.fromkeys(names, 0)
    began = time.time()
    while time.time() - began < seconds:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1.0)
        try:
            for name in names:
                if name not in last:
                    row = db.execute(f'select id, ts from "{name}" order by id desc limit 1').fetchone()
                    if row:
                        last[name] = (row[0], row[1])
                    continue
                ident, before = last[name]
                for ident, ts in db.execute(f'select id, ts from "{name}" where id > ? order by id', (ident,)).fetchall():
                    if ts - before > 0.25:
                        holes[name].append((round(before - began, 1), round(ts - before, 2)))
                    before = max(before, ts)
                    rows_seen[name] += 1
                last[name] = (ident, before)
        finally:
            db.close()
        time.sleep(5.0)
    took = time.time() - began
    out = {name: {"hz": round(rows_seen[name] / took, 1), "holes": len(holes[name]), "silent_s": round(sum(h[1] for h in holes[name]), 2), "longest_s": max((h[1] for h in holes[name]), default=0.0), "at": holes[name][:12]} for name in names}
    print(json.dumps({"seconds": round(took), "streams": out}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
