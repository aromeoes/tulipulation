# Running a project on the real arm

Status on 2026-11-19: first step. A Seeed B601-DM project can be run on the real arm from the page: keyboard jog,
gripper keys, E-STOP, Home, the Planner, the 3D view from the real joint states. Not yet in the real variant: the
camera, recording, the agent's pick skills, the headset. Everything below about what the arm does is read from
DimOS's stock driver in the app's checkout (tag `desktop-gateway-v8.5.1`); the real variant was run only on DimOS's
mock connection. **The real bus has not been opened by the app's author: the first connection is the owner's.**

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
| Joint velocity limits (planner and jog) | joints 1 to 3: 0.2 rad/s; joints 4 to 6: 0.8 rad/s | `B601_DM_VELOCITY_LIMITS` |
| Joint acceleration limit | 0.5 rad/s2 | `B601_DM_ACCELERATION_LIMIT` |
| Gripper | current 0.15, calibrated at enable over a 7 rad travel | `GRIPPER_CURRENT`, `GRIPPER_CALIBRATION_TRAVEL_RAD` |
| Deadman of the connection | 0.1 s without a command: hold | `DamiaoConnectionConfig.deadman_timeout_s` |
| Keyboard jog speed | 0.05 m/s and 0.5 rad/s while a key is held: the defaults of DimOS's KeyboardTeleopModule. The simulated B601 bench uses 0.025 m/s and 0.3 rad/s; on the real arm the app uses DimOS's | `dimos/teleop/keyboard/keyboard_teleop_module.py` |

With joints 1 to 3 limited to 0.2 rad/s the hand cannot always reach 0.05 m/s: on the mock connection a 2 s hold of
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

## Checklist for the first session (the owner, at the arm)

1. Before powering: the arm folded at rest on the table, nothing in reach of it (50 cm around the base), the USB
   bridge plugged in, a hand free for the 24 V switch.
2. Switch the 24 V on. Nothing should move.
3. In the page: open the B601 project in simulation as usual, then "Run on real hardware…", read the text, press
   and hold. Watch the launch log. Expected: the jaws open and close once (calibration), then the band turns to
   REAL and the 3D view shows the arm folded, as it lies.
   If the launch fails: nothing was enabled or the driver switched everything off again; the reason is in the log.
4. First check, arm still resting: press E-STOP, then Clear. Nothing should move either time.
5. First jog: one short tap of Q (up). The hand should rise a few millimetres and hold. Then W, A, S, D, E, short taps.
   If a direction is wrong or the motion is rough: E-STOP (it holds), then lower the arm by hand to rest while
   someone switches the 24 V off, or support it and leave the project.
6. Gripper: `[` and `]`.
7. E-STOP while holding a key: the arm must stop and hold. Clear, jog again.
8. Planner tab: move the target a few centimetres, Plan, Preview (only the ghost moves), then Execute.
9. Before stopping: press Home (the gripper opens, the arm folds), wait until it rests, then "Back to simulation"
   or leave. The motors go off at that moment.
10. If anything is wrong at any time: the 24 V switch. Support the arm first if you can: it will fall.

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
