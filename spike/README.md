# Step 0 spike: the bench in simulation (2026-11-17)

Simulation only, no UI. One MuJoCo bench scene (table, three small objects, open bin, AprilTag) with an arm attached
by DimOS's `MujocoSimModule`, driven by stock DimOS modules. Run on the Legion with DimOS main `6dfbb4f` (the clone
and virtualenv of `seeed-arm-web`, nothing installed into it).

Two passes on the same day. The first pass answered six questions on a bench with a duck, a mug and a bottle
(sections 1 to 6 below, unchanged). The second pass replaced the mug with a block, then chose the objects by what
DimOS's official pick skills can pick, fixed the OpenYAM planner, and found that the runs were not isolated from other
DimOS systems on this machine. Second pass first.

## Second pass: results

| # | Question | Answer | Evidence |
|---|---|---|---|
| A | Block instead of the mug, objects within the B601's reach | Done. The 4.5 cm blue block is found as "cube" (0.55 on the B601, 0.7 to 1.0 cm off) and picked and binned by the xArm7 (4 of 5) and the OpenYAM (3 of 3 with the block turned 30 degrees) with the official skills. **On the B601 it is unreliable: 2 of 6, with 2 false "Pick complete"**: its 6.4 cm diagonal does not fit the 5.7 cm jaw unless the jaws happen to line up with its faces. A 3.5 cm block works there (9 of 9) | "Official skills" below |
| B | OpenYAM: plan and pick | **Works.** Root cause of "Invalid start configuration": the planner's scene keeps the finger joint at 0, outside its URDF limits (0.0108 to 0.0595 m), and the hand's collision meshes overlap with no exclusion. Fixed in the spike's model config. Joint, pose and straight-line moves run; block, box and can are picked and binned with the official skills (9 of 9 in three runs on its layout) | "OpenYAM planner" below |
| C | Which objects can the official skills pick on which arm? | B601: block (3.5 cm), box and can, 9 of 9 in three runs. OpenYAM: the same three, 9 of 9 in three runs, with the box 3 cm nearer the centre line than for the B601. xArm7: the block only (3 of 3); the box is dropped by its grasp check (0 of 3), the can is not recognised from above (0 of 3). The duck is picked by none | "Official skills" below |
| D | Were the runs isolated from other DimOS systems? | **No, until this pass.** `ZENOH_DOMAIN` prefixes streams only; RPC is `dimos/rpc/<Module>/<method>` for every DimOS on the machine. One run sent `start()` and `stop()` to another session's simulated blueprint. Fixed with a private zenoh scouting group per run, checked | "RPC isolation" below |

## The bench

`scene/bench.xml` holds every object tried; `tulip_spike/bench.py` says which are on the table and where (`LAYOUT`,
and `LAYOUT_FOR` for the OpenYAM). The arm base is at the origin, x forward, y left, table top at z = 0.

Recommended set:

| Object (name in the catalog) | Size | Mass | Position (x, y) for the B601 and the xArm7 | Position for the OpenYAM | Prompt | Collision |
|---|---|---|---|---|---|---|
| blue block (`block35`) | 3.5 cm cube | 35 g | 0.36, 0, turned 30 degrees | 0.38, 0, turned 30 degrees | "cube" | box |
| brown box (`box_tall`) | 6.0 x 4.0 x 4.5 cm, long side along y | 60 g | 0.30, 0.15 | 0.33, 0.12 | "brown box" | box |
| red can (`can_small`) | 3.3 cm across, 6.1 cm tall | 60 g | 0.30, -0.15 | 0.33, -0.12 | "red can" | cylinder |
| bin (fixed) | inside 15.6 x 20 cm, walls 6 cm | static | 0.17, 0 (between the arm and the objects) | same | "black box" | 5 boxes |
| AprilTag 36h11 id 0 | 6 cm black square | static | 0.17, -0.21 | same | | none |

The box and the can are DimOS's own simulation meshes (`data/xarm_grasp_sim/assets/manip/box.obj`, `can.obj`),
scaled; friction 1.5, as the first pass. The bin moved from x 0.27 to x 0.17 to make room for the objects at x 0.30
to 0.38, which every arm reaches straight down. The owner's 4.5 cm block is `block` in the catalog: it replaces
`block35` on a bench without the B601 (xArm7 4 of 5, OpenYAM 3 of 3 with the block turned).

No single layout worked for both the B601 and the OpenYAM with the stock grasp: the box 3 cm further out and further
left suits the B601 (6 of 6) and puts the OpenYAM's wrist at its limit (3 of 6); 3 cm nearer the centre line suits the
OpenYAM (4 of 4) and the B601's jaws land on it (0 of 2). Hence two sets of positions.

![bench with the OpenYAM](images/bench_openyam_overview.png)

Why these, and what was dropped:

