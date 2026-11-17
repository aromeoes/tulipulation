# Step 0 spike: the bench in simulation (2026-11-17)

Simulation only, no UI. One MuJoCo bench scene (table, rubber duck, mug, bottle, open bin, AprilTag) with an arm
attached by DimOS's `MujocoSimModule`, driven by stock DimOS modules. Run on the Legion with DimOS main `6dfbb4f`
(the clone and virtualenv of `seeed-arm-web`, nothing installed into it).

## Results

| # | Question | Answer | Evidence | What it means for the app |
|---|---|---|---|---|
| 1 | Does `scan_objects` find the duck, mug, bottle, bin? | **Yes for duck, mug, bottle with the stock settings, if the picture is upright.** Scores 0.82 / 0.62 / 0.58, position error 0.7 / 1.0 / 6.7 cm. The bin is found only as "black box" (0.26, 0.6 cm), never as "bin", "tray" or "container". | `logs/q1_perception_upright.log`, `images/q1_upright_1.png` | Perception from the simulated camera works without ground truth. The scan pose must give an upright picture, and the agent needs prompt hints (bin = "black box"). |
| 2 | Can `pick_object` + `place_at` put the duck in the bin? | **Not as specified with the stock grasp. Yes with three changes** (B601): duck at x 0.33 instead of 0.44, pre-grasp 5 cm instead of 10, and a grasp on the duck's head (new, 50 lines). Duck ended inside the bin. Mug: not done (8.2 cm body, 5.7 cm jaw). | `logs/q2_pick_place_duck_top_near.log`, `images/q2_duck_top_near_after_place.png` | The default layout is out of the B601's top-down reach, and the stock grasp cannot take objects wider than the jaw. Needs a layout per arm and a better grasp provider. |
| 3 | E-stop and operator hold at runtime? | **Yes, both exist and work.** `set_estop(True)` stops a jog and a planned trajectory within 0.5 s, `operator_hold` latches on, cannot be acknowledged while latched. Clear = `set_estop(False)` then `task_invoke("operator_hold", "acknowledge")`. Nothing resumes by itself. | `logs/q3_estop.log` | The app's E-STOP and "Clear E-STOP" map onto two RPCs. The hold task must be added to the coordinator's task list. |
| 4 | Can CollectionModule + EpisodeMonitorModule record every stream? | **Yes.** 10 streams (colour, depth, camera info, joint state, joint commands, twist and gripper commands, tf, true object poses, episode status). DimOS's own check passes once the camera runs at 30 fps and the gripper has been commanded once. 206 MB for 10.7 s. | `logs/q4_record_mcap_30fps.log`, `logs/q4_imitation_inspect_30fps.log` | Recording works in simulation. Depth makes it 19 MB/s. The task text is fixed at launch (one per blueprint run). |
| 5 | Jog with end-effector twists, open and close the gripper? | **Yes**, translation and rotation in the world frame, gripper by `gripper_command`. On the B601 the motion is slow and imprecise: 4.2 cm of 6 asked, and the fingertip drifts 4 to 11 cm during a rotation. At the upright scan pose the jog barely moves (0.4 cm of 6). | `logs/q5_teleop.log`, `logs/q3_estop.log` | Keyboard teleop is wired correctly. The B601's 0.2 rad/s joint limits and the scan pose make it feel bad; the xArm tracks well (5.5 of 6 cm, no drift). |
| 6 | Same bench with xArm7 and OpenYAM? | **xArm7: yes, everything** (planner, jog, gripper, perception, and it picks the duck at the specified position and bins it, with the head grasp). **OpenYAM: loads, jogs, gripper works, best camera view; the planner refuses every start state** (not solved). | `logs/q6_other_arms_xarm7_pick_duck_top.log`, `logs/q6_other_arms_openyam.log`, `images/q6_*` | One bench for three arms is feasible. Each arm needs its own MJCF wrapper, mount height, camera, tip frame, gripper direction and scan pose. |

## The scene

