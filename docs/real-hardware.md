# Running a project on the real arm

Status on 2026-11-19, evening. A Seeed B601-DM project runs on the real arm from the page. Done by the owner at the
arm: connect, enable, gripper calibration, E-STOP, Clear, keyboard jog, the Planner. Built since and run only on
DimOS's mock connection plus the real OAK camera, not yet on the arm: opening straight into real hardware, the
launch overlay, the wrist camera, recording, the agent, the 2.0 rad/s joint speed bound of the jog. Not built: the
headset on the real arm, pick and place on the real arm. Calibrating the real camera: built on 2026-11-24 (below), not run on the arm yet.
**The app's author has never opened the arm's port: every connection and every movement is the owner's.**

## On the newer DimOS (ported 2026-12-10, not yet run on the arm)

The app now runs on DimOS `main` of 2026-12-03 (`c1ff37f820`) with the OpenYAM pull requests #5598, #5644 and #5619
and one fix on top (branch `tulip/dimos-cckfix`, `6f492a3bb7`, gateway API 9.4.0). It no longer runs on the tag
`desktop-gateway-v8.5.1`. **Everything below this section was measured on that tag.** On the newer DimOS the app was
run in simulation and on DimOS's mock connection only (a second Desktop on port 5595, 2026-12-10): no real arm was
connected, nothing was sent on the CAN bus. Each row says what is different for the real arm and what is still to
measure there, with a person at the arm.

| | What it is now | On the real arm |
|---|---|---|
| The arm behind a connection module | DimOS #5542 removed the coordinator's hardware adapters. Every robot is declared to the coordinator (`connections=[ConnectionConfig(source="arm", model, joint_commands)]`) and sits behind a connection module wired onto the coordinator's `arm_position_command` and `arm_joint_state`. The real arms already ran this way (`OpenYamConnection`, `B601DMConnection`, `MockJointConnection`); the simulated arm does now too (`bench_arm.BenchArm`, DimOS's `MujocoArmConnection`) | Composed and its limits worked out offline (`tests/stories/test_bench_arm.py`), run on the mock connection. **Not yet measured on hardware** |
| The coordinator's declaration | The app's model of the arm (`arms.py`: the `tcp` frame, and for the B601-DM the manufacturer's velocity limits), every joint driven by position. The connection keeps DimOS's own model and defaults, as before | **Not yet measured on hardware**: a command past the declared limits is now refused by the connection and shown in its status (DimOS's `ConnectionModule`), where the adapter passed it on |
| CC's learned controller, on by default | `OpenYamConnection(use_rl_policy=True, priority="ee", ee_mode="pose")` is DimOS's default on this branch and the app does not change it: the arm follows its commands through a learned policy (an ONNX file DimOS fetches once from Hugging Face, pinned by its digest: the first real start needs the network or the file in the cache). The jog, the planner and Home send joint positions as before; the policy takes them as its goal | **Not yet measured on hardware.** Expect other tracking than the plain MIT position loop this document measured: the sag under gravity, the jog's sinking (7 to 19 mm), the 2.0 rad/s jog bound and the gripper's timing all have to be measured again. `use_rl_policy=False` on the connection is the old loop. Since 2026-12-11 a planned pick has run on the real arm under the policy; the jog, the sag and the gripper's timing are still not measured |
| The headset on the real OpenYAM | As DimOS's `teleop_webxr_openyam`: the teleop task no longer solves the joints itself. With the grip held it sends the tip's pose (`output_mode: "pose"`, frame `arm_tcp` in the arm's base frame) on `ee_pose_command` to the connection, whose policy moves the arm; the task holds the joints meanwhile. The task still gets the planner's model (the folded arm rests a little past its stops) and DimOS's `feedback_limit_tolerance` of 0.05. On the mock connection (no policy there) the task solves the joints as before | Checked offline: with the app's model the pose sent is the same as with DimOS's own (the app's model stands 7.6 cm up in the world; the pose is taken in the base frame, which does not move). **Not yet measured on hardware**: engaging from the folded rest, the first grip, the feel |
| Letting go of the grip | The fix on top of the branch (`6f492a3bb7`): when the grip is let go (or the headset's signal is lost) the policy keeps its goal and its history while the joint hold takes over. Before it the tip swung 12 to 19 mm for about half a second (measured on the owner's arm with DimOS's own blueprint, 2026-12-10) | Measured with DimOS's blueprint, **not yet through this app** |
| Seeing | DimOS #5204 replaced its scene registration by localize. With depth and a calibrated camera the app's perception module is DimOS's `ManipulationLocalize` (a memory of posed pictures, SigLIP to choose which to read, then the project's detector and masks): a scan waits for the memory's next picture (half a second apart) and reads the pictures taken since it was asked, so a thing that was just moved is found where it is now. A camera without depth (the OpenYAM's USB camera) or without a place loads the models only and looks at single pictures, as before; the table depth feeds its depth picture to the same module | **Measured on the real OpenYAM, 2026-12-11**: the USB camera with the table depth through localize, Moondream with EdgeTAM on the real picture and a pick (a deodorant) work, after a fix: on the table's depth every thing lies on one plane, and localize's surface-patch test dropped them all (six scans found nothing). The test is now off on that depth (`seeing.localize_settings`, `flat_depth`). A tall thing's footprint is stretched by the table's depth (the deodorant's: 24 cm long). Not measured: a place, other things (the charger was not found in that picture) |
| GPU memory | Localize adds SigLIP (about 0.4 GB) to every run that scans in 3D; OWLv2 runs in half precision | Seen on the real OpenYAM, 2026-12-11: with Moondream, EdgeTAM and SigLIP loaded, 1.6 GB of the 8.1 GB GPU free; no out-of-memory in a scan and a pick |
| The private bus | DimOS's gateway (API 9) gives every launch Desktop's zenoh endpoint (`zenoh.connect` in the home's `config.yaml`, as `ZENOH_CONNECT`). In this app's homes that endpoint is the hub's outside port (`desktop/zenoh_hub.py`), so a run that dials it sits on both sides of the hub: measured in simulation on 2026-12-10, every message arrived twice (the coordinator's 100 Hz joint states at 200 Hz, twice the pictures in a recording), and its processes held links to Desktop's side of the hub, where the hub is there to let no RPC through (not tried: no RPC was sent from that side). Every launch the app writes now carries `zenoh_connect: ""` (`server/api.py`, `PRIVATE_BUS`; the run's command line shows `--zenoh-connect=`). With it only Desktop, the hub and the gateway hold a link to the hub's outside port, and the rates are single | **Check at the first real start**: `ss -tnp \| grep :7477` names `dimos-desktop`, the hub's `python` and the gateway's `python`, and no process of the run. A blueprint started from Desktop's Launcher, not from the app, does not carry the setting |
| Recording with the headset | The recorder also takes `ee_pose_command` (the pose the headset asks). The episode's action is still the coordinator's joint command (`arm_position_command`), and while the grip is held that is the task's hold of the measured joints, not a target: the learned controller follows the pose. DimOS's own collection blueprint uses the joint-solving task for that reason (`openyam_webxr_ik`, "scalar action recording") | **Not yet measured on hardware. Decide before recording headset episodes for training**: an export to LeRobot of such an episode has the hold as its action |
| Packages | DimOS moved Ultralytics to its `yolo` extra: `uv sync --extra yolo --inexact --no-default-groups` in the DimOS checkout (the default masks in simulation need it). The OAK driver as before: `uv pip install -e ".[real]"` | |

## How to start it

Open the project (or create it). When its arm is plugged in the app asks "Simulation" or "Real hardware", the mode
the project last ran in first. Real hardware shows what will happen and asks for a held button; after 1.5 s it
connects directly, with the launch's own log in an overlay over the workbench. Inside a project the band's control
switches mode: to real with the same held confirmation, to simulation with a dialog that says the motors switch off.
An arm that is not plugged in: the project opens simulated and the overlay says why real is not offered.

Only the held button starts a real run: the server stamps that one launch and the blueprint ignores a stamp older
than three minutes. The checks, the tools and a leftover project file cannot start one, and they refuse to stop or
start anything while a run has a real connection (`tests/stories/conftest.py`, `tools/gw.py`).

## The OpenYAM on real hardware (added 2026-11-26)

Until 2026-11-26 the real variant refused every arm but the B601-DM. The OpenYAM (Anvil Robotics, Damiao motors) now
runs the same way, through DimOS's own `OpenYamConnection` and `DamiaoTwistCoordinator` (as
`dimos/robot/manipulators/openyam/blueprints/`). Checked offline (`tests/stories/test_openyam_real.py`) and, on
2026-11-26, on DimOS's mock connection through the app's Desktop (`bench-openyam`, `real: "mock"`): the modules, a plan
to the ready pose executed, Home to `[0, 0, 0.02, 0, 0, 0]`, the gripper closed (jaw 0.0595) and open (0.0108). On the
real arm, from the page, by the owner on 2026-11-26: connect, the gripper's open and close (`[` opens, `]` closes, as
expected), and the wrist camera's picture in the camera panel (the run's preview got about 10 pictures a second). A
page opened before an app update keeps its old code: reload it (the run goes on).

