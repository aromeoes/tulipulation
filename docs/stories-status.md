# Stories status

Checked on the Legion on 2026-11-23, in simulation (DimOS `desktop-gateway-v8.5.1`, Desktop 0.2.279 in its own home
on port 5575), recorded on video (`tests/record/run.py`). The R stories and S7 use the real OAK-D-S2 on the desk in
Camera only, with the arm on DimOS's mock connection. The real B601 was run by the owner at the arm (connect, E-STOP,
jog, Planner); no check moves it.

The suite has 269 checks. The full recorded run (14:51 to 17:44 UTC, 2 h 50 min) passed 257 of 267; the ten that
failed were fixed or made sound and passed when recorded again (two offline checks were added with the fixes):

| Check | Why it failed | Then |
|---|---|---|
| R1 to R7 (real camera) | The OAK was on USB the whole time (3-1, 03e7:2485, USB 2), so not a missing camera. After R1's mount change restarted the project, the driver opened the OAK and then hung, with no error and no picture, while building or starting its pipeline: only opening had a time limit. R1 waited 400 s for the restart, R2 to R7 then had no camera | App fixed (`oak_camera.py`): opening, building and starting are one bring-up with a 40 s limit; a hung or failed one is closed and tried again once the OAK is quiet on USB; each step is logged. R1 to R7 passed, recorded |
| R4, on the first rerun | The detector found the power bank and the red box, but `seen_things` left the red box out as "a mark": in the camera's own frame the depth of a box's top seen from above is as thin as a tag | App fixed (`scene_facts.py`): flat is told only in the world frame; `seen_things` names what it leaves out and why. The check now asks that the answer names what the detector found in that turn. Passed |
| T3 plan | Dragging the handle's arrow at one spot moved nothing: from the B601's new start pose another part of the handle lies over it | Check fixed: the arrow is taken at several spots, as the drag check does. Passed |
| T6 | Cancel plan came after the 1.2 rad turn had already ended (the recording slows the check), so the arm was at its target | Check fixed: a 2 rad turn, and the check makes sure the plan still runs when Cancel plan is pressed. Passed |
| Page follows (two pages) | Page A had been hidden for long, so the browser ran its timers once a minute and it did not see the project end within 60 s. Passed alone, unchanged | Check fixed: page A is brought to the front before its last wait. Passed |

The projects' saved poses are the same after the runs as before them (13 projects compared).

"pass" means the story's checks passed in their last run and its video is from that run.
Videos: `../stories/videos/<ID>.mp4`, summary `../stories/results.json`.

Counts (69 stories in results.json): pass 60, partly 2 (C1, S3), built and waiting for the owner's hands-on test 1
(T4), not built 6 (K1 to K6: calibrating a real camera).

| Group | Stories | Pass | Other |
|---|---|---|---|
| P projects | 7 | 7 | |
| H hardware | 7 | 7 | |
| S simulation and modes | 7 | 6 | S3 partly |
| V views | 5 | 5 | |
| T teleop | 6 | 5 | T4 owner QA |
| E episodes | 8 | 8 | |
| A agent | 10 | 10 | |
| L perception panel | 3 | 3 | |
| R real camera | 7 | 7 | |
| K calibration | 6 | 0 | not built |
| C cloud | 3 | 2 | C1 partly |