| File | What |
|---|---|
| `scene/bench.xml` | The bench, no robot. Table top at z = 0, arm base at the origin, x forward, y left |
| `scene/arms/b601.xml` | Seeed B601-DM: vendor kinematics as in `seeed-arm-web`, actuators, gravity compensation, wrist camera |
| `scene/arms/xarm7.xml` | Generated from DimOS's `data/xarm_grasp_sim/xarm7.xml` (keyframe removed) |
| `scene/arms/openyam.xml` | Generated from the vendor MJCF (actuators, damping, gravity compensation, camera, reversed fingers added) |
| `scene/assets/` | `duck.obj` + `duck.png` (Khronos sample duck, converted), `mug.obj` and `bottle.obj` (from DimOS), the tag |

The two files are joined by `MujocoSimModule(scene_xml=..., robot_mjcf=..., robot_meshdir=..., spawn_z=...)`, which is
stock DimOS. `tulip_spike/bench.py` `compose()` does the same join for standalone checks.

| Object | Position (x, y) | Size | Mass | Collision |
|---|---|---|---|---|
| duck | 0.44, 0.17 | 8.5 cm tall, 9.1 long, body 6.4 wide, head 4.6 wide | 60 g | box (body) + cylinder (head) |
| mug | 0.48, 0 | 9.5 cm tall, 8.2 across, handle toward -y | 300 g | cylinder |
| bottle | 0.44, -0.17 | 20 cm tall, 6.8 across | 450 g | cylinder |
| bin (fixed) | 0.27, 0 | inside 15.6 x 20 cm, walls 6 cm | static | 5 boxes |
| AprilTag 36h11 id 0 | 0.27, -0.21 | 6 cm black square | static | none |

![bench with the B601](images/bench_b601_overview.png)

## 1. Perception

