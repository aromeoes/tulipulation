# Perception report, 2026-11-18

Simulated bench (MuJoCo), wrist camera 640 x 480, the three arms. Every number below is **measured** with `tests/manual/perception_bench.py` (raw results in `tests/out/perception_*.json`, not in git) unless a line says *read in the code* or *not measured*. Position error is across the table (x, y) between the centre DimOS gives a detected object and the simulator's object. A pick counts when the simulator shows the object lifted 3 cm.

## Summary

| Question | Answer |
|---|---|
| Can a simulated project see without calibration? | Yes. Camera pose from the mount numbers and from the guided calibration give the same detections, the same position error (5 to 12 mm, both) and the same pick success on all three arms. Built behind the project setting `trust_mount` (badge "Pose from mount (simulation)"); the default is unchanged |
| How good is the current pair (owlv2 + yolo)? | The block, the box and the bin: 20 of 20 scans on every arm from the scan pose. The red can: never seen from the xArm7 (it is called "cube"). 1 to 5 false detections per scan, always "black box" (the calibration tag's plate, the arm itself) or the can as "cube". 0.8 s a scan, 3.1 GB of GPU |
| Is there a better detector in this DimOS? | Yes, measured: `moondream`. All four things in 20 of 20 scans on all three arms, zero false detections, also from two other arm poses (one miss: the bin from the B601's start pose). 2.1 s a scan, 5.2 GB of GPU (fits beside the pick skills on 8 GB; not together with the lookout skill, which loads the same model a second time) |
| Recommendation | Make `moondream` the default detector and keep owlv2 selectable per project; let simulated projects see from the mount pose. Both are one setting each today (`perception.detector`, `trust_mount`); neither default was changed |
| Fixed on the way | A whole-picture false "cube" (2.7 m wide) that made the agent ask "which id?" and never pick: filtered with DimOS's own `max_distance` (0.8 m). The block's prompt is now "blue cube": the bare "cube" also named the red can from above |

## P1. Mount pose versus calibration (owlv2 + yolo, scan pose, 20 scans, 5 picks per object)

| Arm | Camera pose | Seen: block / box / can / bin | Position error mm (median): block / box / can | Picks lifted: block / box / can | Total |
|---|---|---|---|---|---|
| B601 | mount numbers | 20/20 / 20/20 / 20/20 / 20/20 | 8.9 / 8.7 / 5.2 | 4/5 / 2/5 / 4/5 | 10/15 |
| B601 | calibrated (calibration error 1.57 mm) | 20/20 / 20/20 / 20/20 / 20/20 | 9.6 / 8.2 / 6.0 | 4/5 / 4/5 / 3/5 | 11/15 |
| xArm7 | mount numbers | 20/20 / 20/20 / 0/20 / 20/20 | 6.0 / 4.5 / none | 5/5 / 0/5 / 0/5 | 5/15 |
| xArm7 | calibrated (calibration error 2.85 mm) | 20/20 / 20/20 / 0/20 / 20/20 | 7.2 / 5.7 / none | 5/5 / 0/5 / 0/5 | 5/15 |
| OpenYAM | mount numbers | 20/20 / 20/20 / 20/20 / 20/20 | 7.5 / 12.0 / 5.6 | 5/5 / 3/5 / 5/5 | 13/15 |
| OpenYAM | calibrated (calibration error 1.99 mm) | 20/20 / 20/20 / 20/20 / 20/20 | 8.3 / 12.3 / 5.9 | 5/5 / 3/5 / 3/5 | 11/15 |

Why picks fail (the messages DimOS's pick returned), the same with both poses:

| Arm | Failure | Cause |
|---|---|---|
| B601 | "The planner found no path to any of the 1 grasp candidate(s) ... IK failed: JOINT_LIMITS" or "NO_SOLUTION" | DimOS's inverse kinematics for this arm is local; about 1 try in 4. Not a perception fault |
| xArm7 | Box and can: "Generated 0 grasp candidates ... The contact check dropped 1 grasp(s) the arm cannot reach" | The stock grasp provider proposes one grasp and the contact check rejects it for the wider objects. Not a perception fault. With owlv2 the can is also never detected |
| OpenYAM | "not detected" in some tries | A scan straight after the bench was reset and the arm sent home sometimes misses an object (owlv2); with moondream 15 of 15 |
| all | "Pick complete" with nothing lifted | 0 of 135 picks in these runs (90 with owlv2, 45 with moondream) |

The centre DimOS reports for an object is the middle of the points the camera saw, 15 to 37 mm above the table, not the object's base: expected.

## P2. How good is it (owlv2 at 0.07, yolo segmentation), by arm pose

| Arm | Pose | owlv2: seen block / box / can / bin | owlv2: false per scan (what) | moondream: seen | moondream: false per scan |
|---|---|---|---|---|---|
| B601 | scan pose (home) | 20/20 / 20/20 / 20/20 / 20/20 | 1.0 (black box (the tag plate)) | 20/20 / 20/20 / 20/20 / 20/20 | 0.0 (none) |
| B601 | start pose | 18/20 / 0/20 / 20/20 / 20/20 | 3.5 (black box, black box (the tag plate)) | 20/20 / 20/20 / 20/20 / 0/20 | 1.0 (black box (the tag plate)) |
| B601 | scan pose turned 0.25 rad | 20/20 / 20/20 / 20/20 / 20/20 | 1.0 (cube) | 20/20 / 20/20 / 20/20 / 20/20 | 0.0 (none) |
| xArm7 | scan pose (home) | 20/20 / 20/20 / 0/20 / 20/20 | 4.0 (black box, black box (the tag plate), cube) | 20/20 / 20/20 / 20/20 / 20/20 | 0.0 (none) |
| xArm7 | start pose | 20/20 / 20/20 / 0/20 / 20/20 | 4.2 (black box, black box (the tag plate), cube) | 20/20 / 20/20 / 20/20 / 20/20 | 0.0 (none) |
| xArm7 | scan pose turned 0.25 rad | 20/20 / 20/20 / 0/20 / 20/20 | 5.0 (black box, black box (the tag plate), cube) | 20/20 / 20/20 / 20/20 / 20/20 | 0.0 (none) |
| OpenYAM | scan pose (home) | not measured | not measured | not measured | not measured |
| OpenYAM | start pose | not measured | not measured | not measured | not measured |
| OpenYAM | scan pose turned 0.25 rad | not measured | not measured | not measured | not measured |

The OpenYAM's other poses were not measured (the script sent seven joint values to a six joint arm and stopped; the scan pose numbers above stand). The owlv2 pose runs used the old prompt "cube".

| Other questions | Answer |
|---|---|
| Scan time | owlv2 0.7 to 0.8 s, moondream 2.1 s, yoloe 0.1 s (median of 20) |
| GPU memory with the project running | owlv2 + yolo 3.1 GB, moondream + yolo 5.2 GB, yoloe 1.0 GB (of 8 GB) |
| Which objects are confused | owlv2: the red can is called "cube" from the xArm7 (20 of 20); the tag plate and parts of the arm are called "black box"; before the filter, the whole picture was a "cube" on the B601 and xArm7 |
| Does pick_object take the wrong object? | Not in these runs: the detection nearest the asked object was always within 6 cm of it. The agent used to meet two "cubes"; it now gets positions (`object_positions`) and chose the right one in the walk on the xArm7 |
| Wrist picture orientation | *Not measured again.* The pictures are as in the earlier runs (B601 upright after the spike's fix) |
| Detection boxes on the camera panel | The app draws none: the overlay toggle is hidden (never built). Planner obstacles and grasp proposals are drawn in the 3D view (V4, V5) |

## P3. Detector and segmentation choices in this DimOS (`ObjectSceneRegistrationModule`)

| Choice | Model (*read in the code*) | Weights on disk | Measured here (scan pose, 20 scans per arm) | Fits beside the pick skills on 8 GB |
|---|---|---|---|---|
| detector `owlv2` (the app's default) | google/owlv2-base-patch16-ensemble | 0.6 GB | B601: seen 20/20/20/20 of 20, 1.0 false, 0.79 s, 3.2 GB; xArm7: seen 20/20/0/20 of 20, 3.0 false, 0.7 s, 3.1 GB; OpenYAM: seen 20/20/20/20 of 20, 3.0 false, 0.78 s, 3.1 GB | yes |
| detector `moondream` | vikhyatk/moondream2, asked once per prompt | 3.6 GB | B601: seen 20/20/20/20 of 20, 0.0 false, 2.09 s, 5.2 GB; xArm7: seen 20/20/20/20 of 20, 0.0 false, 2.08 s, 5.2 GB; OpenYAM: seen 20/20/20/20 of 20, 0.0 false, 2.08 s, 5.2 GB | yes (5.2 GB); not with the lookout skill running too |
| detector `yoloe` (DimOS's default), prompt mode, confidence 0.25 | yoloe-11l-seg.pt | 0.07 GB | B601: seen 20/0/0/0 of 20, 0.0 false, 0.08 s, 1.1 GB; xArm7: seen 0/0/0/0 of 20, 0.0 false, 0.07 s, 1.0 GB; OpenYAM: seen 20/0/0/0 of 20, 1.0 false, 0.1 s, 1.0 GB | yes |
| segmentation `yolo` (default) | yoloe-11s-seg.pt, box prompted | 0.03 GB | used in every row above | yes |
| segmentation `edgetam` with owlv2 | edgetam.pt | downloaded by DimOS on first use | B601: seen 20/20/20/20 of 20, 2.0 false, 0.79 s, 3.2 GB; xArm7: seen 20/20/0/20 of 20, 4.0 false, 0.72 s, 3.1 GB; OpenYAM: seen 20/20/20/20 of 20, 3.0 false, 0.78 s, 3.1 GB | yes |
| `query` (TemporalMemory) | OpenAI gpt-4o-mini on the picture | none | Answers "what objects are on the table" in words ("a blue square and a red cylinder"), no positions, no ids: not usable for picking. Costs per call | no GPU |
| `look_out_for` (PerceiveLoopSkill) | moondream2 | 3.6 GB | Reported the red can within 2 s (A5). 4.5 GB by itself | not together with owlv2 + yolo (out of memory, measured); not measured together with the moondream detector |

Licences are not stated in DimOS's code for any of these. *Not checked today:* from the models' own pages as I remember them, OWLv2 and moondream2 are Apache 2.0 and YOLOE (Ultralytics) is AGPL-3.0; confirm before shipping.

Picks with the moondream detector (mount pose, 5 per object):

| Arm | block | box | can | Total | owlv2 total (mount / calibrated) |
|---|---|---|---|---|---|
| B601 | 3/5 | 2/5 | 3/5 | 8/15 | 10/15, 11/15 |
| xArm7 | 5/5 | 0/5 | 0/5 | 5/15 | 5/15, 5/15 |
| OpenYAM | 5/5 | 5/5 | 5/5 | 15/15 | 13/15, 11/15 |

**Recommendation.** Change the default detector to `moondream` and offer the choice per project, in the project's settings, worded as a trade: "Careful (finds more, 2 s a look, needs 5 GB of GPU memory)" for moondream and "Fast (under 1 s, 3 GB, misses some things)" for owlv2. A user gains: on the xArm7 the can is found at all; on every arm the agent stops reporting things that are not there. Keep yolo for segmentation. Do not offer yoloe: it missed almost everything here. Cost of the change: a 3.6 GB download on a machine that does not have the weights, 1.3 s more per scan, and the lookout skill would need the detector's model shared instead of loaded twice.

## P4. The prompts

| Question | Finding |
|---|---|
| What do the stock skills accept? | *Read in the code and used:* `scan_objects(prompts: list[str])` and `detect(prompts)` take any words; nothing is fixed in DimOS. The fixed list is in this app's agent prompt |
| What happens today with an object that is not in the list? | *Measured, three arms:* "Pick up the screwdriver": the agent scanned with the fixed list and answered that it sees no screwdriver. It never scanned for the word. Changed today: asked for an unlisted thing, the agent scans with the list plus that word (*not yet run*) |
| How should a user say what to look for? | Three sources, in this order of trust: (1) a list of things per project ("What is on the bench"), edited in the project's settings, which feeds the agent's prompt and the suggestion chips; (2) the task's text, offered as a starting list when the project is made; (3) the agent adding the noun from the user's sentence for one scan. Wording matters and should be tried per object: "cube" also caught the red can, "blue cube" did not |
| Not built | The per-project list and its settings field. The bench's four prompts are still in code (`bench.CATALOG`, the agent prompt) |

## What was changed in the app because of these measurements

| Change | Where |
|---|---|
| `max_distance` 0.8 m on the scene registration (DimOS's own filter) | `src/tulipulation/generator.py` |
| Block prompt "blue cube" | `src/tulipulation/bench.py`, `prompts.py` |
| Per-project settings, both off or default unless set: `trust_mount`, `perception.detector`, `perception.segmenter`, `perception.detector_confidence`, `perception.prompt_mode`, `perception.max_distance` | project file through `PUT api/projects/<id>`; read in `generator.py` |
| Read-only skill `object_positions` for the agent | `src/tulipulation/scene_facts.py` |

## Addendum, 2026-11-19: the B601's wrist camera as on the real bench

The simulated B601's wrist camera was a quarter turn about its view direction off the real one. It is now mounted as
on the real bench (above the gripper, lens row across the hand, fingers at the bottom of the picture) and the home
pose changed with it. The numbers above for the B601 were measured with the old mount. With the new one, owlv2 at
0.07, scan from the home pose (`tests/manual/software_mode.py`, `tests/manual/pick_hold.py`, 2026-11-19):

| | Old mount (above) | New mount |
|---|---|---|
| The block, the box, the can, the bin | found | found in every scan made (about 20), within 1 cm of the simulator's truth |
| Detections that are not things on the table, per scan | 1.0 ("black box": the tag's plate, a part of the arm) | 4: the table as a whole as "blue cube" (85 cm wide, centred 46 cm from the base, so DimOS's distance filter at 0.8 m lets it through), the gripper with the bin as "black box" (39 cm), the tag as "black box" (flat), a part of the arm as "black box" (31 cm up) |
| Picks of the block by RPC, models on the GPU | 5 of 5 (mount pose) | 4 of 4, then 9 of 10 in the placing runs (one "no path": inverse kinematics) |
| Place in the bin by RPC | not measured apart | z = 0.08 always refused (joint limits), z = 0.07 accepted, block in the bin 5 of 5 |

DimOS's scene registration has no filter by size, so the extra detections reach the agent. They are set apart in
what the agent is told (`scene_facts.py`: larger than 30 cm, flat, or centred more than 15 cm above the table), from
the objects' own measurements. The moondream detector returned none of them in the one project it was run in today
(3 of 3 things asked for, nothing else).

Detector default, for the record: the scene module's own default is `yoloe`; DimOS's grasp blueprint sets `owlv2`
at 0.07 with `yolo` masks when simulated and `moondream` with `edgetam` on real hardware; DimOS's xArm simulation
and teleop blueprints set `moondream` with `edgetam`. The app's default is the simulated grasp blueprint's.
