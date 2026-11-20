"""Episodes: cut out of the recorder's session, one DimOS recording file each.

DimOS's CollectionModule records a whole run into one memory2 SQLite file (the session) and
marks episodes with events on its `status` stream. When an episode is saved, its time range
is copied, stream by stream, into a file of its own in Desktop's recordings folder:

    <recordings>/<project>/<task>--<episode>.db

The copy has the session's tables and stream registry unchanged, so anything that reads a
DimOS recording reads it; its two `status` events (start, save) carry the episode's own task.
Name, note and the task live in the project's episodes.json (the recorder has no place for them).
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import re
import shutil
import sqlite3
import time
import urllib.request
import uuid

SHADOW = ("_rtree_node", "_rtree_parent", "_rtree_rowid")
#: streams every episode should have, with the lowest acceptable rate (Hz) for a warning
EXPECTED = {"color_image": 10.0, "coordinator_joint_state": 30.0, "tf": 5.0}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "x"


def open_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)


def streams_of(db: sqlite3.Connection, schema: str = "main") -> list[str]:
    names = {row[0] for row in db.execute(f"select name from {schema}.sqlite_master where type='table'")}
    return sorted(name for name in names if f"{name}_blob" in names)


def stream_types(db: sqlite3.Connection, schema: str = "main") -> dict[str, dict]:
    out = {}
    for name, config in db.execute(f"select name, config from {schema}._streams"):
        try:
            parsed = json.loads(config)
        except ValueError:
            parsed = {}
        out[name] = {"type": str(parsed.get("payload_module", "")).rsplit(".", 1)[-1], "codec": parsed.get("codec_id", "")}
    return out


def stats(path: Path, start: float | None = None, end: float | None = None) -> dict:
    """What a recording (or a time range of the session) holds: streams with type, count, rate and bytes."""
    db = open_ro(path)
    try:
        types = stream_types(db)
        where, args = ("where ts between ? and ?", (start, end)) if start is not None else ("", ())
        streams, first, last = [], None, None
        for name in streams_of(db):
            count, t0, t1 = db.execute(f'select count(*), min(ts), max(ts) from "{name}" {where}', args).fetchone()
            size = db.execute(f'select coalesce(sum(length(b.data)), 0) from "{name}" s join "{name}_blob" b on b.id = s.id {where}', args).fetchone()[0]
            if count:
                first = t0 if first is None else min(first, t0)
                last = t1 if last is None else max(last, t1)
            streams.append({"name": name, "type": types.get(name, {}).get("type", ""), "codec": types.get(name, {}).get("codec", ""), "count": count, "bytes": size, "start": t0, "end": t1})
        span = (end - start) if start is not None else ((last - first) if first is not None else 0.0)
        for stream in streams:
            stream["rate"] = round(stream["count"] / span, 1) if span > 0 else 0.0
        return {"streams": streams, "start": start if start is not None else first, "end": end if end is not None else last, "duration": span, "bytes": sum(s["bytes"] for s in streams)}
    finally:
        db.close()


def warnings_of(info: dict) -> list[str]:
    out = []
    by_name = {s["name"]: s for s in info["streams"]}
    for name, rate in EXPECTED.items():
        stream = by_name.get(name)
        if not stream or not stream["count"]:
            out.append(f"no {name} messages")
        elif stream["rate"] < rate:
            out.append(f"{name} at {stream['rate']} Hz (expected at least {rate:g})")
    if info["duration"] < 1.0:
        out.append("shorter than a second")
    # the coordinator's intended joint positions: on the simulated bench's stream, or the real connection's
    if not (by_name.get("coordinator_joint_command", {}).get("count") or by_name.get("arm_position_command", {}).get("count")):
        out.append("no joint commands (the arm was not moved)")
    return out


#: Seconds of data kept on each side of an episode, so the first and last frame of a dataset have samples around them.
PAD = 0.25


def cut(session_db: Path, out: Path, start: float, end: float, task: str) -> None:
    """Copy [start, end] of every stream of the session (and PAD seconds around it) into a new recording at `out`."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".db.part")
    if tmp.exists():
        tmp.unlink()
    db = sqlite3.connect(f"file:{tmp}", uri=True)
    try:
        db.execute("attach database ? as src", (f"file:{session_db}?mode=ro",))
        # the same objects as the session: tables, rtree indexes (their shadow tables come with them), indexes
        rows = db.execute("select type, name, sql from src.sqlite_master where sql is not null order by case type when 'table' then 0 else 1 end, rowid").fetchall()
        for kind, name, sql in rows:
            if name == "sqlite_sequence" or name.endswith(SHADOW):
                continue
            db.execute(sql)
        db.execute("insert into _streams select * from src._streams")
        for name in streams_of(db, "src"):
            if name == "status":
                continue
            span = (start - PAD, end + PAD)
            db.execute(f'insert into "{name}" select * from src."{name}" where ts between ? and ?', span)
            db.execute(f'insert into "{name}_blob" select b.* from src."{name}_blob" b join src."{name}" s on s.id = b.id where s.ts between ? and ?', span)
            db.execute(f'insert into "{name}_rtree" select r.* from src."{name}_rtree" r join src."{name}" s on s.id = r.id where s.ts between ? and ?', span)
        _carry_commands(db, start - PAD)
        # the episode's two events, in the monitor's own JSON, with this episode's task
        template = db.execute('select b.data, json(s.tags) from src.status s join src.status_blob b on b.id = s.id order by s.id desc limit 1').fetchone()
        base = json.loads(template[0]) if template else {"schema_version": 1}
        for ident, (ts, state, event, saved) in enumerate(((start, "recording", "start", 0), (end, "idle", "save", 1)), start=1):
            doc = {**base, "ts": ts, "state": state, "last_event": event, "episodes_saved": saved, "episodes_discarded": 0, "task_label": task}
            db.execute("insert into status (id, ts, tags) values (?, ?, jsonb(?))", (ident, ts, json.dumps({"reception_ts": ts})))
            db.execute("insert into status_blob (id, data) values (?, ?)", (ident, json.dumps(doc).encode()))
        db.commit()
        db.execute("detach database src")
    finally:
        db.close()
    tmp.replace(out)