Settings: `detector_backend="owlv2"`, `segmentation_backend="yolo"`, `detector_confidence=0.07`,
`segmentation_confidence=0.05` (DimOS's `xarm/blueprints/grasp.py` and `seeed-arm-web`, identical). Error is the
distance between the reported box centre and the true centre of the object's bounding box. First scan 3.1 s, later
scans 0.5 s.

Upright view, B601 joints `[0, -0.5, -1.25, 1.5, 0.3, 1.5708]` (`images/q1_upright_camera.png`):

| Prompts | duck | mug | bottle | bin |
|---|---|---|---|---|
| rubber duck, mug, bottle, bin | 0.82, 0.7 cm | 0.62, 1.0 cm | 0.58, 6.7 cm | not detected |
| yellow rubber duck, blue mug, green bottle, black box | 0.76, 0.7 cm | 0.66, 1.0 cm | 0.68, 6.7 cm | 0.26, 0.6 cm |
| duck, cup, bottle, tray | 0.80, 0.7 cm | 0.55, 1.0 cm | 0.58, 6.7 cm | wrong ("tray" 0.13, a 44 cm box over the gripper finger and the bin) |
| toy, coffee mug, plastic bottle, container | 0.28, 0.7 cm | 0.40, 1.0 cm | 0.49, 6.6 cm | not detected |

Same scene, picture turned a quarter turn (wrist not rotated, joints `[0, -0.7, -1.8, 1.5, 0, 0]`,
`images/q1_overview_camera.png`):

| Prompts | duck | mug | bottle | bin |
|---|---|---|---|---|
| rubber duck, mug, bottle, bin | 0.09, 1.3 cm | 0.09, 0.2 cm | 0.17, 1.6 cm | not detected |
| yellow rubber duck, blue mug, green bottle, black box | 0.09, 0.9 cm | 0.11, 2.7 cm | 0.35, 1.6 cm | 0.21, 0.3 cm |
| duck, cup, bottle, tray | 0.29, 0.8 cm | 0.09, 0.2 cm | 0.17, 1.6 cm | not detected |

| Finding | Detail |
|---|---|
| Picture orientation decides the score | Upright 0.6 to 0.8; turned a quarter turn 0.09, just above the 0.07 threshold. The B601's camera sits beside the gripper, so its natural picture is turned. Fix used: rotate the wrist 90 degrees at the scan pose |
| The bin needs "black box" | "bin", "tray", "container" fail. With "black box" there are false positives at this threshold: a 44 cm box over the gripper finger and the bin (0.12) and the AprilTag (0.07) |
| Bottle position is 6.7 cm off in the upright view | Its mask takes in background (reported size 20 x 20 cm). 1.6 cm in the other view |
| Straight-down view (xArm scan pose) misses the mug | The mug from above is a blue disc: labelled "rubber duck" 0.20. Duck 0.73, bottle 0.16 |
| OpenYAM's camera view is the best | duck 0.85, mug 0.63, bottle 0.50, bin as black box 0.36 (`images/q6_openyam_wrist.png`) |
| Object ids persist across scans | A second scan relabels the same ids; stale and duplicate entries appear (two "mug" entries, one on the bottle) |
| A scan registers detections as planner obstacles | A false detection on the gripper could block planning (not observed to do so here) |

Not tried: other detectors (`yoloe`, `moondream`), a higher threshold, the real camera.

## 2. Pick and place (B601)

| Run | Change from stock | Result | Log |
|---|---|---|---|
| duck at (0.44, 0.17), centred grasp, pre-grasp 10 cm | none (seeed-arm-web's settings) | **fails**: `IK failed: NO_SOLUTION` at the pre-grasp. Out of top-down reach | `q2_pick_place_duck_centered.log` |
| same, pre-grasp 5 cm | pre-grasp | **false success**: "Pick complete", duck still on the table, jaws closed on nothing (the 5.7 cm jaw came down on the 6.4 cm body) | `q2_pick_place_duck_pregrasp5.log` |
| same, head grasp (`TopGraspModule`), pre-grasp 5 cm | grasp, pre-grasp | **fails**: IK again (grasp is 2.7 cm higher) | `q2_pick_place_duck_top.log` |
| duck at (0.33, 0.17), stock `HeuristicGraspModule`, pre-grasp 10 cm | position | **fails**: "Closed the gripper ... Final gripper position 1.03", fingers jammed on the body, duck tilted | `q2_pick_place_duck_stock_near.log` |
| duck at (0.33, 0.17), head grasp, pre-grasp 5 cm | position, grasp, pre-grasp | **works**: lifted 5 cm, `place_at(0.27, 0, 0.12)`, duck ends at (0.273, -0.013, 0.003), inside the bin | `q2_pick_place_duck_top_near.log` |

| Finding | Detail |
|---|---|
| B601 top-down reach | A straight-down grasp needs the wrist about 27 cm above the fingertips. At 0.47 m from the base that only works below about z = 0.07. The objects at x 0.44 to 0.48 are at the edge; x 0.33 works |
| The jaw opens 5.7 cm | Duck body 6.4, mug 8.2, bottle 6.8: none fits across. Only the duck's head (4.6) does, with 5 mm to spare on each side |
| `pick_object` can report "Pick complete" with nothing held | Seen on the B601 and the xArm. The app must not trust the message; in simulation it can check the object's true pose |
| The stock grasp provider gives one grasp | Top-down, around the middle of the object's points. No side grasp, no rim grasp, no handle grasp |

Mug: not attempted. It cannot be taken across its body by the B601, and its collision shape is a solid cylinder, so a
rim grasp cannot work either. It would need a hollow collision shape and a grasp on the wall or the handle.

## 3. E-stop and operator hold

Source: `dimos/control/coordinator.py` (`set_estop`, `task_invoke`), `dimos/control/tasks/operator_hold_task/`.
The hold is a coordinator task (`operator_hold_task()`, priority 100) that the blueprint must list. Its commands:
`request(route, reason)`, `acknowledge()`, `get_status()`; routes `manual`, `failsafe`, `agent`.

| Test | What happened |
|---|---|
| Jog, `set_estop(True)` after 2 s, twists keep arriving | Hand stops within 0.5 s and stays. Status: `on=True route='failsafe' reason='e-stop' estopped=True` |
| `acknowledge` while latched | Refused, hold stays on (log: "cannot be acknowledged while the e-stop is latched") |
| `set_estop(False)` | E-stop cleared, hold still on, a 2 s jog moves the hand 0.00 cm |
| `acknowledge` | Hold off, jog moves again |
| Planned trajectory, `set_estop(True)` mid-way | Stops within 0.5 s (joint1 0.37, settles at 0.39 of 0.6). `move_to_joints` returns "Execution ended with ABORTED". After clear + acknowledge nothing resumes. A new `move_to_joints` completes |
| `request("manual", "spike test")` during a jog, no e-stop | Hand freezes while twists keep arriving. `acknowledge` releases it |

In simulation (hardware adapters) the e-stop leaves the last position target in place, so the arm holds its pose. On a
robot behind a connection module the coordinator stops sending and the robot's own deadman halts it (from the
docstring, not tested).

## 4. Recording

`tulip_spike/recorder.py`: a subclass of `CollectionModule` with extra input ports, `record_tf=True`, depth stored
with `lz4+lcm` (the default for images is JPEG, which would destroy float depth). `EpisodeMonitorModule` driven by
RPC: `command("start" | "save" | "discard")`, `get_status()`.

| Item | Value |
|---|---|
| Written to | `spike/recordings/episode_mcap_<time>/` (`recording.mcap` + `schema.json`); `--format sqlite` gives `recording.db` |
| Size | 206 MB for 10.7 s at 30 fps (102 MB for 10 s at 15 fps); almost all of it is depth |
| What is recorded | Everything from blueprint start to stop, not only the episode. Episodes are time ranges marked by the status events |
| Task text | In every event on the `status` stream, field `task_label`, e.g. `{"last_event": "start", "task_label": "Put the duck in the bin", ...}`. It is `EpisodeMonitorModule`'s `task` config, fixed at launch. Nothing in `schema.json` |
| Episode name or note | Not stored anywhere |

| Stream (30 fps run) | Messages | Encoding |
|---|---|---|
| `color_image` | 321 | jpeg |
| `depth_image` | 321 | lz4+lcm |
| `camera_info` | 11 | lcm |
| `coordinator_joint_state` | 917 | lcm |
| `coordinator_joint_command` | 855 | lcm |
| `ee_twist_command` | 302 | lcm |
| `gripper_command` | 3 | lcm |
| `tf` | 1053 | lcm |
| `body_poses` (true object poses) | 1284 | lcm |
| `status` (episode events) | 4 | json |

`dimos imitation inspect`: 1 saved, 1 discarded, quality **PASS** (150 of 150 frames). The first try **failed** for
two reasons, both fixed by settings: the simulated camera defaults to 15 fps and the dataset grid is fixed at 30 Hz;
and `coordinator_joint_command` does not name the gripper joint until the gripper has been commanded once.

## 5. Teleop by twists

`tulip_spike/probe.py` publishes what `KeyboardTeleopModule` publishes (`ee_twist_command: TwistStamped`,
`gripper_command: Float32`); the keyboard module itself is a pygame window and was not run. B601, hand pointing down
at (0.29, 0, 0.20):

| Command | Asked | Hand did |
|---|---|---|
| linear +x / -x, 2 cm/s, 3 s | 6 cm | +4.18 / -4.17 cm, 0.5 cm off axis |
| linear +y / -y | 6 cm | +3.68 / -3.70 cm |
| linear +z / -z | 6 cm | +1.91 / -3.68 cm, up to 1.7 cm off axis |
| angular x, 0.3 rad/s, 2 s | 34 deg | 22.5 deg about world x, fingertip drifts 4 cm |
| angular y | 34 deg | 17 to 29 deg, drifts 6 to 11 cm |
| angular z | 34 deg | 29 deg, drifts 5.5 cm |
| `gripper_command` 0.0 / 1.0 / 0.5 | closed / open / half | `finger_left` 0.0002 / 0.0283 / 0.0144 m |

Twists are in the world frame. xArm7 for comparison: 5.5 of 6 cm, rotation 31.7 of 34.4 deg, no drift.

## 6. Other arms

| | B601 | xArm7 | OpenYAM |
|---|---|---|---|
| Robot MJCF | written here from the vendor file | DimOS's, keyframe removed | generated from the vendor file |
| What had to be added | actuators, gravity compensation, camera, finger coupling, reversed fingers | nothing but removing the `home` keyframe (MuJoCo refuses to attach it to a scene with free objects) | actuators, damping, gravity compensation, camera, reversed fingers, arm collisions off |
| Mount height | 0 | 0 (as DimOS's grasp scene; the base mesh reaches 4 cm below) | 7.6 cm (its origin is inside its base) |
| Tip frame for grasping | `tcp` added on `link6` | `link_tcp` | `tcp` added on `arm_tcp`, turned a quarter turn |
| Scan pose | `[0, -0.5, -1.25, 1.5, 0.3, 1.5708]` | DimOS's `[0, -0.046, 0, 1.839, 0, 1.871, 0]` | `[0, 0.3, 1.35, -1.6, 0, 0]` |
| Loads on the bench, sim adapter attaches | yes | yes | yes |
| Planner (`move_to_joints`) | yes | yes | **no**: "Invalid start configuration requested" |
| Twist jog, gripper | yes | yes | yes |
| Perception | yes | yes (mug missed from above) | yes |
| Pick duck at (0.44, 0.17), place in bin | no (reach) | **yes** with the head grasp and `grasp_depth_search=0.04`; stock grasp: rejected by the contact check, then a false "Pick complete" | not tried |

OpenYAM planner failure: happens with DimOS's unmodified OpenYAM planning model, at DimOS's own home pose, with the
gripper closed, half open and open, before any scan. Cause not found. Not tested: DimOS's own OpenYAM blueprints in
simulation (they use the CAN connection module, which this spike must not start).

## Reproduce

```bash
cd ~/dimos/dim-playground/tulipulation/spike

# once: the native recorder (question 4), into .cache/ (not into the DimOS checkout)
nix --extra-experimental-features 'nix-command flakes' build -L \
  path:/home/tule/dimos/seeed-arm-web/dimos/dimos/experimental/memory/rust -o .cache/recorder

# once, only to regenerate assets and arm files (results are committed)
PY=/home/tule/dimos/seeed-arm-web/dimos/.venv/bin/python
$PY scripts/convert_duck.py ~/dimos/dim-playground/assets-src/duck/Duck.glb
$PY scripts/convert_mug.py /home/tule/dimos/seeed-arm-web/dimos/data/xarm_grasp_sim/assets/manip/cup.obj
(cd /home/tule/dimos/seeed-arm-web/dimos && $PY ~/dimos/dim-playground/tulipulation/spike/scripts/build_openyam_arm.py \
  && $PY ~/dimos/dim-playground/tulipulation/spike/scripts/build_xarm7_arm.py)

# plain MuJoCo, no DimOS: load, settle, save pictures
(cd /home/tule/dimos/seeed-arm-web/dimos && MUJOCO_GL=egl $PY ~/dimos/dim-playground/tulipulation/spike/scripts/render_bench.py --arm b601)

# through DimOS (each starts the blueprint, runs, stops; output also in logs/)
./run.sh scripts/smoke.py
LOG_TAG=upright  ./run.sh scripts/q1_perception.py --view upright
LOG_TAG=overview ./run.sh scripts/q1_perception.py --view overview
LOG_TAG=duck_centered  ./run.sh scripts/q2_pick_place.py
LOG_TAG=duck_top_near  ./run.sh scripts/q2_pick_place.py --pregrasp 0.05 --grasp top --at 0.33,0.17 --tag _top_near
./run.sh scripts/q3_estop.py
LOG_TAG=mcap_30fps ./run.sh scripts/q4_record.py --fps 30 --prime-gripper
(cd /home/tule/dimos/seeed-arm-web/dimos && .venv/bin/dimos imitation inspect ~/dimos/dim-playground/tulipulation/spike/recordings/<dir> -v)
./run.sh scripts/q5_teleop.py
LOG_TAG=xarm7   ./run.sh scripts/q6_other_arms.py --arm xarm7
LOG_TAG=xarm7_pick_duck_top ./run.sh scripts/q6_other_arms.py --arm xarm7 --pick duck --grasp top --depth-search 0.04
LOG_TAG=openyam ./run.sh scripts/q6_other_arms.py --arm openyam
```

`tulip_spike/session.py` sets `SIMULATION=mujoco`, a private `ZENOH_DOMAIN` per run (a DimOS Desktop was running on
this machine during the spike; the two cannot hear each other) and `MUJOCO_GL=egl`. The only hardware the coordinator
has is the `sim_mujoco` adapter. No serial port, CAN interface or camera is opened.

## Problems found

| # | Problem | Where | Workaround used |
|---|---|---|---|
| 1 | DimOS's `cup.obj` is a mug lying on its handle and squashed (11 x 7 cm), under an upright cylinder collider | `data/xarm_grasp_sim/assets/manip/cup.obj` | `scripts/convert_mug.py` stands it up and makes it round |
| 2 | `xarm7.xml`'s `home` keyframe stops it being attached to a scene with free objects | `data/xarm_grasp_sim/xarm7.xml` | keyframe removed in a generated copy |
| 3 | The OpenYAM MJCF has no actuators, damping, camera or gravity compensation, and its origin is inside its base | `dim_description/openyam_single` | generated wrapper, mount height 7.6 cm |
| 4 | `MujocoSimModule` assumes a gripper joint runs opposite to its command | `mujoco_sim_module.py` `_gripper_joint_to_ctrl` | finger joints reversed in every arm file written here |
| 5 | OpenYAM: planner rejects every start state in simulation | planner / OpenYAM model | none |
| 6 | Detector scores collapse when the picture is turned a quarter turn | OWLv2 on the wrist picture | scan pose with the wrist rotated |
| 7 | `pick_object` reports "Pick complete" with nothing in the jaws | `PickAndPlaceModule` | check the simulator's true pose |
| 8 | One top-down grasp at mid-height only; fails on anything wider than the jaw | `HeuristicGraspModule` | `tulip_spike/grasp.py` `TopGraspModule` |
| 9 | Default bench layout is out of the B601's top-down reach | geometry | duck moved to x 0.33 for the B601 |
| 10 | B601 twist jog is slow and drifts; almost no motion at the upright scan pose | 0.2 rad/s limits on joints 1 to 3, wrist near its limit | none |
| 11 | Recording quality check fails with the default 15 fps camera and before the first gripper command | `MujocoSimModule` default, `coordinator_joint_command` | `fps=30`, command the gripper once at start |
| 12 | Depth makes recordings 19 MB/s | lz4 of float32 depth | none |
| 13 | At start DimOS offers host changes (zenoh locked-memory limit) and applies them with `sudo` when there is no terminal | `system_configurator` | `session.py` makes it report only |
| 14 | The 2D detections message carries no label or score | `detections_2d` | boxes drawn without labels |
| 15 | `EpisodeMonitorModule`'s first "init" event is not in the recording | start order | none |

## New code the app would need (in DimOS or beside it)

| Need | Why |
|---|---|
| A bench package: scene + per-arm MJCF wrapper, mount height, camera mount, tip frame, gripper task, scan pose, object layout | Every arm differed in all of these (section 6) |
| A grasp provider that handles objects wider than the jaw (head, rim, handle, side) or GraspGenX | Stock heuristic fails on duck, mug and bottle with the B601 |
| A real grasp check after closing | "Pick complete" with empty jaws |
| Per-episode task text, name and note | The recorder has one task string per launch |
| Episode-only recording, or trimming, and an option to drop or compress depth | Recording runs from launch to stop at 19 MB/s |
| A second (outside) simulated camera and several cameras per `MujocoSimModule` | The module publishes one camera |
| An upright wrist picture (camera mount or image rotation before detection) | Detector scores |
| Fix for the OpenYAM planner start state in simulation | Section 6 |
| A web keyboard teleop publishing `ee_twist_command` / `gripper_command` | The stock one is a pygame window |

## Not done, and things to know

| Item | Detail |
|---|---|
| Mug pick | Not attempted (geometry, section 2) |
| OpenYAM planner and pick | Planner fails; pick not tried |
| xArm6 | Not tried (DimOS has no simulated xArm6 scene) |
| Hand-eye calibration on the tag | Not run. The tag is in the scene and visible in the upright view |
| Desktop-pinned DimOS | Everything ran on main `6dfbb4f`. In the Desktop 0.2.268 checkout (`desktop-gateway-v8.4.7`) the same source files exist (operator hold, `set_estop`, collection, keyboard teleop, eef twist, B601 config, `scene_xml` / `robot_mjcf`): checked by file, not run |
| Agent chat, MCP server, cockpit, viser | Not in the spike's blueprint (skills were called over RPC) |
| First smoke run | Before the configurator was set to report only, DimOS ran `sudo prlimit` on its own process (per process, gone when it exited) and tried to write `/etc/security/limits.d/99-dimos-memlock.conf`, which failed because the folder does not exist. Nothing on the host changed |
| Files written outside this folder | 196 DimOS run logs (1 MB, git-ignored) in `seeed-arm-web/dimos/logs/` from the runs before `DIMOS_RUN_LOG_DIR` was set; left in place. Any model weights DimOS fetched are in its usual caches |
| Local only (git-ignored) | `recordings/` (one 206 MB recording kept), `.cache/recorder`, `images/*_depth.npy`, `logs/dimos/` |