| | OpenYAM |
|---|---|
| Bus | A gs_usb / candleLight USB-CAN adapter (MKS CANable 2.0, USB `1d50:606f`), SocketCAN `can0`. Wiring of the Anvil unit: the thin red wire of the base cable to CANH, black to CANL, GND empty; the adapter's 120 ohm switch on, BOOT off; 24 V into the round DC socket on the same cable |
| Before a launch | The interface must be up at 1 Mbit/s, which needs root, so the app cannot do it: `sudo ip link set can0 down; sudo ip link set can0 type can bitrate 1000000; sudo ip link set can0 up` once after each plug-in. The server refuses a real launch while it is down, at another bitrate, or BUS-OFF, and says this command |
| Found as | `server/hardware.py`: the adapter's USB id, its interface from sysfs (`/sys/class/net/can*/device`), its state from `ip -json -details` (read-only) |
| Connection | `OpenYamConnection(source="arm", can_port="can0")`: DimOS's OPENYAM robot data (gains, gravity compensation, the jaw motor mapped onto `arm/joint7`) |
| Gripper | DimOS's real gripper task (`open_at: "lower"`) and the URDF's jaw range (0.0108 to 0.0595 m). The simulated bench widens the range from 0 and opens at the upper end; on the real arm that would command the jaw past its travel |
| Home | The folded rest pose with the elbow 0.02 rad (about 5 mm at the wrist) above its stop: `[0, 0, 0.02, 0, 0, 0]`. Exactly on the stop the planner's collision shapes of the upper arm (`link_2`) and the wrist (`link_4`) touch, so all zeros is refused as a goal. That pair is kept: with the elbow folded it alone stops a plan from tipping the wrist into the upper arm |
| Joint 1 | DimOS's zero is the folded arm pointing forward. On the owner's unit it was re-zeroed on 2026-10-21 (`openyam-anvil-arm/`); turned by hand it can arrive far from 0: check the reading before a launch |
| Start from rest | The planner refuses a start outside its limits ("Invalid start configuration requested, cannot plan!", seen on the mock connection): at rest the owner's arm reads joint 2 at -0.007 (on its stop), and the jaw's closed and open ends come through the joint state's float32 just past the URDF's. The planner's world also holds the finger at 0 (outside the URDF's 0.0108 m; the spike's finding for the simulated planner too). The planner's model alone (`ArmSpec.planner_model`) accepts 0.015 rad below the stops of joints 2 and 3, and the jaw from 0 to 2 mm past its closed end; the coordinator and the jog keep the URDF's limits. DimOS's trajectory task does not clamp, so a plan may end up to 0.015 rad past a stop (at most about 1.2 N m on it). It also refuses a start in collision: at rest the arm read joint 3 at 0.006 rad, just free (threshold about 0.006 to 0.008) |
| Wrist camera | The OpenYAM's own wrist camera is a USB camera ("USB 4K" here). As DimOS's OpenYAM blueprints run it (`learning_collection.py`, `learning_rollout.py`), the real variant composes DimOS's `WebcamModule` when the project's first camera is a "USB camera" on the gripper and one is plugged in: 1280x720 at 30 Hz, the device by its `/dev/v4l/by-id/...-video-index0` name, no transform of its own (`CameraPoses` places `wrist/camera_optical` from the project's mount, or from its calibration). No depth: the Perception panel's tries and description run on the colour picture alone (`color_only`: names and boxes, no positions); the agent's detect needs depth, so it has the not-calibrated notes. Camera only stays the OAK's |
| Calibrating the USB camera | Its lens is not known (DimOS's webcam driver guesses 60 degrees across), so the same Calibrate round measures it first: `HandEyeCalibration(estimate_lens=True)` keeps every chessboard view whatever the guessed lens makes of it, needs at least 10, and the solve runs OpenCV's calibrateCamera (k1, k2, p1, p2) on them, solves each view's board pose again with that lens, then the hand-eye solve as for an OAK (`hand_eye.solve_with_lens`; it fails above 1 px). The page plans 15 views instead of 12, spread over the picture as well. With the guessed lens one picture cannot tell a near board through a wide lens from a far one through a narrow lens (the owner's camera: "85 cm" for about 45, and no view passed the planner's 25 to 60 cm rule), so the first look takes the board as lying flat on the table (world z 0) and corrects its distance, and the lens the views are planned with, from there (`hand_eye.on_the_table`); the lens solve starts from OpenCV's own estimate, not from the guess. The measured lens is saved with the calibration and is what `WebcamModule` reports from the next start (`camera_info`). A printed chessboard only (a tag has too few corners). Focus the lens before calibrating and leave it: refocusing changes the lens. Checked on a made-up camera (`tests/stories/test_usb_camera_calibration.py`: lens within 2 %, place within 3 mm); not yet on the arm |
| Calibrating the USB camera, in two steps (since 2026-11-26, evening) | The single round above could not work on the owner's arm: the planned views rest on the lens guess and on the B601's mount numbers, and the gripper hides part of the picture, while a plain chessboard counts only when all 54 corners are seen. Step 1, the lens, with the arm still: the person moves the chessboard by hand under the camera; the page shows the live picture with the board's corners and the parts already covered (`lens_view`, about three looks a second); a look that finds the whole board held still in a new spot or slant is a shot; at 15 shots the lens is measured by itself (Measure the lens from 10; `lens_solve`, fails above 1 px; Start over; Use the saved lens when one is kept with the project). From then on every look of the run uses the measured lens. Step 2, the camera on the hand, the arm moving (First look from a pose looking down, e.g. the saved pose Calibration start `[0, 0.7, 1.3, -1.4, 0, 0]`): stage 1 is four small wrist moves around the first look (board stays in view whatever the camera's true place), then `calibration_estimate` gives a first place on the hand, and stage 2 plans 8 views from it as for any camera; the solve keeps the measured lens in the result. The OpenYAM's own wrist camera is a **fisheye** (barrel-shaped picture, black corners: seen in the live lens step on 2026-11-26), and the gripper's fingers hide much of the lower half of its picture. So the lens is fitted twice, OpenCV's ordinary model and its fisheye (equidistant) model, and the fisheye is kept when its corners fit at most 0.85 as far (`measure_lens`; the fisheye fit needs a start, else OpenCV 4.13 fails in InitExtrinsics); a fisheye's corners are turned into an ideal camera's before the board's pose and the hand-eye solve (`ideal_corners`); a saved fisheye is reported as `equidistant`. Stage 2's views are planned with the page's projection through the measured fisheye and keep the board's corners in the parts of the picture where the whole board was seen during the lens step (`usable_cells`), not behind the fingers. Checked offline on drawn chessboard pictures and a made-up fisheye (`tests/stories/test_lens_step.py`, `test_fisheye_planning.py`: shots, lens within 3 %, first estimate within 1 cm and 2 degrees, the page's fisheye projection equal to OpenCV's); the lens step's live look found the board on the owner's run. **First real calibration, 2026-11-26 evening** (run by the agent at the owner's request, the owner having cleared the table): the arm's lens round from `[0, 0.675, 1.287, -1.05, 0, 0]` (board whole in the upper middle of the picture) gave 9 shots (most moves were "seen before" with the old 0.12 threshold, or lost the board behind the fingers); extra poses checked offline for height gave the 10th. Lens: fisheye (equidistant), 0.17 px (ordinary model 0.23), focal length 404 px (about 180 degrees across), coverage 42 %. Step 2: first look 52 cm, stage 1 estimate from 4 views (camera 9 cm from the tip), 8 planned views, solved from 12: camera 6.6 cm behind the tip, 1.9 cm left, 7.1 cm above, tilt 47 degrees; the views disagree by 11.9 mm, 5.5 px: **fails** the 5 mm / 2 px rule. The owner chose to use it: saved as rough with the measured lens (`calibration_real`, `rough: true`), and in use from the next start (CameraPoses at the calibrated place, WebcamModule reporting the fisheye). Likely causes of the 12 mm: the square size (24 mm came from the B601 bench's board; this table's print was not measured) and the thin lens measurement (10 shots, 42 %). Not done yet: a final solve that measures the lens again from the lens shots and the round's views and tries the square size |
| The kit's calibration (since 2026-12-14) | Calibrate on an OpenYAM with its USB camera on the gripper offers two ways, the kit's numbers first and the chessboard second. Anvil publishes the kit's wrist camera ([anvil-hw](https://github.com/anvil-robotics/anvil-hw) at a081f845be): its place on the hand (`openyam/openyam-cameras.yaml`, `wrist_cam` in `hand`) and one lens per camera module (`anvil-camera-intrinsics/`: fisheye, pseudo-fisheye, standard, 1920x1080, equidistant). Anvil's `hand` has the axes of this app's `tcp` and its `hand_tcp` is the same point (forward kinematics on Anvil's model and DimOS's at random joint angles: the two models differ only by their base's origin, 66.4 mm), so the camera is 7.4 cm above the tcp, 0.1 cm right, 7.1 cm behind, tilted 47.3 degrees. The server (`api.kit_calibration`, `GET api/projects/{id}/kit-calibration`) turns them into the camera's `calibration_real` (`source: "kit"`, the lens scaled to 1280x720) and the page saves it as it saves a chessboard's; the run then uses it unchanged (camera place, the webcam's lens, the table depth, the pick skills). The table's height is not asked for (since 2026-12-14, the owner's ask): the step keeps what a chessboard round measured on the bench, else 0 (the arm standing on the table); no published number knows it. The lens is read from the live picture (the fisheye's black corners) and asked for only when the picture cannot tell. The card shows a side view of the gripper from DimOS's own meshes with the camera's place (7.1, 7.4 cm, 47.3 degrees), and its button asks once more, saves, and closes the step. Against Bench OpenYAM's chessboard calibration (2026-11-26, rough): rotation within 0.2 degrees, the lens within 7.5 px over the picture (about 1 degree), the place within 2.1 cm, of it 2.0 cm sideways, where the chessboard put the camera 1.9 cm left of a camera the owner sees centred. The app's own default OpenYAM mount (tilt 15, used in simulation and to plan a chessboard round's first views) was a guess 32 degrees off; it stays as it is for the simulated scene. Checked offline (`tests/stories/test_kit_calibration.py`). **Measured on the real arm, 2026-12-14** (the agent drove it, the owner away, a 9 x 6 chessboard flat on the table about 42 cm out): applied through the page on Demo internal 2 (the choice, then Use the kit's calibration; the badge says Kit calibration), and the next start placed the camera at Anvil's numbers, reported the fisheye lens and ran the table depth and the pick skills. From 17 views of the board (8 near the rest, 9 around Calibration start, chosen by forward kinematics to keep the whole board in view), the board's centre in the world spread 4.0 mm rms within the low views and 4.2 mm within the high ones; with the 2026-11-26 chessboard calibration on the same views, 4.2 and 6.8 mm (its 1.9 cm sideways error shows when the base turns). Over all 17 views 8.5 mm (chessboard 7.8): the two groups put the board 1.5 cm apart (1.3 of it away from the arm), and every view sees the board tilted 4.1 to 4.7 degrees under both calibrations, rising 7.5 mm per 10 cm away from the arm. Fitting the 17 board normals points at the arm, not the camera: an error in the arm's pitch that turns with joint 1 (a joint's zero, or the arm sagging) leaves 0.5 degrees unexplained, a camera rotation 0.8 and a sloping table or board 1.0; and Anvil's drawing and the chessboard calibration, made independently, agree on the camera's rotation within 0.2 degrees. No camera calibration can fix that: the table under the board is at 4.4 cm in the arm's frame, not the project's 2.5. To confirm, touch the table with the fingertips near (25 cm) and far (45 cm): an arm pitch error shows as about 1.5 cm between the two heights the arm reports. The scan (`scan_objects`) found the chessboard and the tray with world positions. The 2026-11-26 round's 1.9 cm sideways was that round, not the camera nor the solver: its lens fitted within 0.18 px (and within 1% of Anvil's), but its 12 views disagreed by 11.9 mm and 5.5 px (it said "rough"; its views were not kept), and the two rounds before it put the camera 0.2 cm right and 0.8 cm left. The app's solver (`hand_eye.solve_hand_eye`; DimOS has none) on these 17 views puts the camera 0.06 cm from Anvil's sideways, and within 0.3 cm on every one of 200 random sets of 12 of them; it moves the camera 1.8 cm forward and up and turns it 2.3 degrees instead, taking the arm's pitch error into the camera (the board's spread drops from 8.5 to 7.3 mm). So with this arm a chessboard round's answer depends on its views, and the kit's numbers do not. Not done: a pick (no person at the table) |
| Depth from the table (since 2026-11-26, night) | How Dimensional's OpenYAM setups pick (surveyed on three DimOS versions): merged, a learned policy on the wrist picture (LeRobot ACT, `openyam-lerobot-rollout`), no 3D at all; in progress, a fixed overhead RealSense D405 with depth, its place found with AprilTags (draft PRs #5261, #4507). Nothing in DimOS places things from one camera without depth. Tulipulation does it the simplest way that reuses DimOS: `table_depth.TableDepth` undistorts the picture with DimOS's own rectifier (`dimos/evals/vqa/pointcloud_frame.py` `_ImageRectifier`) and, for each pixel, follows the line of sight to the table plane (world z = 0, lifted by `object_mid_height`, 2 cm) through the camera's place in TF (the arm and the calibration): that is the depth image an RGB-D camera would send. The undistorted picture, its pinhole camera info and this depth feed DimOS's scene registration (the perception tester), so its 3D objects, `PickAndPlaceModule`, the grasp module and the agent's pick tools run unchanged, as with the OAK. AprilTags on the table, with their size in the project (`perception.table_tags.size_m`), add DimOS's `MarkerDetectionStreamModule` (fisheye aware, with the measured lens): the table's height is then where the tags are seen. On only with the camera calibrated on the arm (rough counts) and perception on; Camera only and an uncalibrated camera keep the picture-only path. Limits: only things standing on the table (stacked or held things are placed as if on the table under them); a thing much taller or flatter than 4 cm lands a little behind or in front; the accuracy is the calibration's (11.9 mm on 2026-11-26). Checked offline (`tests/stories/test_table_depth.py`) and live on DimOS's mock connection with the real USB camera (2026-11-26, the arm unplugged): TableDepth about 5 depth pictures a second, the whole pick stack composed, a try found chessboard and box with world positions at z 0.018 and 0.021 (the plane; x and y were the drawn arm's), the agent used scan_objects. Not yet on the arm, where x and y come from its real pose |
| The reach check (since 2026-12-17) | **Why.** On 2026-12-15 the agent picked a charger it scanned from the folded rest (the camera 25 degrees below the horizontal) and placed 69 cm from the base: the fingers came down short of it, on the table, and dragged; the skill still said "Pick complete". Not the table (the arm stands on it: the base's underside is at world z -1.3 mm in the run) nor the kit's numbers: the arm. On the 2026-12-14 board views (above), the board lying on the table at z 0 reads 26 to 53 mm up and tilted 4.4 degrees as the joints report; with joint 3 (the elbow) read 3.75 degrees off it lies at +2 mm, tilted 1.0. Joints 2, 3 and 4 together fit about as well (j2 +4.0, j3 +1.3, j4 -3.8 degrees): from views at one distance the two agree at 42 cm and part farther out (at 55 cm the second puts the fingers 7 mm lower; from the rest the camera's misplacement at 65 cm differs by 4 cm). Offline, from the rest: an object at 25 cm is seen 1.9 to 2.6 cm too far, at 45 cm 6.8 to 7.7, at 65 cm 15 to 19; reaching, the fingers end 1.0 to 2.3 cm lower than the arm believes. So a correction fitted at one distance is not to be trusted at another. **What.** `tools/reach_check.py`, with a person at the arm: six points (25, 35, 45, 55 cm ahead; 45 cm turned 30 degrees each way), the closed fingers held 8 cm above each (straight down out to 35 cm, tipped 15 degrees out at 45, 30 at 55: the planner's first reachable hold, solved from the ready pose turned towards the point so it is the same every time), a ruler for the gap and a tape for where the box centred under the fingers is, then a scan from the folded rest. `report` fits per-joint zero corrections plus one constant height on 25 and 45 cm and checks them on the four other points (pass: 5 mm in height, 10 mm across); the camera is a second check (where the app saw the box, against where the fitted joints say it would). `apply` refuses a correction that fails where it was not fitted and writes `joint_offsets`, `pick_reach_cm` and `reach_check` into the project. A run puts the offsets in its model (`arms.with_joint_offsets`: each joint's URDF origin turned about its axis; the motors' limits kept), so the coordinator's frames, the planner, the jog, the pick and the wrist camera's place all use them; simulated arms refuse them. A pick farther than `pick_reach_cm` (50 cm on the OpenYAM until measured) is refused before anything moves (`reach_limit.LimitedPick`, DimOS's PickAndPlaceModule otherwise unchanged). **Checked** offline (`tests/stories/test_reach_check.py`: the corrected model equals the readings plus the correction to 1e-15 m; readings made from a known elbow error give it back within 0.2 degrees and pass on the four unseen points at 0.26 of the mark; readings from the three-joint error make the elbow correction fail there (3.6 times the mark, 18 mm low at 55 cm) and the right one pass (0.28); the launch hands the run its corrections). Dry run on DimOS's mock connection (2026-12-17, no bus): all six points reached; the hold the tool chose first depended on the pose the arm came from (fixed); the report's check against the planner's own tip caught a run started without its corrections, 29 mm off (`activate` did not hand them over; fixed); after the fix a written correction was in the restarted run's planner exactly. Not yet on the arm |
| First picks on the real OpenYAM (2026-11-27) | Through the page (browser), the agent's own tools: the charger found at x 0.32, y 0.00 where the owner put it (25 cm from the base's edge), picked twice from two places and placed twice. Three things found and fixed: (1) the detector named the base's black connector "charger": the table depth now gives no depth within 16 cm of the base (`TableDepth.base_clear_radius_m`), so nothing there can be picked; (2) the fingertips touched the table: the owner's ruler put them 2.2 cm lower than the model said, and the board on the table measured 2.8 to 3.0 cm up in the arm's coordinates (`board_height` from a full-size picture, the measured fisheye lens, the encoders and the hand-eye calibration), so the arm sits about 2.5 cm lower than its model; (3) a place at z 0.08 tipped the charger over, one at 0.03 pressed it into the table. After the fix (`f0910df`) the agent picked and set it back down upright, from "Pick up the black box." and "Put it back down where it was." alone |
| The table's height | The calibration measures it from its board views (`hand_eye.target_height`, kept as `calibration_real.table_z`); Bench OpenYAM's is 0.025 (set from the two measurements above; the 2026-12-14 board views point at the arm's joints for those 2.5 cm instead, which the reach check measures and corrects). The table depth projects things onto it, the grasp keeps the fingertips 5 mm above it (`StandingGrasp.support_z`: with the table depth every thing's points lie on one plane 2 cm up, so its foot is not in the scene), and the agent is told the place height (table + 31 mm: z 0.056) |
| The 3D view's Table gap | Optional (off by default): from the drawn gripper's lowest point (the gripper joint's parent link and everything on it, posed from the joint states) down to the table the app uses, with the gap to z 0 too on the real arm. It agreed with the encoders within 1 mm (`0c0f57e`) |
| Words on the real camera | Moondream does not know the charger as "charger" at the table view's distance (nothing, three times in three); "black box" finds it. A list with two words gave the charger the other word's name ("mate cup"). The agent tries plainer words by itself |
| Known: the keyboard jog sinks | The arm settles 7 to 19 mm (at the tip) below a target under gravity (DimOS's gravity model is the YAM gripper arm's, without this arm's camera), and DimOS's eef twist task starts each key press from the measured pose (#4861), so each press loses that again: Q (up) rose 10 mm of 30, W and S lost 11 and 22 mm of height. Planned moves end low by the same amount but do not add up. DimOS main has no fix for the jog; it has an arm calibration (#5399 to #5402) that fits the masses, which this app's DimOS (desktop-gateway-v8.5.1) lacks. Left as is on the owner's word; use the Planner or saved poses before a pick |
| Known: how high above a spot | The wrist (joint 4) bends at most 95 degrees: 21 cm from the base the tip pointing straight down goes no higher than z 0.20; tilted 45 degrees outward, up to 0.40. "No solution" there is the arm's, not the solver's (the same from nine starting configurations) |
| Known: a restart can come up simulated | Stopping the real run took 6 minutes once (its log ends at "Stopping ManipulationModule"); the page waited and launched after the 180 s the real confirmation is honoured for, so the app built the simulation, as designed. Stop the run first, then open it on Real hardware |
| Calibration views | Automatic by default: after First look the arm goes through all the views by itself and solves at the end; a view the planner cannot reach is skipped and the round goes on. Stop or the top bar's E-STOP halts it; Continue goes on from there. The step has no E-STOP of its own (the owner's call, 2026-11-26): on the real arm it opens at the side and lets the page through, so the top bar's E-STOP is in reach. "One by one" (the Views setting in the dialog, kept in the browser) is the earlier way: one view per press of Next view |
| Motors panel (since 2026-11-27) | Each motor as it reports itself, live, in a Motors panel under the 3D view: real hardware only, when the run has `MotorHealth` (`src/tulipulation/motor_health.py`, `frontend/motors.js`). DimOS's `OpenYamConnection` publishes the six arm joints' position, velocity and torque (`joint_state`; the jaw as its opening only) and keeps the rest inside can_motor_control: the temperatures with no RPC or stream, the motor's state nibble dropped by its decoder (damiao-codec `decode_state`; every state frame clears `fault`), no time of the last frame. So the launch adds a module that only listens on the same interface (the launch's `can_port`): a raw SocketCAN socket with a kernel filter for the reply ids of DimOS's robot data (0x11 to 0x16, 0x18), wrapped so that it can only receive and close. It hears the answers DimOS's own control loop gets, about 200 frames a second per motor, and decodes them with each model's P_MAX / V_MAX / T_MAX (DM4340 12.5 / 10 / 28, DM4310 12.5 / 30 / 10: can_motor_control's table; on the arm, frames decoded to DimOS's own `joint_state` numbers to the bit). Per motor: state in words (faults 8 to E in Ember), position in rad and degrees, velocity, torque, MOS and rotor temperature, and the age of its last frame ("no answer" after 0.5 s). Amber from 100 °C MOS and 80 °C rotor, Ember from 110 and 90: 20 and 10 degrees under Damiao's limits (DM-J4310-2EC and DM-J4340P-2EC manuals, "Key parameters": the driver leaves enabled mode above 120 °C, fixed; the coil above its own setting, OT_Value, recommended at most 100 °C; this arm's setting is not read, that would mean sending). The header's note says the worst (a fault, a silent motor, a hot one), so a minimised panel still shows it. Never in simulation, Camera only, DimOS's mock connection or on the B601 (its temperatures stay the Teleop panel's line). Checked offline (`tests/stories/test_motor_health.py`: frames heard on the arm, the listener never sending, the launch, the page on a stand-in: `screens/real/motors.png`, `motors-alerts.png`); the listener alone, read only, on the live bus during the owner's run on 2026-11-27 (below). Not yet run inside a launch |
| What the motors said on 2026-11-27 | Heard read only during the owner's run (DimOS sending MIT commands to 0x01 to 0x06 at 100 Hz, the jaw's position-force commands to 0x308, refresh requests on 0x7FF): all seven enabled, about 200 answers a second each, no fault. Warmest joint 2 (holds the arm up, about -6.1 N m): MOS 44 to 45 °C, rotor 49 to 56 °C; joint 3 MOS 40 to 41, rotor 43; the rest 33 to 37 °C. The jaw pressed at about -1.35 N m while still at -2.87 rad (the gripper task's closing current, holding something or at its closed end) |
| Not done | Camera only with the USB camera, the xArm7 (DimOS drives it over the network; none here) |

## Camera only: the real camera with no arm

For working with the camera away from the arm. Offered when the project's wrist camera (an OAK) is plugged in,
whether or not the arm's bridge is.

| | |
|---|---|
| Where | Opening the project: a third choice, "Camera only", beside Simulation and Real hardware (Real hardware only when the bridge is plugged in). In a running simulated project: the band's "Camera only" button. No held confirmation: nothing can move |
| What runs | The real variant with DimOS's stock `MockJointConnection` in place of `B601DMConnection`, and the OAK driver. The launch names no port (`can_port` is empty) and the blueprint has no module that opens one. The check asserts that no process of the run has a serial device open |
| What the page says | Band "CAMERA ONLY · Real OAK-D S2 · no arm is connected: the drawn arm is a stand-in and nothing on your desk moves". The 3D view's subtitle and one line in the Teleop panel say the same. "Run on real hardware…" and "Back to simulation" stay in the band |
| What works | The camera panel (1280x720, real), the frustum drawn from the mount on the drawn arm, the mount editor (it restarts in the same mode), the agent's "What do you see?" with the project's list of things to look for, recording (episodes are tagged mock), jog, Planner and Home on the drawn arm |
| What does not | Pick and place (no arm, and a real camera's place is never taken from its mount). The agent is told so and says it |
| Limits | Only a Seeed B601-DM project with an OAK as wrist camera: the real variant exists for that arm only. `POST projects/<id>/activate {"real": "camera"}` |

Check: `test_real_mode.py::test_S7_camera_only_runs_the_real_camera_with_no_arm` (with the OAK plugged in; skipped
without one). Screens: `screens/real/camera-only-choice.png`, `screens/real/camera-only.png`.

## Calibrating the wrist camera on the real arm (built 2026-11-24, not yet run on the arm)

With the printed chessboard the owner has on his desk: 10 x 7 squares, so 9 x 6 inner corners, squares measured at
24 mm (48 mm across two squares; the sheet's header says 25 mm, it was printed at about 96 percent). These are the
defaults of the project setting `calibration_target`; another measurement is typed in the calibration step.

| Step | What happens | What moves |
|---|---|---|
| Press the camera's badge ("Not calibrated") | The step opens at the side of the page: the page's E-STOP, the camera's picture and the 3D view stay in view and usable; the step has its own E-STOP too | Nothing |
| Lay the board flat in front of the arm; jog the arm until the whole board is in the picture | | The person's jog |
| First look | All 54 inner corners must be found, or it says so and asks again; the board's place in the world comes from this look and the camera's mount estimate; the views are chosen around it (camera at least 18 cm above the table, looking down, board 25 to 60 cm away and wholly in the picture with a 7 percent margin, joints within about half a radian of the first look's pose), in the order that keeps each move short. The first look is the first sample | Nothing |
| Next view (one press per view) | DimOS's planner plans to the view and executes it at its normal speed (no speed of ours); 0.9 s after it arrives one picture is taken with the hand's pose | The arm, one planned move |
| Stop (shown during a move) | The planner's cancel; Next view goes on from the next view | The arm stops |
| Solve (after 6 views or more; on its own after the last) | The hand-eye solve, refined on all corners of all views; a pass when the views agree on the board's place within 5 mm and the corners land within 2 px, else a fail with the reason | Nothing |
| Use this calibration (on a pass only) | Stored with the project as the camera's real calibration (`calibration_real`, beside the simulated one); the step says: put the arm at rest, Close project and open it again. Nothing relaunches by itself | Nothing |

At the next start a passed real calibration places the camera (instead of the mount), and the run gets the same
seeing and pick skills as the simulated bench, in the world frame (`generator.build_real`). The agent keeps the
real arm's rules (one movement as asked; no go_home before a pick unless asked). Camera only never gets them: the
camera is not on the arm there, and a calibration rehearsed in Camera only cannot pass.

How the board's frame is kept the same in every view: OpenCV may start the 9 x 6 grid at any of its ends. The rows
are put so that the grid turns the way the picture's axes do, and of the two orders left (a half turn apart) the
origin is the end whose outer corner square is darker. On a 10 x 7 board the corner squares at the two ends of a
diagonal differ in colour, so this is never ambiguous (`hand_eye.board_order`).

### First runs on the real arm (2026-11-24, with the owner's authorisation)

Four whole runs of the step on the real B601, each from First look to Solve, through the page (`tests/manual/
real_calibration_run.py`). Every view was one planned move at the planner's speed: press to "board seen" took 3.1 to
7.3 s, a view the planner refuses is skipped in 0.3 to 0.4 s. No calibration passed, so none was stored.

| Run | Views | Skipped | Spread | Reprojection | Camera on the hand |
|---|---|---|---|---|---|
| Views within 0.45 rad of the first look, 24 mm | 8 of 10 | 3 (no plan) | 3.1 mm | 4.3 px | (8.8, 0.6, -6.8) cm |
| The same, 25 mm | 10 of 10 | 1 (no plan) | 2.9 mm | 3.6 px | (10.4, -0.7, -8.5) cm |
| The simulated bench's reach, near and far, 24 mm | 12 of 12 | 1 (no plan) | 7.1 mm | 9.3 px | |
| The same, pictures kept for the offline look | 11 of 12 | 1 (board not whole) | 12.4 mm | 14.0 px | (9.2, -4.1, -9.9) cm |

What the offline look found (`tests/manual/real_calibration_analyse.py` on the last run's pictures and hand poses):
each picture on its own fits one flat board within 0.5 to 1.0 px, so the camera's intrinsics (fx 980 at 1280 x 720)
and the board are fine. A free square size (25.7 mm) or a free focal length does not help (14.0 to 13.8 px). Freeing
the arm model's joint zeros does: joint 4 about 4 to 5 degrees off brings it to 7 px, all six to 6.8 px. So the hand
poses DimOS computes from the joints do not match where the hand is by several millimetres and degrees: the B601's
joint zeros (or its model) are off, joint 4 most. Narrow views hide this (a few mm of spread, but the camera's place
moved by 2 cm between two such runs); wide views show it. A hand-eye calibration cannot be better than the arm's own
kinematics: the arm's joint zeros need checking first (Seeed's zeroing procedure), then calibrate again.

Also seen: stopping a real run with the gateway's stop escalated to SIGKILL and left this Desktop's dimos gateway
not answering; a Desktop restart (`desktop/run.sh stop`, `start`) brought it back.

Checked: offline on synthetic pictures of the board (the solver recovers a known camera pose on the hand within
2 mm and 0.5 degrees; the same board frame at any turn of the camera; a board partly hidden or partly outside the
picture is refused), and the page's real-mode step on a stand-in (`test_calibrate_real.py`). Not checked yet: on
DimOS's mock connection, and on the real arm (the first real run is the owner's).

## What a real run has

| Part | What it is | State |
|---|---|---|
| Arm | DimOS's `B601DMConnection` and `DamiaoTwistCoordinator`, the stock planner and skills (table below) | run on the arm by the owner |
| Wrist camera | The app's `OakCamera` module (the driver of the owner's earlier project; DimOS has no OAK module, neither at this tag nor on upstream main): colour 1280x720 at 15 a second, depth aligned to colour at 5, camera info, over USB 2. Same stream names, types and frame as the simulated wrist camera. Needs `depthai` (`uv pip install -e ".[real]"`) | run with the real OAK on the mock connection |
| Where the camera is | The project's mount (default: 7.5 cm above the gripper's axis, 10.5 cm behind the fingertips, tilted 20 degrees towards them), editable in the mount editor after going back to simulation. It places the frustum in the 3D view only: a real camera's place is never trusted for picking | as above |
| Seeing | DimOS's scene registration in the camera's own frame, with DimOS's detector setting for real hardware (moondream with edgetam) unless the project chose another. The agent names what is in the picture; pick, place and positions ask for calibration, which is not built for the real arm | as above: on the owner's desk it answered "one blue cube, one brown box, and one black box" |
| Agent | DimOS's agent and MCP server with notes for a real arm: it moves only what was asked, never to look. Its key must be pasted in simulation (the app does not restart a real run) | as above |
| Recording | The same recorder and episode monitor; the action is the stream the coordinator sends to the connection (`arm_position_command`); episodes are tagged simulated, real or mock in the list. Pictures are 15 a second, not the 30 DimOS's dataset preparation expects | as above |
| Headset | Not in the real variant. When it is built its task needs the same `max_joint_velocity_rad_s` | not built |

## What it is made of

The same generated blueprint with the simulator taken out (`src/tulipulation/generator.py`, `build_real`), from
DimOS's own pieces, composed as DimOS's blueprints for Damiao arms compose them:

| Piece | DimOS's | From |
|---|---|---|
| Connection to the arm | `B601DMConnection(source="arm", can_port=<the bridge's serial port>)` | `dimos/robot/manipulators/seeed_b601_dm/connection.py`, as `blueprints/basic.py` |
| Coordinator | `DamiaoTwistCoordinator` (the stock twist coordinator over a Damiao connection), named ControlCoordinator, `zero_stiffness_joints=[]` | `damiao/damiao_blueprint.py`, as `openyam/blueprints/teleop.py` |
| Tasks | `eef_twist` (jog, priority 20), `joint_trajectory_task` (10), `b601_dm_gripper_task()`, `operator_hold_task()` | as the simulated project and DimOS's keyboard-teleop-with-planner blueprints |
| Wiring | connection `position_command` to `arm_position_command`; coordinator `arm_joint_state` to `joint_state` | DimOS's `arm_remaps` |
| Planner | ManipulationModule (behind the app's PlannerDoor), `simple_trapezoid`, and ManipulationSkills (Home) | as the simulated project and `seeed_b601_dm_planner_coordinator` |
| Model | DimOS's `b601_dm_model_config(robot="arm")` with the app's `tcp` frame at the fingertips; home = DimOS's home for this arm (all joints 0, the folded rest pose) | `seeed_b601_dm/config.py` |

Nothing of the app commands the arm: the simulated project's start pose and its "primer" are not in the real
variant. No gain, limit or speed is set by the app. They are DimOS's:

| | Value | Where |
|---|---|---|
| MIT gains | kp 120, 120, 120, 18, 18, 18; kd 5, 5, 5, 2, 2, 2; gravity compensation on | `B601_DM` in `config.py` |
| Joint velocity limits (planner and jog) | From the next real connection after 2026-11-19 17:50: the manufacturer's, from the arm's URDF: 50 rad/s (joints 1 to 3), 200 rad/s (joints 4 to 6). The owner's decision: DimOS's override for this arm (0.2 and 0.8 rad/s, `B601_DM_VELOCITY_LIMITS`) is not applied to the real variant (`_b601_vendor_velocity_limits` in `src/tulipulation/arms.py`, built with DimOS's model API; the DimOS checkout is unchanged). The first real session ran with 0.2 and 0.8 | `src/tulipulation/arms.py` |
| Joint acceleration limit | 0.5 rad/s2 | `B601_DM_ACCELERATION_LIMIT` |
| Gripper | current 0.15, calibrated at enable over a 7 rad travel | `GRIPPER_CURRENT`, `GRIPPER_CALIBRATION_TRAVEL_RAD` |
| Deadman of the connection | 0.1 s without a command: hold | `DamiaoConnectionConfig.deadman_timeout_s` |
| Jog: joint speed bound of the twist task | 2.0 rad/s per joint (`max_joint_velocity_rad_s`; DimOS's default is 5.0, its A1Z headset teleop sets 2.0), from the connection after 2026-11-19 18:10. The owner's choice after one jolt near the folded pose. It clips each joint's command step by itself (the hand can leave its line while a joint is clipped), is a true 2.0 (it is applied after the 5 Hz filter), and acts together with the 10 degree lead bound. Jog only: not the planner, Home or the gripper | `generator.py`, `REAL_JOG_MAX_JOINT_VELOCITY` |
| Keyboard jog speed | 0.05 m/s and 0.5 rad/s while a key is held: the defaults of DimOS's KeyboardTeleopModule. The simulated B601 bench uses 0.025 m/s and 0.3 rad/s; on the real arm the app uses DimOS's | `dimos/teleop/keyboard/keyboard_teleop_module.py` |

What limits motion without the override. Planner: only the acceleration limit, 0.5 rad/s2, with the trapezoid
profile: a joint moves 0.5 rad in 2.0 s with a peak of 0.5 rad/s, and 1.57 rad in 3.54 s with a peak of 0.89 rad/s
(with the override: 2.9 s and 8.25 s at 0.2 rad/s). Jog: the twist task's own bounds, which are DimOS's defaults:
each joint's command moves at most 5 rad/s (2.0 since the second change, see the table), the command is never more than 10 degrees ahead of the measured joint,
commands stay inside the position limits, and they are smoothed (5 Hz low-pass, three-tick average). The task has
no check for stretched or folded-through poses (its solver's damping is 1e-8): near full extension, or with the
wrist straight, a small hand motion can ask for a fast joint motion, up to those bounds.

The first real session (with the override). With joints 1 to 3 limited to 0.2 rad/s the hand cannot always reach 0.05 m/s: on the mock connection a 2 s hold of
"up" from the folded pose moved the tip 33 mm, not 100 mm. An earlier project on this arm noted that above about
0.02 m/s the shoulder limits saturate and the hand can leave the commanded axis. Not changed: DimOS's values.

## What the arm does, moment by moment

The arm has no brakes. Whenever the motors are disabled it falls under gravity. DimOS's own note in the driver:
"Rest the arm in its folded pose first, clear the workspace, and keep the 24 V switch within reach."

| Moment | What happens |
|---|---|
| Order of power | 24 V on first, arm resting folded, then start. With the motors unpowered the start fails and nothing moves |
| Connect and enable (the project starts) | The driver opens the serial port, reads the joints, sets MIT mode, enables all seven motors and calibrates the gripper: the jaws drive to both end stops, full open and full close, at low current. During the calibration the six arm joints carry no torque. No homing, no zeroing, no move to a pose |
| After enable | The target is the measured pose. With the coordinator's first command the arm holds where it is, with gravity compensation. No jump is commanded |
| E-STOP | The coordinator stops sending; within 0.1 s the connection holds every joint at its measured position. The motors stay on: the arm holds. The gripper keeps its opening |
| Clear E-STOP | Tasks are live again; the arm is held where it reads then. No move |
| Page closed, browser lost, key released | The jog stops (the page's publisher has its own deadman), the coordinator keeps holding. Nothing falls |
| The coordinator dies, the connection lives | The connection's 0.1 s deadman: hold in place, motors on |
| Project stop: leaving the project, "Back to simulation", opening another project, a second page that opens another project, Desktop stopping the run | The connection disables the motors: the arm falls from where it is |
| Feedback fault (cable, bus error) | The driver disables the motors: the arm falls |
| Planner, Execute | A joint trajectory with a trapezoid profile inside the limits above. The connection refuses position commands outside the model's joint limits |
| Home | DimOS's `go_home`: opens the gripper first (what it holds drops), then plans and runs a trajectory to the folded pose (all joints 0) at the limits above |
| Gripper keys | `[` open, `]` close: position 0 (closed) to 1 (open) on the left finger, current limited |

In the page: a real run can only be started by holding "Press and hold to connect the real arm" in the confirmation
of "Run on real hardware…". The server stamps that one launch; the blueprint ignores a stamp older than three
minutes, so nothing else (a check, a restart, a leftover file) can start a real run. While the real arm is connected
the app does not restart the project by itself (a key, a setting, a mount change would): it says to go back to
simulation first. Leaving and "Back to simulation" say that the arm will drop.

## Checklist for the next session at the arm

What is new since the first session and was only run on the mock connection: opening straight into real hardware,
the launch view with Cancel, the 2.0 rad/s bound on the jog, the camera, recording and the agent on the real arm.

1. Before powering: the arm folded at rest, nothing within 50 cm of the base, the USB bridge and the OAK plugged in,
   a hand free for the 24 V switch. Switch the 24 V on.
2. Open the project: the app asks "Simulation" or "Real hardware". Choose Real hardware, read, press and hold.
   The launch view shows only this project and its log, with Cancel. Expected: the jaws open and close once, then
   the band reads REAL. Cancel while it connects stops it: if the motors were already on they go off (arm at rest,
   so nothing falls) and the page says so.
3. Arm still resting: E-STOP, then Clear. Nothing should move.
4. Jog with short taps first, from a mid-range pose (Q up out of the folded pose). Then the pull-back that jolted
   last time: with the 2.0 rad/s bound a burst near the folded pose should be softer. If it is still too sharp,
   say so: the same DimOS parameter can go lower.
5. Camera panel: the picture should be upright with the fingers at the bottom, about 15 a second; the frustum in
   the 3D view sits above the gripper (its place is the mount's numbers, not measured).
6. Recording: Record episode, jog, Finish, Save. The row should start with "real". Expected warnings: none about
   joint commands; picture rate 15 a second is below DimOS's 30 for training.
7. Agent (the key must have been pasted in simulation): "What do you see?" should name things without the arm
   moving. "Pick up ..." should answer that the camera must be calibrated first.
8. Planner: Plan, Preview, Execute as before. Execute and Home are up to 4 times faster at their peak than in the
   first session (the planner now has only the 0.5 rad/s2 acceleration limit); lower the Planner's speed for the
   first one.
9. Before stopping: Home (the gripper opens, the arm folds), wait until it rests, then "Back to simulation" or
   leave: the motors go off at that moment.
10. If anything is wrong at any time: E-STOP holds with the motors on; the 24 V switch drops the arm. Support it
    first if you can.

## What was checked without motion, and what only the owner can check

| Checked by the author, on DimOS's mock connection (`"real": "mock"`, no bus opened) | Only at the arm |
|---|---|
| The real variant launches; its modules are DamiaoTwistCoordinator, the connection, PlannerDoor, ManipulationSkills | That the stock connection opens `/dev/ttyACM0` and enables (motor ids, firmware, the bridge) |
| The run holds no serial port (`/proc/<pid>/fd` of every process of the run) | That the arm holds after enable, without drift or oscillation |
| Band REAL, the arm drawn from joint states on a plain floor, no table, objects or camera panels | That the drawn arm matches the real one (joint signs, zero) |
| W and Q jog through the twist task; under E-STOP a held key moves nothing; Clear works | Jog directions and smoothness at DimOS's speeds; the E-STOP hold under load |
| `[` and `]` open and close the mock's finger | The gripper's calibration and grip |
| Planner: evaluate, Plan, Execute (3.4 s for 7 cm), Home (folds, opens the gripper) | The same on the arm |
| A stamp older than 180 s builds the simulated bench | |

## The first real session (2026-11-19) and the velocity limits

Connect, enable, gripper calibration, E-STOP, Clear and jog worked on the real arm. With W, S, A, D, Q, E held for
3 to 10 s the hand moved at 0.5 to 1.7 cm/s where 5 cm/s was commanded, and left the commanded line by 20 to 50
percent (S: joints 1 and 5 turned 16 degrees each). Cause, from the stock code and the owner's log: DimOS's twist
task integrates its target at the commanded speed whatever the arm does; its solver steps at most the model's
velocity limit per tick and then low-passes that step (5 Hz at 100 Hz: 27 percent), so joints 1 to 3 could move at
0.054 rad/s (measured medians 0.041 to 0.052); the target ran tens of centimetres ahead and the solver then moved
whatever joint still had room. The same cap shows on the mock connection (33 mm in 2 s). The arm followed its
commands: no rejection, error or deadman. The owner then decided to drop the 0.2 / 0.8 rad/s override (above).
