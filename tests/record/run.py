#!/usr/bin/env python3
"""Run the story checks while recording the app, then write one video per story and results.json.

  <dimos venv>/bin/python tests/record/run.py [pytest -k expression]

Needs the app's Desktop running (desktop/run.sh start). Outputs go to the stories page's folder:
  ../stories/videos/<ID>.mp4 and ../stories/results.json (merged when only some checks are run).
The frames are kept in tests/out/record/ until the next run.
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
STORIES = REPO.parent / "stories"
FRAMES = REPO / "tests" / "out" / "record"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import screencast  # noqa: E402

#: story id -> (checks that must pass, arm, what the video shows when it passes, kind)
#: kind: "auto" (pass / fail by its checks), "qa" (built, the owner tests it by hand), "partly", "not built"
PLAN: dict[str, tuple[list[str], str, str, str]] = {
    "P1": (["test_P1_P3_P2_P5"], "B601", "A project is created from the form (name, task, arm, two cameras) and opens under its name.", "auto"),
    "P2": (["test_P1_P3_P2_P5"], "B601", "Open project lists the project with its arm, its cameras, when it was last used and how it last ran (its tasks and episodes are in the row's tooltip); opening it brings back its tasks and poses.", "auto"),
    "P3": (["test_P1_P3_P2_P5"], "B601", "Clicking the project name asks first; Stay keeps the project running, Leave stops it.", "auto"),
    "P4": (["test_P4_starting", "test_P4_a_failure", "test_P4_a_launch"], "B601, xArm7", "Every launch shows only the project being started: its name, arm and mode, the current step with the seconds, and the launch's own log, over the blurred workbench, with one Cancel; nothing that opens or creates a project can be reached meanwhile. Cancel stops the launch and returns to the projects. A project that cannot start says why, with the log and a way back.", "auto"),
    "P5": (["test_P1_P3_P2_P5"], "B601", "The key field is skipped at creation; the Agent panel then says a key is missing and offers the field (adding a key there is not clicked by the check).", "auto"),
    "P6": (["test_P6_detector"], "B601", "The New project form has a Detector field, in sight beside the API key, with DimOS's three detectors and DimOS's default chosen; a project is made with Moondream and runs Moondream on the bench's own list. Project settings shows the three detectors with what each is good for and what it costs, and changing back to OWLv2 restarts the project. DimOS's scan takes measurably longer with the one than with the other.", "auto"),
    "P7": (["test_P7_the_home_card"], "B601", "The home is one card: the mark and the name, then Start new project (the one primary button) and Open project (the list, scrolling inside the card) as two choices of equal standing; the New project form opens in the same card, whole. Arriving while a project runs shows it on the home with a five second countdown, Open now and Stay here; Stay here keeps the home and the run, doing nothing opens it. Minimised and maximised panels offer Restore. Close project in the top bar asks, stops the project and lands on the home with nothing running.", "auto"),
    "H1": (["test_H1_H3_H4"], "none", "The Seeed B601-DM and the OAK-D S2, both plugged in, carry the REAL tag; the other arms only SIM.", "auto"),
    "H2": (["test_H2_every_arm"], "B601, xArm7, OpenYAM", "Each of the three arms, in its own project with a RealSense D435i that is not plugged in, is teleoperated in simulation: left, right, up, down, then pitch, yaw and roll with Shift, measured from DimOS, while both cameras keep delivering pictures.", "auto"),
    "H3": (["test_H3_arm_cards"], "none", "Each arm card draws the arm's own model with joints and reach; the hovered card's model sways gently, the others stay still, and it returns to rest when the pointer leaves.", "auto"),
    "H4": (["test_H1_H3_H4"], "none", "Cameras are added one by one; one with a model draws it, one without shows as text only.", "auto"),
    "H5": (["test_H5_camera"], "B601", "A simulated camera that was never calibrated shows Pose from mount (simulation); the guided step moves the arm through views of the bench's tag, shows the camera pose and its error, and after Use this calibration the badge says Calibrated and the calibrated pose replaces the mount pose (wrist camera on the B601; within 1 mm of the simulator's truth).", "auto"),
    "H6": (["test_V1_H6_H7"], "B601", "The wrist camera's mount is changed (3 cm higher, 15 degrees more tilt); after the restart the camera, its frustum and its picture have moved.", "auto"),
    "H7": (["test_V1_H6_H7"], "B601", "A fixed camera is given six new mount values; after the restart it sits there and its picture changes.", "auto"),
    "S1": (["test_S1_band"], "B601", "The band says SIMULATION, and still names the mode beside E-STOP.", "auto"),
    "S2": (["test_S2_new_project"], "B601", "The project starts on the bench: arm on the table with a block, a box, a can and the bin (the duck and bottle were replaced by objects the official pick skill takes).", "auto"),
    "S3": (["test_S3_opening", "test_S3_real_variant", "test_a_real_launch"], "B601", "Opening a project whose arm is plugged in asks Simulation or Real hardware; real hardware shows what will happen on connect and needs a held button (a short press starts nothing, and the check never holds it to the end). Every launch runs in an overlay over the blurred workbench with the launch's own log, and the project list never comes back during a relaunch. The real variant (DimOS's stock connection in place of the simulator) is shown on DimOS's mock connection: band REAL, the arm from joint states on a plain floor, jog, E-STOP, gripper, Plan and Execute, Home, an episode tagged with where it was recorded. On the real arm the owner ran connect, E-STOP, jog and the Planner himself on 2026-11-19; the camera, the recorder and the agent on the real arm are prepared and not yet tried there.", "partly"),
    "S7": (["test_S7_camera_only"], "B601 (drawn) + the real OAK-D-S2", "Opening a project whose camera is plugged in offers Camera only beside Simulation and Real hardware. It starts at once, with no held confirmation: the real OAK's picture in the camera panel, the band CAMERA ONLY, the arm drawn on DimOS's mock connection (no process of the run has a serial port open). The keys move only the drawn arm and the frustum follows it, an episode is recorded with the real pictures and tagged mock, the agent says what the camera sees from the project's list, and a mount change restarts in the same mode.", "auto"),
    "R1": (["test_R1_the_real"], "the real OAK-D-S2 on the desk, no arm (Camera only, DimOS's mock connection)", "The real camera's picture is in the camera panel at the OAK's own size and keeps coming; the camera is drawn on the drawn arm and follows a jog of it (no real arm exists in this mode, and no process of the run holds a serial port); the mount editor turns the drawn camera by the 10 degrees asked. Not checked by the check: that the picture is upright (a person looks at it).", "auto"),
    "R2": (["test_R2_the_list"], "the real OAK-D-S2 on the desk, no arm (Camera only, DimOS's mock connection)", "On a real bench the list starts empty and asks. Power bank, red box and banana are typed into the one field: each is tried at once, then kept. Each row tried in place says on the row what came of it: the power bank and the red box found, the banana not found; the picture shows where. Verified on the owner's desk on the day of the run; another desk was not tried.", "auto"),
    "R3": (["test_R3_the_free"], "the real OAK-D-S2 on the desk, no arm (Camera only, DimOS's mock connection)", "Describe says in free words what the real camera shows, under the name of the model that wrote it, and offers the things it names as words: one press adds one to the list.", "auto"),
    "R4": (["test_R4_what_do_you_see"], "the real OAK-D-S2 on the desk, no arm (Camera only, DimOS's mock connection)", "What do you see? in the chat, on the real camera: two answers, the description under the model that wrote it and the detection under the perception module with its models (the names the tools report); the detection names the power bank and the red box; under the answer, how long the turn took and the tokens.", "auto"),
    "R5": (["test_R5_a_try"], "the real OAK-D-S2 on the desk, no arm (Camera only, DimOS's mock connection)", "One try with another detector (OWLv2 instead of the project's Moondream), chosen in Details for the next tries only: the try says who answered and shows scores; the project's setting and the detector it runs stay as they were.", "auto"),
    "R6": (["test_R6_an_episode"], "the real OAK-D-S2 on the desk, no arm (Camera only, DimOS's mock connection)", "An episode is recorded with the real camera's pictures (colour and depth) and the drawn arm's joints, saved, tagged as recorded without an arm, and replayed: the recorded pictures play back in the camera panel.", "auto"),
    "R7": (["test_R7_the_line"], "the real OAK-D-S2 on the desk, no arm (Camera only, DimOS's mock connection)", "The line under the chat, during a question on the real camera: it names the tool that runs, the clock of the turn counts, and afterwards it shows the turn's time and the token counts the model's provider reported (no money).", "auto"),
    "S4": (["test_S4_estop"], "B601", "E-STOP during a jog: the arm holds, keys and the planner do nothing, and it stays on until Clear E-STOP.", "auto"),
    "S5": (["test_S5_same_bench_other_arm[b601]", "test_S5_same_bench_other_arm[xarm7]", "test_S5_same_bench_other_arm[openyam]"], "B601, xArm7, OpenYAM", "The three arms one after the other on the same bench: jog, gripper, E-STOP, Home through the planner, an episode (the OpenYAM has the objects 3 cm nearer the centre line).", "auto"),
    "S6": (["test_S6_without_a_gpu"], "B601", "The project run as on a server without a GPU (5 camera pictures a second, each taking 120 ms as software drawing does, no shadows): simulated time still follows the clock because the physics steps a picture held up are made up, the band says camera pictures are slower when the server reports no GPU, and the keyboard jog and the 3D view work at that picture rate. Shown on this machine, which has a GPU: the mode is switched on for the run.", "auto"),
    "V1": (["test_V1_camera_panel", "test_V1_H6_H7"], "B601", "One camera panel with a live picture, then a project with three cameras and three live panels.", "auto"),
    "V2": (["test_V2_3d_view"], "B601", "The 3D view orbits and zooms, and the drawn arm follows the joint state while it is jogged.", "auto"),
    "V3": (["test_V3_panels"], "B601", "Panels are minimised, maximised, closed and brought back, resized by a splitter and dragged onto another panel.", "auto"),
    "V4": (["test_V4_planner"], "B601", "The Planner obstacles switch draws the planning world's obstacles as amber outlines with ids, exactly where DimOS's planner has them; after a scan they appear once DimOS's refresh_obstacles is asked (the Add scanned button), and a block moved without a new scan leaves its obstacle behind.", "auto"),
    "V5": (["test_V5_grasp"], "B601", "The grasp provider's ranked proposals are drawn on the block before the arm moves, on demand from the Grasps menu and when a pick starts, the best one marked; count and poses match what the provider returned and they clear afterwards.", "auto"),
    "T1": (["test_T1_keyboard"], "B601", "W A S D Q E move the hand along the three axes; with Shift the same keys turn it.", "auto"),
    "T2": (["test_T2_gripper"], "B601", "[ and ] open and close the gripper; closed on the block, it lifts the block.", "auto"),
    "T3": (["test_T3_plan", "test_T3_rings", "test_T3_every_small_drag"], "B601, xArm7, OpenYAM", "The target is dragged with the arrows and turned with the rings of the handle: each arrow points along the plus direction of the axis of its colour (x red, y green, z blue) and moves the target that way by the distance the pointer went, each ring turns it about its axis the way the pointer goes round it and by that arc, read from the pose DimOS's planner was sent, on all three arms. The ghost arm shows feasible and infeasible; Plan, Preview, Execute, Cancel and Clear plan run on DimOS's planner, and the hand ends turned as the target was. From each arm's start pose and from Home, a small drag of the target in each of the six directions (real mouse drags on the arrows) and a small turn about each axis is feasible; a target the arm cannot reach says why in words, naming the joint that is at the end of its range.", "auto"),
    "T4": (["test_T4_headset_page", "test_T4_controller"], "B601", "Built; with controller data sent the way the headset page sends it, the arm follows with the grip held, the trigger works the gripper and B / Y start, stop and discard an episode. Not yet tried with a real headset.", "qa"),
    "T5": (["test_T5_save_a_pose"], "B601", "A pose is saved, the arm is moved away, Go brings it back; Home is in the list.", "auto"),
    "T6": (["test_T6_a_key_pressed"], "B601", "A teleop key pressed while the arm is someone else's turns amber instead of the active colour and sends nothing, and a strip at the top of the 3D view says who has the arm, why, and the one thing that can be done: the planner while a plan is executed (Cancel plan, which stops it), Home while it runs (Cancel), E-STOP (Clear E-STOP), a replay (Back to live), another browser page that is jogging, the agent while it works and while one of its tools moves the arm (Cancel the movement). Who has it is read from DimOS's own state: the control coordinator's active tasks and e-stop latch, and the agent's running tool. With the arm free the key takes the active colour, twists are sent and the arm moves; the strip is gone. The headset's hold is not produced by the check (it needs a headset session).", "auto"),
    "E1": (["test_E1_record"], "B601", "Record episode turns the whole app to RECORDING with Finish and Discard in reach; Discard drops it.", "auto"),
    "E2": (["test_E2_finish"], "B601", "Finish opens the dialog with the name, a note, duration, size and the streams recorded.", "auto"),
    "E3": (["test_E3_episodes"], "B601", "A second task gets its own episodes; This task and All tasks list them separately and together.", "auto"),
    "E4": (["test_E4_saved"], "B601", "An episode is saved as a DimOS recording file that Desktop's recordings API, DimOS's store and its imitation tools open (the checks run outside the page).", "auto"),
    "E5": (["test_E5_recordings_list"], "B601", "Rows show preview, name, time, duration, size, streams, warnings and note, and sort by date, size, duration and name.", "auto"),
    "E6": (["test_E6_replay"], "B601", "Playing an episode shows the REPLAY band and a timeline; keys do nothing until Back to live.", "auto"),
    "E7": (["test_E7_recording_saves_all"], "B601", "An episode recorded without choosing anything holds the camera streams, joint states, commands and transforms.", "auto"),
    "E8": (["test_E8_export"], "B601", "Export to LeRobot shows episodes, duration and size, takes a name and writes a dataset that LeRobot loads.", "auto"),
    "A2": (["test_A2_what_do_you_see"], "B601", "Asked what it sees, the agent looks from where the camera is and lists what is on the bench; the question moves nothing (no tool that moves is called and the joint command stream stays where it was: it used to send the arm home first). With the can taken off the table the answer no longer has it.", "auto"),
    "A3": (["test_A3_pick_and_place"], "B601", "\"Pick up the block\", then \"Put it in the bin\": the block ends in the bin.", "auto"),
    "A4": (["test_A4_stock_skills"], "B601", "The calls shown in the chat are DimOS's own skills (scan_objects, pick_object, place_at and the others).", "auto"),
    "A5": (["test_A5_every_skill"], "B601", "The agent runs all 17 skills once with a visible answer; query, look_out_for and stop_looking_out come with the project's watch setting and, because the lookout model does not fit beside the pick detector on this 8 GB GPU, are run in a second run of the project without the pick skills.", "auto"),
    "A6": (["test_A6_pasting"], "B601", "In a project made without a key, a key OpenAI does not accept is refused at once; the real key (from the keyring, typed into the form) restarts the project by itself, the chat appears without a reload and What do you see gets an answer from a scan.", "auto"),
    "A7": (["test_A7_uncalibrated"], "B601", "In a project that may not use the mount pose (the setting switched off, as on real hardware) and was never calibrated, the agent still says what is in the camera picture (DimOS's scene registration and its detect skill, in the camera's own frame), the panel says it sees the picture but not where things are and offers Calibrate, the suggestions that need a place are off, asked to pick or for a position it says to calibrate the camera first and the arm stays, and after calibrating the panel is back to normal without a reload.", "auto"),
    "A8": (["test_A8_a_new"], "B601, xArm7, OpenYAM", "A brand-new simulated project on each of the three arms, never calibrated: the badge says Pose from mount (simulation), nothing is switched off, What do you see is answered from a scan, and calibration is still offered.", "auto"),
    "A9": (["test_A9_the_agent"], "B601", "In a project whose list of things to look for has no can, What do you see is scanned with the project's list; asked whether there is a red can, the agent scans with the list plus that word and finds the can. The project's list stays as it was.", "auto"),
    "A10": (["test_A10_camera_only", "test_A10_simulation"], "B601 (simulated), and the real OAK-D-S2 in Camera only", "What do you see? asked in the chat is answered every time, three times in a row and once while the Perception panel tries a word at the same moment, in Camera only on the real camera and on the simulated bench: two parts, each under who answered it (the model that described the picture; the perception module and its models), the names being the ones the tools report. The line under the chat says what the agent is doing while it works and then the turn's time and the provider's token counts. The question never moves the arm: through every such turn no tool that moves is called and no joint is commanded anywhere. With the arm turned so that the camera looks away from the bench, the answer says that it sees nothing from the list, with what the picture does show; the arm stays where it is and no move is offered.", "auto"),
    "A11": (["test_A11_the_agent_goes"], "B601, xArm7, OpenYAM", "The agent knows the poses saved in the project. A pose saved in the Poses panel after the project started is known to it at once; asked in words to go there, it lists the saved poses, goes by DimOS's plan (with collisions, the gripper as it is, stopped by E-STOP like any plan) and ends within 1 degree of every saved joint value; while it moves the chat says where it is going and the arm is the agent's. Asked to remember where the arm is, it saves a pose that is in the Poses panel at once; a name that is taken is refused, in the chat and in the panel. On B601, xArm7 and OpenYAM, in simulation.", "auto"),
    "L1": (["test_L1_the_list"], "B601", "The Perception panel lists the things the project looks for, one row each: in simulation they are the things on the bench, asked of the run. A new word typed into the one field is tried at once and kept with Add to list; a thing is taken out and put back; the order is changed with the keyboard. Nothing restarts, the list is the project's data, and the agent knows the new list with the next message.", "auto"),
    "L2": (["test_L2_each_thing"], "B601", "Try all tries every row in place with the project's own detector on the project's own models (no second copy): each row says found, with its score, the picture shows what was taken for what, and every found thing has a place on the bench near where the thing is. A thing that is not there says nothing found and does not join the list. Another detector can be chosen for the next tries only (Details); the project keeps its own.", "auto"),
    "L3": (["test_L3_what_the_camera_shows"], "B601", "Describe gives the camera's picture in free words under the name of the model that wrote them, with the things it names offered for the list; the list tried stands under the perception module and the models it ran. The two names come from the run and differ.", "auto"),
    "C1": (["test_C1_sign_in"], "none", "The panel shows who is signed in (real, on this machine) and, with the account answer replaced in the page, the signed-out state and the one-time code to enter; a real sign-in with a code was not done because it would drop the owner's login.", "partly"),
    "C2": (["test_C2_upload"], "none", "One real upload was made on 2026-11-18 through Save and upload (a 2 second, 86.7 MB episode of the project Cloud check: uploading 0, 79, 100 percent, then in cloud, still so after a reload; the cloud lists it as a complete recording); the video shows the states with the account and the uploads replaced in the page: off with the reason when signed out, progress, a failed upload with its reason in the list and the retry, and the request checked without sending.", "auto"),
    "C3": (["test_C3_view"], "none", "An episode that is in the cloud shows, where its Upload button was, a plain grey arrow, and the arrow is a link: it opens that recording in the Dimensional console in a new tab (console/data?open=<the id the cloud gave the upload>, the address DimOS's own command prints after an upload). View in Dimensional Cloud in the row's menu opens the same. What the cloud answered is kept with the episode, so the link survives a reload and a rename. Where no address for the one recording can be built, the arrow opens the account's data page and its tooltip says so. Checked on the episode that really is in the cloud (Bench xArm7) and with the cloud's answers put into the page; the console's page itself is not opened by the check.", "auto"),
}
for _k in range(1, 7):
    PLAN[f"K{_k}"] = ([], "none", "Calibration on real hardware is not built (simulation only).", "not built")


def outcomes(log: str) -> dict[str, str]:
    """pytest -rA lines: node name -> PASSED / FAILED / ERROR / SKIPPED."""
    out = {}
    for verdict, node in re.findall(r"^(PASSED|FAILED|ERROR|SKIPPED) \S+::(\S+)", log, re.M):
        out[node] = verdict
    return out


def main() -> int:
    expression = sys.argv[1] if len(sys.argv) > 1 else ""
    if expression == "--encode":   # encode again from the frames and the log of the last full run
        log = (REPO / "tests" / "out" / "all.log").read_text()
        return report(log)
    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir(parents=True)
    command = [sys.executable, "-m", "pytest", str(REPO / "tests" / "stories"), "-q", "-p", "no:cacheprovider", "-rA"]
    if expression:
        command += ["-k", expression]
    log_file = REPO / "tests" / "out" / ("record.log" if expression else "all.log")
    with log_file.open("w") as handle:
        subprocess.run(command, cwd=REPO, env={**os.environ, "TULIP_RECORD": str(FRAMES)}, stdout=handle, stderr=subprocess.STDOUT)
    return report(log_file.read_text())


def reason(log: str, check: str) -> str:
    """The whole error of a failed check, as a sentence (pytest's summary line cuts it short)."""
    section = re.search(rf"^_+ {re.escape(check)} _+$(.*?)(?=^_+ \S+ _+$|^=+ )", log, re.M | re.S)
    errors = re.findall(r"^E\s+(.+)$", section.group(1), re.M) if section else []
    text = next((e for e in errors if re.match(r"\w*(Error|Exception)\b", e)), errors[0] if errors else "the check stopped without a message")
    text = re.sub(r"^AssertionError: ", "", text).strip()
    text = re.sub(r"^TimeoutError: ", "it waited too long: ", text)
    return text[:1].lower() + text[1:].rstrip(".") + "."


def report(log: str) -> int:
    ran = outcomes(log)
    print(log.strip().splitlines()[-1])
    videos = screencast.encode(FRAMES, STORIES / "videos")
    results_file = STORIES / "results.json"
    results = json.loads(results_file.read_text()) if results_file.exists() else {}
    today = datetime.date.today().isoformat()
    for ident, (checks, arm, shows, kind) in PLAN.items():
        mine = {name: verdict for name, verdict in ran.items() if any(name.startswith(check) for check in checks)}
        if checks and not mine:
            if ident not in results:
                results[ident] = {"status": "fail", "note": "Its check has not been run.", "video": None, "seconds": None, "arm": arm, "date": today}
            continue   # not part of this run: keep what is there
        video = videos.get(ident)
        entry = {"status": kind, "note": shows, "video": f"videos/{ident}.mp4" if video else None, "seconds": video["seconds"] if video else None, "arm": arm, "date": today}
        if kind == "not built":
            entry["video"] = entry["seconds"] = None
        else:
            failed = sorted(name for name, verdict in mine.items() if verdict != "PASSED")
            complete = all(any(name.startswith(check) for name in mine) for check in checks)
            if failed or not complete:
                entry["status"] = "fail" if kind == "auto" else kind
                entry["note"] = "Its check failed: " + (reason(log, failed[0]) if failed else "not every check of this story ran.") + " The video shows what happened."
            elif kind == "auto":
                entry["status"] = "pass" if video else "fail"
                if not video:
                    entry["note"] = "Its check passed but no video was recorded."
        results[ident] = entry
    results_file.write_text(json.dumps(results, indent=1) + "\n")
    total = sum(v["bytes"] for v in videos.values())
    for ident, video in sorted(videos.items()):
        print(f"{ident}: {video['seconds']} s, {video['bytes'] / 1e6:.2f} MB (crf {video['crf']})")
    print(f"{len(videos)} videos, {total / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
