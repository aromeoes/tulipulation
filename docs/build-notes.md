# Build notes

Started 2026-11-17. Simulation only. Branch `tule/feat/app` (from `tule/spike/sim-bench`).

## How it is put together

| Part | Where | What |
|---|---|---|
| Page | `frontend/` (`index.html`, `app.js`, `bus.js`, `assets/`) | The approved Paper mockup made real. Three.js r128 and dim-app from CDNs, as the mockup and Mustafa's app do |
| App server | `server/` (`main.py`, `api.py`) | Python, standard library only: serves the page and the app's API (`api/...`): project store, the open project's launch config |
| Manifest | `dimos.yaml`, `icon.svg`, `flake.nix` | The app's contract with Desktop; `nix build .#dimosApp` gives `bin/dimos-app-server` |
| DimOS package | `src/tulipulation/` | Bench scene, arm table, the blueprint generator (`generator.build(project)`), registered as `tulipulation.project` (entry point `dimos.blueprints`) |
| Desktop | `desktop/run.sh`, `desktop/zenoh_hub.py` | Start and stop Tulipulation's own Desktop (separate home, port 5575) and its bus hub |
| Story checks | `tests/stories/` | Headless Chromium over the DevTools protocol against the running simulation; results read back from DimOS |

## Run it from a clean checkout

