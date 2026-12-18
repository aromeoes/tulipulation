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
| Bench objects: block (3.5 cm), box, can, bin | The spike's final set: what DimOS's official pick skill takes (B601 and OpenYAM 3 of 3 each, xArm7 the block only). One scene, a placement table per arm (`bench.LAYOUT_FOR`): the OpenYAM needs the objects 3 cm nearer the centre line. The duck, mug and bottle were dropped |
| The band names the mode at all times | In RECORDING, REPLAY and E-STOP the band's label changes (as in the mockup); a SIMULATION tag stays at its right end (story S1) |
| Headset teleop is a project option | It adds DimOS's `ArmTeleopModule` and a `teleop_ik` task and changes the coordinator class, so turning it on restarts the project |
| Paper look kept instead of Desktop's theme tokens | The owner approved the Paper design; Desktop's app rule 8 (follow the saved skin) is not followed |

## Episodes and recordings (slice 2)

| Step | How |
|---|---|
| Recorder | Stock `CollectionModule` (as `BenchRecorder`, with depth, camera info, teleop commands, object poses and tf added as ports) + stock `EpisodeMonitorModule`, format SQLite. It records the whole run into one file: the **session**, under the app's data folder (`sessions/<project>/<time>/recording.db`), removed at the next launch |
| Record / Discard | The page calls `EpisodeMonitorModule.command("start" / "discard")` |
| Session size | The server keeps the session to its last minute and under a ceiling of 10 GB, from outside the recorder (`server/session.py`, `docs/session-limit.md`); the folder goes when the project stops |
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
| 11 | The recorder writes about 11 MB/s for as long as the blueprint runs (float depth at 30 Hz, lz4), not only during episodes | `CollectionModule` / `RustRecorder`: no start and stop at runtime, no rate limit per stream | The session file is scratch: episodes are cut out of it. Since 2026-11-20 the app's server keeps it to the last minute and under a 10 GB ceiling by deleting old rows from outside the recorder, and removes it when the project stops (`docs/session-limit.md`). Upstream would still do well to offer a retention setting and a pause |
| 12 | `coordinator_joint_command` has no messages until the arm is first commanded; an episode without motion has no actions | coordinator | The save dialog warns ("no joint commands") |
| 10 | The first launch downloads `mobileclip_blt.ts` (572 MB) into the DimOS checkout's folder | ultralytics, via ObjectSceneRegistrationModule | Left there (git-untracked in the checkout) |

## What should change upstream in DimOS (from the spike, `spike/README.md`)

| # | Change | Where |
|---|---|---|
| 1 | Give the planning scene a valid value for joints it does not plan with: clamp RoboPlan's default into the joint's limits, or feed the gripper joint state into the world. Today any robot whose finger joint excludes 0 cannot plan | `RoboPlanWorld` |
| 2 | Ship the three hand exclusion pairs (or an SRDF) with the OpenYAM model config | `openyam/config.py` |
| 3 | Say which check failed and for which joint or link pair. "Invalid start configuration" names neither; finding it took a standalone script | `roboplan_planner.py` `_plan_group` |
| 4 | `RobotModel.with_joint_position_limits` on a view with renamed joints wants the name before the rename (`joint7`, not `arm/joint7`); `with_joint_velocity_limits` already handles this | `dimos/robot/assets/model.py` |
| 5 | A simulated OpenYAM: the vendor MJCF has no actuators, and `open_at="lower"` only fits the real motor | `openyam` blueprints, `dim_description` |
| 6 | Offer each parallel-jaw grasp also turned half a turn (or pick the turn the wrist can reach) | `HeuristicGraspModule` |
| 7 | A grasp aim and a `GripperConfig` for the OpenYAM, so the grasp check can run | `openyam/config.py` |
| 8 | Wait until the arm has arrived (measured, not commanded) before the relative last leg of a pick, or make that leg absolute | `PickAndPlaceModule._servo`, trajectory task |
| 9 | Give out what a Damiao motor reports: its state (enabled, or which fault: the high nibble of byte 0, dropped today by the decoder, while every state frame clears `fault`), both temperatures and the time of its last frame, per motor, as an RPC or a stream of the connection. Tulipulation listens on the bus itself for its Motors panel (`motor_health.py`) | can_motor_control damiao-codec `decode_state`, `DamiaoConnection` |

Not tested: whether DimOS's real-arm OpenYAM blueprints (`openyam-planner-coordinator`) fail the same way on main
`6dfbb4f`. They use the same model config and the same planner, so cause 1 and 2 should apply; `openyam-anvil-arm`
ran that blueprint on the real arm in October on an older DimOS. Nothing was run on hardware here.

## Slices 3 and 4, headset, cloud: what was added

| What | Where | Why no primitive fitted |
|---|---|---|
| `PlannerDoor` | `tulipulation/planner.py` | `ManipulationModule` unchanged plus JSON RPCs over `ManipulationOperator`, the facade DimOS's viser panel drives in-process: target evaluation, plan (joint / pose / Cartesian), execute, cancel, clear. The module's own RPCs take DimOS message objects and there is no RPC for the evaluation |
| `AgentChat` | `tulipulation/agent_chat.py` | The agent's streams (`human_input`, `agent`, `agent_idle`: what `dimos humancli` uses) carry LangChain messages a browser cannot decode; this keeps the conversation as JSON. It adds no prompt and no skill |
| Agent prompt notes | `tulipulation/prompts.py` | DimOS's `MANIPULATION_AGENT_SYSTEM_PROMPT` plus the bench: scan with the whole word list, the block is "cube", the bin is fixed at (0.17, 0) and shows up as "black box", place at z 0.08, check the gripper after a pick |
| `BenchSim` | `tulipulation/bench_sim.py` | `MujocoSimModule` publishes one camera; this registers the project's other cameras with the same engine (streams `cam1_*` ...), and adds `move_body` |
| Mounts | `tulipulation/mounts.py` | Six numbers per camera to a MuJoCo camera pose, on the gripper or on the table; each arm's stock wrist camera is a mount (reproduced to under 0.5 mm) |
| `Primer` | `tulipulation/primer.py` | The coordinator's command stream names a joint only while a task commands it; one invisible twist and "open" at start make every joint appear once |
| Carried commands in a cut episode | `server/episodes.py` | Same reason: the last command of every joint before the episode is copied to its first instant, as DimOS's dataset preparation does inside one recording |
| `BenchTeleopCoordinator` | `tulipulation/headset.py` | `TeleopControlCoordinator` plus the `tf` output |
| Hardware detection | `server/hardware.py` | DimOS has none. USB ids and device names from sysfs only; nothing is opened |

## More problems found (slices 3, 4, headset)

