# Stories status

Checked on the Legion in simulation (B601 + wrist camera on the bench, DimOS `desktop-gateway-v8.5.1`,
Desktop 0.2.279 on port 5575). A story is "pass" only if its check ran against the running simulation and passed.
Checks: `tests/stories/` (run: see `docs/build-notes.md`). Evidence files are under `docs/screens/` and `tests/out/`.

| Story | Status | Evidence | Notes |
|---|---|---|---|
| P1 | not built | | |
| P2 | not built | | |
| P3 | not built | | |
| P4 | pass | `test_slice1.py::test_P4_starting_a_project_shows_progress`, `::test_P4_a_failure_says_what_failed`, `screens/starting.png`, `screens/start-failed.png` | Steps come from the launch output of Desktop's Launcher |
| P5 | not built | | |
| H1 to H7 | not built | | |
| S1 | pass | `test_slice1.py::test_S1_band_says_simulation`, `screens/workbench.png` | REAL HARDWARE cannot be reached in this version |
| S2 | pass | `test_slice1.py::test_S2_new_project_starts_on_the_bench` | Objects read from the simulator and compared with the 3D view |
| S3 | not built | | Real hardware is out of scope |
| S4 | pass | `test_slice1.py::test_S4_estop_halts_and_latches`, `screens/estop.png` | Teleop and planner checked; the agent is checked with slice 3 |
| S5 | not built | | |
| V1 | pass (one camera) | `test_slice1.py::test_V1_camera_panel_shows_live_picture` | Three cameras: slice 4 |
| V2 | pass | `test_slice1.py::test_V2_3d_view_follows_the_arm`, `screens/view-3d.png` | |
| V3 | pass | `test_slice1.py::test_V3_panels_move_resize_minimise_maximise_close`, `screens/panels-moved.png` | |
| T1 | pass | `test_slice1.py::test_T1_keyboard_moves_all_six_axes`, `tests/out/T1_moves.json` | B601 leaves the axis by up to half the travel on "down" (DimOS's twist task, see build notes) |
| T2 | pass | `test_slice1.py::test_T2_gripper_keys_and_holding`, `screens/holding-block.png` | The block is lifted with the keyboard only |
| T3, T4, T5 | not built | | |
| E1 to E8 | not built | | |
| A2 to A5 | not built | | |
| K1 to K6 | not built | | Real hardware: not to be done |
| C1 to C3 | not built | | |
