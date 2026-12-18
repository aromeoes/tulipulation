# Tulipulation

A [DimOS](https://github.com/dimensionalOS/dimos) Desktop app for arm manipulation: projects, a simulated bench, teleop
(keyboard, planner, headset), recorded episodes for LeRobot, and an AI agent that sees the table and picks things up.
Every project runs in simulation. An **Anvil OpenYAM** (and a Seeed B601-DM) also runs on the real arm.

This README takes you from an OpenYAM on the desk to a working pick and place:
**wire it → install → connect → calibrate the wrist camera → add things to look for → pick and place.**

> **For AI agents following this file.** Each step ends with a **Check** and the result to expect. Do not go on when
> a check fails: see [Troubleshooting](#troubleshooting). Steps marked **Person** need someone at the arm (power, the
> printed board, the press-and-hold that connects the real arm). Ask them; never work around it. Everything an agent
> can do from a shell is listed in [Automating it](#automating-it).

## Quick facts

| Thing | Value |
|---|---|
| The page | `http://127.0.0.1:5575/apps/tulipulation/` |
| The app's API | `http://127.0.0.1:5575/apps/tulipulation/api/` (`GET projects`, `POST projects`, `GET`/`PATCH projects/{id}`) |
| DimOS (what runs) | `http://127.0.0.1:5575/gateways/dimos/` (`GET active`, `POST active/stop`, `GET active/modules`, `POST active/modules/{id}/rpcs/{name}` with `{"args": [...], "kwargs": {}}`) |
| Start / stop the app | `desktop/run.sh start` / `desktop/run.sh stop` |
| The arm's bus | SocketCAN `can0`, classic CAN, 1 Mbit/s |
| The arm's motors | Damiao; joints 1-3 DM4340 (ids `0x01`-`0x03`), joints 4-6 DM4310 (`0x04`-`0x06`), gripper DM4310 (`0x08`); each answers on id + `0x10` |
| Bus check (read-only) | `python3 tools/openyam_motors.py can0` |
| Calibration board | chessboard, **9 x 6 inner corners** (10 x 7 squares), **24 mm** squares, lying flat on the table |
| Tested with | DimOS main of 2026-12-03 (`c1ff37f820`, gateway API 9.4.0) with the OpenYAM pull requests #5598, #5644 and #5619 and one fix on top (see [the DimOS it runs on](#the-dimos-it-runs-on)), DimOS Desktop 0.2.279, Linux, NVIDIA GPU with 8 GB. **On that DimOS: simulation and DimOS's mock connection only so far; the real arm has not run on it yet.** Everything this file says was measured on the real arm was measured on DimOS tag `desktop-gateway-v8.5.1`, which this version of the app no longer runs on |

## 1. What you need

| Item | Notes |
|---|---|
| Anvil OpenYAM arm, with its own USB wrist camera | the camera is a fisheye; the app measures its lens |
| The arm's 24 V supply | into the round DC socket on the base cable |
| MKS CANable 2.0 USB-CAN adapter | candleLight firmware: it shows up as USB `1d50:606f`, kernel driver `gs_usb`, interface `can0` |
| A data USB cable for the CANable | plugged straight into the computer, no hub |
| A printed chessboard | 9 x 6 inner corners, 24 mm squares (10 squares on the long side measure 240 mm), on stiff card |
| A ruler | to check the square size and, later, heights |
| A Linux computer with an NVIDIA GPU | the detector (Moondream) and the segmenter (EdgeTAM) run on it; 8 GB was enough |
| An OpenAI API key | for the agent (it stays on this machine, with the project) |
| Software | `git`, [`uv`](https://docs.astral.sh/uv/), `iproute2` (`ip`), `sudo` for the CAN interface, the `dimos-desktop` binary (DimOS Desktop, tested 0.2.279) |

## 2. Wire the arm (Person)

| Connection | How |
|---|---|
| CAN | The thin **red/black pair** hanging from the arm's base cable is CAN, not power: **red → CANH**, **black → CANL** on the CANable. Leave **GND empty**. Go by the labels printed on the board. |
| CANable switches | **120 Ω ON** (termination), **BOOT OFF** |
| Power | 24 V supply into the **round DC socket** on the same base cable |
| USB | CANable straight into the computer with a data cable |
| The arm | **folded** (every joint near 0) on the table, workspace clear |

Wiring from [Edge City's notes on the same unit](https://github.com/Edge-City/openyam-robot-arm). Motor LEDs:
steady red = powered, torque off; steady green = enabled; flashing red = fault.

Bring the bus up. Linux lets only an administrator configure a network interface, and a replugged adapter comes back
down with no bitrate, so either install the udev rule once (it brings the CANable up by itself whenever it is
plugged in, and right now):

```bash
sudo cp tools/80-openyam-can.rules /etc/udev/rules.d/ && sudo udevadm control --reload \
  && sudo udevadm trigger --action=add --subsystem-match=net --sysname-match='can*'
```

or do it by hand after every replug or reboot:

```bash
sudo ip link set dev can0 down
sudo ip link set dev can0 type can bitrate 1000000
sudo ip link set dev can0 txqueuelen 1000
sudo ip link set dev can0 up
```

**Check:**

```bash
ip -details link show can0          # "can state ERROR-ACTIVE", "bitrate 1000000"
python3 tools/openyam_motors.py can0  # 7 lines "answers, CTRL_MODE 1", exit code 0
```

With the arm folded, every joint reads within a few degrees of 0. **Joint 1 at 0 means the arm faces forward.** If
joint 1 reads far from 0 (someone turned the base by hand), turn the arm about its base by hand, with no project
running, until it reads near 0. Never turn it past ±180 degrees.

## 3. Install the app (once)

The app runs in its own DimOS Desktop "home" on port 5575, separate from any other Desktop on the machine
(never `~/.dimos`, never `dimos-desktop setup --home`).

```bash
export TULIP_DESKTOP_HOME=~/tulipulation-desktop     # desktop/run.sh reads this
H=$TULIP_DESKTOP_HOME
git clone https://github.com/aromeoes/tulipulation ~/tulipulation
mkdir -p $H/desktop/bin $H/apps $H/recordings
cp /path/to/dimos-desktop $H/desktop/bin/dimos-desktop   # the DimOS Desktop binary

# DimOS for it: the public commit the app is ported to. The checks ran on that commit plus three open OpenYAM pull
# requests and one fix (see "The DimOS it runs on" below), not on this commit alone
git clone https://github.com/dimensionalOS/dimos $H/dimos
cd $H/dimos && git checkout c1ff37f820
# the yolo extra is DimOS's Ultralytics models (the default masks in simulation, and the YOLO-E detector)
uv sync --extra manipulation --extra mapping --extra apriltag --extra cuda --extra learning --extra yolo --no-default-groups
uv pip install --python .venv/bin/python -e "$HOME/tulipulation[real]"   # the blueprint package (tulipulation.project); [real]: the OAK camera's driver

# the app inside the Desktop home, served from this checkout
ln -sfn ~/tulipulation $H/apps/tulipulation
ln -sfn dev-result ~/tulipulation/result
```

`$H/config.yaml` (Desktop fills in the rest on its first start):

```yaml
desktop:
  host: 127.0.0.1
  port: 5575
  shell_port: 5576
  start_on_boot: false
zenoh:
  connect: tcp/127.0.0.1:7477
  gossip: false
dimos:
  dir: /home/YOU/tulipulation-desktop/dimos
zenoh_gateway:
  enabled: true
  external_port: 7458
recordings:
  dir: /home/YOU/tulipulation-desktop/recordings
```

Start it:

```bash
cd ~/tulipulation && desktop/run.sh start
```

**Check:** it prints the hub's and Desktop's pids, and
`curl -s http://127.0.0.1:5575/apps/tulipulation/api/projects` answers `{"projects": [...]}`. Open the page. If the
bus hub started before Desktop had written its namespace (first start only), `desktop/run.sh stop` and `start` once
more. Simulation only, no hardware: the Docker image is another way in (`docs/docker.md`).

### The DimOS it runs on

| | |
|---|---|
| Base | DimOS `main` at `c1ff37f820` (2026-12-03). The app needs at least this: the arm behind a connection module in simulation too (DimOS #5542), and perception on DimOS's localize (#5204) |
| What the checks ran on, and what the real OpenYAM is to run on | the branch `tulip/dimos-cckfix` (`6f492a3bb7`): that `main` plus the open pull requests #5598, #5644 and #5619 (the Anvil OpenYAM's model and its learned controller) and one fix on top (the arm keeps still when the headset's grip is let go). The branch is local to that machine until those are merged |
| What was run on it | every simulated arm, the mock connection, the headset's page and a stand-in controller, calibration, perception and pick and place in simulation, the agent, recordings, replay and the LeRobot export, through the page (2026-12-10). **Not yet: the real arm, the real cameras, a headset.** `docs/real-hardware.md` says what changes for them |
| A home with its DimOS elsewhere | `desktop/run.sh` reads `dimos.dir` from the home's `config.yaml`: the checkout need not be `$H/dimos` |
| A second Desktop on the same machine | its own ports in `config.yaml`, and before `desktop/run.sh start`: `TULIP_DESKTOP_HOME`, `TULIP_HUB_PORT`, `TULIP_SCOUT_ADDR` (its own zenoh hub and scouting group), `TULIPULATION_STATE` (the open project's file), `TULIPULATION_MCP_PORT` and `TULIPULATION_HEADSET_PORT` (a run listens on 9995 and 8453 otherwise, and two runs cannot share them) |

## 4. Make an OpenYAM project

In the page: **New project** → a name → create. With the OpenYAM and its camera plugged in, the form starts with
the arm **OpenYAM** and the camera **USB camera**, both marked REAL (it starts with what is plugged in, nothing
else; with nothing plugged in, with the B601 and its OAK in simulation). The camera's place defaults to the OpenYAM's
wrist mount.

Or from a shell:

```bash
curl -s -X POST http://127.0.0.1:5575/apps/tulipulation/api/projects -H 'content-type: application/json' -d '{
  "name": "OpenYAM bench", "arm": "openyam",
  "cameras": [{"type": "uvc", "mount": {"parent": "gripper", "fwd": -7, "left": 0, "up": 7, "tilt": 15, "pan": 0, "roll": 0}}]}'
```

Add a saved pose that looks down at the table. Calibration starts from it, and so do picks:

```bash
curl -s -X PATCH http://127.0.0.1:5575/apps/tulipulation/api/projects/PROJECT_ID -H 'content-type: application/json' -d '{
  "poses": [{"name": "Calibration start", "joints": [0.0, 0.7, 1.3, -1.4, 0.0, 0.0],
             "joint_names": ["arm/yam_joint1", "arm/yam_joint2", "arm/yam_joint3", "arm/yam_joint4", "arm/yam_joint5", "arm/yam_joint6"],
             "tip": {"x": 0.153, "y": 0.0, "z": 0.304, "roll": 180.0, "pitch": -44.2, "yaw": 0.0}}]}'
```

**Check:** the project is in the list, with "OpenYAM" and "USB camera"; its Poses panel shows "Calibration start".

## 5. Connect the real arm (Person)

Open the project → **Real hardware** → **Press and hold to connect the real arm** (hold for 1.5 s).

| Before you hold | On connect | While connected |
|---|---|---|
| Arm folded, 24 V on, workspace clear | DimOS switches the motors on and calibrates the gripper: the jaws open and close once, and the joints carry no torque while they do | **E-STOP** (top right) holds the arm in place with the motors on. **Stopping or leaving the project switches the motors off and the arm drops: send it Home first.** |

**Check:** the band reads `REAL · OpenYAM on can0 · motors on`, the wrist camera's picture is live, and
`curl -s http://127.0.0.1:5575/gateways/dimos/active` says `"running": true`.

The press-and-hold is honoured for 180 s. If a project that was running takes longer to stop, the app starts the
**simulation** instead, by design. Close the project first, wait until nothing runs, then open it on Real hardware.

## 6. Calibrate the wrist camera

The app has to know the camera's lens, where the camera sits on the gripper, and where the table is.
Camera panel → **Calibrate** offers two ways (A and B); C checks the arm itself.

**A. The kit's calibration (first, nothing moves).** Anvil publishes where the OpenYAM kit's wrist camera sits on the
hand and its lens ([anvil-hw](https://github.com/anvil-robotics/anvil-hw): `openyam/openyam-cameras.yaml`,
`anvil-camera-intrinsics/`). For the camera as the kit ships it (not moved, swapped or refocused) that is all the app
needs:

1. Camera panel → **Calibrate** → "Choose your calibration method" → **Anvil's OpenYAM kit default calibration**
   (a drawing of where the camera sits on the gripper: 7.1 cm behind the grasp point between the fingers (about 2 cm in from their ends), 7.4 cm off the gripper's axis,
   tilted 47.3 degrees).
2. **Use the kit's calibration** → **Use it**. The step closes and a notice says it is saved.
3. Send the arm **Home**, then **Restart** (or Close project and open it again on Real hardware): it applies from the
   next start.

The lens is read from the camera's picture: Anvil's camera module comes with one of three lenses, and the fisheye's
round picture has black corners. Only when the picture cannot tell (no black corners) does the step ask which lens it
is. The table's height is not the kit's: the step keeps what a chessboard round measured on this bench, else 0 (the
arm standing on the table).

On the first real arm a chessboard calibration found the same camera angle within 0.2 degrees and the same lens
within about 1 degree (about 7 mm at 40 cm).

**B. A chessboard calibration** measures this camera on this arm: for a camera that was moved, swapped or refocused,
or to check the kit's numbers.

1. Poses → **Calibration start** → **Go**: the arm looks down at the table.
2. **Person:** lay the chessboard **flat** on the table about 25 to 30 cm in front of the base, all of it in the camera's picture.
3. Camera panel → **Calibrate** → **Calibrate with a chessboard**.
   - **Step 1, the lens:** the arm turns the camera around the board in small moves, about 15 shots, then solves the fisheye lens. It passes under 1 px.
   - **Step 2, the camera on the hand:** the arm looks at the board from about 15 views (Automatic is the default; One by one is offered), then solves. It **passes** when the views agree within 5 mm and 2 px.
4. **Use this calibration.** If it does not pass, **Use anyway** keeps it as rough: it works, but picks may miss by about the disagreement (11.9 mm on the first real arm).
5. Send the arm **Home**, **Close project**, and open it again on Real hardware. The pick skills come with the calibration on the next start.

Saved with the project: the camera's place on the hand, the lens (model `equidistant`), and the **table's height**
(`table_z`, the board's height in the arm's coordinates).

**Check:** the camera panel says Kit calibration, Calibrated or Roughly calibrated, and on the next run
`POST .../active/modules/tabledepth/rpcs/table_depth_status` answers `sent` > 0 and `table_z` equal to the
calibration's.

**C. Check the reach (Person, recommended).** The real OpenYAM reads its joints a few degrees off, and the miss that
makes grows with how far the arm reaches: on the first real arm a pick at 69 cm came down short and dragged on the
table, while near the base the same error is about 1.5 cm. The reach check measures it at six points from 25 to 55 cm
(`P25`, `P35`, `P45`, `P55` straight ahead, `L45` and `R45` at 45 cm turned 30 degrees each way), fits a correction
and checks it on points its fit did not see. About 20 minutes; the arm moves slowly and its fingers stay 8 cm above
the table. On the first real arm (2026-12-17) it took the misses from 12 to 38 mm down to 2 to 6.

You need a tape measure and a line on the table from the middle of the base's front face, square to it, and
something small to mark the table under the finger tips (a coin). A box about 4 cm tall that the Perception panel
finds by its word adds the camera's check (`scan`); without one, skip `scan`. The project runs on Real hardware.

**Keep the holds short.** Holding the arm out heats the shoulder motor: on the first real arm joint 2 stopped on rotor
overtemperature two minutes into the hold at 55 cm, after about an hour of holds, and the arm dropped onto the table.
Read the three numbers within a minute, send the arm **Home** between points if the session is long, and `go`
refuses while a motor is warm (rotor 60 C) or faulted. If a motor does stop: do not press Home (the others would drag
the gripper), hold the arm, **Close project**, fold it by hand, and let it cool 15 to 20 minutes.

```sh
cd <this checkout>
tools/reach_check.py setup --object "small box" --object-mm 40
tools/reach_check.py points                     # whether the planner reaches all six; nothing moves
tools/reach_check.py go P25 --person-at-arm     # gripper closed, finger ends 8 cm above the point
#   Person: the gap from the table up to the very tip of the fingers (mm); a coin on the table right under the tips;
#   the coin's distance along the line from the base's front face (mm) and from the line (mm, left +)
tools/reach_check.py measure P25 --gap 66 --fwd 196 --side 0
tools/reach_check.py scan P25 --person-at-arm   # optional, with the box: the folded rest, looks for it; then take it away
#   ... the same for P35, P45, P55 (and L45, R45), then:
tools/reach_check.py home --person-at-arm
PYTHONPATH=src <DimOS checkout>/.venv/bin/python tools/reach_check.py report
PYTHONPATH=src <DimOS checkout>/.venv/bin/python tools/reach_check.py apply --model <the one report recommends> --yes
```

`report` and `apply` need no arm (they read the records). `report` gives each point's errors (height, along the
reach, sideways, and what a pick there would miss by), then each correction, judged on every point left out of a fit
on the others (with two points: fitted on `P25` and `P45`), and which to use. The tape's line is rarely square to the
arm to the degree: its turn is fitted and taken out (a pick does not feel it; the wrist camera turns with the arm).
`apply` saves with the project `joint_offsets` (degrees per joint: every part of the run places the hand and the
camera with them, and the 3D view draws the arm with them), `pick_reach_cm` (up to the first point that fails left
out) and `reach_check` (where they came from). Then send the arm **Home**, **Restart**, and measure two or three
points again: the gap should read 80 mm within 5 mm at every distance.

Until the arm is checked, a pick farther than **50 cm** from the base is refused (the agent says so); `pick_reach_cm`
moves that limit. Before this check existed, the first real arm's fingertips measured 2.2 cm lower than the model
said (2026-11-27), read then as the table's height (`table_z` 0.025 on Bench OpenYAM); the 2026-12-14 board views
point at the joints instead, which a table height cannot correct (`docs/real-hardware.md`).

## 7. Add things to look for

Perception panel → type a word in **A thing to look for** → **Enter**: the detector tries it on the live picture. If it
finds it, **Add to list** (up to 12 words). **Describe** says what the camera sees and offers its words to add.

| Tip | Why |
|---|---|
| Use plain words: "black box", "red cup", "blue block" | On the OpenYAM's camera, "charger" found nothing three times out of three; "black box" found the same charger at once |
| Try each word before relying on it | The list is what the agent scans for by default |
| Keep the list short | With two words on the list, the detector once gave a charger the other word's name |

**Check:** the word's row turns green ("found") with its position on the table.

## 8. Pick and place

1. Agent panel: paste the **OpenAI API key** once ("Start the agent"). It stays on this machine.
2. Put a thing on the table **20 to 35 cm in front of the base**: standing on the table, at least about 1 cm tall,
   narrow enough for the open gripper.
3. Poses → **Calibration start** → **Go** (the camera sees the table).
4. In the Agent chat: **"Pick up the black box."**, then **"Put it back down where it was."** (or "Put it down at x 0.30, y 0.08").

What happens: the agent scans (`scan_objects`), reads the positions (`object_positions`), picks
(`pick_object` → "Pick complete"), and places (`place_at` at the table + 31 mm → "Place complete"). Turn on **Table
gap** to watch the gripper's height: its fingertips stop about 8 mm above the table.

**Check:** the thing ends where you asked, upright, and nothing scraped the table.

**Into a tray, basket or box:** the agent knows a container only by a pose saved above it. Put the arm over the
container (Teleop), save the pose ("above tray"), then ask **"Put the bottle in the tray."** The agent picks, then
calls `place_into` with that pose: the arm moves to the pose, lowers the thing straight down until it hangs 2 cm above
the height it stood at when it was gripped, lets go and rises back. Save the pose with the container's walls clear
below the gripper: the way down is straight and not checked for collisions.

| What it cannot do (yet) | |
|---|---|
| Things on top of other things, or held up | depth comes from the table under them |
| Things within 16 cm of the base | that area is left out, so the arm's own base is never "found" |
| Things farther than 50 cm from the base | the pick is refused until the reach check (section 6C) measured the arm farther out: its error grows with the reach |
| Very flat things (under about 1 cm) | the fingertips stop about 8 mm above the table |
| Rise straight up near the base with the gripper pointing down | the wrist bends at most 95 degrees: tilt the gripper outward, or move out first |

## 9. Stop

Send the arm **Home** (Teleop → Home, or Poses → Home → Go) → **Close project** → Leave. Then switch the 24 V off.
`desktop/run.sh stop` stops the app; it refuses while a person's project runs (`--anyway` overrides).

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Launch fails: `opening-control mode verification failed for 'gripper': CTRL_MODE read-back timed out` | No motor answers | 24 V on? CAN wiring (section 2)? Then `tools/openyam_motors.py` |
| `tools/openyam_motors.py`: all silent; `tc -s qdisc show dev can0` shows a backlog | Nothing on the bus acknowledges frames (arm unpowered or unplugged) | Power and cable; the queued frames go out once the arm answers |
| A running real project goes quiet; the log says `send buffer full after retries` | The arm lost power or its cable while running; DimOS switched the motors off | Close the project, fix power, connect again |
| No `can0` | CANable not seen | `lsusb` should list `1d50:606f`; candleLight firmware; a data cable |
| Real hardware is not offered | The arm is not detected | Plug in the CANable |
| After Restart the project is a simulation | The real confirmation is honoured for 180 s and the old run took longer to stop | Close the project, wait until nothing runs, open on Real hardware |
| Calibration: board found but no views chosen | The lens was not measured yet | Do step 1 (the lens) first, from Calibration start |
| The agent finds nothing | The word | Plainer words; try them in the Perception panel |
| Fingers touch the table | The table's height is off | Table gap and a ruler; correct `table_z` (section 6) |
| Keyboard jog (Q/E/W/S/A/D) sinks, Q barely rises | Known: the arm sags 7-19 mm under gravity and DimOS's jog restarts each press from where the arm sagged to | Position the arm with the Planner or saved poses |
| "No solution" when raising the gripper near the base | The wrist (joint 4) limit, ±95 degrees, with the gripper straight down | Tilt the gripper outward, or move out first |
| The Motors panel shows a hot or silent motor | What the motors report on the bus | Let it cool; check its cable; the thresholds are in the panel's footer |

## Automating it

An agent can do everything but the Person steps from a shell. Module ids are the class names in lower case.

| Goal | Call |
|---|---|
| What runs | `GET /gateways/dimos/active` |
| Its modules | `GET /gateways/dimos/active/modules` |
| Arm state, tip pose | `POST .../modules/manipulationmodule/rpcs/door_status` |
| Plan and move to joints | `door_plan_joints` `[[q1..q6]]`, then `door_execute` |
| Plan to a tip pose (world frame, metres; top-down is orientation `[1, 0, 0, 0]`) | `door_plan_pose` `[{"position": [x, y, z], "orientation": [qx, qy, qz, qw]}, "joint"]` |
| Is a pose reachable (nothing moves) | `door_evaluate_pose` `[{"position": [...], "orientation": [...]}, seed_joints]` → `feasible` |
| Try words on the live picture | `objectsceneregistrationmodule` `try_words` `[["black box"]]` → `{"job": n}`, then `tried` `[n]` → `found` with `position` |
| Scan for things (a calibrated camera with depth) | `objectsceneregistrationmodule` `scan_objects` `[["black box"]]` → ids; `get_detected_objects` → their positions; `pickandplacemodule` `pick_object` `[id]`, `place_at` `[x, y, z]` |
| Table depth status | `tabledepth` `table_depth_status` |
| Motors (temperatures, state) | `motorhealth` `motor_health` |
| Talk to the agent | `agentchat` `say` `["Pick up the black box."]`, then `chat_since` `[n]` |
| Bus check without a run | `python3 tools/openyam_motors.py can0` |

Rules for agents: connecting the real arm is a person's press-and-hold in the page. Never send on the CAN bus
except with the read-only check. Before stopping a real run, send the arm Home.

## Repository map

| Path | What |
|---|---|
| `dimos.yaml`, `icon.svg`, `flake.nix` | the Desktop app |
| `frontend/` | the page |
| `server/` | the app's server (Python, standard library) |
| `src/tulipulation/` | the DimOS package: bench scene, arms, blueprint generator (`tulipulation.project`), table depth, hand-eye calibration, grasps, motor health |
| `desktop/` | start / stop the app's own Desktop and its zenoh hub |
| `tools/` | shell helpers: `openyam_motors.py` (read-only bus check), `gw.py` (gateways) |
| `tests/stories/` | the checks (`<DimOS checkout>/.venv/bin/python -m pytest tests/stories -q -p no:cacheprovider`, the checkout being `dimos.dir` of the home) |
| `docs/real-hardware.md` | the real arm in depth: what runs, each moment, what was measured |
| `docs/build-notes.md` | how it is put together, decisions, problems found in DimOS and Desktop |
| `docs/stories-status.md` | which user stories pass, with evidence |
| `docs/docker.md` | the Docker image (simulation) |
| `AGENTS.md` | working on this repository |