| # | Problem | Where | What we do |
|---|---|---|---|
| 13 | `scan_objects` answers ids and names only: no position, no score. An agent cannot tell two "cube" detections apart or find the bin | `PickAndPlaceModule` | The prompt gives the bin's fixed position; the scan uses the whole word list so labels compete |
| 14 | Scanning for one word alone labels other things with it (a scan for "brown box" named the block) | OWLv2 at confidence 0.07 | Prompt note: always scan with the whole list |
| 15 | `pick_object` says "Pick complete" with nothing held, and then refuses the next pick ("Still holding") until a `place_at` | `PickAndPlaceModule` | The story check reads the simulator's truth; prompt note to check the gripper |
| 16 | `place_at` above z 0.10 over the bin fails IK on the B601 | reach | Prompt: z 0.08 |
| 17 | Raw pictures through the zenoh gateway: three cameras arrive at about 2 pictures a second each in the page (one camera: about 12) | uncompressed `sensor_msgs.Image` relayed to the page | None. A JPEG stream per camera for the page would fix it |
| 18 | The headset page's certificate folder and port are fixed in code (`assets/teleop_certs`, self-signed) | `WebXRTeleopModule` | Port set to 8453 by config; the QA sheet says how to put the Tailscale certificate in that folder |
| 19 | A planned move started within 0.3 s of the last jog key is preempted by the jog task and does not run | task priorities | Wait a moment before Go |
| 20 | This machine already has a stored Dimensional Cloud login, so the gateway reports "signed in" in a fresh Desktop home | DimOS cloud credential store | Reported in `docs/qa-cloud.md`; nothing was uploaded |

## Camera calibration (H5) and the story videos (2026-11-18)

| What | Where | How |
|---|---|---|
| Calibration module | `tulipulation/hand_eye.py` | seeed-arm-web's hand-eye solver and capture step, copied; RPCs instead of agent skills, one camera per call, a fixed camera from one look at the tag whose place is known |
| The camera's pose for perception | `tulipulation/camera_pose.py` (`CameraPoses`) | Publishes hand <- camera (gripper) or world <- camera (fixed) on tf from the project: the calibration once there is one, the mount's numbers until then |
| The simulator's own camera pose | `tulipulation/bench_sim.py` | No longer published under the camera's frame: only as `<camera>_truth_optical_frame`, which the app never reads (the checks do, to judge the calibration) |
| Guided step | `frontend/calibrate.js` | Chooses joint poses around home from which the tag would be inside the picture (tried on the arm model in the page with the camera's current believed pose), visits up to 14 through the planner, captures at each, solves, shows the pose in mount terms and the error, and stores it with the camera on "Use this calibration" (the project restarts) |
| Picking blocked | `tulipulation/generator.py` | `PickAndPlaceModule`, the grasp provider and the scene registration are in the blueprint only when every camera of the project is calibrated; the Agent panel says so. Changing a mount drops the camera's calibration |
| Result on the B601 | `tests/out/H5_against_truth.json` | 10 views, tag spread 3 mm; the calibrated pose is 2.9 mm and 1.0 degree from the simulator's |

Why views are chosen in joint space: DimOS's IK reaches only poses near the current one and the B601's wrist is at its
limits in the home pose, so "look at the tag from a dome of directions" found no reachable pose at all.

Videos: `tests/record/run.py` runs the story checks with a second DevTools connection recording the page
(`Page.startScreencast`, at most 10 frames a second). The checks name the story on screen (`story("P1")`) and cut slow
waits (`cut_wait`); still screens are held for at most 2.5 s. Output: `../stories/videos/<ID>.mp4` (H.264, yuv420p,
10 fps, 1280 wide, faststart, caption) and `../stories/results.json`. `run.py "<pytest -k expression>"` records only
some stories and merges into results.json; `run.py --encode` encodes again from the last frames.

A5: `query` (in this DimOS only `TemporalMemory` has it), `look_out_for` and `stop_looking_out` (`PerceiveLoopSkill`)
need a vision-language model: "moondream" run locally (several GB on an 8 GB GPU that already holds the detector and
the segmenter) or "qwen" (an Alibaba key). Not added.

## Problems found in the app itself (2026-11-18)

| Problem | Cause | Fix | Check |
|---|---|---|---|
| With the app open in two browsers, the page that did not start the project showed the cameras and objects moving but its arm standing still (reported by the owner) | A page kept the project it had opened. The camera and object topics have the same names in every project, so they kept updating; the joint states carried another arm's joint names and were ignored without a word | Every page asks every 1.5 s which run and which project are active (`gateways/dimos/active` and the app's `api/active`) and follows: another project or a restart of the same one makes it join that run and rebuild the arm, cameras, panels, tasks and recordings; no run any more sends it to the project list. Joint states with no joint of the drawn arm count as "wrong project" (a notice over the 3D view and an immediate look at what is running), never as silence. A page that stops a project itself does not rejoin it while it winds down | `tests/stories/test_follow.py`: page A opens a B601 project, page B opens an xArm7 project, A follows (draws seven joints, its arm moves when B jogs), B restarts the project, A follows the new run, B leaves, A shows the project list |
| A camera picture stalled for two seconds once in a full run (V1) | Raw pictures go through the gateway at a few per second and can pause briefly | The check waits up to 8 s for ten new pictures instead of exactly 2 s | `test_V1_camera_panel_shows_live_picture` |

## The 3D view's look (2026-11-18)

The view is no longer black: a sky from Ink (#1A1A1A) overhead to graphite at the horizon, a matte floor a little lighter that fades into it and takes the table's and the arm's shadows, and the Dimensional box symbol four times on the floor (from the supplied `frontend/assets/dimensional-symbol.svg`, drawn from its own path and rectangles, a tone slightly lighter than the floor, along the scene's x axis, clear of the table). three.js r128 mixes fog in after tone mapping, so the fog and the sky use display values and the sky is not tone mapped; otherwise the horizon goes black. Screenshots: `docs/screens/scene-b601.png`, `scene-xarm7.png`, `scene-openyam.png`, made by `tests/record/scene_shots.py`.

## Planner obstacles, grasp proposals, target rings, watching skills (2026-11-18)

| What | How it is built | Found on the way |
|---|---|---|
| V4, what the planner believes is in the way | `PlannerDoor.door_obstacles` returns the planning world's obstacles (`world_monitor.world.get_obstacles()`, what DimOS's viser scene draws under `manipulation/obstacles`) as JSON; `frontend/layers.js` draws them as amber outlines with their ids over the scene when the "Planner obstacles" switch in the 3D view's header is on (off by default). `door_detections` lists the scanned objects the planner was told about, `door_clear_obstacles` takes them out again | Stock DimOS does not put scanned objects into the planning world by itself: after `scan_objects` they sit in a cache (`get_perception_status`: cached 7, added 0) until someone calls the module's `refresh_obstacles`. Nothing in DimOS calls it. So after a scan the planner believes nothing is in the way; the layer shows that honestly and offers "Add scanned" (the stock `refresh_obstacles`) and "Clear". The table is not an obstacle in the planning world either. The boxes DimOS makes for a detection can be much larger than the object and tilted |
| V5, how the arm means to grasp | `PlannerDoor` overrides `show_grasp_proposals` (the call PickAndPlaceModule makes when a pick starts) to keep the ranked proposals and still hand them to the stock module; `door_grasps` returns them; the page polls it and draws each as DimOS's viser scene does (approach axis 5 cm, closing axis 2 cm each side, green to orange by rank, at most 20, the three leaders labelled), the best with a ball, a ring and "best". On demand: `GraspPreview.preview_grasps(object_id)` makes the same three calls as the pick (object points from the scene registration, `propose_grasps` of the provider, `show_grasp_proposals`) and does not move the arm; the "Grasps" menu lists the scanned objects | HeuristicGraspModule returns one proposal for the block. A pick started from the arm's start pose closed short twice, and a pick or place from the home pose sometimes fails with "Pink IK candidate violates DimOS joint limits" on the B601 (local inverse kinematics): the check starts from home and tries the bin at several heights, as the agent's notes say |
| T3, turn the target | The turn rings were already there but lay inside the move arrows (sizes 0.5 and 0.8 as in the mockup), where three.js's move handle took the pointer first: a drag on a ring moved the target. The rings are now outside the arrows (size 1.15) and the free-turn ball and view ring of three.js's rotate handle are removed. The check drags a ring with the mouse, sees the target turn without moving, be evaluated, planned and executed, and the hand end turned | A turn of 22 degrees about a horizontal axis is out of reach for the B601 at some places; the check tries the vertical ring first, then the others |
| A5, the three watching skills | Project setting `watch` (stored with the project, no switch in the page yet) adds DimOS's `PerceiveLoopSkill` (look_out_for, stop_looking_out; a moondream2 model on this machine, 3.9 GB download, about 4.5 GB of GPU memory, loaded at the first look_out_for) and `TemporalMemory` (query; it asks OpenAI gpt-4o-mini about the picture every 20 s while the project runs, so it costs: off unless asked) | On this 8 GB GPU moondream does not fit beside the pick skills' detector (owlv2 and yolo, 2.6 GB): CUDA out of memory. The check therefore runs the three skills in a second run of the project with `watch` on and the pick skills off. TemporalMemory must not write into the recorder's session folder (the recorder wants to create it), it gets a folder beside it |
| Desktop's dimos gateway and changed module code | The gateway process imports the app's module classes once; after `src/tulipulation/*.py` gains an RPC, the gateway refuses it ("no @rpc method named ...") until this app's Desktop is restarted (`desktop/run.sh stop`, `start`) | Only matters while developing |

