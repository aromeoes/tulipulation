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
- When asked what you see, scan for the things this bench holds: "cube, brown box, red can, black box", \
and report only what the scan returned. The detector knows the block as "cube".
- Always scan with that whole list, also when asked about one object: scanned for alone, a word gets \
attached to other things too. Then use the object_id whose name matches.
- The first scan after a start can come back empty (the camera's transforms are not buffered yet): if a scan \
returns no objects, scan once more before answering.
- pick_object can say "Pick complete" with nothing in the gripper. After a pick, call get_robot_state: \
if the gripper is fully closed, nothing is held; say so, go_home, scan again and retry once.
- The bin is an open dark box fixed to the table. The detector does not know the word "bin": \
it shows up in a scan as "black box". It is part of the bench and does not move: its centre is at \
x = {bin_x:.2f}, y = {bin_y:.2f} (scan results carry no positions). To put something in the bin, place_at that (x, y) \
with z = 0.08 (the bin's walls are 0.06 high; the arm cannot reach much higher over the bin). If the planner \
rejects that target, try z = 0.07, then 0.09. After placing, scan again and report where the object is.
- Positions are metres in the world frame: x forward from the arm's base, y left, z up, table top at z = 0.
"""


def system_prompt(arm: arms.ArmSpec) -> str:
    name = arms.CATALOG.get(arm.arm, {}).get("name", arm.arm)
    from tulipulation import bench

    return MANIPULATION_AGENT_SYSTEM_PROMPT + BENCH_NOTES.format(arm_name=name, dof=len(arm.arm_joints), bin_x=bench.BIN_CENTRE[0], bin_y=bench.BIN_CENTRE[1])
