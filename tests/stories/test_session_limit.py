"""The recorder's session has a ceiling (server/session.py): rows that belong to no episode are deleted as they
age, an episode's rows are held, an episode ends at its share of the ceiling, the folder goes with the run.

The first check needs no DimOS: a thread writes a session the way the recorder does (the same tables, its own
connection, write-ahead log) while the keeper works on the file. The second runs on the simulated bench."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import threading
import time

from conftest import OUT, api, wait_until

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))

STREAMS = {"depth_image": (50, 40_000), "coordinator_joint_state": (100, 300), "coordinator_joint_command": (100, 100)}


class Writer(threading.Thread):
    """Stands in for DimOS's recorder: batches of rows, one transaction each, every 50 ms."""

    def __init__(self, path: Path) -> None:
        super().__init__(daemon=True)
        self.path, self.on, self.failed, self.written = path, True, None, {name: [] for name in STREAMS}
        db = sqlite3.connect(str(path), isolation_level=None)
        db.execute("pragma journal_mode=WAL")
        db.execute("create table _streams (name text primary key, config text)")
        for name in [*STREAMS, "status"]:
            db.execute(f'create table "{name}" (id integer primary key autoincrement, ts real not null, value numeric, tags blob default (jsonb(\'{{}}\')))')
            db.execute(f'create table "{name}_blob" (id integer primary key, data blob not null)')
            db.execute(f'create virtual table "{name}_rtree" using rtree(id, x_min, x_max, y_min, y_max, z_min, z_max)')
            db.execute("insert into _streams values (?, '{}')", (name,))
        db.close()

    def run(self) -> None:
        db = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)   # the recorder waits five seconds for the file too
        db.execute("pragma synchronous=NORMAL")
        owed = dict.fromkeys(STREAMS, 0.0)
        last = time.time()
        try:
            while self.on:
                time.sleep(0.05)
                now = time.time()
                db.execute("begin")
                for name, (hz, size) in STREAMS.items():
                    owed[name] += (now - last) * hz
                    while owed[name] >= 1:
                        owed[name] -= 1
                        ident = db.execute(f'insert into "{name}" (ts) values (?)', (now,)).lastrowid
                        db.execute(f'insert into "{name}_blob" (id, data) values (?, ?)', (ident, bytes(size)))
                        self.written[name].append(now)
                db.execute("commit")
                last = now
        except Exception as error:
            self.failed = error
        db.close()

    def event(self, what: str) -> float:
        db = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        ts = time.time()
        ident = db.execute("insert into status (ts) values (?)", (ts,)).lastrowid
        db.execute("insert into status_blob (id, data) values (?, ?)", (ident, json.dumps({"schema_version": 1, "ts": ts, "state": "recording" if what == "start" else "idle", "last_event": what}).encode()))
        db.close()
        return ts