## From the owner's own testing (2026-11-18, evening)

| Report | Cause | What changed |
|---|---|---|
| "The 3D viewer is choppy" | The view applied each joint state and object pose as it arrived (capped at 30 a second, with uneven gaps), so the arm moved in steps and a late message showed as a stutter | The view keeps a short history and draws every frame at "now minus 70 ms", between the two states around that moment (`smooth` in `frontend/app.js`); the sender's time stamps are used when present, so network jitter does not move the picture; a jump (reset, another project) is not smoothed over; replay draws by itself. The caps are 60 a second now (the coordinator ticks at 100 Hz). An old 3D scene kept rendering after a change of arm: its loop stops now |
| Camera pictures at a few a second, worse with three cameras or from another machine | Pictures travel raw through Desktop's zenoh gateway: `sensor_msgs.Image`, 0.92 MB each, 28 MB a second per camera at the source's 30 Hz, and each one was converted pixel by pixel in JS on the main thread (3.4 ms). Desktop's gateway has no compressed video for an image topic that I could find | `src/tulipulation/preview.py`: `PicturePreview` republishes each camera as `sensor_msgs.CompressedImage` (JPEG, quality 72, at most 20 a second) on `<topic>_jpeg`; the page draws those, decoded off the main thread (`createImageBitmap`), newest wins; a run without them falls back to the raw pictures after 3.5 s. The raw streams stay for the recorder and the detector |
| "The top of the xArm7 is not visible; I want to move the view" | One fixed camera position for every arm | The default view is fitted to the arm as it stands plus the table, for any arm and panel shape, again on resize unless the view was moved by hand. Drag turns, wheel or pinch zooms, right-drag, Shift+drag and two fingers on a trackpad move the view (three.js's OrbitControls has no trackpad pan: the page takes those wheel events itself), "Reset view" in the 3D view's header and a double-click on empty space bring the default back |
| "What do you see?" in a new project: the agent flailed with unrelated tools and said perception is not available | By design the scan, pick and place skills are in the run only once every camera is calibrated; nothing in the app said so, the suggestions offered what could not work, and the agent's prompt described skills it did not have | Agent panel: "The agent cannot see yet: calibrate the wrist camera first." with Calibrate (or "this project has no camera"); the three suggestions that need sight are off with the reason and three that work are offered; the camera badge says "Not calibrated". The prompt of such a run lists the tools it really has and tells the agent to answer in one sentence and call nothing. The tool server's own agent_send, list_modules and server_status cannot be hidden with stock DimOS (McpServer and Agent have no setting for it): the prompt forbids them |
| Upload answered 400 | The page sent kind "episode"; the cloud accepts recording, video, pointcloud, log, blob (fixed by the coordinator in b3ee50e) | `test_C2` now catches the request in the page and checks its kind, for the row button and for "Save and upload"; nothing is uploaded. Both go through `tulip.cloud.upload`, the only place a kind is set |

## Cloud, agent and perception pass (2026-11-18, night)

| Area | What was done | Evidence |
|---|---|---|
| Cloud upload, for real | One upload through "Save and upload": project "Cloud check", episode "Tulipulation cloud check" (86.7 MB, 2.1 s). The row went uploading 0, 79, 100 percent, "in cloud"; the same after a reload. The cloud lists it as kind recording, state complete. The request is `POST gateways/dimos/cloud/uploads {path, kind: "recording"}`; a retry is `{retry: <upload id>}`; DimOS infers the kind itself when none is sent. The link DimOS returns is the console's data page | `tests/manual/cloud_real_upload.py`, `tests/out/cloud_real_upload.json` |
| A failed upload | Its reason is in the row; the cloud button retries the same upload | `test_cloud.py::test_C2` |
| Agent, not calibrated | Notice, chips, one-sentence answer, recovery (A7) | `test_blind.py` |
| Agent, key (A6) | The server asks OpenAI's model list whether it accepts the key before saving; the project restarts by itself; 30 s from the key to the chat | `test_agent_more.py::test_A6` |
| Agent, truth | After "Pick complete" or "Place complete" the chat module compares the simulator's object poses and adds a "check" line (lifted or not; in the bin or not). Tool errors are marked. E-STOP during an action is said in the chat | `agent_chat.py`, `frontend/agent.js`, `test_agent_more.py` |
| Agent, positions | `object_positions`, our own read-only skill, from the scene registration's `objects` stream. Stock DimOS has no skill that tells where a scanned object is | `scene_facts.py` |
| Agent, as a new user on each arm | Fresh project, calibrate from the notice, eight requests: after the fixes, see, pick and place in the bin worked on B601, xArm7 and OpenYAM | `tests/manual/agent_walk.py`, `tests/out/agent_walk_*.json` |
| Perception | See `perception-report-2026-11-18.md`. Settings added per project, defaults unchanged: `trust_mount`, `perception.detector` and others | `tests/manual/perception_bench.py` |
| First-time pass on each arm | New project form, jog, every panel maximised, record with a reload in the middle, replay, export, pose, planner, layers, view, second page, leave and reopen: no script errors, no failed step after the fixes | `tests/manual/first_time.py`, `docs/qa-pass-2026-11-18.md`, `docs/screens/qa/` |

Not hidden from the agent: `agent_send`, `list_modules`, `server_status` (stock McpServer exposes them, stock Agent takes every tool); the prompt forbids them and in the walks the agent did not call them.

## Five items from the owner's use (2026-11-19)

| Item | Cause | What changed | Check |
|---|---|---|---|
| A simulated project must see without calibrating | By design the scan, pick and place skills waited for a calibration, although the mount's numbers are exactly where the simulated camera is (measured, `perception-report-2026-11-18.md`) | `trust_mount` is the default for every project today (all are simulated): the camera badge reads "Pose from mount (simulation)", the pick skills are in the run, calibrating is still offered and its result replaces the mount pose ("Calibrated"). A project with `trust_mount: false`, as real hardware will be, keeps the notice and the blind prompt (A7) | `test_blind.py` (A7 with the setting off, A8 on the three arms), `test_calibration.py` (H5) |
| After the one-time code was confirmed at the console the app stayed on "Sign in" until a reload | DimOS's gateway sets the login to "approved" a moment before its account answer says `loggedIn` (it caches the account for 20 s). The page's long request returned at "approved" with the cached, signed-out account; the page took that as the end of the login, stopped following, drew the sign-in state again and went back to asking every 15 s. The login itself had worked | The page polls once a second while a login is starting, pending, or approved but not yet signed in, asks for a fresh account in the last case (`?fresh=true`), redraws an open popup whenever the state changes, and does the same for a login it did not start (after a reload, from another page) and with the popup closed. No long request is left for a proxy to cut | `test_cloud.py::test_C1`: the gateway's answers scripted in the page through signed out, starting, pending, a failed request, approved with a stale account, signed in |
| The sign-in popup's look; "a highlight in a colour that breaks" | The link was the browser's default blue (purple once visited) and a selected code the system's selection blue; the primary button turned grey under the pointer because the menu's hover rule won over it; dashed boxes and rounded corners are not Paper | Square corners, hairlines, Ink text; Cobalt for the one action and the link only (also visited, selection and focus); the code at 24 px with a Copy button; the link opens in a new tab; a failed, expired or refused try says so in words | screenshots `docs/screens/cloud/before`, `after` (`tests/manual/cloud_states.py`) |
| On opening, the arm stood folded at made-up joint values with no objects, then jumped | The scene was drawn from the model's zero pose until the first joint state arrived, and each object appeared at its first pose message | The arm and the objects stay hidden behind the panel's own state line ("Starting the bench…") until the first joint state and the first object poses are in (1.5 s at most for the objects), are put in place, the view is framed, and then the line fades. The same on a restart, when following another page's project, and when no project runs. Joint states of an arm the page does not draw are never drawn | `test_scene_quiet.py::test_opening_shows_nothing_made_up` (three arms: joined and restarted) |
| The Planner's ghost appeared somewhere else than the arm and shimmered over it | The ghost took the inverse kinematics' answer for the arm's own pose, which can be another configuration; it was a lit, translucent copy drawn over the arm; and the simulator's joint values tremble in the sixth decimal, so a "still" arm was redrawn slightly differently | Until the target is moved, the handle rides on the hand and the ghost has the arm's own joints; the ghost is drawn only when it is more than 0.012 rad away from the arm; it is one flat translucent tone without shadows, drawn after the arm with a polygon offset; an arm or object that has not moved by 0.0002 rad or 0.1 mm is not redrawn | `test_scene_quiet.py::test_planner_ghost_is_quiet_and_the_handle_is_easy_to_take`: six screenshots of the 3D view over 5 s are identical |
| The handle's lines were one pixel wide and hard to take | three.js draws shafts and rings as lines; WebGL has no line width | Shafts and rings are real geometry, about 6 px wide at the default view (heads 14 px); the grab shapes are about 24 px wide; rings outside the arrows; three.js's squares in yellow, cyan and magenta and its free-turn ball are gone; red, green and blue only; the handle under the pointer brightens, the others dim while one is dragged, and the pointer becomes a hand | Same check: a press 6 px beside each arrow and ring takes that handle on the three arms; a drag on empty space still turns the view |

## Three more items (2026-11-19)

| Item | What changed | Check |
|---|---|---|
| New project form: text first, pictures later | The form is laid out in full from the first frame: the page's own HTML carries three arm cards, a camera card and the add card as skeletons (a flat block where the model will be, blocks for the two text lines), the real cards take their place when the catalog arrives, and each card keeps a skeleton over its model slot until that model has been drawn, then fades it. The reach line is a skeleton until the model is read. No shimmer with `prefers-reduced-motion`. A camera without a model stays text only. The Open project list has three skeleton rows until the projects arrive | `test_scene_quiet.py::test_new_project_form_is_laid_out_before_its_models_arrive`: with the models held back 1.5 s, the boxes of every field and card are the same at the first frame, with the catalog in, and with every model drawn (`tests/out/form_layout.json`) |
| Recordings header: three sizes | Record episode and Export to LeRobot share the control height (`--h`, 28 px), padding, 13 px type and one centre line; the two selectors and the cloud status use one small size (new token `--h-sm`, 24 px, 12 px type, muted); the folder path always has the line below, with its full text as a tooltip, so nothing in the row moves when a text changes | screenshots `docs/screens/recordings/before`, `after` (normal, narrow, recording, replay), made by `tests/manual/recordings_header.py`, which also prints the measured heights (before: 34, 28 and 24 px) |
| Test projects | 59 projects made by checks and by my scripts and 12 exported datasets were deleted with their recordings (386 MB; names in `tests/out/projects_deleted.json`); nine are kept: Story bench, Bench B601, Bench xArm7, Bench OpenYAM, Three cameras, Teleop Seeed B601-DM, Teleop UFACTORY xArm7, Teleop OpenYAM, Broken arm (the suite reuses them; the owner used Bench xArm7). From now on a check that makes itself a project (a name ending in a clock number) removes it when it has passed (`tests/stories/cleanup.py`, fixture `_tidy_projects`), and the manual scripts remove theirs | the project list after the run |
| Addresses in recordings | Pages driven by the checks show "you@example.com" instead of the signed-in account's address (`window.__tulipMaskEmail`), so no address is in a video or a screenshot from now on | `test_cloud.py::test_C1` |

## Eight items (2026-11-19, afternoon)

| Item | Cause, as found | What changed | Check |
|---|---|---|---|
| Without a GPU the simulation ran slow | DimOS's MuJoCo engine draws each due camera picture inside its physics loop and never makes up the time. A picture drawn in software takes 100 ms and more | `sim_keep_time.py`: a subclass of the stock engine (30 lines) that, after the pictures of a step, runs the physics steps that came due meanwhile, with the stock step's hooks and controls. Used only in the no-GPU mode (`TULIP_SIM_SHADOWS=0`, `TULIP_SIM_MODE=software`, or a run's own `software_sim` setting); with a GPU the stock engine is built exactly as before. The no-GPU default is now 5 pictures a second. `BenchSim.sim_status` reports the made-up steps. The band says "MuJoCo · No GPU on this server: camera pictures are slower" when the server's state says so | `test_no_gpu.py` (S6): on the Legion, with every picture made to take 120 ms, 5.2 pictures a second and a real-time factor of 1.00 with 70 percent of the steps made up; T1 and V2 pass at that rate (their pose readings now wait for two equal readings) |
| Picks failed without a GPU | Not the picture rate and not a time limit. Reproduced on the Legion by hiding the GPU from the models: 0 of 6 picks. With the models on a CPU the points DimOS keeps for the block (the mask from its detector and segmenter) are its top face alone (1.0 cm tall; 2.3 cm with the same models and scene on a GPU). DimOS's heuristic grasp takes the object's low end from those points, so the tool tip went to z = 3.5 cm, the block's top, instead of 1.5 cm, and the fingers closed on its top edge or above it | `standing_grasp.py`: a subclass of DimOS's heuristic grasp provider that asks the scene registration for the scene around the object (the call the pick skill makes for its contact check), takes what is next to the object's outline as the surface it stands on, and hands the stock code the object's points with their shadow on that surface. Nothing from the simulator. The grasp is then 5 mm above the table whichever mask came back | `tests/manual/software_mode.py` (see below) |
| Rings: "I move a ring and it turns in another direction" | three.js r128 draws its handle in the target's own frame whatever space it is given (its gizmo tests the space the wrong way round) and moves and turns the target in the world's frame. As soon as the hand was turned, an arrow pulled one way moved the target another and a ring turned it about another axis. The earlier check measured the motion along the axis three.js names, so it could not see this | The handle is drawn in the world's frame, the one it acts in. Colours follow DimOS's axes (x red, y green, z blue) and every arrow points along plus. A ring turns the target by the angle the pointer sweeps round the centre in the ring's plane, so it follows the pointer on either side of the ring (three.js turned by the travel along one screen direction). Rings are 60 percent of their radius (60 px at the default view, tube 6 px, grab 24 px), the arrows end inside them (45 px long). Where an arrow and a ring, or two rings, are both in reach, the one whose drawn line is nearer the pointer takes it, the arrow from 9 px further | `test_rings.py` (T3), three arms: each arrow moves the target along the plus axis of its colour by the pointer's distance (60.8 of 60.8 mm), each ring turns it about its axis by the pointer's arc, both ways round (40.0 of 40.0 degrees, 0.0 degrees off axis), read from the pose DimOS's planner module was sent (`door_last_pose`); the ghost's tip is on the handle within 1 mm |
| The mount editor's handle | The mount editor has six number fields and no handle | Nothing to fix: each field does what its label says | `test_mount_fields.py` (no run): on each arm and on the table, 3 cm more in a distance field moves the camera 3 cm along that direction, 15 degrees more in an angle field turns it 15 degrees about the axis the label names, the way it says |
| Detector as a project setting | The detector was a hidden setting | Project settings (the gear beside the project's name) and a collapsed "Advanced" in the New project form: DimOS's three detectors with one line on what each is good for and what it costs, and the list of things to look for. Apply restarts the project. The list feeds the agent's prompt and the suggestion chips | `test_seeing.py` (P6, A9), `test_seeing_settings.py` |
| Seeing without calibration | The scan, pick and place skills are in the run only when the camera's place is known; nothing else looked at the picture | With a camera whose place is not known, DimOS's scene registration runs with the same detector in the camera's own frame (it needs no transform then), and the agent has its stock `detect` skill: names, no positions. Pick, place and positions say to calibrate the camera first | `test_blind.py` (A7) |
| B601 wrist camera a quarter turn off | The simulated camera's orientation was copied from another simulation of this arm: picture-up was the hand's side, so the gripper was at the left of the picture, and the home pose turned the wrist a quarter turn to make the picture upright. The real bench's camera (seeed-arm-web's `hand_eye.json`, and a real picture in seeed-arm-desktop's notes) has the lens row across the hand and the fingers at the bottom of the picture | The simulated camera is turned a quarter turn about its view direction (same place: 7.5 cm above the gripper's axis, 10.5 cm behind the fingertips, tilted 20 degrees towards them). Default mount: up 7.5, left 0, tilt 20, pan 0. Home pose: the same with joints 5 and 6 at 0. Stored projects with the old default are moved over and lose a calibration made with it | `test_mount_fields.py`: on every arm the default mount is above the gripper, lens row across, fingertips below the middle of the picture |
| Camera panel title cut ("OA…") | The note beside the title shrank with an ellipsis | The header shows what fits, in steps: name and "(simulated)", the name, nothing, then "Wrist" alone; the whole text is its tooltip | `test_view.py::test_camera_panel_header_never_shows_a_cut_name`, 460 to 200 px |

What the new wrist mount of the B601 brought with it, and what was done about it:

| Finding | What changed | Check |
|---|---|---|
| With the fingers at the bottom of the picture the detector returns more that is not a thing on the table: per scan from the home pose, besides the four things, the table as a whole as "blue cube" (85 cm wide), the gripper and bin together as "black box" (39 cm), the tag as "black box" (flat) and a part of the arm as "black box" (31 cm up). The agent said "2 blue cubes, 4 black boxes" | DimOS has no filter by size. `object_positions` (our read-only skill) now sets apart what cannot be a thing on the table, from the object's own measurements: larger than 30 cm, flat, or centred more than 15 cm above the table. The prompt has the agent report only the rest. In the picture-only mode a second read-only skill, `seen_things`, does the same by name, without positions. The agent then says "four things on the table" | `test_slice3.py::test_A2` (no count of cubes or black boxes above one), `test_blind.py::test_A7` |
| DimOS's `go_home` opens the gripper before it moves ("Open the gripper and move to the configured home preset"). The prompt told the agent to go home with the object when a place is rejected: the block fell where the arm was, and `place_at` then said "Place complete" | The prompt now says to use `move_to_joints` with the home pose's values (the gripper stays closed), never `go_home` or an open gripper while something is held, and to stay put after a pick. Measured on the B601: place at z = 0.08 is always rejected by the inverse kinematics (joint limits), z = 0.07 is accepted and puts the block in the bin, 5 of 5, straight after the pick or from the home joints | `test_slice3.py::test_A3`, `tests/manual/pick_hold.py` |
| The T3 check planned a straight (Cartesian) move that also had to turn the hand back; DimOS's Cartesian planner refuses that from the properly turned pose | The check keeps the hand's orientation for the straight move and takes the first target DimOS plans | `test_slice3.py::test_T3_plan` |

## Real hardware, the way in, the launch overlay, the handle again (2026-11-19, evening)

| Item | What was wrong or asked | What changed | Check |
|---|---|---|---|
| Real arm, first session | The owner connected the B601 through DimOS's stock connection from the page: enable, gripper calibration, E-STOP, Clear, jog and the Planner worked. The jog was slow and left its line | See `docs/real-hardware.md`: DimOS's twist task caps joint speed at 27 percent of the model's limit (its 5 Hz filter acts on a step already limited), and its target runs ahead of an arm that cannot follow. The owner dropped DimOS's 0.2 / 0.8 rad/s override for this arm (the real variant builds the model with the manufacturer's limits through DimOS's model API) and bounded the jog with the task's own `max_joint_velocity_rad_s` = 2.0 | `test_real_mode.py::test_a_real_launch_needs_this_launchs_own_confirmation` (offline) |
| The way into real hardware | Real was reached by a detour through simulation | One project, two modes, chosen when opening: a project whose arm is plugged in asks "Simulation" or "Real hardware" (the last mode first); real asks for the held confirmation and connects directly. Not plugged in: opens simulated and says why. The band still switches inside the project. The server's stamp for one launch stays | `test_real_mode.py::test_S3_opening_asks_where_to_run_and_every_launch_shows_over_the_workbench` (it presses the hold for a third of its time only) |
| Launch feedback | A click on a project showed nothing for 20 s (the progress was in the dialog's footer, below the list); "Run on real hardware" went back to the project list while it started | Every launch and relaunch shows in one overlay over the blurred workbench: phase, seconds, the launch's own log; it clears by itself; a failure stays there with its reason, the log and the ways on. The project list never comes back during a relaunch | same check; P4's checks |
| Planner handle | The plane handles were gone, the handle was thick and kept its size on screen when zooming | Squares for the three planes are back (colour of the axis they do not move along), the centre moves freely. The handle has a size in the scene (a ring's radius is 14 cm) and grows and shrinks with the zoom, never smaller than 40 px and never larger than 30 percent of the view's height. Lines are 3 px at the default view (6 before, 1 in three.js's own); the invisible grab shapes are 20 px. Still drawn on top, in the world's frame | `test_rings.py` (arrows, rings, squares, three arms), `test_scene_quiet.py`, `docs/screens/planner/handle-zoom-before-after.png` |
| Wrist camera on real | DimOS has no OAK module (this tag and upstream main) | `oak_camera.py`: the owner's earlier driver as a module, same streams and frame as the simulated camera. On real hardware a camera's place is never trusted, and a calibration made in simulation does not count | run on the mock connection with the real OAK: 15 colour and 5 depth pictures a second |
| Seeing on real | With the simulated default (owlv2 at 0.07) the real desk gave "12 black boxes" | A project on the default detector gets DimOS's default for real hardware there (moondream with edgetam): "one blue cube, one brown box, and one black box" on the owner's desk | by hand, `docs/screens/real/mock-real-camera.png` |
| Recording on real | With a connection module the coordinator does not publish `coordinator_joint_command` | The real variant's recorder takes the action from `arm_position_command`, the stream the coordinator sends to the connection. Episodes are tagged simulated, real or mock | `test_real_mode.py::test_S3_real_variant_runs_on_the_mock_connection` |
| Agent on real | The simulated notes send the arm home before looking | Notes for a real arm: it moves only what was asked, never to look | by hand on the mock connection: detect and seen_things, no motion |

## Camera only (2026-11-20)

| Item | What was there | What it is now | Check |
|---|---|---|---|
| The real camera without the arm | The real camera appeared only in the real variant, which the page offers only when the arm's bridge is detected; "mock connection with the real OAK" was a hand-made launch | A third mode, "Camera only": the real variant on DimOS's stock `MockJointConnection` with the OAK driver, asked for by `"real": "camera"`. Offered when the project's wrist camera is detected, started without the held confirmation, never names a port. Band CAMERA ONLY; the agent's notes say that no arm is connected; a relaunch (mount, settings) stays in the mode | `test_real_mode.py::test_S7_...` with the real OAK, video S7 |

## The recording session's ceiling (2026-11-20)

| Item | What was there | What it is now | Check |
|---|---|---|---|
| Session size | The recorder's session grew by 11 MB a second for as long as a project ran (10.7 GB in 16 minutes); two forgotten projects filled the server's disk | `server/session.py`: a thread of the app's server deletes rows older than a minute that belong to no episode, from outside the recorder; the file stops growing at about 0.8 GB. Ceiling 10 GB (a setting): an episode is warned of it and ended at 85 % of it. The folder goes when the project stops. `docs/session-limit.md` has the reasoning, the measurements and what depth costs | `test_session_limit.py` (one check without DimOS, one on the simulated bench), `tests/manual/session_growth.py`, `tests/manual/session_holes.py` |
| The export's schema | Read from the live session's folder | Copied into the project at every save, since the session folder no longer outlives the run | by the export check |
| Saving late in a long run | The cut read the whole session: 65 s for a 45 s episode after 10 minutes | 1 s: the session is small | measured |

## The checks act only on their own runs (2026-11-20)

On 2026-11-20 the owner opened the app while checks were running on a simulated project and pressed "Camera
only"; the checks went on recording and saving episodes on his run, and a probe stopped it. The guard until then
looked at the run's kind (a real arm connection or not), which says nothing about whose the run is.

| Rule | How |
|---|---|
| A run belongs to whoever launched it | Every launch through the app's server can carry a token (`launched_by` in `activate`, or `POST api/run` before a launch through the Launcher itself). The page of a person sends none. The server notes the token with the time, ties it to the first run that starts after it, and answers `GET api/run`: the run that is up and its token. `server/owner.py` is the rule |
| The checks' token | New for every test session and every tool run (`conftest.TOKEN`). Their pages carry it too (`window.__tulipChecks`, set before the page loads; `frontend/app.js` sends it with a launch). A shell that runs a tool and then checks on the same run on purpose exports `TULIP_CHECKS_TOKEN` to both |
| A run without the session's token is a person's | Whatever its kind: simulated, camera only, mock or real. A run with another session's token counts the same, and so does a run the server cannot speak for (an older server) |
| Then nothing is touched | Every request of the helpers that starts, stops, commands or changes something (the Launcher, the dimos gateway's stop and RPCs, the app's non-GET routes, the app's server restart) asks first, and so does every click, key, typed text, scroll and wait on a page of the checks. Reads are not refused |
| And the session ends at once | `pytest.exit` with "The app is in use by someone else: ...", return code 3, instead of failing check after check; a tool ends with the same sentence. Tidying is skipped too |
| The tools | `tools/gw.py` (launch, stop, rpc, app-restart) and `desktop/run.sh stop` refuse the same way; a person at the machine stops the Desktop with `desktop/run.sh stop --anyway` |

Check: `tests/stories/test_own_runs.py` (46 cases, no app needed: the server's rule called directly, the helpers
against a stand-in).

Tried against the live app on 2026-11-20, after the server was restarted on it:

| Case | What happened |
|---|---|
| A run launched without a token (as a person's page does) | `pytest` on one check, and on two whole files, ended at once with "The app is in use by someone else: run ... was not launched by these checks (it has no token: a person's)", return code 3, no check started. `tools/gw.py stop` and `rpc` (with and without a token of the shell), `tests/manual/launch.py` and `desktop/run.sh stop` refused. The run was still up afterwards with the same id, its episode monitor untouched |
| A check that launches its own project through the page | Accepted: the run carried the session's token and the check passed |
| A request without a token while the checks' run is up (what happened at 13:12: someone presses "Camera only") | From that moment the run reads as nobody's: the tools refuse and `pytest` ends with the same sentence |

Day to day: a session that leaves its project running leaves it to nobody (the next session has another token and
refuses). To go on with the same run, the shell exports `TULIP_CHECKS_TOKEN` (any word) to the tools and checks it
runs one after the other; that never makes a person's run its own, because a person's launch carries no token.

## No hardcoded list, the Perception panel, the home screen (2026-11-20, written offline)

Written in a separate worktree while the owner used the app: everything below passed its offline checks and none
of it has run on DimOS or been seen in the real app yet. What is still to do with the app is listed last.

| Item | What was there | What it is now | Offline check |
|---|---|---|---|
| The list of things to look for | Written twice in code (blueprint and server), a word per object in `bench.py`, object names in the agent's notes | Scene data: `scene/things.json` gives each body of the simulated bench its label, its words and what the agent is told about it (and where the bodies stand). A simulated run looks for the words of the things on its bench, less what the user took out, plus what the user added, in the user's order; the project stores those changes (`perception.look_for.sim`). On real hardware and in Camera only the list is only what the user said is on the bench (`look_for.real`): empty at first. `seeing.look_for()` makes the list for the blueprint, the page makes the same one from the run's `scene_things` | `test_look_for.py`: no word of the scene is in any source file; another scene's data gives another list and other notes; old projects are read as changes |
| Dynamic | A changed list restarted the project | The stock skills take their words per call, so nothing restarts: the page saves the change, and the chat module tells the agent the new list with the person's next message (`AgentChat.set_look_for`, a note in front of the message that the chat does not show). Changing the detector still restarts the project: scene registration loads its detector when it starts | the note's wording and its place in the code |
| The agent's notes | Sentences about the bench's objects | Generated from the list and the scene's data (`prompts.system_prompt(..., look_for, things)`), with a different wording when the list is empty | as above |
| Perception tester | Nothing in DimOS puts its pieces together (table in the report to the owner: boxes only as a stream, masks nowhere, no timing, detector and thresholds fixed while a module runs, a scan is remembered by the pick skills) | `perception_tester.py`: DimOS's own detector, segmenter and vision-language classes run by a module of ours, one try at a time, loaded on demand and let go when idle; a try answers the picture, boxes, confidences, mask outlines, times, settings and, when the camera's place is known, the position. The free description comes from DimOS's local Moondream, or the way DimOS's VLMAgent asks a chat model when the local one cannot run and the project has a key; the answer says which | `test_perception_tester.py`: outlines, positions from depth, words offered, who describes, a try's settings. No model was loaded |
| Perception panel | The list was a field of Project settings | `frontend/perception.js`: the list (add, remove, reorder), the tester with the last five tries, "What do you see?" asked both ways with words offered for the list, the detector with the way to change it | syntax only |
| Home | Opening the app showed New project, then switched to Open project | One screen: the mark and the name, "Start new project", "Open project" with the list (name, arm, cameras, last used, last run). Decided before anything of it is drawn; a running project is joined without the home showing; 12 rows fit at 1280x720, 16 at 1440x900; the list scrolls, the page never | `test_home.py` on a stand-in (`home_stand.py`), every frame from navigation to idle: 7 checks |

Limits and open points, as built:

| | |
|---|---|
| The free description through OpenAI | Follows VLMAgent's code path (its default model, DimOS's image encoding) inside the tester instead of running the VLMAgent module beside it: calling one module from another needs wiring that could not be tried offline |
| GPU memory of the tester | Not measured. It holds one model at a time and none when idle; whether Moondream fits beside owlv2 and the simulation on 8 GB is to be measured, and "not enough GPU memory" is said plainly when it does not |
| The server's own scene table (labels and shapes for the 3D view) | Still in `server/api.py`: it is the 3D view's catalogue, not the list of things to look for. It could be read from the run too |
| Reordering the list | By dragging a word onto another, or with the arrow keys on a focused word |

Still to do with the app: run every changed path on DimOS (the list at run time, the agent learning a changed list,
the tester with each detector, both describers, the panel in a browser), adapt the checks that used the old dialog
and the old word field (`test_seeing.py`, `test_seeing_settings.py`, the first-paint check in `test_scene_quiet.py`,
P1 and P2), write the checks and record the videos of the new stories, measure the tester's memory.

## The Agent panel: status line, who answered, wallpaper (2026-11-20, written offline)

Written while the owner used the app: checked on the stand-in Desktop and with recorded messages only. The two live
checks in `tests/stories/test_chat_sees.py` (A10) are written and have not run yet.

| What | Where | How it is checked |
|---|---|---|
| A line under the messages: what the agent does (thinking, a tool by its name, waiting for the arm), the turn's clock, the tokens so far; afterwards the turn's summary, also under the turn's last message; the session's total in the line's tooltip and after the second turn | `src/tulipulation/turns.py`, `agent_chat.py` (`chat_since` returns `status` and `ended`), `frontend/agent.js` | `test_turns.py`, `test_chat_entries.py`, `test_chat_panel.py` |
| Stop (shown once a tool has been out for 8 s) makes waiting tools answer through `give_up`; a message sent while a turn hangs on a tool does the same first; while the arm moves the old rule stays (wait, or E-STOP) | `frontend/agent.js` | `test_chat_panel.py` |
| The two answers to "What do you see?" stand under who answered: the model that described the picture, and "Perception module · detector + masks" | `src/tulipulation/answered.py`, `perception_tester.py`, `agent_chat.py`, `prompts.py`, `frontend/agent.js`, `frontend/perception.js` | `test_answered.py`, `test_chat_entries.py`, `test_camera_queue.py`, `test_chat_panel.py` |
| A wallpaper of the Dimensional symbol behind the messages only | `frontend/assets/chat-wallpaper.svg` (made by `tools/wallpaper.py`), `frontend/index.html` | `test_chat_panel.py` |
| No notice in the Agent panel in Camera only | `frontend/calibrate.js` | `test_chat_panel.py`, S7 |

Where the token figures come from. DimOS's stock Agent publishes every reply of the model on its `agent` stream as
a LangChain `AIMessage`; the provider's count of that one call rides on it as `usage_metadata` (`input_tokens`,
`output_tokens`, `input_token_details.cache_read`), or on older replies as `response_metadata["token_usage"]`.
`AgentChat` already listens to that stream and adds the counts up per turn; DimOS is not patched. A turn's figure
is the sum over its calls, so the prompt (system notes, conversation, tool results) is counted once per call, as the
provider bills it. Not included: models a tool calls by itself. `describe_picture` answered through the OpenAI key
reports its own count in its result and is shown as "inside tools"; the local Moondream and the detectors use no
tokens; DimOS's watch memory is not seen from the chat module and is not counted (the tooltip says so). A reply
that carries no count is shown as "1 reply not counted", never guessed. No money is shown.

Who answered. The names are read from the objects that ran (`config.model_name` of DimOS's Hugging Face models, the
checkpoint of its YOLO-E models, else the class name) and spelled by family (`answered.readable`). The tools put
them on the first line of their results ("Answered by: ..."); `AgentChat` takes them from there per turn. The agent
is told to mark its two parts with "Picture:" and "Detector:" and to name no model; the chat module cuts the answer
at those marks and the page draws each part under the name from the tools' results. A part whose tool gave no
answer in the turn gets no name. DimOS's "yolo" masks are its YOLO-E box segmenter (`yoloe-11s-seg.pt`), so the
simulated default reads "Perception module · OWLv2 + YOLOE".

The wallpaper stays in place while the messages move (`background-attachment: scroll` on the scrolling area), as
Telegram and WhatsApp do; the variant that moves with the messages (`local`) was tried and makes the marks slide
under the text, which reads as noise. One tiled SVG of 132 by 92 px holds the supplied symbol twice, staggered,
34 px wide, at 5 % of ink (4.5 % darker than the panel's white). Messages and tool blocks are solid.

## 2026-11-20, with the app: planner poses, a launch race, the real-camera stories

| What a person saw | Cause | Fix | Check that now holds it |
|---|---|---|---|
| "The planner is not working in sim": from the B601's start pose every target above the hand was infeasible, from its Home 8 of 12 small drags, from the OpenYAM's Home 2 | The poses held the wrist pitch within 0.07 rad of its limit; with the hand's orientation kept there is no joint solution (a search over the whole joint range finds none either). Not a regression: the poses were so since the first commit | New start and Home poses (`arms.py`), with every joint at least 0.12 rad inside its range; an infeasible target says why (`planner.why_no_solution`, shown under Feasibility) | `test_planner_reach.py` (offline, stock IK, start and Home of each arm), `test_planner_drags.py` (live, real mouse drags, each arm), T3 asserts "feasible" |
| A project opened right after another one was stopped did not start ("unable to open database file") | The session keeper removed the whole `sessions` tree when a run had ended; a launch asked for in that moment lost the folder it had just made | The keeper removes only its own finished session, and only while it is still the one asked for last (`server/session.py`) | `test_session_limit.py` (offline part) |
| The line under the chat said "Thinking" for ever after an answer | DimOS's Agent says "idle" on one stream and its replies on another; when the word overtook the last reply, the reply opened a turn of its own | A reply within 5 s after a turn ended, with no message of the person between, belongs to that turn (`turns.py`, `agent_chat.py`) | `test_turns.py`, `test_chat_entries.py`, A10 live |
| The camera panel's header lost its tooltip (camera name and where its pose comes from) | The Restore work wrote the header's title on every layout change | The header keeps its own words (`app.js`) | S7, R1 |

Why the old checks did not see the first two: T3 took its targets from a helper that tried a few offsets going
down and sideways and stopped at the first reachable one, and accepted any verdict for its mouse drag; no check
opened a project within seconds of stopping another one with a slow answer from the Desktop in between.

The camera's view from the new Home poses was rendered offline with MuJoCo before choosing them (the app's own
bench and camera mount): B601 5 cm forward, block, box, can and tag whole, the bin's near edge cut (85 % of its
pixels stay); OpenYAM 6 cm forward, the three things whole, the bin 70 %, the tag mostly out. The xArm7 is unchanged.

The real-camera stories R1 to R7 (`test_real_camera.py`) run in Camera only on the OAK on the desk, in a project
made new for the run ("Desk camera"), with the words of what is on the owner's desk (power bank, red box) and one
thing that is not there (banana). They never open the arm's port: each asserts DimOS's mock connection and that no
process of the run holds a serial device.

## 2026-11-22, offline: who is in a run, the link to one recording, no motion for a question

Written in the second worktree while the owner used the app; unit and stand-in checks only, nothing of this has run
in the live app yet.

| What | Where | Checked by |
|---|---|---|
| A person who joins a run that checks launched makes it theirs at once; a person's page never goes into a check's run by itself; the home says "An automated check is running" with Take over | `server/owner.py` (`present`, `taken_from`), `server/api.py` (`POST api/present`), `frontend/app.js`, `tests/stories/conftest.py`, `tools/gw.py` | `test_own_runs.py`, `test_home.py` (stand-in) |
| The green "in cloud" mark is a link to that recording in the console | `frontend/cloud.js` (`recordingLink`), `frontend/recs.js`, `server/api.py` (the episode keeps `cloud`) | `test_cloud_link.py`; C3 rewritten, not run |
| A question never moves the arm | `src/tulipulation/prompts.py` (`NO_MOTION`; the go-home-before-a-look lines are gone) | `test_seeing_settings.py`; A2, A10 and a new "camera turned away" check written, not run |

The address of one recording. The cloud's API returns no address for an upload (`GET /v1/data/uploads` rows have
`id`, `filename`, `state`, `kind`, `manifest`, ... and no `url`; `GET /v1/data/uploads/<id>` has `state` and `parts`),
and DimOS's gateway returns only the console's data page as `link`. DimOS's own command prints the address after an
upload (`dimos/cloud/cli.py`, "feat(data): print Console link after upload", #4505):
`<console>/console/data?open=<upload id>`, the console being the cloud's address with `api.` turned into `console.`.
The page builds exactly that from the gateway's `link` and the upload's `uploadId`, and nothing else. The console's own
page code could not be read (everything under `/console/` needs a login); that the console opens the item for
`?open=` rests on DimOS's command, and was not seen in a browser by the checks.

No motion for a question. The agent's instructions used to say "Call go_home before scan_objects" (simulation) and
"call go_home ..., then detect" (picture only): asked "What do you see?", the arm went home first. Now a question is
answered from where the camera is; if nothing of the list is in view the answer says so, and no move is offered.
Going home is tied to a pick that was asked for. Before a movement that was asked for, the agent says in one line
what it is about to do. The checks read the coordinator's joint command stream through the turn (`conftest.Stillness`).

## 2026-12-18, real OpenYAM: into the tray

Asked "put it in the tray", the agent went to the saved pose "above tray" (`go_to_saved_pose`), then called
`place_at(x 0.17, y 0, z 0.08)`: the simulated bench's bin, which the agent's notes still gave it on the real arm. The
arm moved to 17 cm in front of its base, near home, and let the bottle go there. A place is a point to the agent, and
on the real desk a container's only known place is a pose saved above it.

| What | Where |
|---|---|
| `place_into(pose)`: DimOS's planned move to the saved pose, straight down until the thing hangs 2 cm above the height it stood at when gripped (the tip's height at the grasp, so nothing is measured), open, straight back up; the thing is released | `reach_limit.py` (LimitedPick) |
| The real arm's notes no longer give the simulator's bin; they say to use `place_into` with the pose saved above a container, and never a position no tool gave | `prompts.py` (`REAL_INTO_NOTE`, `SIM_BIN_NOTE`) |
| `list_saved_poses` says where each pose's gripper is (x, y, z), when the pose was saved with it | `poses.py` |
| The chat says "Placing into the container below 'above tray'" while it runs | `frontend/agent.js` |

The release height assumes the thing stood on the table when it was gripped. A thing gripped from the side and lowered
with the gripper pointing down lies in the jaws, reaches less far below the tip, and is let go a little higher.
