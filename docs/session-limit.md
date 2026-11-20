# The recorder's session and its ceiling

While a project runs, DimOS's recorder writes every stream into one SQLite file, the **session**
(`<app data>/sessions/<project>/<launch time>/recording.db`). Saving an episode copies its time range out of the
session into a file of its own in the recordings folder. Before 2026-11-20 the session only grew: about 11 MB a
second on the Legion, 4.8 MB a second on the server without a GPU, and a project left running filled the disk.

Now the session has a ceiling (10 GB unless set otherwise) and in practice stays far below it: between episodes
it holds the last minute of the run.

## What the session is needed for

| Reader | What it reads | Needs older data? |
|---|---|---|
| Finish (the save dialog's preview) | Counts, rates and bytes of `[start, end]` | No |
| Save (the cut) | Every stream's rows in `[start - 0.25 s, end + 0.25 s]`, and for the sparse command stream the last command of each joint before the start | Only those commands |
| LeRobot export | `schema.json` beside the session (now copied into the project at every save) | No |
| Replay, the recordings list, the cloud upload | The saved episode files, never the session | No |
| The watch memory (A5) | A folder of its own beside the session (`<session>-memory`, text, small) | No |

Nothing reads the session's past. There is no "save the last N seconds".

## Why not record only between Record and Finish

It would be the simplest design, and DimOS's recorder does not allow it: the native `dimos-memory-recorder` is
started with the blueprint, its whole configuration is a path, the number of encoder threads and the list of
streams, and it has no pause, no start on an event and no pre-roll. Its Python side refuses a path that exists
(`on_existing` is fixed to error for collection). DimOS's own collection flow is the one the app uses: record
everything, mark episodes with the episode monitor's events, split afterwards.

Starting and stopping the recorder per episode would be a module of ours around the native process. What it
would lose: the quarter second before the start, the commands in force when the episode begins (an arm that is
held has none inside the episode), the first second of slow streams (camera info is sent once a second), an
immediate start (a process has to come up and subscribe), and episodes started on the headset, where the monitor
changes state by itself. About two days with the checks, against the half day of what was built.

## What DimOS's recorder offers for retention

Nothing: no time or size limit, no ring, no rotation into segments, no rate per stream. What it has is a codec
per stream (`lcm`, `jpeg`, `lz4+lcm`), which the app already uses (JPEG for colour, lz4 for depth).

## What was built: the server keeps the session small (`server/session.py`)

The recorder's file is an ordinary SQLite database in write-ahead mode, which two processes can write in turn. A
thread of the app's server works on it from outside, every two seconds:

| Rule | How |
|---|---|
| Rows that belong to no episode go when they are older than 60 s | `delete` in transactions of about 6 MB. SQLite puts the freed pages on its free list and the recorder's next rows go into them: the file stops growing. No second file, no restart of the recorder |
| An episode's rows are held | From the monitor's `start` event (the recorder writes the monitor's events into the session's `status` stream, so the session itself says when an episode is on) until it is saved and cut, or discarded. An episode that waits in the save dialog is held for as long as the dialog is open |
| The seconds after an episode's end are not its own | The page's Finish tells the server the end; later rows go again after 60 s while the dialog is open |
| The latest commands stay | The newest 3000 rows of the command stream older than the kept minute are never deleted: the cut carries each joint's last command into the episode |
| A ceiling of 10 GB | A setting. With no episode the session stays under 80 % of it (the kept minute shrinks, down to 15 s, if a minute is more than that). An episode is ended when what is in use reaches 85 % of the ceiling less the log's file and less 15 s of the recorder's writing (about 8.3 GB of 10): the rest is for the write-ahead log and the seconds after it |
| When the project stops, the folder goes | The gateway says no run of this app is up and nothing was written for 10 s: the `sessions` folder is removed. A launch that never ran is removed after 15 minutes |
| On btrfs the session is written in place | The folder gets the No_COW attribute before the recorder starts (what `chattr +C` does; other filesystems refuse it and write in place anyway). Without it btrfs writes every changed page somewhere new and compresses it, and deletes that take 1 ms took up to a second now and then |
| The same on real hardware | The keeper knows nothing about the streams: it reads their list from the session. Seen on a Camera only run (the real variant on the mock connection with the real OAK, 1.5 MB a second): after five minutes the session was 0.2 GB on disk with 0.09 GB in use, 283 MB deleted in 455 transactions of 0.7 ms. Not measured on the real arm |

The recorder is never restarted, paused or reconfigured. Its connection waits up to five seconds for the file
(rusqlite's default); a delete holds it for about a millisecond. Three settings of the server's own connection
make it so, each found the hard way:

| Setting | Without it |
|---|---|
| `secure_delete=OFF` | Arch's and Debian's SQLite overwrite deleted pages with zeros: deleting 10 MB wrote 10 MB, a delete took 10 ms, the write-ahead log grew by hundreds of megabytes after a large episode |
| `synchronous=NORMAL` | Every delete waited for the disk: up to a second with the file held |
| `wal_autocheckpoint=0` | A checkpoint started from the server races the recorder's writes, never finishes and keeps the recorder's own out: the log grows without end. The recorder alone checkpoints, and the server never checkpoints at all. An earlier version started the log over (a truncating checkpoint) when its file had passed 64 MB: in a later run that held the recorder for 10 to 15 seconds at a time and episodes lost those seconds, so it was taken out. The log's file keeps the size of its largest moment (a long cut) until the project stops; it is counted against the ceiling |

A delete that holds the file longer than 150 ms ends the pass (the disk is busy; the next pass goes on), and
between two deletes the server waits twice as long as the delete took.

### An episode larger than the ceiling

| Moment | What happens |
|---|---|
| The session reaches 65 % of the ceiling while an episode is recorded | The episode's clock turns amber and counts down ("ends in 3:10"), and a notification says that the episode is ended at about 8.3 GB and that finishing before then lets you choose its end |
| It reaches the point above | The server ends the episode there: its rows stay held, the seconds after it are let go. The page opens the save dialog with the warning "ended at the session limit (10 GB)". Save or Discard as usual |
| Nobody has the page open (an episode started on the headset) | The same end is applied when the episode is saved: `end` is cut to where it was ended |

Nothing of an episode is ever deleted while it is recorded or waits to be saved; an episode cannot go on past
its share. At 10.3 MB a second (the Legion, the arm at its start pose) that is an episode of about 13 minutes, and about
4 minutes at 35 MB a second (the same bench when the camera looks at the table from close by: depth then does
not compress, and the kept minute between episodes is 2.1 GB instead of 0.6); at the server's 4.8 MB
a second about 28 minutes; with the real OAK (1.5 MB a second) about an hour and a half. Depth is 95 % of it
(see below). Only the 3 GB and 0.6 GB ceilings were run to their end; the 10 GB one was not.

### Settings

| Setting | Default | Where |
|---|---|---|
| Ceiling | 10 GB | `PUT api/session {"limit_gb": 10}` (stored in the app's `settings.json`), or the environment variable `TULIP_SESSION_LIMIT_GB` for a server. At least 0.5 |
| Seconds kept between episodes | 60 | `{"idle_keep_s": 60}` or `TULIP_SESSION_IDLE_KEEP_S`. At least 15 |

`GET api/session` says what is going on: `limit_bytes`, `bytes` (on disk: database, log, watch memory),
`used_bytes` (pages in use), `write_bytes_s`, `freed_bytes`, `deletes`, `mean_delete_ms`, `slowest_delete_ms`,
`waited_for_recorder`, the `episode` being held (`start`, `end`, `warn`, `seconds_left`, `capped`) and `error`.
`GET api/state` carries the two settings as `session`.

A file does not shrink: a ceiling lowered while a project runs holds for what is in use, and for the file from
the next launch.

## Measured on the Legion (2026-11-20, Story bench in simulation, RTX 5070)

Before (no ceiling), 16 minutes with two episodes saved (20 s at minute 4, 45 s at minute 10):

| | 1 min | 2 min | 5 min | 10 min | 15 min | 16 min |
|---|---|---|---|---|---|---|
| Session on disk | 1.0 GB | 1.7 GB | 3.6 GB | 6.5 GB | 10.0 GB | 10.7 GB |

10.9 MB a second on average, without end. Saving the second episode took 65 s: the cut reads the whole session.

After, the same 16 minutes and the same two episodes, ceiling 10 GB (the default):

| | 1 min | 2 min | 5 min | 10 min | 15 min | 16 min |
|---|---|---|---|---|---|---|
| Session on disk | 0.61 GB | 0.72 GB | 0.74 GB | 0.74 GB | 0.82 GB | 0.82 GB |

| | |
|---|---|
| Largest size in 16 minutes | 0.82 GB (the database 0.80 GB, the write-ahead log 0.02 GB): 8 % of the ceiling, 13 times less than before, and flat |
| Deleted meanwhile | 9.5 GB in 4763 transactions that held the file for 2.2 ms on average. Ten of them took longer than 150 ms, the longest 1.1 s (the disk was busy; the pass ends there) |
| The two episodes | Saved in 1.0 s and 1.1 s (211 MB and 468 MB). Depth and colour at 30 Hz, joints at 100 Hz, no warnings; the longest time between two messages of a stream is one period (35 ms for pictures, 11 ms for joint states) |
| Holes in the recording | None in 950 s: read from the live session every 5 s, no stream (joint states, colour, depth) was silent for more than 0.25 s |
| The recorder | Never waited for the file longer than its limit (`waited_for_recorder` 0) |
| After Stop | The session folder was gone within 20 s |

### Holes: why the three connection settings matter

The first version of the keeper lost data, and the size table did not show it. Read from the live session over
five minutes each (`tests/manual/session_holes.py`):

| Keeper | Joint states | Colour | Depth |
|---|---|---|---|
| Off (nothing deleted) | 98.4 Hz, no hole | 29.5 Hz, no hole | 29.5 Hz, no hole |
| First version (deleted pages overwritten with zeros, cold pages read while holding the file) | 85.2 Hz, 19 holes, 35 s silent, longest 7.7 s | 2 holes, 8.6 s silent | 2 holes, 2.9 s silent |
| As built, 5 minutes right after clearing a 3 GB backlog | 97.4 Hz, one stall (0.4 s and 2.1 s) | no hole | no hole |
| As built, the 16 minutes above | 99.5 Hz, no hole | 29.8 Hz, no hole | 29.8 Hz, no hole |

When the recorder cannot write for more than about a second its input queues overflow and the fast streams lose
messages. Short stalls like the one in the third row are also in episodes recorded before the keeper existed
(6 of about 100 episodes saved on 2026-11-19 have a silence of 0.3 to 1.5 s in a stream): the disk here is btrfs with
compression, which stalls a writer now and then. The episode check (`test_session_limit.py`) now looks for holes
in the pictures of the episode it saves.

### The ceiling at work: 3 GB, an episode left running

To see an episode reach its share without waiting 13 minutes, the ceiling was set to 3 GB and an episode started
at minute 2 was never finished (11 minutes, two ordinary episodes before and after):

| Second | Session on disk | What |
|---|---|---|
| 60 | 0.54 GB | idle, the last minute |
| 120 | 0.54 GB | the episode starts |
| 240 | 1.13 GB | recording; "154 s left" |
| 324 | 2.0 GB | warned: 204 s into the episode, "58 s left" |
| 370 | 2.46 GB | "11 s left" |
| 379 | 2.55 GB | ended by the server at 85 % of 3 GB: 258.8 s, 2.50 GB, with the warning "ended at the session limit (3 GB)". (The final version ends it about 0.17 GB earlier, so that the 15 s kept after it also fit under the ceiling) |
| 392 | 2.84 GB | saved in 12.7 s; the largest moment of the run (the log grew to 0.13 GB during the copy) |
| 420 to 655 | 2.74 GB on disk, 0.64 GB in use | the file keeps its size and is reused; the third episode (30 s) saved in 1.1 s. (In this run the log was started over once after the save, which the final version no longer does: with it the 0.13 GB of log stay, 2.84 GB on disk) |

| | |
|---|---|
| Largest size | 2.84 GB under the 3 GB ceiling |
| Deletes | 6.0 GB in 2652 transactions, 1.3 ms each on average, the longest 166 ms |
| The ended episode | Every picture is there (depth and colour at 30 Hz, longest time between two 35 ms). The joint states have holes: see below |

### What is not solved: the recorder falls behind now and then

In two of the three long runs the 100 Hz streams lost messages for some seconds while the pictures did not:

| Run | Where | What |
|---|---|---|
| 3 GB run, session written the btrfs way | seconds 540 to 600 | joint states: 20 holes, 21 s silent, longest 4.5 s; saving a 30 s episode took 27 s |
| 3 GB run, session written in place | seconds 337 to 346, and 389 | joint states: 7 holes, 10.7 s silent, longest 3.5 s, inside the long episode |
| 16 minutes at the default | nowhere | no hole |

In the second case nothing was being deleted at that moment (the episode held everything), and the rows around
the hole reached the recorder 5 to 9 seconds late: the recorder itself was behind, and its queue for the fast
stream overflowed. The same kind of silence is in episodes saved the day before, without any keeper. So the
recorder (or the disk under it) stalls by itself from time to time. All three cases here were with a session file
of 2 GB or more; with the file small, 16 minutes of steady deleting had no hole. Whether the size matters was not
established, and what stalls the recorder was not found. An episode saved with such a hole says so only through a lower rate (the save dialog
warns under 30 Hz for joint states); a check for holes at save time would be a small addition.


## What takes the space, and the cheap wins not built

Per second of a simulated run (640x480, 30 pictures a second), read from the running session:

| Stream | Rate | Each | MB/s | Share |
|---|---|---|---|---|
| `depth_image` (float32 metres, lz4) | 30 Hz | 324 kB | 9.72 | 95 % |
| `color_image` (JPEG) | 30 Hz | 14.8 kB | 0.45 | 4.4 % |
| joint states, commands, tf, object poses, buttons | 50 to 120 Hz | 0.1 to 0.3 kB | 0.07 | 0.6 % |

Depth is nearly all of it, and how much it is depends on the view: lz4 gets a float picture down to a quarter or
a third when much of it is the far plane (324 to 400 kB in the session above), and not at all when the camera
looks at the table from close by: an episode saved on 2026-11-18 has 1229 kB per depth picture, the raw size.
That is 37 MB a second at 30 pictures, and it is why the server without a GPU writes 4.8 MB a second at only 5
pictures a second.

The same pictures as 16-bit millimetres (what the real OAK sends), with the same lz4, tried on stored pictures
(not built):

| Depth picture | float32 + lz4 (today) | 16-bit mm + lz4 | 16-bit mm + zstd |
|---|---|---|---|
| Close view of the table (the incompressible case) | 1229 kB | 40 kB | 13 kB |
| The view of the session above | 400 kB | 13 kB | not tried |

| Cheap win | Saves | Cost |
|---|---|---|
| Depth recorded as 16-bit millimetres | About 30 times less depth in both views tried: a session of about 1 MB a second instead of 10 to 37 | A small module of ours in front of the recorder's depth port that converts the picture (the simulator publishes float metres). Whoever reads an episode's depth has to take millimetres: DimOS's image type carries the format (`DEPTH16`), the LeRobot export and replay would need a look. Depth beyond 65 m and steps finer than 1 mm are lost. Perhaps half a day with checks |
| Depth recorded at 10 Hz, colour at 30 | Two thirds of the depth | The recorder has no rate per stream: the same small module could drop pictures. Episodes then have depth at 10 Hz |
| No depth between episodes | Almost everything while nobody records | Not possible with the stock recorder (a stream cannot be switched on at Record), and the keeper already brings the idle session down to one minute |

The first one is the one to do next if disk or upload size matters: it would also make the episodes themselves
about 20 times smaller (a 45 s episode is 436 MB today).
