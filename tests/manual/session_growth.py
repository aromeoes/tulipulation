"""Watch the recorder's session of the running project grow, saving episodes on the way.

    <venv python> tests/manual/session_growth.py MINUTES OUT.csv [EPISODE_AT_S:LENGTH_S ...] [EPISODE_AT_S:limit]

Every 5 s one line: seconds, size of the session on disk (recording.db + -wal + -shm), the database file, the
write-ahead log, and what the server says about the session when it has a ceiling. An episode is recorded the
way the page does it (the episode monitor's start, then the server's preview and save); with `limit` for its length
it is left running until the server ends it at the session limit, then saved. Simulated or mock runs only.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stories"))

from conftest import Dimos, api, refuse_if_real  # noqa: E402


def sizes(folder: Path) -> tuple[int, int, int]:
    def size(name: str) -> int:
        try:
            return (folder / name).stat().st_size
        except OSError:
            return 0

    db, wal, shm = size("recording.db"), size("recording.db-wal"), size("recording.db-shm")
    return db + wal + shm, db, wal


def largest_gaps(path: Path, names=("depth_image", "color_image", "coordinator_joint_state", "tf")) -> dict[str, float]:
    """The longest time between two messages of a stream in a saved episode: a hole in the recording shows here."""
    import sqlite3

    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    out = {}
    try:
        for name in names:
            if not db.execute("select 1 from sqlite_master where name = ?", (name,)).fetchone():
                continue
            stamps = [row[0] for row in db.execute(f'select ts from "{name}" order by ts')]
            out[name] = round(max((b - a for a, b in zip(stamps, stamps[1:])), default=0.0), 3)
    finally:
        db.close()
    return out


def episode(dimos: Dimos, project: dict, length: float, log: list) -> None:
    task = project["tasks"][min(int(project.get("task") or 0), len(project["tasks"]) - 1)]
    began = dimos.rpc("episodes", "command", "start")
    warned = None
    if length > 0:
        time.sleep(length)
        end = time.time()
    else:   # until the server ends it at the limit, as the page waits for it
        while True:
            said = (api("GET", "session").get("episode") or {})
            if said.get("warn") and warned is None:
                warned = {"after_s": round(time.time() - began["ts"]), "seconds_left": said.get("seconds_left")}
            if said.get("capped"):
                end = said["end"]
                break
            time.sleep(2.0)
    try:
        seen = api("POST", "recording/preview", {"start": began["ts"], "end": end})
        end = seen.get("end") or end
        dimos.rpc("episodes", "command", "save")
        t0 = time.time()
        saved = api("POST", f"projects/{project['id']}/episodes", {"task_id": task["id"], "name": f"Growth {int(length)} s", "note": "session growth measurement", "start": began["ts"], "end": end})
        log.append({"length_s": round(end - began["ts"], 1), "warned": warned, "bytes": sum(s["bytes"] for s in seen.get("streams", [])), "save_s": round(time.time() - t0, 1), "warnings": seen.get("warnings"), "streams": {s["name"]: s["rate"] for s in seen.get("streams", [])}, "largest_gap_s": largest_gaps(Path(saved["path"])) if saved.get("path") else None, "id": saved.get("id")})
    except Exception as error:  # the measurement goes on; the failure is its result
        log.append({"length_s": round(end - began["ts"], 1), "failed": str(error)[:300]})
    print("episode", json.dumps(log[-1]), flush=True)


def main() -> int:
    minutes, out = float(sys.argv[1]), Path(sys.argv[2])
    plan = sorted((float(a), 0.0 if b == "limit" else float(b)) for a, b in (item.split(":") for item in sys.argv[3:]))
    refuse_if_real()
    dimos = Dimos()
    active = json.loads((Path.home() / ".local/state/tulipulation/active-project.json").read_text())
    folder = Path(active["session_dir"])
    project = api("GET", f"projects/{active['id']}")
    episodes: list[dict] = []
    began = time.time()
    with out.open("w") as lines:
        lines.write("s,total_bytes,db_bytes,wal_bytes,server\n")
        while (now := time.time() - began) < minutes * 60:
            while plan and plan[0][0] <= now:
                threading.Thread(target=episode, args=(dimos, project, plan.pop(0)[1], episodes), daemon=True).start()
            total, db, wal = sizes(folder)
            try:
                said = api("GET", "session")
            except Exception:
                said = None
            lines.write(f"{now:.0f},{total},{db},{wal},{json.dumps(json.dumps(said)) if said else ''}\n")
            lines.flush()
            time.sleep(5.0 - (time.time() - began) % 5.0)
    time.sleep(1.0)
    rows = [line.split(",")[:4] for line in out.read_text().splitlines()[1:]]
    top = max(int(r[1]) for r in rows)
    first, last = rows[0], rows[-1]
    rate = (int(last[1]) - int(first[1])) / max(1.0, float(last[0]) - float(first[0]))
    print(json.dumps({"minutes": minutes, "largest_bytes": top, "last_bytes": int(last[1]), "mean_growth_MB_s": round(rate / 1e6, 2), "episodes": episodes}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
