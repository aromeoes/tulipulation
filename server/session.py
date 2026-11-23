"""The recorder's session, held under a ceiling.

DimOS's recorder writes the whole run into one SQLite file and has no setting for how much it keeps (its
configuration is a path, the encoder threads and the list of streams). Nothing reads the session except the cut
of an episode, which wants the episode's own time range and nothing older. So the server keeps the session small
itself, from outside the recorder, with plain SQL on the same file:

* rows older than `idle_keep_s` that belong to no episode are deleted. SQLite puts their pages on its free list
  and the recorder's next rows go into them, so the file stops growing (it is a ring, without a second file);
* the rows of an episode that is being recorded, or that waits in the save dialog, are held: never deleted;
* an episode may take `EPISODE_SHARE` of the ceiling. There it is ended: its rows stay held for saving, the
  rows after its end are let go again, and the page (which was warned at `WARN_SHARE`) opens the save dialog;
* when the project stops, the session folder is removed.

Episodes are known from the session itself: the recorder writes the episode monitor's events (start, save,
discard) into its `status` stream. The page's Finish (the preview) and Save (the cut) add what only they know.

The recorder is another process with its own connection to the file. SQLite's write-ahead log lets both write in
turn; every delete here is a short transaction of a few megabytes, far below the five seconds the recorder's
connection waits for the lock.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time
import urllib.request

GB = 1e9
#: the ceiling of a running project's session, when no setting says otherwise
DEFAULT_LIMIT_GB = 10.0
LOWEST_LIMIT_GB = 0.5
#: seconds of the run kept when they belong to no episode (the cut wants a quarter second before an episode)
DEFAULT_IDLE_KEEP_S = 60.0
#: the least of it that is kept even when the ceiling is small
LEAST_KEEP_S = 15.0
#: with no episode, the session stays under this share of the ceiling (the kept seconds shrink to make it so)
TRIM_SHARE = 0.80
#: an episode is ended at this share of the ceiling (the rest is for the write-ahead log and the seconds after it)
EPISODE_SHARE = 0.85
#: the page warns from this share
WARN_SHARE = 0.65
#: seconds kept before an episode's start and after its end (the cut's pad and some slack between clocks)
MARGIN_S = 2.0
#: an episode the monitor saved (on the headset, say) that no page came to cut is let go after this long; one that
#: waits in the save dialog is held until it is saved or discarded
UNCLAIMED_S = 1800.0
#: sparse command streams: the cut carries each joint's last command into an episode, so their latest rows stay
CARRY = {"coordinator_joint_command": 3000, "arm_position_command": 3000}
#: never deleted: the episode events (a few rows per episode)
KEEP = ("status",)
#: a delete transaction frees about this much, then the recorder gets its turn
STEP_BYTES = 6e6
#: and a pass (every PERIOD_S) frees at most this much
PASS_BYTES = 400e6
#: and takes at most this long over it, so that episodes' events are never read late
PASS_SECONDS = 1.5
PERIOD_S = 2.0
#: a delete that held the file longer than this ends the pass (and is listed in the state)
SLOW_MS = 150.0
#: the run is over when the gateway says so and nothing was written for this long; a launch that never ran, after the second
QUIET_S = 10.0
NEVER_RAN_S = 900.0
#: rows read per look at a stream
SCAN = 400


@dataclass
class Hold:
    """An episode's time range, kept."""

    start: float
    end: float | None = None      # None: being recorded
    capped: bool = False          # ended here because it reached the episode's share of the ceiling
    closed_at: float | None = None   # when the monitor said it was saved (the cut is expected next)
    cutting: int = 0

    def covers(self, ts: float) -> bool:
        return ts >= self.start - MARGIN_S and (self.end is None or ts <= self.end + MARGIN_S)