def joint_names(blob: bytes) -> tuple[str, ...]:
    """The joint names of an LCM-encoded sensor_msgs.JointState (hash, four lengths, header, names...)."""
    import struct

    count = struct.unpack_from(">i", blob, 8)[0]
    at = 8 + 16 + 12  # hash, 4 lengths, header seq + stamp
    frame = struct.unpack_from(">i", blob, at)[0]
    at += 4 + frame
    names = []
    for _ in range(count):
        size = struct.unpack_from(">i", blob, at)[0]
        names.append(blob[at + 4 : at + 4 + size - 1].decode("utf-8", "replace"))
        at += 4 + size
    return tuple(names)


def _carry_commands(db: sqlite3.Connection, start: float, stream: str = "coordinator_joint_command") -> None:
    """Carry the last command of every joint into the episode's start.

    The coordinator's command stream is sparse: a message names only the joints a task is commanding at that
    moment, and DimOS's dataset preparation keeps a joint's last command until the next one. Cut out of the
    session, an episode would lose the commands given before it began (an arm that is being held has none
    inside the episode), so the latest earlier message for each joint is copied to the episode's first instant.
    """
    if not db.execute("select 1 from src.sqlite_master where name = ?", (stream,)).fetchone():
        return
    wanted: set[str] = set()
    for (blob,) in db.execute(f'select b.data from src."{stream}" s join src."{stream}_blob" b on b.id = s.id where s.ts <= ? order by s.ts limit 2000', (start,)):
        wanted.update(joint_names(bytes(blob)))
    covered: set[str] = set()
    picked: list[int] = []
    cursor = db.execute(f'select s.id, b.data from src."{stream}" s join src."{stream}_blob" b on b.id = s.id where s.ts < ? order by s.ts desc', (start,))
    scanned = 0
    for ident, blob in cursor:
        scanned += 1
        names = set(joint_names(bytes(blob)))
        if names - covered:
            picked.append(ident)
            covered |= names
        if (wanted and covered >= wanted and len(covered) >= 2) or scanned > 400000:
            break
    cursor.close()
    # oldest first, each a hair before the next, all at the episode's start
    for offset, ident in enumerate(reversed(picked)):
        ts = start + offset * 1e-4
        columns = [row[1] for row in db.execute(f'pragma src.table_info("{stream}")')]
        listed = ", ".join(f'"{c}"' for c in columns if c != "ts")
        db.execute(f'insert into "{stream}" (ts, {listed}) select ?, {listed} from src."{stream}" where id = ?', (ts, ident))
        db.execute(f'insert into "{stream}_blob" select * from src."{stream}_blob" where id = ?', (ident,))