```bash
# 1. a Desktop home of its own (never ~/.dimos, never `dimos-desktop setup --home`)
H=~/dimos/dim-playground/desktop-home
mkdir -p $H/desktop/bin $H/apps            # binary: dimos-desktop v0.2.279 from dimos-desktop-releases (sha256 checked)
# config.yaml: desktop.port 5575, desktop.shell_port 5576, start_on_boot false, dimos.dir $H/dimos,
#              zenoh.connect tcp/127.0.0.1:7477, zenoh_gateway.external_port 7458, recordings.dir $H/recordings
# 2. DimOS for it: tag desktop-gateway-v8.5.1
git clone https://github.com/dimensionalOS/dimos $H/dimos && cd $H/dimos && git checkout desktop-gateway-v8.5.1
~/.local/bin/uv sync --extra manipulation --extra mapping --extra apriltag --extra cuda --extra learning --no-default-groups
~/.local/bin/uv pip install --python .venv/bin/python -e ~/dimos/dim-playground/tulipulation-app   # the blueprint package
# 3. the app: linked into the Desktop home; `result` -> dev-result runs the working tree (or `nix build .#dimosApp`)
ln -sfn ~/dimos/dim-playground/tulipulation-app $H/apps/tulipulation
# 4. start (plain processes, pids in $H/*.pid), open http://127.0.0.1:5575/?app=tulipulation
desktop/run.sh start        # stop: desktop/run.sh stop
# 5. story checks
$H/dimos/.venv/bin/python -m pytest tests/stories -q -p no:cacheprovider
```

`tools/gw.py` is a shell helper for the gateways (status, launch, stop, rpc, app-restart).

## Decisions

| Decision | Why |
|---|---|
| DimOS checkout at `desktop-gateway-v8.5.1`, not main `6dfbb4f` | Desktop 0.2.279 runs the checkout's own gateway; main's gateway (API 8.0) lacks `msgs.js`, which pages need to decode topics. The tag is main minus one xArm commit plus the gateway |
| A server beside the page | The project store, the API key file, hardware detection and LeRobot export cannot be done by a static page |
| The project reaches the blueprint through a file | The Launcher launches a blueprint by name; `tulipulation.project` reads `~/.local/state/tulipulation/active-project.json` (written by the server right before the launch) at import and builds itself from it |
| Start pose and home pose differ (B601) | Start: hand over the table pointing down, where the twist jog works. Home (`go_home`): the pose whose wrist picture is upright and shows the whole bench (spike finding) |
| Jog speed per arm | B601: 2.5 cm/s and 0.3 rad/s. At 6 cm/s its first three joints (0.2 rad/s limit) saturate and the hand leaves the axis (measured: "left" moved 0.7 cm of 7.2; at 2 cm/s 4.2 of 7.2) |
| Bench objects: duck, block (4.5 cm cube), bottle, bin | The stories name a block; the spike's mug cannot be grasped. Duck at (0.33, 0.17), block at (0.36, -0.15), bottle at (0.50, 0): inside the B601's reach |
| The band names the mode at all times | In RECORDING, REPLAY and E-STOP the band's label changes (as in the mockup); a SIMULATION tag stays at its right end (story S1) |
| Paper look kept instead of Desktop's theme tokens | The owner approved the Paper design; Desktop's app rule 8 (follow the saved skin) is not followed |

## Episodes and recordings (slice 2)

| Step | How |
|---|---|
| Recorder | Stock `CollectionModule` (as `BenchRecorder`, with depth, camera info, teleop commands, object poses and tf added as ports) + stock `EpisodeMonitorModule`, format SQLite. It records the whole run into one file: the **session**, under the app's data folder (`sessions/<project>/<time>/recording.db`), removed at the next launch |
| Record / Discard | The page calls `EpisodeMonitorModule.command("start" / "discard")` |
| Finish | The page asks the server what `[start, now]` of the session holds (`api/recording/preview`): duration, bytes, and per stream the type, rate and message count |
| Save | `command("save")`, then the server copies `[start, end]` of every stream into `<recordings>/<project>/<task>--<episode>.db`: same tables and stream registry as the session, two `status` events (start, save) with the episode's own task label. Name, note and task are kept in the project's `episodes.json` |
| List | From the server (file size, streams, warnings computed at save: missing or slow streams, no joint commands) |
| Replay | The server hands the page the episode's joint states and object poses (LCM bytes, decoded in the page with the gateway's `msgs.js`) and its pictures as JPEG; the 3D view and the camera panel draw them. Live streams are not drawn meanwhile; teleop, the recorder and the agent are locked |
| LeRobot export | The server merges the task's episode files into one collection (`recording.db` + the session's `schema.json`) and runs `dimos imitation prepare <dir> --output <recordings>/../datasets/<name>` |

## New code where no DimOS or Desktop primitive fitted

| What | Why nothing stock fitted |
|---|---|
| `desktop/zenoh_hub.py` | See "RPC isolation" below |
| `tulipulation/host.py` | DimOS applies host changes with `sudo` at start when there is no terminal; this makes them report-only for our runs |
| `tulipulation/generator.py`, `arms.py`, `bench.py`, `project.py` | DimOS has no call that composes a blueprint from chosen parts; each arm needs its own model, tip frame, gripper task and poses |
| Web keyboard teleop (in `frontend/app.js`) | `KeyboardTeleopModule` is a pygame window. The page publishes what it publishes: `ee_twist_command` (TwistStamped) and `gripper_command` (Float32), through the zenoh gateway, only while a key is held, with a deadman stop value |
| `server/episodes.py` (cut, list, replay data, merge) | The recorder has one task string and one file per launch, no episode name or note, and no start / stop of a file at runtime (spike finding) |
| Three.js view of the simulator's state | Drawn from `coordinator_joint_state`, `body_poses` (MujocoSimModule's `tracked_bodies`, stock) and `tf` (camera frames) |

## Problems found in DimOS and Desktop

| # | Problem | Where | What we do |
|---|---|---|---|
| 1 | **RPC is not isolated between runs.** RPC keys are `dimos/rpc/<Module>/<method>` whatever the zenoh domain, and sessions find each other by multicast on the loopback: two DimOS runs on one machine execute each other's RPCs for same-named modules (seen: another agent's simulation started and stopped this app's modules). A simulation would answer, and send, the RPCs of a real stack | `dimos/protocol/rpc/zenohrpc.py`, zenoh scouting defaults | Every DimOS process of this app (Desktop's dimos gateway and all it launches) scouts on a private multicast group (`ZENOH_SCOUT_ADDR=224.0.0.224:7476`, set by `desktop/run.sh`). Verified: the gateway's RPCs reach only our run |
| 2 | Desktop's own zenoh session cannot be moved to another scouting group, and a zenoh router does not route between two peers | Desktop 0.2.279 (`zenoh:` has only namespace, connect, gossip) | `desktop/zenoh_hub.py`: two unlinked sessions, one on the private group, one a router only Desktop dials (`zenoh.connect`); it copies publications of `dimos-domains/tulipulation-*/**` both ways and the gateway's events toward Desktop. Queries are never copied |
| 3 | Streams of un-domained runs share keys (`dimos/<topic>/<type>`): a page's jog would reach any stack on the bus | DimOS default | Simulated runs use `zenoh_domain=tulipulation-sim`; the page and its `dimos.yaml` permissions name only `dimos-domains/tulipulation-sim/...` |
| 4 | At start DimOS runs `sudo prlimit` and writes under `/etc` when there is no terminal (and `sudo -n` works on this machine) | `system_configurator` | `tulipulation/host.py` (report only) |
| 5 | `ManipulationModule.get_state` through the gateway loses the pose: `end_effector_pose` arrives as `{frame_id, ts}` | gateway JSON encoding of `PoseStamped` | The page computes the tip pose from the joint state (forward kinematics of the drawn arm) |
| 6 | The B601's twist jog leaves its axis and is slow (first three joints 0.2 rad/s) | `eef_twist` task + B601 limits | Slower jog for the B601 (see Decisions); measured numbers in `tests/out/T1_moves.json` |
| 7 | A fresh Desktop home has no Recordings / Controller apps, and its migrations run steps written for a real install ("link dimos-desktop onto PATH", "turn on nix-command") | Desktop 0.2.279 `serve --home` | Checked that `~/.local/bin/dimos-desktop`, `~/.claude/skills`, the systemd units and `~/.dimos/config.yaml` were unchanged after the first start |
| 8 | `dimos-desktop serve` re-executes itself: the pid of the started process is not the server's | Desktop | `desktop/run.sh` records the pid that listens on the port |
| 9 | Stopping Desktop leaves its dimos gateway running, and the old gateway keeps its old environment | Desktop (documented) | `desktop/run.sh stop` stops this home's gateway by pid |
| 11 | The recorder writes about 11 MB/s for as long as the blueprint runs (float depth at 30 Hz, lz4), not only during episodes | `CollectionModule` / `RustRecorder`: no start and stop at runtime, no rate limit per stream | The session file is scratch: episodes are cut out of it, and it is deleted at the next launch. An open workbench still grows by about 40 GB an hour: needs a recorder that can be paused, or depth left out (owner's decision) |
| 12 | `coordinator_joint_command` has no messages until the arm is first commanded; an episode without motion has no actions | coordinator | The save dialog warns ("no joint commands") |
| 10 | The first launch downloads `mobileclip_blt.ts` (572 MB) into the DimOS checkout's folder | ultralytics, via ObjectSceneRegistrationModule | Left there (git-untracked in the checkout) |