| Rule found | Consequence |
|---|---|
| B601 jaw opens 5.7 cm and the stock grasp lands 1 to 2 cm toward the camera | Narrow side 4 cm or less. DimOS's can at 0.65 scale (4.3 cm) jammed; at 0.5 scale (3.3 cm) it is picked 11 of 11 |
| B601 holds its hand straight down only up to z = 0.16 (`logs/reach_probe_b601.log`) and the pre-grasp is 10 cm above the grasp | Objects up to about 10 cm tall. The 20 cm bottle is out (pre-grasp at 0.24); not tried with the stock grasp |
| A cube has no narrow side: the stock grasp's jaw angle on it is arbitrary (seen: -1, -62, -88, 79 degrees) | A cube must fit the jaw on its diagonal: 3.5 cm for the B601 (9 of 9; the 4.5 cm block 2 of 6). 4.5 cm is fine for the xArm7 (8.5 cm jaw) and the OpenYAM (9.7 cm) |
| A block seen square on is segmented as its top face only (flat cloud, 1 mm high) | The block is turned 30 degrees: "cube" goes from 0.14 (top face only) to 0.65 (whole block) on the OpenYAM |
| "cube" also takes other boxy things | Distinct colours and a prompt per object. A squat can (3.6 x 5.1 cm) was labelled "cube" on every arm and is not used |
| The box end on (long side along x) or at 45 degrees is labelled "cube" (0.53) by the B601 and the OpenYAM, "brown box" 0.09 to 0.12 | Long side across the camera's view, along y: "brown box" 0.50 to 0.66 |
| The B601 does not recognise the box on the right of the arm ("brown box" 0.08 to 0.10, top face only, at (0.31, -0.17) and (0.34, -0.08)) | Box on the left |
| OpenYAM wrist roll goes to +105 degrees. The stock grasp closes the jaws across the box (jaw angle -74 to -86 degrees), and on the left of the arm the base angle adds to that. The same grasp turned half a turn would be at -68 degrees, but the stock provider does not offer it | Box at (0.30, 0.15): wrist at 101 to 105 degrees, picked in 3 runs of 6, IK failed in 3. At (0.33, 0.12): 97 to 98 degrees, 4 of 4. A slimmer box (3.2 cm) at (0.33, 0.12) gave -86 degrees: 106, IK failed |
| The B601's 4 cm box is picked at (0.30, 0.15) (6 of 6) and jams at (0.33, 0.12) (0 of 2): the jaw has 0.85 cm to spare a side and the grasp is 1.6 to 1.8 cm off | Box at (0.30, 0.15) for the B601. The 3.2 cm box (`box_slim`) is picked by the B601 at (0.33, 0.12) (1 of 1) but not by the OpenYAM there (row above) |
| The xArm7's grasp check dropped every object at (0.30, 0.15) and kept the same objects at (0.36, 0) and (0.33, 0.12) | Not solved: on the recommended layout the xArm7 picks the block only |
| Released on top of another object, the jaws cannot open fully and `place_at` stops | One spot per object in the bin, 6 cm apart |
| Rubber duck: found by every arm ("rubber duck" 0.50 to 0.88), picked by none with the stock grasp | Dropped. B601: jaws jammed on its 6.4 cm body. OpenYAM: IK failed (wrist limit). xArm7: grasp check dropped the grasp. With the spike's own head grasp the OpenYAM lifts it 10 cm (`logs/pick_trial_openyam_DKtop.log`); its release stopped with the jaws at 0.70 and the duck came to rest on the bin's wall |
| Marker (14 x 3.2 x 3.2 cm) | Picked by the B601 (2 of 2) and the OpenYAM (1 of 1), but it is too long for the bin with other objects in it (ends leaning on the wall, 5.5 to 6.2 cm up), and the xArm7's grasp check dropped it |

## Official skills, per arm and object

"Official" here: `PickAndPlaceModule.scan_objects`, `pick_object`, `place_at` with their defaults (pre-grasp 10 cm,
no grasp depth search, 5 attempts) and DimOS's `HeuristicGraspModule`, as `xarm-grasp` composes them
(`dimos/robot/manipulators/xarm/blueprints/grasp.py`); detector settings of its simulation branch (OWLv2 + YOLO-E,
0.07 / 0.05). DimOS has no pick blueprint for the Seeed or the OpenYAM, so those two use the same modules with:

| Arm | Grasp aim (`pad_behind_tcp`, `fingertip_reach`, `palm_behind_tcp`) | `robot=` (grasp check) | Scan pose |
|---|---|---|---|
| B601 | 0.03, 0, 0.064 (`seeed-arm-web`'s measurements) | model has no gripper config: no check | first pass: `[0, -0.5, -1.25, 1.5, 0.3, 1.5708]` |
| xArm7 | DimOS's `XARM_HEURISTIC_AIM` | DimOS's model with its gripper config: check runs | hand 45 cm up at x 0.15, camera straight down: `[0, -0.8866, 0, 1.162, 0, 2.047, 0]`. DimOS's own scan pose hides everything nearer than x 0.36 behind the gripper |
| OpenYAM | 0.005, 0.021, 0.05 (measured on the vendor meshes) | no gripper config: no check | first pass: `[0, 0.3, 1.35, -1.6, 0, 0]` |

Not in the spike's blueprint, unlike `xarm-grasp`: the voxel map (`manipulation_mapping`) and its obstacle stream.

`scripts/pick_trial.py` runs one arm over the objects in turn: scan, take the best-scoring detection with the
object's prompt, `pick_object`, check the simulator's true pose (lifted 2 cm or more), `place_at` a spot in the bin,
check the true pose again. `pick_object` is repeated (3 times at most) only when it says the planner found no path.

Recommended layout of each arm, three runs each (`final` uses the defaults, the others name the same layout):

| Arm, run | Object | Found (prompt, score, error) | Picked | In the bin |
|---|---|---|---|---|
| b601, `C1` | `block35` | 'cube' 0.54, 1.0 cm | yes | yes |
| b601, `C1` | `box_tall` | 'brown box' 0.51, 0.8 cm | yes | yes |
| b601, `C1` | `can_small` | 'red can' 0.27, 0.5 cm | yes | yes |
| b601, `C2` | `block35` | 'cube' 0.54, 1.0 cm | yes | yes |
| b601, `C2` | `box_tall` | 'brown box' 0.52, 0.9 cm | yes | yes |
| b601, `C2` | `can_small` | 'red can' 0.26, 0.5 cm | yes | yes |
| b601, `final` | `block35` | 'cube' 0.54, 1.0 cm | yes | yes |
| b601, `final` | `box_tall` | 'brown box' 0.52, 1.0 cm | yes | yes |
| b601, `final` | `can_small` | 'red can' 0.27, 0.5 cm | yes | yes |
| openyam, `H1` | `block35` | 'cube' 0.65, 0.9 cm | yes | yes |
| openyam, `H1` | `box_tall` | 'brown box' 0.66, 1.3 cm | yes | yes |
| openyam, `H1` | `can_small` | 'red can' 0.47, 0.7 cm | yes | yes |
| openyam, `H2` | `block35` | 'cube' 0.65, 0.9 cm | yes | yes |
| openyam, `H2` | `box_tall` | 'brown box' 0.66, 1.3 cm | yes | yes |
| openyam, `H2` | `can_small` | 'red can' 0.46, 0.7 cm | yes | yes |
| openyam, `final` | `block35` | 'cube' 0.65, 0.9 cm | yes | yes |
| openyam, `final` | `box_tall` | 'brown box' 0.66, 1.3 cm | yes | yes |
| openyam, `final` | `can_small` | 'red can' 0.47, 0.7 cm | yes | yes |
| xarm7, `C1` | `block35` | 'cube' 0.13, 0.7 cm | yes | yes |
| xarm7, `C1` | `box_tall` | 'brown box' 0.56, 1.4 cm | **no**: grasp check dropped the grasp |  |
| xarm7, `C1` | `can_small` | no | not tried |  |
| xarm7, `C2` | `block35` | 'cube' 0.13, 0.6 cm | yes | yes |
| xarm7, `C2` | `box_tall` | 'brown box' 0.57, 1.3 cm | **no**: grasp check dropped the grasp |  |
| xarm7, `C2` | `can_small` | no | not tried |  |
| xarm7, `final` | `block35` | 'cube' 0.13, 0.4 cm | yes | yes |
| xarm7, `final` | `box_tall` | 'brown box' 0.56, 1.3 cm | **no**: grasp check dropped the grasp |  |
| xarm7, `final` | `can_small` | no | not tried |  |

Every candidate, all runs with the final arm settings, every position and turn tried (picked and binned / runs;
the rules above say which positions fail):

| Object | B601 | OpenYAM | xArm7 |
|---|---|---|---|
| `block35` | **9 of 9** | **10 of 10** | **3 of 7**: 4 x not found under its prompt |
| `block` | **2 of 6**: 2 x false "Pick complete"; 1 x jaws jammed on the object; 1 x not found under its prompt | **3 of 5**: 2 x not found under its prompt | **4 of 5**: 1 x grasp check dropped the grasp |
| `box_tall` | **6 of 10**: 1 x jaws closed on nothing; 2 x jaws jammed on the object; 1 x not found under its prompt | **8 of 12**: 3 x IK failed; 1 x not found under its prompt | **4 of 11**: 7 x grasp check dropped the grasp |
| `box` | **1 of 2**: 1 x picked, not binned | **1 of 1** | **0 of 1**: 1 x grasp check dropped the grasp |
| `can_small` | **11 of 11** | **12 of 13**: 1 x not found under its prompt | **0 of 10**: 10 x not found under its prompt |
| `can` | **0 of 1**: 1 x jaws jammed on the object | not run | not run |
| `can_squat` | **0 of 1**: 1 x not found under its prompt | **0 of 1**: 1 x not found under its prompt | **0 of 1**: 1 x not found under its prompt |
| `marker` | **2 of 2** | **0 of 1**: 1 x picked, not binned | **0 of 1**: 1 x grasp check dropped the grasp |
| `duck` | **0 of 1**: 1 x jaws jammed on the object | **0 of 1**: 1 x IK failed | **0 of 1**: 1 x grasp check dropped the grasp |

False "Pick complete" (the skill reports success, the object is still on the table):

| Arm | Object | Run | What happened |
|---|---|---|---|
| b601 | `block` | `A1` | found ('cube' 0.54, 1.6 cm), "Pick complete", object not lifted |
| b601 | `block` | `B1` | found ('cube' 0.49, 1.4 cm), "Pick complete", object not lifted |
| openyam | `box` | `t2` | the same, before the servo fix: the hand stopped 2 cm high, the jaws stalled on the box's top edge |
| openyam | `box` | `t3` | the same, before the servo fix |
| xarm7 | `box` | `t3` | found ('brown box' 0.57, 0.9 cm), "Pick complete", object not lifted, jaws fully closed (0.05 of 0.85 rad); tilted scan pose |

Not counted here: 8 runs (`openyam_t1`, `_t2`, `_t4`, `_t5`, `xarm7_D1`, `_F1`, `_H1`, `_I1`) where the skill said "Pick complete" after picking a different object than the one asked for
(the best-scoring detection under the prompt was another object). First pass: the same on the B601 and the xArm7 with the duck.

Failure points:

| Failure | Where | Detail |
|---|---|---|
| `IK failed: NO_SOLUTION` at a reachable pose | B601 | DimOS's IK (Pink) starts from random seeds. For top-down poses the B601 reaches (x 0.18 to 0.39, z up to 0.16) `plan_to_poses` found a plan 97 times of 120; the xArm7 and the OpenYAM 120 of 120 (`logs/reach_probe_*.log`). Calling `pick_object` again works |
| Jaws land on the object | B601, objects 4.3 cm or wider | The grasp is aimed at the median of the points the camera sees, which is 1.1 to 1.8 cm toward the camera from the object's centre. `seeed-arm-web`'s `CenteredGraspModule` fixes it, but is not stock |
| Jaws across a cube's diagonal | B601, 4.5 cm block | "Pick complete" with the block still on the table: the jaws stop on its corners and the check reads that as a held object |
| "The contact check dropped 1 grasp(s)" | xArm7, any object at (0.30, 0.15) | The same box is accepted at (0.36, 0) and (0.33, 0.12), the same block is dropped at (0.30, 0.15) (`logs/pick_trial_xarm7_X3.log`, `_X4.log`). The check makes a single IK attempt from the current pose and reports "cannot reach" and "would touch" with one message, so which of the two it was is not known |
| Wrong label from above | xArm7 | The can from straight above is a red disc: "cube" 0.11, never "red can". The 3.5 cm block scores 0.10 to 0.13 there (the 4.5 cm one 0.31 to 0.48) |
| Wrong object picked | all | With several detections under one label the best score is not always the object: the bin scores "blue block" 0.22 on the B601 (block 0.18), an object already in the bin keeps its label |

Perception from each arm's scan pose, recommended layout (`scripts/perception_trial.py`, score and distance of the
detection from the object's true centre):

| Arm | Prompts | block | box | can | bin | On nothing |
|---|---|---|---|---|---|---|
| b601 | cube, brown box, red can, black box | 'cube' 0.54, 1.0 cm | 'brown box' 0.53, 1.0 cm | 'red can' 0.28, 0.6 cm | 'black box' 0.27, 11.9 cm | 'cube' 0.09, 'black box' 0.14 |
| b601 | cube, brown box, red can, bin | 'cube' 0.54, 1.0 cm | 'brown box' 0.53, 1.0 cm | 'red can' 0.30, 0.6 cm | 'cube' 0.11, 11.9 cm | 'cube' 0.09, 'cube' 0.10 |
| b601 | blue block, brown box, red can | 'blue block' 0.11, 1.4 cm | 'brown box' 0.53, 1.0 cm | 'red can' 0.29, 0.6 cm | 'blue block' 0.19, 11.9 cm | 'blue block' 0.12, 'blue block' 0.11, 'blue block' 0.07, 'blue block' 0.21 |
| b601 | block, box, can | 'block' 0.45, 1.0 cm | 'block' 0.51, 1.0 cm | 'block' 0.08, 0.6 cm | 'box' 0.10, 11.9 cm | 'block' 0.11, 'block' 0.20 |
| openyam | cube, brown box, red can, black box | 'cube' 0.65, 0.9 cm | 'brown box' 0.59, 1.3 cm | 'red can' 0.39, 0.7 cm | 'black box' 0.29, 1.5 cm | 'black box' 0.12, 'black box' 0.19, 'black box' 0.16, 'black box' 0.12 |
| openyam | cube, brown box, red can, bin | 'cube' 0.65, 0.9 cm | 'brown box' 0.59, 1.3 cm | 'red can' 0.39, 0.7 cm | 'cube' 0.10, 1.7 cm | 'brown box' 0.11, 'cube' 0.10 |
| openyam | blue block, brown box, red can | 'blue block' 0.11, 1.3 cm | 'brown box' 0.59, 1.3 cm | 'red can' 0.40, 0.7 cm | 'blue block' 0.23, 1.7 cm | 'brown box' 0.11, 'blue block' 0.11, 'blue block' 0.07 |
| openyam | block, box, can | 'block' 0.55, 0.9 cm | 'block' 0.57, 1.3 cm | 'can' 0.20, 0.7 cm | 'block' 0.11, 1.7 cm | 'box' 0.13, 'block' 0.19, 'block' 0.10 |
| xarm7 | cube, brown box, red can, black box | 'cube' 0.13, 0.7 cm | 'brown box' 0.57, 1.4 cm | 'cube' 0.12, 1.2 cm | 'black box' 0.09, 0.3 cm | 'black box' 0.12, 'black box' 0.07, 'black box' 0.09 |
| xarm7 | cube, brown box, red can, bin | 'cube' 0.13, 0.3 cm | 'brown box' 0.57, 1.5 cm | 'cube' 0.12, 1.2 cm | not found | none |
| xarm7 | blue block, brown box, red can | 'blue block' 0.09, 0.6 cm | 'brown box' 0.57, 1.5 cm | not found | not found | 'blue block' 0.11 |
| xarm7 | block, box, can | 'block' 0.10, 0.7 cm | 'box' 0.47, 1.5 cm | not found | not found | 'block' 0.11 |

## OpenYAM planner

**Root cause.** `ManipulationModule` refused every plan with "Planning failed: Invalid start configuration requested,
cannot plan!". The message comes from RoboPlan's RRT, which first checks the start state against the position limits
and then for collisions. Both fail for DimOS's OpenYAM model, at every arm pose:

| # | Check | Why it fails | In DimOS |
|---|---|---|---|
| 1 | Position limits | The planning world (`RoboPlanWorld`) tracks the six arm joints only; a joint state that names `arm/joint7` is refused ("unknown joints"). The finger joint therefore stays at RoboPlan's default 0 in the scene, and the OpenYAM URDF limits it to 0.01081 .. 0.0594641 m. 0 is out of limits. The B601's and the xArm's finger joints include 0, so they never hit this | `roboplan_world.py` `_full_scene_q`, `roboplan_planner.py` `_plan_group`; `dim_description/openyam_single/openyam_single.urdf` `hand_finger_joint1` |
| 2 | Self-collision | `hand`, `hand_right_finger` and `hand_left_finger` all hang off `arm_link_6`: they are siblings, so the adjacent-link rule does not exclude them, and `make_openyam_model_config` sets `collision_exclusion_pairs=[]`. Their collision meshes overlap at every finger position | `dimos/robot/manipulators/openyam/config.py` |

It is not the mount (planner tip and simulator tip agree to 0.1 mm at every pose tried, `logs/tcp_truth_openyam*.log`),
not the arm joints' limits, signs or order, and not stale joint state.

**Evidence** (`scripts/diag_openyam_planner.py`: builds the planning world as `ManipulationModule` does, no simulator,
and asks RoboPlan directly; `logs/diag_openyam_planner_bench_*.log`):

```
--fixed ""          outside position limits: [('arm/joint7', 0.0, 0.01081, 0.0594641)]
                    Collision detected between hand_right_finger_0 and hand_left_finger_0 / ... and hand_0
                    plan joint1 +0.4: RuntimeError: Invalid start configuration requested, cannot plan!
--fixed limits      isValidConfiguration True   hasCollisions True
                    plan joint1 +0.4: RuntimeError: Start configuration is in collision, cannot plan!
--fixed exclusions  isValidConfiguration False  hasCollisions False
                    plan joint1 +0.4: RuntimeError: Invalid start configuration requested, cannot plan!
--fixed yes         isValidConfiguration True   hasCollisions False
                    plan joint1 +0.4: PlanningStatus.SUCCESS RoboPlan path found waypoints 2
```

The same failure with DimOS's unmodified model at its own home pose: `logs/diag_openyam_planner_vendor.log`.

**Fix** (`tulip_spike/arms.py` `openyam_model`, configuration only, nothing in DimOS changed):

```python
robot_model = vendor.model.with_joint_position_limits("joint7", lower=0.0, upper=0.0594641)
collision_exclusion_pairs = [("hand", "hand_right_finger"), ("hand", "hand_left_finger"),
                             ("hand_right_finger", "hand_left_finger")]
```

The planner then sees the jaws at finger position 0, which is closed. It does not know the jaws are open (9.7 cm).

**Proof through DimOS** (`logs/q6_other_arms_openyam_fixed.log`, `images/q6_openyam_fixed_wrist.png`):

| Move | Result |
|---|---|
| `move_to_joints` joint 1 +0.4 and back | COMPLETED, 0.89 s each |
| `move_to_pose` (0.092, 0.051, 0.283), IK + joint-space plan | COMPLETED, tip 2.3 mm from the goal |
| `move_linear(dz=+0.05, check_collision=True)`, straight Cartesian line | SUCCEEDED, "RoboPlan Cartesian path found", 100 waypoints |
| Top-down reach, `plan_to_poses` on a grid | 120 of 120 for x 0.18 to 0.39, z up to 0.16 (`logs/reach_probe_openyam.log`) |
| Pick and bin with the official skills | 9 of 9 in three runs on its layout (table above) |

![OpenYAM holding the block](images/pick_openyam_final_block35_after_pick.png)

**What else the OpenYAM needed before it could pick** (all in spike code):

| Problem | Symptom | Fix |
|---|---|---|
| The gripper task ran the wrong way | `open_gripper` closed the jaws. The first pass copied `open_at="lower"` from DimOS's teleop blueprints: that is the real motor's convention; in the model the jaws are open at the joint's upper end | default `open_at` (`scripts/gripper_truth.py` measures the real jaw opening against the command, all three arms correct now) |
| Tip frame a half turn off | `IK failed` for top-down poses with the jaws across the arm (jaw angle 0), which need the wrist roll at 180 degrees. It goes from -135 to +105; `HeuristicGraspModule` gives jaw angles from -90 to +90 and never the same grasp turned half a turn | `tcp` frame turned half a turn about the approach, so jaw angle 0 is wrist roll 0. Not a full cure: see the box, "The bench". The other way round (`TULIP_OPENYAM_HALF_TURN=0`) reaches the box on the left and was no better over two runs (`logs/pick_trial_openyam_N1.log`, `_N2.log`) |
| Finger collision shapes | MuJoCo collides with a mesh's convex hull, and the vendor's finger collision mesh is already a hull of an L-shaped finger: a wedge that fills the jaw behind the tips | boxes cut from the visual mesh (`scripts/build_openyam_arm.py`) |
| Soft simulated servos | Every grasp ended 2.1 cm above its target. The arm (kp 400, kv 40, as the B601) was still arriving when the coordinator reported the trajectory done; `pick_object`'s last leg is a move relative to the measured pose | kp 4000 / kv 120 (wrist 1000 / 30) |
| No grasp aim for the OpenYAM in DimOS | | measured: pads from 3 cm behind the tip frame to 2.1 cm past it, palm 5 cm behind |

**What should change upstream in DimOS**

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

Not tested: whether DimOS's real-arm OpenYAM blueprints (`openyam-planner-coordinator`) fail the same way on main
`6dfbb4f`. They use the same model config and the same planner, so cause 1 and 2 should apply; `openyam-anvil-arm`
ran that blueprint on the real arm in October on an older DimOS. Nothing was run on hardware here.

## RPC isolation

| | |
|---|---|
| What the first pass assumed | A private `ZENOH_DOMAIN` per run keeps the spike apart from a DimOS Desktop on the same machine |
| What is true | `ZENOH_DOMAIN` prefixes stream topics (`dimos-domains/<name>/`). RPC keys are `dimos/rpc/<Module>/<method>` whatever the domain (`dimos/protocol/rpc/zenohrpc.py`). Two DimOS systems that discover each other each execute the other's RPCs for modules with the same name |
| What happened | 2026-11-17 19:39:16 to 19:39:22 local: `pick_trial.py --arm b601` started while another session's blueprint `tulipulation.project` (DimOS Desktop under `dim-playground/desktop-home`, MuJoCo, started 19:36:52) was running. The spike's `start()` for `ObjectSceneRegistrationModule` was answered by that system (its traceback came back, from its checkout's files). The spike's other `start()` calls and its `stop()` calls went out on the same keys for six modules with the same names; whether that system executed them was not checked. Both systems were simulations. That run's log was overwritten by its rerun under the same name; the mechanism is shown by `scripts/check_isolation.py`. The other Desktop on the machine (`seeed-arm-desktop`, running since Nov 16) had no blueprint process, so no module of a real arm could answer. Every earlier spike run had ended by 19:35:38 |
| Fix | `tulip_spike/session.py` puts each run on its own zenoh scouting group (`ZENOH_SCOUT_ADDR=239.255.x.y:port`, loopback only, nothing dialled). That is DimOS's own mechanism for parallel sessions (`global_config.py` `zenoh_scout_addr`) |
| Check | `scripts/check_isolation.py`: three servers of a test RPC nothing else uses (default group, this run's group, another private group). The isolated client is answered only by its own group, 5 of 5; a client with only its own `ZENOH_DOMAIN` is answered by the default-group server, 5 of 5 |
| For the app | An app that starts DimOS runs next to a Desktop, or two projects at once, must give each run its own scouting group (or zenoh namespace). A domain is not enough. Upstream: put the domain into the RPC key |

## First pass: results

The first pass's bench: duck at (0.44, 0.17), mug at (0.48, 0), bottle at (0.44, -0.17), bin at (0.27, 0). Sections 1
to 6 are as written then, with notes where the second pass changed something.

| # | Question | Answer | Evidence | What it means for the app |
|---|---|---|---|---|
| 1 | Does `scan_objects` find the duck, mug, bottle, bin? | **Yes for duck, mug, bottle with the stock settings, if the picture is upright.** Scores 0.82 / 0.62 / 0.58, position error 0.7 / 1.0 / 6.7 cm. The bin is found only as "black box" (0.26, 0.6 cm), never as "bin", "tray" or "container". | `logs/q1_perception_upright.log`, `images/q1_upright_1.png` | Perception from the simulated camera works without ground truth. The scan pose must give an upright picture, and the agent needs prompt hints (bin = "black box"). |
| 2 | Can `pick_object` + `place_at` put the duck in the bin? | **Not as specified with the stock grasp. Yes with three changes** (B601): duck at x 0.33 instead of 0.44, pre-grasp 5 cm instead of 10, and a grasp on the duck's head (new, 50 lines). Duck ended inside the bin. Mug: not done (8.2 cm body, 5.7 cm jaw). | `logs/q2_pick_place_duck_top_near.log`, `images/q2_duck_top_near_after_place.png` | The default layout is out of the B601's top-down reach, and the stock grasp cannot take objects wider than the jaw. Needs a layout per arm and a better grasp provider. |
| 3 | E-stop and operator hold at runtime? | **Yes, both exist and work.** `set_estop(True)` stops a jog and a planned trajectory within 0.5 s, `operator_hold` latches on, cannot be acknowledged while latched. Clear = `set_estop(False)` then `task_invoke("operator_hold", "acknowledge")`. Nothing resumes by itself. | `logs/q3_estop.log` | The app's E-STOP and "Clear E-STOP" map onto two RPCs. The hold task must be added to the coordinator's task list. |
| 4 | Can CollectionModule + EpisodeMonitorModule record every stream? | **Yes.** 10 streams (colour, depth, camera info, joint state, joint commands, twist and gripper commands, tf, true object poses, episode status). DimOS's own check passes once the camera runs at 30 fps and the gripper has been commanded once. 206 MB for 10.7 s. | `logs/q4_record_mcap_30fps.log`, `logs/q4_imitation_inspect_30fps.log` | Recording works in simulation. Depth makes it 19 MB/s. The task text is fixed at launch (one per blueprint run). |
| 5 | Jog with end-effector twists, open and close the gripper? | **Yes**, translation and rotation in the world frame, gripper by `gripper_command`. On the B601 the motion is slow and imprecise: 4.2 cm of 6 asked, and the fingertip drifts 4 to 11 cm during a rotation. At the upright scan pose the jog barely moves (0.4 cm of 6). | `logs/q5_teleop.log`, `logs/q3_estop.log` | Keyboard teleop is wired correctly. The B601's 0.2 rad/s joint limits and the scan pose make it feel bad; the xArm tracks well (5.5 of 6 cm, no drift). |
| 6 | Same bench with xArm7 and OpenYAM? | **xArm7: yes, everything** (planner, jog, gripper, perception, and it picks the duck at the specified position and bins it, with the head grasp). **OpenYAM: loads, jogs, best camera view; the planner refuses every start state** (solved in the second pass, and the gripper ran the wrong way). | `logs/q6_other_arms_xarm7_pick_duck_top.log`, `logs/q6_other_arms_openyam.log`, `images/q6_*` | One bench for three arms is feasible. Each arm needs its own MJCF wrapper, mount height, camera, tip frame, gripper direction and scan pose. |

## First pass: the scene

| File | What |
|---|---|
| `scene/bench.xml` | The bench, no robot: table, bin, tag and every object tried. Table top at z = 0, arm base at the origin, x forward, y left |
| `scene/arms/b601.xml` | Seeed B601-DM: vendor kinematics as in `seeed-arm-web`, actuators, gravity compensation, wrist camera |
| `scene/arms/xarm7.xml` | Generated from DimOS's `data/xarm_grasp_sim/xarm7.xml` (keyframe removed) |
| `scene/arms/openyam.xml` | Generated from the vendor MJCF (actuators, damping, gravity compensation, camera, reversed fingers, finger collision boxes added) |
| `scene/assets/` | `duck.obj` + `duck.png` (Khronos sample duck, converted), `bottle.obj`, `box.obj`, `can.obj`, `marker.obj` (from DimOS), the tag. The mug is gone |

The two files are joined by `MujocoSimModule(scene_xml=..., robot_mjcf=..., robot_meshdir=..., spawn_z=...)`, which is
stock DimOS. `tulip_spike/bench.py` `compose()` does the same join for standalone checks.

The first pass's objects (the duck and the bottle are still in the catalog, the bin and the tag have moved):

| Object | Position (x, y) | Size | Mass | Collision |
|---|---|---|---|---|
| duck | 0.44, 0.17 | 8.5 cm tall, 9.1 long, body 6.4 wide, head 4.6 wide | 60 g | box (body) + cylinder (head) |
| mug | 0.48, 0 | 9.5 cm tall, 8.2 across, handle toward -y | 300 g | cylinder |
| bottle | 0.44, -0.17 | 20 cm tall, 6.8 across | 450 g | cylinder |
| bin (fixed) | 0.27, 0 | inside 15.6 x 20 cm, walls 6 cm | static | 5 boxes |
| AprilTag 36h11 id 0 | 0.27, -0.21 | 6 cm black square | static | none |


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
| Scan pose | `[0, -0.5, -1.25, 1.5, 0.3, 1.5708]` | DimOS's `[0, -0.046, 0, 1.839, 0, 1.871, 0]` (second pass: `[0, -0.8866, 0, 1.162, 0, 2.047, 0]`) | `[0, 0.3, 1.35, -1.6, 0, 0]` |
| Loads on the bench, sim adapter attaches | yes | yes | yes |
| Planner (`move_to_joints`) | yes | yes | **no** in the first pass: "Invalid start configuration requested". Fixed, see "OpenYAM planner" |
| Twist jog, gripper | yes | yes | jog yes; the gripper moved, but the wrong way (found in the second pass) |
| Perception | yes | yes (mug missed from above) | yes |
| Pick duck at (0.44, 0.17), place in bin | no (reach) | **yes** with the head grasp and `grasp_depth_search=0.04`; stock grasp: rejected by the contact check, then a false "Pick complete" | not tried |

OpenYAM planner failure: solved in the second pass, see "OpenYAM planner" above.

## Reproduce

```bash
cd ~/dimos/dim-playground/tulipulation/spike

# once: the native recorder (question 4), into .cache/ (not into the DimOS checkout)
nix --extra-experimental-features 'nix-command flakes' build -L \
  path:/home/tule/dimos/seeed-arm-web/dimos/dimos/experimental/memory/rust -o .cache/recorder

# once, only to regenerate assets and arm files (results are committed)
PY=/home/tule/dimos/seeed-arm-web/dimos/.venv/bin/python
$PY scripts/convert_duck.py ~/dimos/dim-playground/assets-src/duck/Duck.glb
(cd /home/tule/dimos/seeed-arm-web/dimos && $PY ~/dimos/dim-playground/tulipulation/spike/scripts/build_openyam_arm.py \
  && $PY ~/dimos/dim-playground/tulipulation/spike/scripts/build_xarm7_arm.py)

# plain MuJoCo, no DimOS: load, settle, save pictures
(cd /home/tule/dimos/seeed-arm-web/dimos && MUJOCO_GL=egl $PY ~/dimos/dim-playground/tulipulation/spike/scripts/render_bench.py --arm b601)

# second pass (each starts the blueprint, runs, stops; output also in logs/)
./run.sh scripts/check_isolation.py                                  # RPC stays inside the run
LOG_TAG=bench_unfixed ./run.sh scripts/diag_openyam_planner.py       # the planner failure, no simulator
LOG_TAG=bench_yes     ./run.sh scripts/diag_openyam_planner.py --fixed yes
LOG_TAG=openyam_fixed ./run.sh scripts/q6_other_arms.py --arm openyam --tag _fixed   # joint, pose, line moves
LOG_TAG=openyam ./run.sh scripts/gripper_truth.py --arm openyam      # which way the jaws go
LOG_TAG=b601    ./run.sh scripts/reach_probe.py --arm b601           # where the hand can point down
LOG_TAG=openyam ./run.sh scripts/tcp_truth.py --arm openyam          # planner tip against simulator tip
LOG_TAG=b601_final ./run.sh scripts/perception_trial.py --arm b601 --tag _final
LOG_TAG=b601_final    ./run.sh scripts/pick_trial.py --arm b601 --tag _final      # official skills, the arm's layout
LOG_TAG=openyam_final ./run.sh scripts/pick_trial.py --arm openyam --tag _final
LOG_TAG=xarm7_final   ./run.sh scripts/pick_trial.py --arm xarm7 --tag _final
# another layout: --layout "block@0.38,0,30 box_tall@0.33,0.12 can_small@0.33,-0.12"; one object: --objects block

# first pass (they run on the second pass's bench now; the logs in logs/q*.log are from the old layout)
./run.sh scripts/smoke.py
LOG_TAG=upright  ./run.sh scripts/q1_perception.py --view upright
./run.sh scripts/q2_pick_place.py                                    # B601, one object, stock grasp
./run.sh scripts/q3_estop.py
LOG_TAG=mcap_30fps ./run.sh scripts/q4_record.py --fps 30 --prime-gripper
(cd /home/tule/dimos/seeed-arm-web/dimos && .venv/bin/dimos imitation inspect ~/dimos/dim-playground/tulipulation/spike/recordings/<dir> -v)
./run.sh scripts/q5_teleop.py
LOG_TAG=xarm7   ./run.sh scripts/q6_other_arms.py --arm xarm7
```

`tulip_spike/session.py` sets `SIMULATION=mujoco`, `MUJOCO_GL=egl`, a private zenoh scouting group and a private
`ZENOH_DOMAIN` per run ("RPC isolation"), and makes DimOS's start-up configurator report only (no `sudo`). The only
hardware the coordinator has is the `sim_mujoco` adapter. No serial port, CAN interface or camera is opened. Run one
at a time: each run takes about 3 GB of the 8 GB GPU, and two ran out of memory next to another session's DimOS.

## Problems found

| # | Problem | Where | Workaround used |
|---|---|---|---|
| 1 | DimOS's `cup.obj` is a mug lying on its handle and squashed (11 x 7 cm), under an upright cylinder collider | `data/xarm_grasp_sim/assets/manip/cup.obj` | first pass: a script stood it up and made it round (removed with the mug) |
| 2 | `xarm7.xml`'s `home` keyframe stops it being attached to a scene with free objects | `data/xarm_grasp_sim/xarm7.xml` | keyframe removed in a generated copy |
| 3 | The OpenYAM MJCF has no actuators, damping, camera or gravity compensation, and its origin is inside its base | `dim_description/openyam_single` | generated wrapper, mount height 7.6 cm |
| 4 | `MujocoSimModule` assumes a gripper joint runs opposite to its command | `mujoco_sim_module.py` `_gripper_joint_to_ctrl` | finger joints reversed in every arm file written here |
| 5 | OpenYAM: planner rejects every start state (finger joint at 0 is outside its limits; hand collision meshes overlap) | `RoboPlanWorld`, `openyam/config.py` | limits and exclusions in `tulip_spike/arms.py` |
| 6 | Detector scores collapse when the picture is turned a quarter turn | OWLv2 on the wrist picture | scan pose with the wrist rotated |
| 7 | `pick_object` reports "Pick complete" with nothing in the jaws | `PickAndPlaceModule` | check the simulator's true pose |
| 8 | One top-down grasp at mid-height only; fails on anything wider than the jaw | `HeuristicGraspModule` | `tulip_spike/grasp.py` `TopGraspModule` |
| 9 | The first layout was out of the B601's top-down reach | geometry | second pass: objects at x 0.30 to 0.38 |
| 10 | B601 twist jog is slow and drifts; almost no motion at the upright scan pose | 0.2 rad/s limits on joints 1 to 3, wrist near its limit | none |
| 11 | Recording quality check fails with the default 15 fps camera and before the first gripper command | `MujocoSimModule` default, `coordinator_joint_command` | `fps=30`, command the gripper once at start |
| 12 | Depth makes recordings 19 MB/s | lz4 of float32 depth | none |
| 13 | At start DimOS offers host changes (zenoh locked-memory limit) and applies them with `sudo` when there is no terminal | `system_configurator` | `session.py` makes it report only |
| 14 | The 2D detections message carries no label or score | `detections_2d` | boxes drawn without labels |
| 15 | `EpisodeMonitorModule`'s first "init" event is not in the recording | start order | none |
| 16 | RPC is not isolated by `ZENOH_DOMAIN`: two DimOS systems on one machine run each other's RPCs | `dimos/protocol/rpc/zenohrpc.py` | a private scouting group per run |
| 17 | IK fails at random on poses the B601 reaches (23 of 120) | `planning/kinematics/pink_ik.py`, random seeds | call `pick_object` again |
| 18 | The stock grasp aims at the median of the points the camera sees, 1 to 2 cm toward the camera | `HeuristicGraspModule` | objects 4 cm or narrower for the B601 |
| 19 | The stock grasp's jaw angle on a square footprint is arbitrary | `HeuristicGraspModule._narrow_axis_yaw` | a cube must fit the jaw on its diagonal |
| 20 | The stock grasp never offers the same grasp turned half a turn | `HeuristicGraspModule` | OpenYAM tip frame turned half a turn, and its own object positions |
| 21 | A pick's last leg is relative to the measured pose and starts while the arm is still arriving | `PickAndPlaceModule._servo`, trajectory task | stiff simulated servos |
| 22 | The xArm7's grasp check drops objects 15 cm off the centre line; one message for "cannot reach" and "would touch" | `planning/gripper_contact.py` | none (the xArm7 picks only what is near the centre line) |
| 23 | Labels depend on the view: "cube" takes other boxy objects, a block seen square on keeps only its top face, a can from above is a "cube" | OWLv2 + YOLO-E on simulated pictures | block and box turned, distinct colours |
| 24 | `place_at` onto another object stops with the jaws half open and the module still "holding" | `PickAndPlaceModule` | one spot per object; a second `place_at` clears it |
| 25 | DimOS writes a run log into its checkout from any script that imports it | `dimos/utils/logging_config.py` | `DIMOS_RUN_LOG_DIR` set in `bench.py` and `run.sh` |
| 26 | OpenYAM: `open_at="lower"` (the real motor's convention) closes the model's jaws | `openyam` teleop blueprints | default `open_at` in simulation |
| 27 | OpenYAM finger collision meshes are hulls of an L shape | `dim_description/openyam_single` | boxes from the visual mesh |
| 28 | `with_joint_position_limits` on a renamed view needs the old joint name | `dimos/robot/assets/model.py` | old name used |

## New code the app would need (in DimOS or beside it)

| Need | Why |
|---|---|
| A bench package: scene + per-arm MJCF wrapper, mount height, camera mount, tip frame, gripper task and direction, grasp aim, servo gains, scan pose, object layout | Every arm differed in all of these (section 6, "OpenYAM planner") |
| A grasp provider that handles objects wider than the jaw (head, rim, handle, side) or GraspGenX, aims at the object's centre and not at the visible points' median, and offers a grasp both ways round | The stock heuristic picks only small box-like objects ("Official skills") |
| A real grasp check after closing | "Pick complete" with empty jaws |
| Per-episode task text, name and note | The recorder has one task string per launch |
| Episode-only recording, or trimming, and an option to drop or compress depth | Recording runs from launch to stop at 19 MB/s |
| A second (outside) simulated camera and several cameras per `MujocoSimModule` | The module publishes one camera |
| An upright wrist picture (camera mount or image rotation before detection) | Detector scores |
| The OpenYAM fixes of the second pass, upstream | "OpenYAM planner", upstream table |
| A private zenoh scouting group (or namespace) for every DimOS run the app starts | "RPC isolation" |
| Prompt words tested per object and per camera view, and a rule for several detections under one label | "Official skills": labels change with the view; the best score is not always the object |
| A web keyboard teleop publishing `ee_twist_command` / `gripper_command` | The stock one is a pygame window |

## Not done, and things to know

| Item | Detail |
|---|---|
| xArm7 with three objects | Not reached. On the recommended layout it picks and bins the block only. It also picked the box at (0.36, 0) and (0.33, 0.12) (4 of 4 there), never the can (not recognised from straight above). A tilted scan pose found all three labels but its picks failed (`logs/pick_trial_xarm7_t3.log`) |
| One layout for the B601 and the OpenYAM | Not found with the stock grasp: the box needs different positions ("The bench") |
| Why the xArm7's grasp check drops objects at (0.30, 0.15) | Not isolated (unreachable for its single IK attempt, or a touch) |
| Rubber duck, bottle, mug | The duck is not picked by any arm with the stock grasp and is off the bench ("The bench"). The bottle was not tried in the second pass (too tall for the B601's pre-grasp). The mug is removed |
| Voxel map (`manipulation_mapping`) | Not in the spike's blueprint; DimOS's `xarm-grasp` has it |
| DimOS's own OpenYAM blueprints on main | Not run (they start the CAN connection module). Whether they hit the same planner failure on the real arm is not known |
| The other session's blueprint | The run that received the spike's `start()` / `stop()` RPCs ("RPC isolation") was left as it was. Whether its modules survived is not known |
| xArm6 | Not tried (DimOS has no simulated xArm6 scene) |
| Hand-eye calibration on the tag | Not run. The tag moved to (0.17, -0.21) with the bin |
| Desktop-pinned DimOS | Everything ran on main `6dfbb4f`. In the Desktop 0.2.268 checkout (`desktop-gateway-v8.4.7`) the same source files exist (operator hold, `set_estop`, collection, keyboard teleop, eef twist, B601 config, `scene_xml` / `robot_mjcf`): checked by file, not run |
| Agent chat, MCP server, cockpit, viser | Not in the spike's blueprint (skills were called over RPC) |
| First-pass questions on the new bench | Questions 3 to 5 (e-stop, recording, teleop) were not rerun. `logs/q*.log` and `images/q*` are from the first layout, except `q6_other_arms_openyam_fixed.log`, `q1_perception_block_upright.log`, `q2_pick_place_block_stock.log` and `images/q1_upright_*` (second pass, 4.5 cm block at (0.36, 0), duck and bottle still on the table) |
| First smoke run | Before the configurator was set to report only, DimOS ran `sudo prlimit` on its own process (per process, gone when it exited) and tried to write `/etc/security/limits.d/99-dimos-memlock.conf`, which failed because the folder does not exist. Nothing on the host changed |
| Files written outside this folder | First pass: DimOS run logs (git-ignored) in `seeed-arm-web/dimos/logs/`, left in place. Second pass: `render_bench.py` made three empty log files there before `DIMOS_RUN_LOG_DIR` was also set in `bench.py` and `run.sh`; those three were deleted again, nothing else was written there (512 files before and after). Any model weights DimOS fetched are in its usual caches |
| Local only (git-ignored) | `recordings/` (one 206 MB recording kept), `.cache/recorder`, `images/*_depth.npy`, `logs/dimos/`, `scene/bench.variant.*.xml`, pictures of the development runs (`images/tcp_*`, `images/pick_*` except the `final` runs, `images/perception_*` except `_final`) |