def longest_gaps(path: Path, names=("depth_image", "color_image", "coordinator_joint_state", "tf")) -> dict[str, float]:
    """The longest time between two messages of a stream in a saved episode: a hole in the recording shows here."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        out = {}
        for name in names:
            stamps = [row[0] for row in db.execute(f'select ts from "{name}" order by ts')]
            out[name] = round(max((b - a for a, b in zip(stamps, stamps[1:])), default=0.0), 3)
        return out
    finally:
        db.close()


def count(path: Path, name: str, start: float = 0.0, end: float = 1e12) -> int:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return db.execute(f'select count(*) from "{name}" s join "{name}_blob" b on b.id = s.id where s.ts between ? and ?', (start, end)).fetchone()[0]
    finally:
        db.close()


def test_the_session_keeper_holds_a_session_under_its_ceiling(tmp_path, monkeypatch):
    import session

    # the same rules on a small scale: a 60 MB ceiling, 3 s kept, a pass every 0.2 s (the stand-in writes about 2 MB/s)
    for name, value in {"LOWEST_LIMIT_GB": 0.001, "LEAST_KEEP_S": 1.0, "MARGIN_S": 0.5, "QUIET_S": 1.0, "STEP_BYTES": 1e6, "CARRY": {"coordinator_joint_command": 500}}.items():
        monkeypatch.setattr(session, name, value)
    folder = tmp_path / "sessions" / "p" / "one"
    folder.mkdir(parents=True)
    state_file = tmp_path / "active-project.json"
    state_file.write_text(json.dumps({"session_dir": str(folder)}))
    keeper = session.Keeper(data_dir=tmp_path, state_file=state_file, desktop_url="http://127.0.0.1:9", blueprint="x")
    running = [True]
    keeper._running = lambda: running[0]
    keeper.set({"limit_gb": 0.06, "idle_keep_s": 3.0})
    limit = 0.06e9
    writer = Writer(folder / "recording.db")
    writer.start()
    largest = [0]

    def passes(seconds: float, until=None) -> None:
        end = time.time() + seconds
        while time.time() < end:
            keeper.step()
            assert keeper.error is None and writer.failed is None, (keeper.error, writer.failed)
            largest[0] = max(largest[0], session.disk_bytes(folder))
            if until is not None and until():
                return
            time.sleep(0.2)

    def within(start: float, end: float, name: str) -> int:
        return sum(1 for ts in writer.written[name] if start <= ts <= end)

    # 1. nobody records: only the last seconds stay, the file stops growing
    passes(10.0)
    said = keeper.state()
    assert said["limit_bytes"] == int(limit) and said["freed_bytes"] > 8e6, said
    oldest = time.time() - sqlite3.connect(str(folder / "recording.db")).execute("select min(ts) from depth_image").fetchone()[0]
    assert oldest < 3.0 + 1.5, f"rows {oldest:.1f} s old are still there (3 s are kept)"
    assert count(folder / "recording.db", "coordinator_joint_command") >= 500, "the latest commands stay for the cut to carry"
    after_idle = session.disk_bytes(folder)
    assert after_idle < 0.5 * limit, f"an idle session of {after_idle / 1e6:.0f} MB"

    # 2. an episode longer than what is kept: every row of it is there when it is saved
    start = writer.event("start")
    passes(8.0)
    end = time.time()
    keeper.finished(start, end)       # the page's Finish
    passes(5.0)                       # the save dialog stays open: the seconds after the end go, the episode stays
    writer.event("save")
    with keeper.cutting(start, end):
        for name in STREAMS:
            assert count(folder / "recording.db", name, start, end) == within(start, end, name), f"{name}: rows of the episode are missing"
        newer = count(folder / "recording.db", "depth_image", end + 1.0, time.time() - 3.5)
        assert newer == 0, f"{newer} rows from after the episode's end were kept past their time"
    assert not keeper.holds
    passes(5.0)
    assert count(folder / "recording.db", "depth_image", start, end) == 0, "a saved episode's rows are let go"

    # 3. an episode alone reaches its share of the ceiling: warned, then ended there with all its rows
    start = writer.event("start")
    passes(60.0, until=lambda: (keeper.state()["episode"] or {}).get("warn"))
    warned = keeper.state()
    assert warned["episode"]["warn"] and not warned["episode"]["capped"] and warned["episode"]["seconds_left"] is not None, warned
    passes(60.0, until=lambda: (keeper.state()["episode"] or {}).get("capped"))
    said = keeper.state()
    assert said["episode"]["capped"] and abs(said["episode"]["start"] - start) < 1.0, said
    end = said["episode"]["end"]
    assert keeper.end_of(start, time.time() + 100) == end
    assert 0.5 * limit < within(start, end, "depth_image") * 40_000 < session.EPISODE_SHARE * limit
    passes(6.0)                       # it waits to be saved; the session does not grow meanwhile
    for name in STREAMS:
        assert count(folder / "recording.db", name, start, end) == within(start, end, name), f"{name}: rows of the ended episode are missing"
    assert largest[0] <= limit, f"the session took {largest[0] / 1e6:.0f} MB under a ceiling of {limit / 1e6:.0f} MB"

    # 4. discarded: its rows go; the file is reused, not grown
    writer.event("discard")
    passes(6.0)
    assert keeper.state()["used_bytes"] < 0.5 * limit
    assert largest[0] <= limit

    # 5. the run stops: the folder goes (not before the run was seen, and not while it writes)
    assert folder.exists()
    writer.on = False
    writer.join()
    running[0] = False
    # a new launch was asked for in the meantime and has made its own folder: the keeper takes only the old session,
    # never the new launch's place (it once removed the whole tree, and the project opened next did not start)
    next_launch = tmp_path / "sessions" / "q"
    next_launch.mkdir(parents=True)
    passes(4.0, until=lambda: not folder.exists())
    assert not folder.exists() and next_launch.exists()
    assert writer.failed is None and keeper.state()["waited_for_recorder"] == 0
    # and once another launch is the one asked for, the old folder is not the keeper's to remove at all
    again = tmp_path / "sessions" / "p" / "two"
    again.mkdir(parents=True)
    keeper.folder, keeper.ran = again, True
    passes(1.5)
    assert again.exists(), "the keeper removed a folder that is not the session asked for last"


def test_the_running_session_stays_under_its_ceiling_and_an_episode_ends_there(bench, dimos):
    page = bench
    before = api("GET", "session")
    assert before["running"] and before["limit_gb"] == api("GET", "state")["session"]["limit_gb"]
    samples: list[dict] = []
    on = [True]

    def watch() -> None:
        while on[0]:
            try:
                samples.append(api("GET", "session"))
            except Exception:
                pass
            time.sleep(1.0)

    watcher = threading.Thread(target=watch, daemon=True)
    try:
        # A small ceiling, so that the check does not take a quarter of an hour. How small depends on how fast the
        # recorder writes right now (10 to 37 MB a second on this bench: depth compresses or not with the view): the
        # ceiling is set so that an episode of about half a minute reaches its end, with 30 s kept between episodes.
        wait_until(lambda: api("GET", "session")["write_bytes_s"] > 1e6 and api("GET", "session")["passes"] > 5, 60, "the recorder's rate to be known")
        now = api("GET", "session")
        rate = now["write_bytes_s"]
        wanted = round((60 * rate + now["log_bytes"]) / 0.85 / 1e9 + 0.05, 1)
        said = api("PUT", "session", {"limit_gb": max(0.6, wanted), "idle_keep_s": 30})
        limit = said["limit_bytes"]
        assert limit == int(max(0.6, wanted) * 1e9)
        # the project was running under a larger ceiling: first the session comes down under the new one
        wait_until(lambda: api("GET", "session")["used_bytes"] < 0.8 * limit and api("GET", "session")["passes"] > 3, 120, "the session to come under its ceiling")
        watcher.start()
        page.pump(20.0)
        idle = api("GET", "session")
        assert idle["used_bytes"] < 0.8 * limit and idle["write_bytes_s"] > 1e6 and idle["episode"] is None, idle
        floor = max(idle["bytes"], limit)   # a file that was larger before the ceiling came down does not shrink

        # an episode is recorded past its share: the page says so before, then ends it and asks to save
        page.click("#rec")
        page.wait_js("tulip.state().recording", 10)
        page.wait_js("document.getElementById('rec-time').classList.contains('near') && /ends in/.test(document.getElementById('rec-time').textContent)", 120, "the clock to say when the episode ends")
        assert page.js("document.getElementById('save').hidden")
        page.wait_js("!document.getElementById('save').hidden", 120, "the episode to be ended at the session limit")
        page.wait_js("!document.getElementById('save-yes').disabled", 60, "the preview of the ended episode")
        assert "session limit" in page.js("document.getElementById('sv-warn').textContent"), page.js("document.getElementById('sv-warn').textContent")
        ended = api("GET", "session")["episode"]
        assert ended["capped"] and ended["end"]
        page.pump(8.0)                      # the dialog stays open: nothing more is taken
        page.js("document.getElementById('save-name').value = 'Ended at the limit'")
        page.click("#save-yes")
        page.wait_js("document.getElementById('save').hidden", 120, "the save")
        project = page.js("tulip.state().project")
        saved = next(e for e in api("GET", f"projects/{project}/episodes")["episodes"] if e["name"] == "Ended at the limit")
        try:
            length = ended["end"] - ended["start"]
            assert abs(saved["duration"] - length) < 0.5, (saved["duration"], length)
            rates = {s["name"]: s["rate"] for s in saved["streams"]}
            # nothing of it was deleted on the way: every stream at the rate it is published at
            assert rates["depth_image"] > 25 and rates["color_image"] > 25 and rates["coordinator_joint_state"] > 90 and rates["tf"] > 80, rates
            size = sum(s["bytes"] for s in saved["streams"])
            assert 12 * rate < size < 0.85 * limit, f"at {rate / 1e6:.0f} MB a second the ended episode holds {size / 1e6:.0f} MB under a ceiling of {limit / 1e6:.0f} MB"
            # and the recorder was never kept from the file long enough to lose pictures: no hole in them
            gaps = longest_gaps(Path(saved["path"]))
            (OUT / "session_limit.json").write_text(json.dumps({"limit_bytes": limit, "episode_s": length, "episode_bytes": size, "rates": rates, "longest_gap_s": gaps, "session": api("GET", "session")}, indent=1))
            assert gaps["depth_image"] < 0.5 and gaps["color_image"] < 0.5, gaps
        finally:
            api("DELETE", f"projects/{project}/episodes/{saved['id']}")
            page.js("tulip.loadEpisodes()")   # the page's list is the page's own: it counts episodes for the next default name
        page.pump(12.0)
        after = api("GET", "session")
        assert after["episode"] is None and after["used_bytes"] < 0.8 * limit, after
        on[0] = False
        watcher.join()
        assert len(samples) > 30
        assert max(s["used_bytes"] for s in samples) < limit, max(s["used_bytes"] for s in samples)
        assert max(s["bytes"] for s in samples) <= floor * 1.02, (max(s["bytes"] for s in samples), floor)
        assert not any(s["error"] for s in samples), [s["error"] for s in samples if s["error"]][:2]
        assert after["waited_for_recorder"] == 0
    finally:
        on[0] = False
        api("PUT", "session", {"limit_gb": before["limit_gb"], "idle_keep_s": before["idle_keep_s"]})
