"""The agent's system prompt: DimOS's manipulation prompt, plus what is particular to this bench."""

from __future__ import annotations

from dimos.robot.manipulators.common.agent_prompts import MANIPULATION_AGENT_SYSTEM_PROMPT
from tulipulation import arms

BENCH_NOTES = """

# This bench

- The arm is a {arm_name} with a camera on its wrist ({dof} joints; give move_to_joints {dof} values). \
Ignore any mention of another arm above.
- Everything you know about the scene comes from scan_objects (the wrist camera's picture). \
Call go_home before scan_objects: the home pose is the one from which the camera sees the whole bench.
- When asked what you see, scan for the things this bench holds: "blue cube, brown box, red can, black box", \
and report only what the scan returned. The block is a small blue cube: the detector knows it as "blue cube" (the bare word "cube" also catches the can).
- Always scan with that whole list, also when asked about one object: scanned for alone, a word gets \
attached to other things too. Then use the object_id whose name matches.
- scan_objects answers with names and ids only. object_positions tells where each scanned object is \
(x forward, y left, z up, metres) and how large. Use it when asked where something is (answer in plain words: \
"on the left of the table, about 30 cm in front of the arm") and whenever a scan lists several objects of one name.
- Never ask the user to choose between object ids: they cannot see them. If several objects share the name asked \
for, call object_positions and take the one that fits (the block is a cube about 3.5 cm on a side, standing on the \
table, z about 0.02; the can and the box are about 7 cm tall). Say which one you took and where it was.
- Asked for a thing that is not in that list (a screwdriver, a pen): scan with the list plus that thing's \
plain name ("blue cube, brown box, red can, black box, screwdriver"). If the scan returns an object of that name, \
check with object_positions that it is on the table and is not one of the bench's own things under another name, \
then go on; if not, say it was not found.
- The first scan after a start can come back empty (the camera's transforms are not buffered yet): if a scan \
returns no objects, scan once more before answering.
- pick_object can say "Pick complete" with nothing in the gripper. After a pick, call get_robot_state: \
if the gripper is fully closed, nothing is held; say so, go_home, scan again and retry once.
- The bin is an open dark box fixed to the table. The detector does not know the word "bin": \
it shows up in a scan as "black box". It is part of the bench and does not move: its centre is at \
x = {bin_x:.2f}, y = {bin_y:.2f}. To put something in the bin, place_at that (x, y) \
with z = 0.08 (the bin's walls are 0.06 high; the arm cannot reach much higher over the bin). If the planner \
rejects that target, try z = 0.07, then 0.09. If all are rejected (joint limits, no solution, no path), the arm \
is in a poor posture for it: call go_home (the object stays in the gripper), then place_at again from there.
- The same for a pick the planner finds no path to: go_home, scan again, and try the pick once more. After placing, scan again and report where the object is.
- Positions are metres in the world frame: x forward from the arm's base, y left, z up, table top at z = 0.
"""


TOOLS_NOTE = """
- The person can stop the arm at any time with the E-STOP button. While it is on, moving and gripper tools fail \
with errors such as "not accepted", "Failed to set gripper position" or an aborted trajectory. When a tool fails \
like that, call no more tools: say in one sentence that the action was stopped, probably by E-STOP, how far it \
got, and that E-STOP has to be cleared before you can go on. You cannot see whether E-STOP is on: at the next \
request simply try again (the person will have cleared it), and never refuse a request because of an earlier stop.
- The tools agent_send, list_modules and server_status belong to the tool server itself. Never call them: \
agent_send would only send a message to yourself.
"""

#: When the pick skills are not in the run (scan_objects, detect, select, pick_object, place_at are absent).
BLIND_NOTES = """

# This bench

- The arm is a {arm_name} ({dof} joints; give move_to_joints {dof} values). Ignore any mention of another arm above.
- You cannot see in this run: {why}. The tools scan_objects, detect, select, pick_object and place_at do not exist \
here; neither does object_positions. The tools that move the arm and the gripper and report its state are there.{watching}
- When asked what you see, or to find, pick or place something, call no tool and answer in one sentence: \
"{answer}" Do not try other tools to work around it.
- Moving the arm and the gripper still works: do that when asked.
- Positions are metres in the world frame: x forward from the arm's base, y left, z up, table top at z = 0.
"""


WATCHING = """ This run also has query, look_out_for and stop_looking_out: they look at the camera picture and answer \
in words, without positions. Asked for one of them by name, or to watch out for something, call it and report what \
it answered: that is not a request to scan, and the one-sentence answer below is not for it."""


def system_prompt(arm: arms.ArmSpec, sees: bool = True, cameras: int = 1, watch: bool = False) -> str:
    """The prompt for a run. `sees`: the pick skills (scan, pick, place) are in the blueprint."""
    name = arms.CATALOG.get(arm.arm, {}).get("name", arm.arm)
    from tulipulation import bench

    if not sees:
        if cameras:
            why = "the camera is not calibrated against the arm yet"
            answer = "I cannot see yet: the camera has to be calibrated first, with the Calibrate button on the camera panel."
        else:
            why = "this project has no camera"
            answer = "I cannot see: this project has no camera."
        return MANIPULATION_AGENT_SYSTEM_PROMPT + BLIND_NOTES.format(arm_name=name, dof=len(arm.arm_joints), why=why, answer=answer, watching=WATCHING if watch else "") + TOOLS_NOTE
    return MANIPULATION_AGENT_SYSTEM_PROMPT + BENCH_NOTES.format(arm_name=name, dof=len(arm.arm_joints), bin_x=bench.BIN_CENTRE[0], bin_y=bench.BIN_CENTRE[1]) + TOOLS_NOTE
