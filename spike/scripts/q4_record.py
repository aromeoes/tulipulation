"""Question 4: record an episode with every stream, then list what is in the recording.

    ./run.sh scripts/q4_record.py [--format mcap|sqlite] [--task "Put the block in the bin"]

Runs the bench with CollectionModule (as `BenchRecorder`, see tulip_spike/recorder.py) and
EpisodeMonitorModule, starts an episode over RPC, jogs the hand and works the gripper for a
few seconds, saves the episode, records a second one and discards it, stops everything and
reads the recording back from disk.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import session  # noqa: E402  (sets the environment before dimos loads)


def describe(recording: Path) -> None:
    """Print the recording directory, its schema and every stream's message count."""
    print(f"\nrecording directory: {recording}")
    for path in sorted(recording.iterdir()):
        print(f"  {path.name:16s} {path.stat().st_size / 1e6:8.2f} MB")
    schema = json.loads((recording / "schema.json").read_text())
    print("schema.json keys:", sorted(schema))
    print("  observation:", {k: (v["stream"], v["dtype"], v["shape"]) for k, v in schema["observation"].items()})
    print("  action:", {k: (v["stream"], v.get("source_kind")) for k, v in schema["action"].items()})
    print("  episodes:", schema.get("episodes"), " sync:", schema.get("sync"), " metadata:", schema.get("metadata"))
    statuses: list[dict] = []
    if (recording / "recording.mcap").exists():
        from mcap.reader import make_reader

        with (recording / "recording.mcap").open("rb") as file:
            reader = make_reader(file)
            summary = reader.get_summary()
            stats = summary.statistics
            print(f"mcap: {stats.message_count} messages, {(stats.message_end_time - stats.message_start_time) / 1e9:.1f} s")
            for channel_id, channel in sorted(summary.channels.items(), key=lambda item: item[1].topic):
                schema_name = summary.schemas[channel.schema_id].name if channel.schema_id else "-"
                count = stats.channel_message_counts.get(channel_id, 0)
                print(f"  stream {channel.topic:28s} {count:6d} messages  encoding {channel.message_encoding:10s} type {schema_name}")
            for _schema, channel, message in reader.iter_messages(topics=["status"]):
                statuses.append(json.loads(message.data))
    else:
        import sqlite3

        db = sqlite3.connect(recording / "recording.db")
        tables = [row[0] for row in db.execute("select name from sqlite_master where type='table' order by name")]
        print("sqlite tables:", tables)
        for table in tables:
            count = db.execute(f'select count(*) from "{table}"').fetchone()[0]
            print(f"  table {table:36s} {count:6d} rows")
    print("episode events on the status stream (this is where the task text lives):")
    for status in statuses:
        print("  ", status)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--format", default="mcap")
    parser.add_argument("--task", default="Put the block in the bin")
    parser.add_argument("--fps", type=int, default=15, help="simulated camera rate")
    parser.add_argument("--prime-gripper", action="store_true",
                        help="command the gripper once before the first episode")
    args = parser.parse_args()

    from tulip_spike.blueprint import b601_bench
    from tulip_spike.probe import BenchProbe
    from tulip_spike.recorder import RECORDER_BINARY

    if not RECORDER_BINARY.exists():
        raise SystemExit(f"recorder binary missing: {RECORDER_BINARY} (see README, 'Recorder binary')")
    recording = session.SPIKE_DIR / "recordings" / f"episode_{args.format}_{datetime.now():%Y%m%d_%H%M%S}"
    jog_start = [0.0, -1.61, -1.63, 1.5, 0.0, 0.0]
    blueprint = b601_bench(
        scan_joints=jog_start, recording=recording, recording_format=args.format, task=args.task,
        camera_fps=args.fps,
    )
    with session.running(blueprint) as coordinator:
        probe = coordinator.get_instance(BenchProbe)
        episodes = coordinator.get_instance("episodes")
        session.wait_for(lambda: probe.counts()["color_image"] > 15, 60, "camera frames")
        print("status before:", episodes.get_status())
        if args.prime_gripper:
            # The coordinator's command stream only names joints that have been commanded; the
            # dataset's action needs the gripper in it from the first frame of an episode.
            probe.gripper(1.0)
            time.sleep(1.0)
        started = time.time()
        print("start ->", episodes.command("start"))
        probe.jog([0.02, 0.0, 0.0], [0.0, 0.0, 0.0], 2.0)
        probe.gripper(0.0)
        probe.jog([0.0, 0.02, 0.0], [0.0, 0.0, 0.0], 2.0)
        probe.gripper(1.0)
        probe.jog([0.0, 0.0, 0.0], [0.0, 0.0, 0.3], 1.0)
        print("save ->", episodes.command("save"), f"after {time.time() - started:.1f} s")
        time.sleep(0.5)
        print("start ->", episodes.command("start"))
        probe.jog([-0.02, 0.0, 0.0], [0.0, 0.0, 0.0], 1.0)
        print("discard ->", episodes.command("discard"))
        time.sleep(1.0)
        print("live counts while running:", probe.counts())
    describe(recording)


if __name__ == "__main__":  # DimOS workers re-import the main script
    main()
