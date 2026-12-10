"""Slice 2 stories: E1 to E8 (episodes, the recordings list, replay, LeRobot export)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import os
import shutil
import subprocess
import time

import pytest

from conftest import OUT, SCREENS, api, call, cut_wait, point, story_project, wait_until, top_menu

DIMOS_DIR = Path(call("GET", "gateways/dimos/info")["paths"]["dimosDir"])
PY = DIMOS_DIR / ".venv/bin/python"


def monitor(dimos) -> dict:
    return dimos.rpc("episodes", "get_status")


def episodes(project_id: str) -> list[dict]:
    return api("GET", f"projects/{project_id}/episodes")["episodes"]


def set_task(page, name: str) -> None:
    """Choose a task in the top bar, adding it if the project does not have it."""
    if page.js("tulip.state().task") == name:
        return
    page.click("#ptask-btn")
    found = page.js(f"(() => {{ const b = [...document.querySelectorAll('.menu > button')].find(b => b.firstChild.textContent === {json.dumps(name)}); if (b) b.click(); return !!b }})()")
    if not found:
        page.type(".menu form input", name)
        page.js("document.querySelector('.menu form').requestSubmit()")
    page.wait_js(f"tulip.state().task === {json.dumps(name)}", 5)


def record(page, dimos, name: str | None = None, note: str = "", seconds: float = 3.0, move: bool = True) -> dict:
    """Record one episode through the page: Record, move, Finish, fill the dialog, Save."""
    project = page.js("tulip.state().project")
    before = {e["id"] for e in episodes(project)}
    page.click("#rec")
    wait_until(lambda: monitor(dimos)["state"] == "recording", 6, "the episode monitor to record")
    if move:
        page.key_hold("a", seconds / 2)
        page.key_hold("]", 0.1)
        page.key_hold("d", seconds / 2)
        page.key_hold("[", 0.1)
    else:
        page.pump(seconds)
    page.click("#rec-finish")
    page.wait_js("!document.getElementById('save').hidden && !document.getElementById('save-yes').disabled", 20, "the save dialog with the recording's numbers")
    if name:
        page.type("#save-name", name)
    if note:
        page.type("#save-note", note)
    page.click("#save-yes")
    page.wait_js("document.getElementById('save').hidden", 60, "the episode to be saved")
    created = wait_until(lambda: [e for e in episodes(project) if e["id"] not in before], 10, "the new episode in the project")
    page.js("document.activeElement && document.activeElement.blur()")
    return created[0]


@pytest.fixture()
def clean(bench, dimos):
    """The bench with the default task chosen and no recording or replay going on."""
    page = bench
    if page.js("tulip.state().replay"):
        page.click("#rp-exit")
    if monitor(dimos)["state"] == "recording":
        dimos.rpc("episodes", "command", "discard")
        page.goto(page.js("location.href"))
        page.wait_js("window.tulip && tulip.ready", 120)
    set_task(page, "Put the block in the bin")
    return page


def test_E1_record_finish_discard(clean, dimos):
    page = clean
    assert page.js("document.querySelector('#dock .panel[data-id=recs] #rec').textContent.trim()") == "Record episode"
    point(page, "#rec", 2.5, "one clear button")
    discarded = monitor(dimos)["episodes_discarded"]
    count = len(episodes(page.js("tulip.state().project")))
    page.click("#rec")
    wait_until(lambda: monitor(dimos)["state"] == "recording", 6, "DimOS's episode monitor to record")
    page.pump(1.2)
    assert page.js("document.getElementById('app').dataset.rec") == "1"
    assert page.js("document.getElementById('band-what').textContent") == "RECORDING"
    visible = page.js("['rec-discard', 'rec-finish'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return r.width > 0 && r.height > 0 })")
    assert visible == [True, True], "Finish and Discard are not in reach"
    assert page.js("document.getElementById('rec-time').textContent") != "0:00"
    assert page.js("!document.getElementById('band-mode').hidden")
    page.shot(SCREENS / "recording.png")
    point(page, "#band", 3.0, "the whole app shows it")
    point(page, ["#rec-discard", "#rec-finish"], 2.5, "Discard and Finish in reach")
    page.click("#rec-discard")
    wait_until(lambda: monitor(dimos)["state"] == "idle", 6, "the monitor to go idle")
    assert monitor(dimos)["episodes_discarded"] == discarded + 1
    assert page.js("!document.getElementById('app').dataset.rec") and page.js("document.getElementById('band-what').textContent") == "SIMULATION"
    assert len(episodes(page.js("tulip.state().project"))) == count


def test_E2_finish_says_what_is_saved(clean, dimos):
    page = clean
    project = page.js("tulip.state().project")
    number = 1 + len([e for e in episodes(project) if e["task"] == "Put the block in the bin"])
    page.click("#rec")
    wait_until(lambda: monitor(dimos)["state"] == "recording", 6, "recording")
    started = time.time()
    page.key_hold("a", 1.5)
    page.key_hold("]", 0.1)
    page.key_hold("d", 1.5)
    page.key_hold("[", 0.1)
    page.click("#rec-finish")
    elapsed = time.time() - started
    page.wait_js("!document.getElementById('save').hidden && !document.getElementById('save-yes').disabled", 20)
    shown = page.js("({name: document.getElementById('save-name').value, noteField: !!document.getElementById('save-note'), task: document.getElementById('sv-task').textContent, dur: document.getElementById('sv-dur').textContent, size: document.getElementById('sv-size').textContent, path: document.getElementById('sv-path').textContent, rows: [...document.querySelectorAll('#sv-streams tr')].map(r => [...r.children].map(c => c.textContent))})")
    page.shot(SCREENS / "save-episode.png")
    point(page, "#save-name", 2.5, "name, editable")
    point(page, "#save .facts", 2.5, "duration and size")
    point(page, "#sv-streams", 3.0, "the sensors recorded")
    assert shown["name"] == f"Episode {number}" and shown["noteField"] and shown["task"] == "Put the block in the bin"
    duration = float(shown["dur"].split()[0])
    assert abs(duration - elapsed) < 1.5, f"duration {duration} s, about {elapsed:.1f} s were recorded"
    rows = {r[0]: r for r in shown["rows"]}
    for stream in ("color_image", "depth_image", "coordinator_joint_state", "ee_twist_command", "gripper_command", "tf"):
        assert stream in rows and int(rows[stream][3].replace(",", "")) > 0, f"{stream} missing from the dialog: {rows.get(stream)}"
    # the numbers are the recording's: about rate x duration pictures, megabytes of depth
    assert abs(int(rows["color_image"][3].replace(",", "")) - 30 * duration) < 12
    assert rows["color_image"][1] == "Image" and "Hz" in rows["color_image"][2]
    assert float(shown["size"].split()[0]) > 5 and shown["path"].endswith(".db")
    # the name is editable, a note is optional
    known = {e["id"] for e in episodes(project)}
    page.type("#save-name", "Block from the left")
    page.type("#save-note", "came in low")
    assert "block-from-the-left" in page.js("document.getElementById('sv-path').textContent")
    page.click("#save-yes")
    page.wait_js("document.getElementById('save').hidden", 60)
    # the one just saved: earlier runs of this check left episodes of the same name in the project
    saved = wait_until(lambda: [e for e in episodes(project) if e["name"] == "Block from the left" and e["id"] not in known], 10, "the saved episode")[-1]
    assert saved["note"] == "came in low" and saved["exists"] and abs(saved["duration"] - duration) < 0.3
    assert monitor(dimos)["state"] == "idle" and monitor(dimos)["last_event"] == "save"


def test_E3_episodes_belong_to_project_and_task(clean, dimos):
    page = clean
    project = page.js("tulip.state().project")
    first = record(page, dimos, seconds=2)
    point(page, "#ptask-btn", 2.5, "a second task")
    set_task(page, "Stack the block on the bin")
    second = record(page, dimos, name="Block run", seconds=2)
    assert first["task"] == "Put the block in the bin" and second["task"] == "Stack the block on the bin"
    page.wait_js(f"!!document.querySelector('#rlist .rrow[data-episode=\"{second['id']}\"]')", 10)
    listed = page.js("[...document.querySelectorAll('#rlist .rrow')].map(r => r.dataset.episode)")
    assert second["id"] in listed and first["id"] not in listed, "the other task's episodes are mixed in"
    point(page, "#rlist", 2.5, "only this task's episodes")
    point(page, "#r-task", 2.5, "This task / All tasks")
    page.js("(() => { const s = document.getElementById('r-task'); s.value = 'all'; s.dispatchEvent(new Event('change')) })()")
    listed = page.js("[...document.querySelectorAll('#rlist .rrow')].map(r => [r.dataset.episode, r.querySelector('.tg') && r.querySelector('.tg').textContent])")
    by_id = dict(listed)
    assert by_id[first["id"]] == "Put the block in the bin" and by_id[second["id"]] == "Stack the block on the bin"
    point(page, "#rlist .rrow .tg", 2.5, "each with its task")
    page.js("(() => { const s = document.getElementById('r-task'); s.value = 'cur'; s.dispatchEvent(new Event('change')) })()")
    set_task(page, "Put the block in the bin")
    listed = page.js("[...document.querySelectorAll('#rlist .rrow')].map(r => r.dataset.episode)")
    assert first["id"] in listed and second["id"] not in listed
    stored = api("GET", f"projects/{project}")
    assert [t["name"] for t in stored["tasks"]][:2] == ["Put the block in the bin", "Stack the block on the bin"]
    # both files sit in the project's folder
    assert Path(first["path"]).parent == Path(second["path"]).parent and Path(first["path"]).parent.name == "story-bench"


def test_E4_saved_the_way_dimos_saves(clean, dimos, tmp_path):
    page = clean
    episode = record(page, dimos, seconds=2.5)
    path = Path(episode["path"])
    recordings = Path(call("GET", "gateways/dimos/history/recordings")["path"])
    assert path.is_file() and path.parent.parent == recordings, f"{path} is not in the DimOS recordings folder {recordings}"
    point(page, "#r-path", 3.0, "a file in the DimOS recordings folder")
    point(page, f'.rrow[data-episode="{episode["id"]}"]', 2.5, "this episode's file")
    # Desktop's own recordings API lists it and reads its index
    listed = call("GET", "gateways/desktop/recordings")["recordings"]
    ident = f"{path.parent.name}/{path.name}"
    assert any(r["id"] == ident and r["format"] == "db" for r in listed), [r["id"] for r in listed]
    meta = call("GET", f"gateways/desktop/recordings/{ident}")
    assert abs(meta["duration"] - episode["duration"]) < 0.5 and {s["name"] for s in meta["streams"]} >= {"color_image", "coordinator_joint_state", "tf"}
    # DimOS's memory store opens it and decodes its messages
    code = (
        "import sys, json\n"
        "from dimos.memory.store.sqlite import SqliteStore\n"
        "store = SqliteStore(path=sys.argv[1])\n"
        "out = {}\n"
        "with store:\n"
        "    for name in store.list_streams():\n"
        "        stream = store.stream(name)\n"
        "        if stream.count():\n"
        "            out[name] = type(stream.first().data).__name__\n"
        "print(json.dumps(out))\n"
    )
    done = subprocess.run([str(PY), "-c", code, str(path)], capture_output=True, text=True, cwd=DIMOS_DIR, timeout=120)
    assert done.returncode == 0, done.stderr[-1500:]
    types = json.loads(done.stdout.strip().splitlines()[-1])
    assert types["color_image"] == "Image" and types["coordinator_joint_state"] == "JointState" and types["tf"] == "TFMessage", types
    # DimOS's imitation tools read it as a collection with one saved episode
    collection = tmp_path / "collection"
    collection.mkdir()
    session = Path(json.loads((Path(os.environ.get("TULIPULATION_STATE") or Path.home() / ".local/state/tulipulation") / "active-project.json").read_text())["session_dir"])
    schema = json.loads((session / "schema.json").read_text())
    schema["payload"] = "recording.db"
    (collection / "schema.json").write_text(json.dumps(schema))
    shutil.copyfile(path, collection / "recording.db")
    done = subprocess.run([str(PY.parent / "dimos"), "imitation", "inspect", str(collection)], capture_output=True, text=True, cwd=DIMOS_DIR, timeout=180)
    (OUT / "E4_imitation_inspect.log").write_text(done.stdout + done.stderr)
    assert done.returncode == 0, (done.stdout + done.stderr)[-1500:]
    text = (done.stdout + done.stderr).lower()
    assert "saved" in text and "1" in text


def test_E5_recordings_list_fields_and_sorting(clean, dimos):
    page = clean
    project = page.js("tulip.state().project")
    mine = [e for e in episodes(project) if e["task"] == "Put the block in the bin"]
    if len(mine) < 2:
        record(page, dimos, seconds=2)
        record(page, dimos, name="Long one", note="twice as long", seconds=5)
    page.js("tulip.loadEpisodes()")
    page.wait_js("document.querySelectorAll('#rlist .rrow').length >= 2 && [...document.querySelectorAll('#rlist .rrow img')].every(i => i.complete)", 40)
    rows = page.js("[...document.querySelectorAll('#rlist .rrow')].map(r => ({id: r.dataset.episode, preview: r.querySelector('img') ? r.querySelector('img').naturalWidth : 0, nopic: !!r.querySelector('.noimg'), name: r.querySelector('.ename').textContent, meta: r.querySelector('.meta').textContent, note: r.querySelector('.note') ? r.querySelector('.note').textContent : ''}))")
    page.shot(SCREENS / "recordings.png")
    point(page, "#rlist .rrow img", 2.2, "preview")
    point(page, "#rlist .rrow .meta", 3.0, "time, duration, size, streams, warnings")
    point(page, "#rlist .rrow .note", 2.2, "note")
    point(page, "#r-sort", 2.5, "sort by date, size, duration, name")
    stored = {e["id"]: e for e in episodes(project)}
    for row in rows:
        e = stored[row["id"]]
        pictures = any(s.get("name") == "color_image" and s.get("count") for s in e["streams"] if isinstance(s, dict)) if e["streams"] and isinstance(e["streams"][0], dict) else True
        if pictures:
            assert row["preview"] == 640 and not row["nopic"], f"no preview picture for {row['name']}"
        else:   # an episode recorded without a camera (the real variant on the mock connection): its place says so
            assert row["nopic"] and row["preview"] == 0, f"{row['name']} has no pictures and its row shows {row}"
        assert row["name"] == e["name"] and row["note"] == e["note"]
        parts = [p.strip() for p in row["meta"].split("·")]
        # where it was recorded (simulated, real or mock), then the time, duration, size, streams and warnings
        assert len(parts) == 6 and parts[0] == {"sim": "simulated", None: "simulated"}.get(e.get("mode"), e.get("mode")) and ":" in parts[1] and parts[2] == f"{e['duration']:.1f} s" and parts[3].endswith(("MB", "kB"))
        assert parts[4] == f"{len(e['streams'])} streams" and "warning" in parts[5]
    assert any(row["note"] for row in rows), "no row shows a note"

    def order(by):
        page.js(f"(() => {{ const s = document.getElementById('r-sort'); s.value = '{by}'; s.dispatchEvent(new Event('change')) }})()")
        return page.js("[...document.querySelectorAll('#rlist .rrow')].map(r => r.dataset.episode)")

    shown = [stored[i] for i in order("date")]
    assert [e["created"] for e in shown] == sorted((e["created"] for e in shown), reverse=True)
    shown = [stored[i] for i in order("size")]
    assert [e["size"] for e in shown] == sorted((e["size"] for e in shown), reverse=True)
    shown = [stored[i] for i in order("duration")]
    assert [e["duration"] for e in shown] == sorted((e["duration"] for e in shown), reverse=True)
    shown = [stored[i] for i in order("name")]
    import re

    def natural(text):
        return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", text.lower())]

    assert [e["name"] for e in shown] == sorted((e["name"] for e in shown), key=natural)
    order("date")
    # the row menu renames and keeps the note
    target = shown[0]
    api("PUT", f"projects/{project}/episodes/{target['id']}", {"name": target["name"] + " b"})
    renamed = next(e for e in episodes(project) if e["id"] == target["id"])
    assert renamed["exists"] and Path(renamed["path"]).name != Path(target["path"]).name
    api("PUT", f"projects/{project}/episodes/{target['id']}", {"name": target["name"]})


def test_E6_replay_is_obviously_a_replay(clean, dimos):
    page = clean
    project = page.js("tulip.state().project")
    episode = record(page, dimos, name="For replay", seconds=4)
    page.js("tulip.loadEpisodes()")
    page.wait_js(f"!!document.querySelector('.rrow[data-episode=\"{episode['id']}\"]')", 10)
    live_before = dimos.joints()
    page.click(f'.rrow[data-episode="{episode["id"]}"] [data-act="replay"]')
    page.wait_js("tulip.replayState && tulip.replayState.frames > 2", 30, "the replay to play")
    assert page.js("document.getElementById('band-what').textContent") == "REPLAY"
    assert page.js("document.getElementById('app').dataset.replay") == "1"
    assert page.js("!document.getElementById('rp').hidden && !!document.getElementById('rp-seek') && !document.getElementById('camtag0').hidden")
    t0 = page.js("+document.getElementById('rp-seek').value")
    page.pump(1.2)
    page.shot(SCREENS / "replay.png")
    point(page, "#band-what", 2.5, "REPLAY")
    point(page, "#rp-seek", 2.5, "timeline")
    point(page, "#rp-exit", 2.2, "Back to live")
    assert page.js("+document.getElementById('rp-seek').value") > t0, "the timeline does not advance"
    # the view shows the recording: the drawn joints are the recorded ones at that time, not the live ones
    page.click("#rp-play")   # pause
    shown = page.js("(() => { const r = tulip.replayState, a = tulip.world().arm; const o = {}; r.shownJoints.name.forEach((n, i) => { o[n] = [r.shownJoints.position[i], a.joints[n.split('/').pop()].q] }); return {t: r.e.start + r.t, o} })()")
    samples = api("GET", f"projects/{project}/episodes/{episode['id']}/samples?stream=coordinator_joint_state&max_hz=30")
    assert min(abs(t - shown["t"]) for t in samples["ts"]) < 0.2
    assert all(abs(recorded - drawn) < 1e-6 for recorded, drawn in shown["o"].values())
    # teleop and the agent are off
    sent = page.js("tulip.jogs || 0")
    page.key_hold("w", 0.8)
    assert (page.js("tulip.jogs || 0")) == sent, "teleop still sends commands during a replay"
    assert page.js("document.getElementById('say-in').disabled && document.getElementById('rec').disabled")
    assert max(abs(dimos.joints()[k] - live_before[k]) for k in live_before) < 0.01, "the real (simulated) arm moved during the replay"
    # seeking works
    page.js("(() => { const s = document.getElementById('rp-seek'); s.value = 500; s.dispatchEvent(new Event('input')) })()")
    page.pump(0.5)
    assert abs(page.js("tulip.replayState.t") - episode["duration"] / 2) < 0.3
    page.click("#rp-exit")
    page.wait_js("!tulip.state().replay", 5)
    assert page.js("document.getElementById('band-what').textContent") == "SIMULATION"
    page.pump(1.0)
    drawn = page.js("(() => { const a = tulip.world().arm; const o = {}; for (const k in a.joints) o[k] = a.joints[k].q; return o })()")
    live = dimos.joints()
    assert max(abs(drawn[name.split('/')[-1]] - value) for name, value in live.items()) < 0.02, "the view did not go back to live"
    assert not page.js("document.getElementById('say-in').disabled && document.getElementById('rec').disabled")


def test_E7_recording_saves_all_available_data(clean, dimos):
    page = clean
    episode = record(page, dimos, seconds=3)   # nothing chosen: just Record, move, Finish, Save
    info = api("GET", f"projects/{page.js('tulip.state().project')}/episodes/{episode['id']}/info")
    counts = {s["name"]: s["count"] for s in info["streams"]}
    point(page, f'.rrow[data-episode="{episode["id"]}"] .meta', 3.0, "every stream, without choosing")
    (OUT / "E7_streams.json").write_text(json.dumps(info["streams"], indent=1))
    # every camera stream, the joint states, the commands and the transforms
    for stream in ("color_image", "depth_image", "camera_info", "coordinator_joint_state", "coordinator_joint_command", "ee_twist_command", "gripper_command", "tf"):
        assert counts.get(stream, 0) > 0, f"the recording has no {stream}: {counts}"
    assert counts["body_poses"] > 0 and counts["status"] == 2
    # and every stream the running blueprint publishes that a recorder can take is in it
    published = {s["name"] for s in call("GET", "gateways/dimos/active/streams")["streams"] if s["direction"] == "out"}
    cameras = len(api("GET", f"projects/{page.js('tulip.state().project')}")["cameras"])
    unused = {f"cam{i}_{kind}" for i in range(cameras, 4) for kind in ("color_image", "camera_info")}   # ports of cameras this project does not have
    missing = published - set(counts) - unused - {"pointcloud", "imu", "odom", "depth_camera_info", "detections_2d", "detections_3d", "objects", "human_input", "answered_by"}   # answered_by: who answered a look, a label for the chat, not data of an episode
    # not recordable or not used: the agent's LangChain messages, the left controller, button edges, body tracking
    missing -= {"agent", "agent_idle", "left_controller_output", "left_gripper_command", "right_gripper_command", "right_controller_output", "button_pressed", "button_released", "body_tracking"}
    # the coordinator and its connection module talk on two more streams, which say what the recorded ones say: the
    # positions it sends the arm (coordinator_joint_command) and the arm's joint states (coordinator_joint_state)
    missing -= {"arm_position_command", "joint_state"}
    missing -= {"detections"}   # localize's boxes of a scan, for a viewer: as `objects`, not data of an episode
    # the JPEG copies of the pictures made for the page (preview.py): the pictures themselves are recorded, raw
    missing -= {name for name in published if name.endswith("_jpeg")}
    (OUT / "E7_not_recorded.json").write_text(json.dumps(sorted(published - set(counts))))
    assert not missing, f"published but not recorded: {missing}"


def test_E8_export_to_lerobot(clean, dimos):
    page = clean
    project = page.js("tulip.state().project")
    task = f"Export check {int(time.time())}"
    set_task(page, task)
    record(page, dimos, seconds=3)
    record(page, dimos, seconds=3)
    mine = [e for e in episodes(project) if e["task"] == task and e["exists"]]
    assert len(mine) == 2
    name = f"story-export-{int(time.time())}"
    page.click("#lr-btn")
    page.wait_js("document.getElementById('lr-n').textContent !== '…'", 10)
    shown = page.js("({task: document.getElementById('lr-task').textContent, n: document.getElementById('lr-n').textContent, dur: document.getElementById('lr-dur').textContent, size: document.getElementById('lr-size').textContent, name: document.getElementById('lr-name').value})")
    assert shown["task"] == task and int(shown["n"]) == 2
    assert abs(float(shown["dur"].split()[0]) - sum(e["duration"] for e in mine)) < 0.2 and shown["size"].endswith(("MB", "GB")) and shown["name"]
    page.type("#lr-name", name)
    page.shot(SCREENS / "export.png")
    point(page, "#lrx .facts", 2.5, "episodes, duration, size")
    point(page, "#lr-name", 2.2, "dataset name")
    page.click("#lr-yes")
    state = cut_wait(page, "tulip.exportJob && tulip.exportJob.state !== 'running' && tulip.exportJob.state", 1500, "the export to end", lead=5.0)
    page.pump(3.0)
    job = page.js("tulip.exportJob")
    (OUT / "E8_export_log.txt").write_text("\n".join(job["log"]) + "\n" + json.dumps(job["skipped"]))
    assert state == "done", f"export failed: {job['error']}"
    assert job["exported"] == 2 and not job["skipped"], f"episodes were left out: {job['skipped']}"
    assert "Exported 2 of 2" in page.js("document.getElementById('lr-st').textContent")
    point(page, "#lr-st", 3.5, "the dataset that was written")
    dataset = Path(job["output"])
    assert (dataset / "meta" / "info.json").is_file(), sorted(p.name for p in dataset.iterdir())
    info = json.loads((dataset / "meta" / "info.json").read_text())
    assert info["total_episodes"] == 2, info
    assert "observation.images.wrist" in info["features"] and "action" in info["features"] and "observation.state" in info["features"]
    page.click("#lr-no")
    # LeRobot's own loader reads it (the isolated LeRobot environment DimOS uses for the export)
    code = (
        "import sys, json\n"
        "from lerobot.datasets.lerobot_dataset import LeRobotDataset\n"
        "d = LeRobotDataset('local/tulipulation', root=sys.argv[1])\n"
        "item = d[0]\n"
        "print(json.dumps({'episodes': d.num_episodes, 'frames': d.num_frames, 'keys': sorted(item.keys()), 'task': item.get('task')}))\n"
    )
    done = subprocess.run([str(Path.home() / ".local/bin/uv"), "run", "--frozen", "python", "-c", code, str(dataset)], capture_output=True, text=True, cwd=DIMOS_DIR / "native/python/lerobot", timeout=900)
    (OUT / "E8_lerobot_load.log").write_text(done.stdout + done.stderr)
    assert done.returncode == 0, done.stderr[-2000:]
    loaded = json.loads(done.stdout.strip().splitlines()[-1])
    assert loaded["episodes"] == 2 and loaded["frames"] > 30 * 4 and loaded["task"] == task
    shutil.rmtree(dataset)