| Story | Status | Check and evidence | Notes |
|---|---|---|---|
| P1 | pass | `test_slice4.py::test_P1_P3_P2_P5_create_leave_reopen` | |
| P2 | pass | same, `screens/open-project.png` | Tasks, poses and cameras come back |
| P3 | pass | same, `screens/leave.png` | |
| P4 | pass | `test_slice1.py::test_P4_starting_a_project_shows_progress`, `::test_P4_a_failure_says_what_failed`, `test_real_mode.py::test_P4_a_launch_shows_only_the_project_being_started_and_cancel_cancels`, `screens/real/launch-view.png` | Every launch and relaunch shows in one view over the blurred workbench: the project's name, arm and mode, the step with seconds, the launch's own log, one Cancel. Nothing that opens or creates a project can be seen, pointed at or focused meanwhile. Cancel stops the launch and returns to the projects (a cancelled connection to a real arm says what state the arm is in). A failure stays there with its reason |
| P5 | pass (skip path); adding a key in the panel: built, form not clicked by a check | same as P1, `screens/agent-no-key.png` | The agent checks give the key through the same server route the form uses, then restart the project |
| P6 | pass | `test_seeing.py::test_P6_detector_and_things_to_look_for_are_project_settings`, `test_seeing_settings.py`, `screens/seeing/*.png`, `tests/out/P6_seeing.json` | Project settings (the gear beside the project's name) and a collapsed Advanced in the New project form: DimOS's three detectors with what each is good for and what it costs, DimOS's own default marked (OWLv2 at 0.07 with YOLO-E masks, the setting of DimOS's simulated grasp blueprint; the module's bare default is YOLO-E), and the list of things to look for. Apply restarts the project. DimOS's scan took 1.9 s with Moondream and 0.8 s with OWLv2 in the check |
| P7 | pass | `test_home_live.py::test_P7_the_home_card...`, `test_home.py`, `screens/home/*.png` | One card: Start new project, Open project; an automated check's run shows with Take over |
| H1 | pass | `test_slice4.py::test_H1_H3_H4_new_project_form_shows_hardware_and_models`, `tests/out/H1_hardware.json` | B601 bridge (USB 2e88:4603) and OAK (03e7:2485) carry REAL. Read from sysfs only, nothing opened |
| H2 | pass | `test_slice4.py::test_H2_every_arm_is_teleoperated_in_simulation`, `tests/out/H2_teleop.json` | B601, xArm7 and OpenYAM, each in a project with the OAK-D S2 and a RealSense D435i that is not plugged in: left, right, up, down, then pitch, yaw and roll with Shift, measured from DimOS, both cameras live |
| H3 | pass | `test_slice4.py::test_H3_arm_cards_show_the_model_and_sway_on_hover`, `screens/new-project.png` | The hovered card's model sways gently, the others stay still, it returns to rest when the pointer leaves. Arms: B601, xArm7, OpenYAM |
| H4 | pass | H1's check, `screens/new-project-cameras.png` | "Other camera" has no model and shows as text |
| H5 | pass | `test_calibration.py::test_H5_camera_is_calibrated_with_the_bench_tag`, `screens/calibrat*.png` | A simulated camera that was never calibrated shows "Pose from mount (simulation)" and the project already sees; the guided calibration against the bench's tag then replaces the mount pose (badge "Calibrated"), within 1 mm and 0.3 degrees of the simulator's truth on the B601. Also run on the xArm7 and OpenYAM (`test_slice5_other_arms.py`) |
| H6 | pass | `test_slice4.py::test_V1_H6_H7_three_cameras_and_mounts`, `screens/mount.png` | Tilt +15 degrees and 3 cm up: measured 15 degrees and 3 cm. Applying a mount restarts the project |
| H7 | pass | same | Fixed cameras are within 5 mm of their mount numbers |
| S1 | pass | `test_slice1.py::test_S1_band_says_simulation` | REAL HARDWARE cannot be reached in this version |
| S2 | pass, with other objects | `test_slice1.py::test_S2_new_project_starts_on_the_bench` | The bench has a block, a box, a can and the bin: the set DimOS's official pick skill takes. The duck and the bottle were dropped (no arm picks them with the stock grasp) |
| S3 | partly: built, run by the owner on the real arm for connect, E-STOP, jog and the Planner; the rest on DimOS's mock connection | `test_real_mode.py` (three checks), `docs/real-hardware.md`, `screens/real/*.png` | One project, two modes. Opening a project whose arm is plugged in asks Simulation or Real hardware; real needs a held confirmation that says what happens, then connects directly through DimOS's stock connection for the B601 (twist coordinator, planner, Home, E-STOP as in simulation). Camera (the app's OAK module), recorder and agent are in the real variant and were run with the real OAK on the mock connection, not yet on the arm. Checks never hold the confirmation to its end and never open the arm's port. Only the Seeed B601-DM |
| S7 | pass, with the real OAK-D-S2 on the Legion | `test_real_mode.py::test_S7_camera_only_runs_the_real_camera_with_no_arm`, `tests/out/S7_camera_only.json`, `screens/real/camera-only*.png` | Camera only: the real camera's picture, the arm drawn on DimOS's mock connection, no serial port open. Only for a B601 project with an OAK as wrist camera |
| S4 | pass | `test_slice1.py::test_S4_estop_halts_and_latches`, `screens/estop.png` | Jog and planner checked; the agent's skills go through the same coordinator hold (not checked with a running agent move) |
| S5 | pass for the stories run per arm | `test_slice4.py::test_S5_same_bench_other_arm[b601]`, `[xarm7]`, `[openyam]`, `tests/out/S5_*.json`, `screens/bench-*.png` | One scene definition (same table, bin, block, box, can) with a placement table per arm: the OpenYAM has the objects 3 cm nearer the centre line. Per arm the check runs S1, S2, V1, V2, T1 (two axes and a rotation), T2, S4, T5 (Home through the planner), E1, E2, E7. Not run per arm: agent pick, replay, export, mounts |
| S6 | pass, on the Legion with the mode switched on | `test_no_gpu.py::test_S6_without_a_gpu_the_bench_keeps_time`, `tests/out/S6_no_gpu.json`, `screens/no-gpu-band.png` | The project run as on a server without a GPU (5 pictures a second, each made to take 120 ms, no shadows): real-time factor 1.00 with 70 percent of the physics steps made up after the pictures; the band says "MuJoCo · No GPU on this server: camera pictures are slower" when the server's state says there is no GPU; V2 and T1 pass at that picture rate. Not run on the AWS machine by me |
| V1 | pass | `test_slice1.py::test_V1_...`, `test_slice4.py::test_V1_H6_H7_...`, `screens/three-cameras.png` | Three cameras arrive at about 2 pictures a second each in the page (`tests/out/V1_three_camera_rates.json`) |
| V2 | pass | `test_slice1.py::test_V2_3d_view_follows_the_arm` | |
| V3 | pass | `test_slice1.py::test_V3_panels_move_resize_minimise_maximise_close` | |
| V4 | pass | `test_layers.py::test_V4_planner_obstacles_layer`, `screens/planner-obstacles*.png` | Planner obstacles switch (off by default): the planning world's obstacles as amber outlines with ids, compared with what DimOS's planner reports. Stock DimOS adds scanned objects only when `refresh_obstacles` is asked: the "Add scanned" button |
| V5 | pass | `test_layers.py::test_V5_grasp_proposals_before_the_arm_moves`, `screens/grasp-proposals.png` | The grasp provider's proposals on the block, best marked, on demand (Grasps menu) and when a pick starts; count and poses match the provider's; cleared afterwards |
| T1 | pass | `test_slice1.py::test_T1_keyboard_moves_all_six_axes`, `tests/out/T1_moves.json` | B601: "down" also moves 2 cm forward per 3.5 cm (DimOS's twist task) |
| T2 | pass | `test_slice1.py::test_T2_gripper_keys_and_holding`, `screens/holding-block.png` | The block is lifted with the keyboard only |
| T3 | pass | `test_slice3.py::test_T3_plan_with_a_handle_on_the_gripper`, `test_rings.py::test_T3_rings_turn_the_target_the_way_the_pointer_goes` (B601, xArm7, OpenYAM), `screens/planner/ring-*.png`, `tests/out/rings_*.json` | The handle is drawn in the world's frame, the one it acts in (three.js r128 drew it in the target's own). Each arrow points along plus of the axis of its colour (x red, y green, z blue) and moves the target that way by the pointer's distance; each ring turns it about its axis the way the pointer goes round, by the pointer's arc (40.0 of 40.0 degrees both ways, 0.0 degrees off axis), read from the pose DimOS's planner was sent. The handle has a size in the scene (a ring's radius is 14 cm: 56 px at the default view, between 40 px and 30 percent of the view's height when zooming), lines 3 px wide, squares for the three planes and a free centre. Evaluate, plan (joint and Cartesian), preview, execute, cancel, clear call DimOS's ManipulationModule; the hand ends turned as the target was |
| T4 | built, ready for owner QA | `test_headset.py` (2 checks pass with injected controller data), `docs/qa-headset.md` | Local WebXR teleop. No headset was used |
| T5 | pass | `test_slice3.py::test_T5_save_a_pose_and_go_back`, `screens/poses.png` | |
| T6 | pass | `test_who_has_the_arm.py::test_T6_a_key_pressed_while_someone_else_has_the_arm...`, `screens/who/*.png` | Keys turn amber and send nothing; the strip names the holder (planner, Home, agent, replay, headset, E-STOP) and its one action |
| E1 | pass | `test_slice2.py::test_E1_record_finish_discard`, `screens/recording.png` | |
| E2 | pass | `test_slice2.py::test_E2_finish_says_what_is_saved`, `screens/save-episode.png` | |
| E3 | pass | `test_slice2.py::test_E3_episodes_belong_to_project_and_task` | |
| E4 | pass | `test_slice2.py::test_E4_saved_the_way_dimos_saves`, `tests/out/E4_imitation_inspect.log` | A memory2 SQLite `.db` per episode; opened by Desktop's recordings API, DimOS's `SqliteStore`, `dimos imitation inspect` |
| E5 | pass | `test_slice2.py::test_E5_recordings_list_fields_and_sorting`, `screens/recordings.png` | No "Open in Replayer / Rerun / Foxglove / Convert" in the row menu (Desktop's Recordings app is not installed in this Desktop home) |
| E6 | pass | `test_slice2.py::test_E6_replay_is_obviously_a_replay`, `screens/replay.png` | |
| E7 | pass | `test_slice2.py::test_E7_recording_saves_all_available_data`, `tests/out/E7_streams.json` | Extra cameras: colour and camera info, no depth. Not recorded: the agent's messages, IMU, odometry, point cloud |
| E8 | pass | `test_slice2.py::test_E8_export_to_lerobot`, `tests/out/E8_lerobot_load.log`, `screens/export.png` | `dimos imitation prepare`; the dataset loads in LeRobot's `LeRobotDataset`. Episodes that fail DimOS's check are named in the dialog |
| A2 | pass | `test_slice3.py::test_A2_what_do_you_see_comes_from_the_camera`, `tests/out/A2_*.json`, `screens/agent-sees.png` | DimOS's agent + `scan_objects`, then `object_positions`, which sets apart what is not a thing on the table (the arm's own gripper in the picture, the tag, the table as a whole): the answer is the four things. With the can moved off the table the answer no longer has it |
| A3 | pass (block) | `test_slice3.py::test_A3_pick_and_place`, `tests/out/A3_*.json`, `screens/agent-placed.png` | "Pick up the block", "Put it in the bin": the block ends inside the bin (simulator truth). The agent no longer goes home with the block (DimOS's `go_home` opens the gripper). B601 only |
| A4 | pass | `test_slice3.py::test_A4_stock_skills_only`, `tests/out/A4_skill_owners.json` | Every call is a skill of ManipulationSkills, PickAndPlaceModule or ObjectSceneRegistrationModule |
| A5 | pass | `test_slice3.py::test_A5_every_skill_once`, `tests/out/A5_skills_run.json` | All 17 skills run by the agent with a visible answer. query, look_out_for and stop_looking_out come with the project's `watch` setting (no switch in the page yet) and are run in a second run without the pick skills, because the lookout model does not fit beside the pick detector on this 8 GB GPU |
| A6 | pass | `test_agent_more.py::test_A6_pasting_a_key_starts_the_agent`, `tests/out/A6_key.json` | A key OpenAI does not accept is refused at once (the server asks OpenAI's model list, no tokens); the real key restarts the project by itself, the chat is there after about 30 s without a reload, "What do you see?" is answered from a scan |
| A7 | pass | `test_blind.py::test_A7_uncalibrated_project_sees_the_picture_only`, `screens/agent-sees-picture-only.png`, `tests/out/A7_picture_only.json` | For a project that may not use the mount pose (`trust_mount: false`, as real hardware will be): DimOS's scene registration runs in the camera's own frame and the agent names what is in the picture through its stock `detect` skill ("a blue cube, a brown box, a red can, and a black box"); asked to pick or where something is, it says to calibrate the camera first and the arm stays; notice with Calibrate, the two chips that need a place off with the reason; back to normal after calibrating without a reload |
| A8 | pass | `test_blind.py::test_A8_a_new_simulated_project_sees_at_once` (B601, xArm7, OpenYAM) | A brand-new simulated project, never calibrated: badge "Pose from mount (simulation)", nothing switched off, "What do you see?" answered from a scan, calibration still offered |
| A9 | pass | `test_seeing.py::test_A9_the_agent_looks_for_a_thing_that_is_not_on_the_list`, `tests/out/A9_named_thing.json` | In a project whose list has no can, "What do you see?" is scanned with the project's list; "Is there a red can on the table?" is scanned with the list plus that word, and the can is found. The project's list is not changed by it. The suggestion chips come from the list ("Pick up the blue cube") |
| A10 | pass | `test_chat_sees.py::test_A10_camera_only...`, `::test_A10_simulation...`, `screens/chat/live-*.png` | Answered three times in a row and during a panel try; turned away from the bench it says nothing is seen and never moves the arm |
| A11 | pass | `test_saved_poses_live.py::test_A11_the_agent_goes...` (B601, xArm7, OpenYAM), `test_saved_poses.py`, `screens/chat/saved-pose-*.png` | A pose saved after the start is known at once; asked in words, the agent goes there |
| L1 | pass | `test_perception.py::test_L1_the_list...`, `tests/out/L1_list.json` | |
| L2 | pass | `test_perception.py::test_L2_each_thing...` | Tried in place with the project's own detector |
| L3 | pass | `test_perception.py::test_L3_what_the_camera_shows...` | |
| R1 | pass, with the real OAK-D-S2 | `test_real_camera.py::test_R1_...`, `tests/out/R_real_camera.json`, `screens/real-camera/` | Picture at the OAK's own size; the camera drawn on the arm follows a jog and a mount change |
| R2 | pass, with the real OAK-D-S2 | `test_real_camera.py::test_R2_...`, `tests/out/R_real_camera.json`, `screens/real-camera/` | Power bank and red box found, banana not found |
| R3 | pass, with the real OAK-D-S2 | `test_real_camera.py::test_R3_...`, `tests/out/R_real_camera.json`, `screens/real-camera/` |  |
| R4 | pass, with the real OAK-D-S2 | `test_real_camera.py::test_R4_...`, `tests/out/R_real_camera.json`, `screens/real-camera/` | Two answers: the description and the detection, each under who answered |
| R5 | pass, with the real OAK-D-S2 | `test_real_camera.py::test_R5_...`, `tests/out/R_real_camera.json`, `screens/real-camera/` | OWLv2 for one try; the project keeps Moondream |
| R6 | pass, with the real OAK-D-S2 | `test_real_camera.py::test_R6_...`, `tests/out/R_real_camera.json`, `screens/real-camera/` | Tagged as recorded without an arm |
| R7 | pass, with the real OAK-D-S2 | `test_real_camera.py::test_R7_...`, `tests/out/R_real_camera.json`, `screens/real-camera/` |  |
| K1 to K6 | not built | | Real hardware: not to be done |
| C1 | partly | `test_cloud.py::test_C1_sign_in_state_and_code_flow`, `docs/qa-cloud.md` | Who is signed in is real; the signed-out state and the one-time code are shown with the account answer replaced in the page. No real sign-in: it would drop the owner's login |
| C2 | pass | `test_cloud.py::test_C2_upload_only_when_signed_in`, `tests/manual/cloud_real_upload.py`, `tests/out/cloud_real_upload.json` | One real upload on 2026-11-18 (86.7 MB, uploading 0, 79, 100 percent, in cloud, same after a reload; the cloud lists it complete). The check covers signed-out, progress, a failed upload's reason in the row, the retry and the request's shape without sending |
| C3 | pass | `test_cloud.py::test_C3_view_in_cloud` | Opens the link DimOS gives: the account's data page in the console, not the single recording (DimOS has no such link) |

## Checks beside the stories

| Check | What it covers |
|---|---|
| `test_slice5_other_arms.py` | xArm7 and OpenYAM: calibration, agent pick and place in the bin, replay, export, mount change |
| `test_motor_health.py` (offline) | The real OpenYAM's Motors panel: frames heard on the arm decode to DimOS's own joint_state numbers, faults said in words, hot and warm from Damiao's limits, the listener only ever receives (a filtered raw CAN socket, nothing that sends), it is in the real OpenYAM launch only, and the panel on a stand-in (`screens/real/motors.png`, `motors-alerts.png`) |
| `test_follow.py` | Two pages: an open page follows the project another page opens, restarts or leaves |
| `test_link.py` | The jog works again after the gateway's deadman fired; a held jog ends |
| `test_view.py` | Motion drawn without steps; the whole arm framed for the three arms; turn, move, zoom and reset the view; JPEG pictures with 1 and 3 cameras |
| `test_agent_more.py::test_agent_one_request_at_a_time_and_estop` | Second request refused, E-STOP during a pick, works again after clearing and after a restart |
| `test_scene_quiet.py::test_opening_shows_nothing_made_up` (three arms) | From page load to ready, and through a restart, the arm is never drawn at joint values that were not received and no object is missing while the arm is shown |
| `test_scene_quiet.py::test_planner_ghost_is_quiet_and_the_handle_is_easy_to_take` (three arms) | On opening the Planner the ghost has the arm's joints and is not drawn; six screenshots of the still view over 5 s are identical; a press 6 px beside each arrow and ring takes that handle |
| `test_scene_quiet.py::test_new_project_form_is_laid_out_before_its_models_arrive` | The form's boxes are the same at the first frame and with every model drawn; a skeleton in each model slot until its model is drawn |

Not in the suite, run by hand on 2026-11-18: `tests/manual/cloud_real_upload.py` (one real upload), `tests/manual/agent_walk.py` (the agent as a new user on each arm), `tests/manual/perception_bench.py` (`docs/perception-report-2026-11-18.md`), `tests/manual/first_time.py` (`docs/qa-pass-2026-11-18.md`).
