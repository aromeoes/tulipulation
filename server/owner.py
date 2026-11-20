"""Whose run is it.

The app is used by people and by its own checks on the same machine. A check must never start, stop, switch or
record on a run a person launched, whatever the run's kind (simulated, camera only, mock or real). So every launch
through this server can carry a token (`launched_by`): the checks send theirs, the page of a person sends none.
The server notes the token with the time of the request, ties it to the first run that starts after it, and
answers for the run that is up: whose it is (`GET api/run`). A run that is not tied to a token is a person's.

This module is the rule itself, without the server around it: plain dictionaries in, plain dictionaries out.
"""

from __future__ import annotations

import datetime

#: a launch follows its request within this long (a cold start takes minutes); a run that starts later is not it
WINDOW_S = 900.0
#: the clocks are the same machine's; the gateway rounds the launch's start to the second
EARLY_S = 2.0


def note(launched_by: str | None, now: float, before: dict | None = None) -> dict:
    """What a launch request leaves: the token (None for a person), when, and no run yet.

    When the same token asks again while its earlier run is still up (a relaunch: the old run is stopped by the
    launch itself), that run stays the token's for as long as it lasts."""
    token = (str(launched_by).strip()[:80] or None) if launched_by else None
    also = []
    if token and before and before.get("launched_by") == token:
        also = [run for run in [before.get("run_id"), *(before.get("also") or [])] if run][:4]
    return {"launched_by": token, "asked_at": float(now), "run_id": None, "also": also}


def when(stamp: str | None) -> float | None:
    """The gateway's ISO time as seconds since the epoch."""
    if not stamp:
        return None
    try:
        return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def describe(active: dict, record: dict | None, blueprint: str) -> tuple[dict, dict | None]:
    """The run that is up (the gateway's `active`), and whose it is by the note of the last launch request.

    Returns the answer and the note (with the run tied to it, if this look tied it)."""
    launch = active.get("launch") or {}
    running = bool(active.get("running"))
    starting = not running and launch.get("phase") == "starting"
    if not (running or starting):
        return {"running": False, "starting": False, "run_id": None, "launched_by": None, "blueprint": None}, record
    name = active.get("blueprint") or launch.get("blueprint")
    run_id = active.get("runId") if running else None
    began = when(launch.get("startedAt")) or when(active.get("startedAt"))
    by = None
    if name == blueprint and record and record.get("launched_by"):
        if run_id and run_id in (record.get("also") or []):
            by = record["launched_by"]            # the token's earlier run, winding down under its relaunch
        elif record.get("run_id"):
            by = record["launched_by"] if run_id == record["run_id"] else None
        elif began is not None and -EARLY_S <= began - float(record.get("asked_at") or 0.0) <= WINDOW_S:
            by = record["launched_by"]            # the first run after the request: it is the one asked for
            if run_id:
                record = {**record, "run_id": run_id}
    return {"running": running, "starting": starting, "run_id": run_id, "launched_by": by, "blueprint": name}, record