@dataclass
class Keeper:
    """Keeps the active session under the ceiling; one thread, started with the server."""

    data_dir: Path
    state_file: Path
    desktop_url: str
    blueprint: str
    lock: threading.RLock = field(default_factory=threading.RLock)
    holds: list[Hold] = field(default_factory=list)
    folder: Path | None = None
    seen_status: int = 0
    resume: dict[str, int] = field(default_factory=dict)
    cut: list[float] = field(default_factory=list)
    first_look: bool = True
    freed: int = 0
    passes: int = 0
    used: int = 0
    wal: int = 0
    rate: float = 0.0
    last: tuple[float, int, int] | None = None
    ran: bool = False
    over: bool = False
    error: str | None = None
    slowest_ms: float = 0.0
    deletes: int = 0
    slow: list = field(default_factory=list)
    backed_off: bool = False
    deadline: float = 0.0
    delete_ms: float = 0.0
    busy: int = 0
    thread: threading.Thread | None = None

    # ───────── settings ─────────
    def _settings_file(self) -> Path:
        return self.data_dir / "settings.json"

    def settings(self) -> dict:
        try:
            stored = json.loads(self._settings_file().read_text())
        except (OSError, ValueError):
            stored = {}
        limit = stored.get("session_limit_gb") or os.environ.get("TULIP_SESSION_LIMIT_GB") or DEFAULT_LIMIT_GB
        keep = stored.get("session_idle_keep_s") or os.environ.get("TULIP_SESSION_IDLE_KEEP_S") or DEFAULT_IDLE_KEEP_S
        return {"limit_gb": max(LOWEST_LIMIT_GB, float(limit)), "idle_keep_s": max(LEAST_KEEP_S, float(keep))}

    def set(self, body: dict) -> dict:
        with self.lock:
            try:
                stored = json.loads(self._settings_file().read_text())
            except (OSError, ValueError):
                stored = {}
            if "limit_gb" in body:
                value = float(body["limit_gb"])
                if not value >= LOWEST_LIMIT_GB:
                    raise ValueError(f"the session limit is at least {LOWEST_LIMIT_GB:g} GB")
                stored["session_limit_gb"] = value
            if "idle_keep_s" in body:
                value = float(body["idle_keep_s"])
                if not value >= LEAST_KEEP_S:
                    raise ValueError(f"at least {LEAST_KEEP_S:g} s of the run are kept")
                stored["session_idle_keep_s"] = value
            tmp = self._settings_file().with_suffix(".tmp")
            tmp.write_text(json.dumps(stored, indent=1))
            tmp.replace(self._settings_file())
        return self.state()

    # ───────── what the page and the checks read ─────────
    def state(self) -> dict:
        settings = self.settings()
        limit = settings["limit_gb"] * GB
        with self.lock:
            folder = self.folder
            hold = next((h for h in reversed(self.holds) if h.end is None or h.capped), None) or (self.holds[-1] if self.holds else None)
            episode = None
            if hold is not None:
                room = max(0.0, self._ends_at(limit) - self.used)
                episode = {
                    "start": hold.start, "end": hold.end, "capped": hold.capped,
                    "warn": hold.end is None and self.used >= WARN_SHARE / EPISODE_SHARE * self._ends_at(limit),
                    "seconds_left": round(room / self.rate) if (hold.end is None and self.rate > 1e3) else None,
                }
            return {
                "limit_gb": settings["limit_gb"], "limit_bytes": int(limit), "idle_keep_s": settings["idle_keep_s"],
                "episode_bytes": int(self._ends_at(limit)),
                "running": bool(folder and self.ran), "folder": str(folder) if folder else None,
                "bytes": disk_bytes(folder) if folder else 0, "used_bytes": self.used, "write_bytes_s": round(self.rate),
                "freed_bytes": self.freed, "passes": self.passes, "deletes": self.deletes, "mean_delete_ms": round(self.delete_ms / self.deletes, 1) if self.deletes else 0.0, "slowest_delete_ms": round(self.slowest_ms, 1), "slow_deletes": list(self.slow), "log_bytes": _size(folder / "recording.db-wal") if folder else 0, "waited_for_recorder": self.busy,
                "episode": episode, "error": self.error,
            }

    def _ends_at(self, limit: float) -> float:
        """How much may be in use before an episode is ended: its share of the ceiling, less the log's file and less
        the seconds after an episode that are always kept (at the rate the recorder writes), so that the episode,
        those seconds and the log together stay under the ceiling. With a 10 GB ceiling this is about 8.3 GB."""
        return max(0.0, EPISODE_SHARE * limit - self.wal - self.rate * LEAST_KEEP_S)

    # ───────── what the episode routes tell ─────────
    def finished(self, start: float, end: float) -> None:
        """The page's Finish: the episode's end is known, the seconds after it are no longer its own."""
        with self.lock:
            hold = self._hold_of(start)
            if hold is None:
                hold = Hold(start=start)
                self.holds.append(hold)
            if hold.end is None or end < hold.end:
                hold.end = end
                self.resume.clear()

    def end_of(self, start: float, end: float) -> float:
        """The end an episode can have: its own, or where it was ended at the ceiling."""
        ended = self.ended_at_limit(start)
        return end if ended is None else min(end, ended)

    def ended_at_limit(self, start: float) -> float | None:
        """Where the episode that began at `start` was ended because it reached its share of the ceiling, if it was."""
        with self.lock:
            hold = self._hold_of(start)
            return hold.end if (hold is not None and hold.capped) else None

    @contextmanager
    def cutting(self, start: float, end: float):
        """While an episode is copied out of the session its rows are held and the folder stays; then they are let go."""
        with self.lock:
            hold = self._hold_of(start)
            if hold is None:
                hold = Hold(start=start, end=end, closed_at=time.time())
                self.holds.append(hold)
            hold.cutting += 1
        done = False
        try:
            yield
            done = True
        finally:
            with self.lock:
                hold.cutting -= 1
                if done:
                    self.cut = [*self.cut[-50:], hold.start]
                    if hold in self.holds:
                        self.holds.remove(hold)
                    self.resume.clear()

    def _hold_of(self, start: float) -> Hold | None:
        return next((h for h in self.holds if abs(h.start - start) < 1.0), None)

    # ───────── the thread ─────────
    def begin(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, name="session-keeper", daemon=True)
            self.thread.start()

    def _run(self) -> None:
        checked = 0.0
        while True:
            began = time.time()
            try:
                self.step(check_run=began - checked >= 5.0)
                if began - checked >= 5.0:
                    checked = began
                self.error = None
            except Exception as error:  # the keeper never takes the server down; the state says what failed
                self.error = f"{type(error).__name__}: {error}"[:300]
            time.sleep(max(0.2, PERIOD_S - (time.time() - began)))

    def step(self, check_run: bool = True) -> None:
        """One pass: is the run still there (asked every few passes), then the session's upkeep."""
        first = self._adopt()
        if check_run or first:
            self._gone_with_the_run()
        self._look()

    def _active_folder(self) -> Path | None:
        try:
            return Path(json.loads(self.state_file.read_text())["session_dir"])
        except (OSError, ValueError, KeyError):
            return None

    def _adopt(self) -> bool:
        """The session of the launch that was asked for last; True when it is another one than before."""
        folder = self._active_folder()
        with self.lock:
            if folder == self.folder:
                return False
            self.folder, self.holds, self.seen_status, self.resume = folder, [], 0, {}
            self.cut, self.first_look = [], True
            self.freed = self.passes = self.used = self.busy = self.deletes = 0
            self.delete_ms, self.slow = 0.0, []
            self.rate, self.last, self.ran, self.over, self.slowest_ms = 0.0, None, False, False, 0.0
            return True

    def _look(self) -> None:
        folder = self.folder
        if folder is None or self.over or not (folder / "recording.db").exists():
            return   # no session, or its run is over: the file is left alone until the folder goes
        db = sqlite3.connect(str(folder / "recording.db"), timeout=2.0, isolation_level=None)
        # the recorder alone checkpoints the write-ahead log, after its own commits. A checkpoint started from
        # here would run while the recorder writes on, never reach the end of the log, and keep the recorder's
        # own checkpoints out: the log would grow instead of being started over
        db.execute("pragma wal_autocheckpoint=0")
        # and like the recorder, a commit here does not wait for the disk (the session is scratch): with the default
        # a delete held the file for up to a second while the log of the last seconds was flushed
        db.execute("pragma synchronous=NORMAL")
        # deleted pages are not overwritten with zeros. Many SQLite builds do that by default (Arch's, Debian's),
        # and then deleting 10 MB writes 10 MB: the log grew by hundreds of megabytes and a delete took 10 ms
        # instead of 1. The session is scratch on the user's own disk; nothing in it needs wiping
        db.execute("pragma secure_delete=OFF")
        try:
            self._events(db)
            self._keep_under(db)
        finally:
            db.close()

    def _events(self, db: sqlite3.Connection) -> None:
        """Episodes, from the monitor's events in the session."""
        if not db.execute("select 1 from sqlite_master where name = 'status'").fetchone():
            return
        rows = db.execute("select s.id, b.data from status s join status_blob b on b.id = s.id where s.id > ? order by s.id", (self.seen_status,)).fetchall()
        with self.lock:
            for ident, blob in rows:
                self.seen_status = ident
                try:
                    doc = json.loads(bytes(blob))
                    event, ts = doc["last_event"], float(doc["ts"])
                except (ValueError, KeyError, TypeError):
                    continue
                if any(abs(ts - t) < 1.0 for t in self.cut) and event == "start":
                    continue                 # already saved: its events arrive after its cut
                if event == "start":
                    if self._hold_of(ts) is None:
                        # the monitor has one episode at a time: what was not cut by now is let go
                        self.holds = [h for h in self.holds if h.cutting] + [Hold(start=ts)]
                elif event == "save":
                    for hold in self.holds:
                        hold.end, hold.closed_at = (ts if hold.end is None else hold.end), time.time()
                elif event == "discard":
                    self.holds = [h for h in self.holds if h.cutting]
                self.resume.clear()
            if self.first_look:
                # the server came up beside a running project: only an episode still being recorded is held
                self.first_look = False
                self.holds = [h for h in self.holds if h.end is None or h.cutting]
            # an episode that was ended or saved and that nobody came to cut
            now = time.time()
            stale = [h for h in self.holds if h.closed_at is not None and not h.cutting and now - h.closed_at > UNCLAIMED_S]
            if stale:
                self.holds = [h for h in self.holds if h not in stale]
                self.resume.clear()

    def _used(self, db: sqlite3.Connection) -> int:
        size = db.execute("pragma page_size").fetchone()[0]
        return (db.execute("pragma page_count").fetchone()[0] - db.execute("pragma freelist_count").fetchone()[0]) * size

    def _keep_under(self, db: sqlite3.Connection) -> None:
        settings = self.settings()
        limit = settings["limit_gb"] * GB
        now = time.time()
        used = self._used(db)
        wal = _size(self.folder / "recording.db-wal") if self.folder else 0
        # what the recorder writes: the growth, plus what was freed in between
        if self.last is None:
            self.last = (now, used, self.freed)
        elif now - self.last[0] >= 1.0:
            rate = max(0.0, (used - self.last[1] + (self.freed - self.last[2])) / (now - self.last[0]))
            self.rate = rate if self.rate == 0 else 0.8 * self.rate + 0.2 * rate
            self.last = (now, used, self.freed)
        with self.lock:
            holds = [Hold(h.start, h.end) for h in self.holds]
        streams = [r[0] for r in db.execute("select name from _streams")] if db.execute("select 1 from sqlite_master where name = '_streams'").fetchone() else []
        streams = [s for s in streams if s not in KEEP]
        budget = PASS_BYTES
        self.backed_off, self.deadline = False, time.time() + PASS_SECONDS
        # 1. the seconds that belong to no episode and are older than what is kept
        budget -= self._free(db, streams, holds, now - settings["idle_keep_s"], budget)
        used = self._used(db)
        # 2. over the share: keep fewer seconds, oldest first, down to the least
        trim = TRIM_SHARE * limit - wal
        keep = settings["idle_keep_s"]
        while used > trim and keep > LEAST_KEEP_S and budget > 0:
            keep = max(LEAST_KEEP_S, keep * 0.7)
            budget -= self._free(db, streams, holds, now - keep, min(budget, used - trim + STEP_BYTES))
            used = self._used(db)
        # The log's file keeps the size of its largest moment (a long cut holds the recorder's checkpoints back) until
        # the project stops. It is counted against the ceiling (`wal` above) and left alone: starting it over from
        # here was tried and taken out. A truncating checkpoint holds the file while it copies what the recorder
        # wrote in the meantime, and a passive one keeps the recorder's own checkpoints out; in a run with a small
        # ceiling the two held the recorder for 10 to 15 seconds at a time, and episodes lost those seconds.
        # 3. an episode alone at its share: it ends here (its rows stay, the seconds after it are let go)
        with self.lock:
            self.used = used
            self.passes += 1
            self.wal = wal
            if used >= self._ends_at(limit):
                for hold in self.holds:
                    if hold.end is None:
                        hold.end, hold.capped = now, True
                        self.resume.clear()

    def _free(self, db: sqlite3.Connection, streams: list[str], holds: list[Hold], cutoff: float, budget: float) -> float:
        """Delete rows older than `cutoff` that no episode holds, oldest first, at most `budget` bytes. Returns the bytes."""
        total = 0.0
        now = time.time()
        for name in streams:
            if self.backed_off or time.time() > self.deadline:
                break
            ceiling = None
            if name in CARRY:
                row = db.execute(f'select id from "{name}" where ts < ? order by id desc limit 1 offset ?', (cutoff, CARRY[name])).fetchone()
                if row is None:
                    continue
                ceiling = row[0]
            while total < budget and not self.backed_off and time.time() <= self.deadline:
                after = self.resume.get(name, 0)
                rows = db.execute(f'select s.id, s.ts, length(b.data) from "{name}" s left join "{name}_blob" b on b.id = s.id where s.id > ? order by s.id limit {SCAN}', (after,)).fetchall()
                ids, size, last, more = [], 0.0, after, len(rows) == SCAN
                for ident, ts, length in rows:
                    if (ceiling is not None and ident > ceiling) or cutoff <= ts <= now + 5.0:
                        more = False         # from here on the rows are young (or the carried commands)
                        break
                    last = ident
                    if any(h.covers(ts) for h in holds):
                        continue             # an episode's: passed over, kept
                    ids.append(ident)
                    size += (length or 0) + 64
                    if size >= STEP_BYTES:
                        more = True
                        break
                if ids and not self._delete(db, name, ids):
                    return total             # the recorder holds the file: the next pass goes on from here
                self.resume[name] = last
                total += size
                if not more:
                    break
        return total

    def _delete(self, db: sqlite3.Connection, name: str, ids: list[int]) -> bool:
        marks = ",".join("?" * len(ids))
        before = db.execute("pragma freelist_count").fetchone()[0]
        # A blob's pages are a chain: to free them SQLite reads every one. Read them here, before the file is
        # taken (the last byte of each blob walks its chain), so that the delete finds them in memory: with the
        # pages cold, 6 MB held the file for 200 ms; read first, for 2 ms
        db.execute(f'select count(substr(data, -1)) from "{name}_blob" where id in ({marks})', ids).fetchall()
        try:
            db.execute("begin immediate")
        except sqlite3.OperationalError:
            self.busy += 1
            return False
        began = time.time()   # from here the recorder waits
        try:
            db.execute(f'delete from "{name}_blob" where id in ({marks})', ids)
            db.execute(f'delete from "{name}_rtree" where id in ({marks})', ids)
            db.execute(f'delete from "{name}" where id in ({marks})', ids)
            db.execute("commit")
        except sqlite3.Error:
            db.execute("rollback")
            raise
        took = (time.time() - began) * 1000
        if took > SLOW_MS:
            self.backed_off = True   # the disk or the recorder is busy: the rest of this pass waits for the next
        self.slowest_ms = max(self.slowest_ms, took)
        self.deletes += 1
        self.delete_ms += took
        if took > SLOW_MS:   # the last few long ones, for whoever looks into a stall
            self.slow = [*self.slow[-9:], {"at": round(began, 1), "ms": round(took), "stream": name, "rows": len(ids)}]
        self.freed += max(0, db.execute("pragma freelist_count").fetchone()[0] - before) * db.execute("pragma page_size").fetchone()[0]
        time.sleep(max(0.005, min(0.25, 2 * took / 1000)))  # the recorder's turn: twice as long as it waited
        return True

    # ───────── after the run ─────────
    def _running(self) -> bool | None:
        """Is this app's blueprint running? None when the Desktop does not answer."""
        try:
            with urllib.request.urlopen(f"{self.desktop_url}/gateways/dimos/active", timeout=4) as response:
                active = json.loads(response.read())
        except (OSError, ValueError):
            return None
        return bool(active.get("running")) and active.get("blueprint", self.blueprint) == self.blueprint

    def _gone_with_the_run(self) -> None:
        """The session is scratch: when its run is over (or never came), the folder goes."""
        folder = self.folder
        if folder is None:
            return
        running = self._running()
        if running:
            self.ran, self.over = True, False
            return
        if running is None or any(h.cutting for h in self.holds):
            return
        try:
            asked = self.state_file.stat().st_mtime
        except OSError:
            asked = 0.0
        newest = max((_mtime(folder / n) for n in ("recording.db", "recording.db-wal")), default=0.0)
        quiet = time.time() - max(newest, asked)
        # no run: the file is left alone from here (a new launch names a new folder, and its run is seen when it writes)
        self.over = True
        # the folder goes when a run that was seen is gone, or when a launch is long over without one
        if folder.exists() and ((self.ran and quiet > QUIET_S) or quiet > NEVER_RAN_S):
            sessions = self.data_dir / "sessions"
            # Only this session's own folder goes, and only while it is still the one that was asked for last. A new
            # launch may have been asked for while the Desktop was being asked whether the run is there (that takes up
            # to seconds): it has made its own folder under `sessions` by now, and taking the whole tree away, as
            # this did until 2026-11-20, left its recorder without a place for its file ("unable to open database
            # file": a project opened right after another one was stopped did not start).
            if folder.is_relative_to(sessions) and self._active_folder() == folder:
                shutil.rmtree(folder, ignore_errors=True)
            with self.lock:
                self.holds, self.resume, self.used, self.rate, self.last, self.ran = [], {}, 0, 0.0, None, False


def write_in_place(folder: Path) -> bool:
    """On btrfs, have the files made in `folder` written in place (the No_COW attribute, what `chattr +C` sets).

    The session is one file whose pages are rewritten all the time. btrfs by default writes every changed page
    somewhere new (and compresses it, where compression is on): under the recorder's 10 MB a second the disk
    then stalls for seconds now and then, and the recorder loses messages. Files inherit the attribute from
    their folder when they are made, so it is set on the folder before the recorder starts. Other filesystems
    write in place anyway and refuse the attribute: that is fine. True if it is set."""
    import fcntl
    import struct

    get_flags, set_flags, no_cow = 0x80086601, 0x40086602, 0x00800000
    try:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return False
    try:
        flags = struct.unpack("l", fcntl.ioctl(fd, get_flags, struct.pack("l", 0)))[0]
        if not flags & no_cow:
            fcntl.ioctl(fd, set_flags, struct.pack("l", flags | no_cow))
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def disk_bytes(folder: Path) -> int:
    """What the session takes on disk: the recorder's folder and the watch memory beside it."""
    total = 0
    for root in (folder, folder.with_name(folder.name + "-memory")):
        if root.is_dir():
            for path in root.rglob("*"):
                total += _size(path) if path.is_file() else 0
    return total