def jpeg_at(path: Path, fraction: float = 0.5, stream: str = "color_image", t: float | None = None) -> bytes | None:
    """One recorded picture as JPEG bytes: the blob is an LCM Image envelope around a JPEG."""
    db = open_ro(path)
    try:
        if t is None:
            t0, t1 = db.execute(f'select min(ts), max(ts) from "{stream}"').fetchone()
            if t0 is None:
                return None
            t = t0 + (t1 - t0) * fraction
        row = db.execute(f'select b.data from "{stream}" s join "{stream}_blob" b on b.id = s.id where s.ts <= ? order by s.ts desc limit 1', (t,)).fetchone()
        row = row or db.execute(f'select b.data from "{stream}" s join "{stream}_blob" b on b.id = s.id order by s.ts limit 1').fetchone()
        if not row:
            return None
        data = bytes(row[0])
        at = data.find(b"\xff\xd8\xff")
        return data[at:] if at >= 0 else None
    finally:
        db.close()


def samples(path: Path, stream: str, max_hz: float = 20.0) -> dict:
    """A stream's messages thinned to max_hz: {type, ts: [...], data: [base64 LCM bytes...]} for the page to decode."""
    db = open_ro(path)
    try:
        if stream not in streams_of(db):
            return {"type": "", "ts": [], "data": []}
        kind = stream_types(db).get(stream, {})
        ts, data, last = [], [], None
        for t, blob in db.execute(f'select s.ts, b.data from "{stream}" s join "{stream}_blob" b on b.id = s.id order by s.ts'):
            if last is not None and t - last < 1.0 / max_hz:
                continue
            last = t
            ts.append(t)
            data.append(base64.b64encode(bytes(blob)).decode())
        return {"type": kind.get("type", ""), "codec": kind.get("codec", ""), "ts": ts, "data": data}
    finally:
        db.close()


def merge(files: list[Path], out: Path) -> None:
    """Several episode recordings as one (for DimOS's dataset preparation, which takes one recording)."""
    shutil.copyfile(files[0], out)
    db = sqlite3.connect(f"file:{out}", uri=True)
    try:
        for extra in files[1:]:
            db.execute("attach database ? as src", (f"file:{extra}?mode=ro",))
            for name in streams_of(db, "src"):
                offset = (db.execute(f'select coalesce(max(id), 0) from "{name}"').fetchone()[0] or 0) + 1
                columns = [row[1] for row in db.execute(f'pragma src.table_info("{name}")') if row[1] != "id"]
                listed = ", ".join(columns)
                db.execute(f'insert into "{name}" (id, {listed}) select id + ?, {listed} from src."{name}"', (offset,))
                db.execute(f'insert into "{name}_blob" (id, data) select id + ?, data from src."{name}_blob"', (offset,))
            db.commit()
            db.execute("detach database src")
        # the monitor's counters, in order
        saved = 0
        for ident, data in db.execute("select s.id, b.data from status s join status_blob b on b.id = s.id order by s.ts").fetchall():
            doc = json.loads(data)
            if doc.get("last_event") == "save":
                saved += 1
                doc["episodes_saved"] = saved
            else:
                doc["episodes_saved"] = saved
            db.execute("update status_blob set data = ? where id = ?", (json.dumps(doc).encode(), ident))
        db.commit()
    finally:
        db.close()


def recordings_dir(desktop_url: str) -> Path:
    """Desktop's recordings folder, as the dimos gateway answers it (the one place that knows)."""
    with urllib.request.urlopen(f"{desktop_url}/gateways/dimos/history/recordings", timeout=10) as response:
        return Path(json.loads(response.read())["path"])


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def now() -> float:
    return time.time()
