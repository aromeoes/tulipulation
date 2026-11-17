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
- When asked what you see, scan for the things a tabletop may hold, for example \
"rubber duck, cube, bottle, brown box, black box", and report only what the scan returned. The detector finds \
the block best under the word "cube".
- Always scan with that whole list, also when asked about one object: scanned for alone, a word gets \
attached to other things too. Then use the object_id whose name matches.
- The bin is an open dark box fixed to the table. The detector does not know the word "bin": \
scan for "black box" to find it. To put something in the bin, place_at the box's centre (x, y) \
with z about 0.12, so the object is released above the bin's walls.
- Positions are metres in the world frame: x forward from the arm's base, y left, z up, table top at z = 0.
"""


def system_prompt(arm: arms.ArmSpec) -> str:
    name = arms.CATALOG.get(arm.arm, {}).get("name", arm.arm)
    return MANIPULATION_AGENT_SYSTEM_PROMPT + BENCH_NOTES.format(arm_name=name, dof=len(arm.arm_joints))
