"""Make scene/arms/openyam.xml from the OpenYAM MJCF in DimOS's robot asset cache.

    python scripts/build_openyam_arm.py

The vendor file (dim_description/openyam_single/openyam_single.mjcf.xml) is geometry and
inertias only. MujocoSimModule needs more, so this adds, as seeed-arm-web did for the B601:

- position actuators, six arm joints then the gripper (the sim adapter's order);
- joint damping / armature and gravity compensation, so the arm holds a pose;
- a wrist camera on the hand;
- finger joints running the other way (0.0108 closed .. 0.0595 open): MujocoSimModule treats
  a gripper joint as running opposite to its command;
- collisions only between the hand / fingers and the scene (the arm's collision meshes
  overlap each other);
- box collision shapes for the fingers in place of their meshes (see below).

It drops the vendor's skybox, light and headlight (the bench has its own).
"""

from __future__ import annotations

from pathlib import Path
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tulip_spike import bench  # noqa: E402

source = bench.openyam_package() / "openyam_single.mjcf.xml"
root = ET.parse(source).getroot()
root.set("model", "openyam")

for texture in root.find("asset").findall("texture"):
    root.find("asset").remove(texture)
root.remove(root.find("visual"))
world = root.find("worldbody")
world.remove(world.find("light"))
option = ET.Element("option", timestep="0.002", integrator="implicitfast", noslip_iterations="10")
root.insert(1, option)

default = ET.Element("default")
arm_class = ET.SubElement(default, "default", {"class": "openyam"})
ET.SubElement(arm_class, "joint", damping="2.0", armature="0.05", frictionloss="0.05")
# Stiff position servos (time constant kv / kp = 30 ms). With the B601's kp 400 / kv 40
# (100 ms) the OpenYAM, which DimOS drives at up to 3 rad/s, was still 2 cm short of a
# trajectory's end when the coordinator reported it done; pick_object's last leg is a move
# relative to the measured pose, so the hand stopped 2 cm above the grasp every time.
ET.SubElement(ET.SubElement(arm_class, "default", {"class": "openyam_arm_act"}), "position", kp="4000", kv="120", forcerange="-80 80")
ET.SubElement(ET.SubElement(arm_class, "default", {"class": "openyam_wrist_act"}), "position", kp="1000", kv="30", forcerange="-25 25")
root.insert(2, default)

base = world.find("body")
base.set("childclass", "openyam")
grasping = {"hand", "hand_right_finger", "hand_left_finger"}
for body in base.iter("body"):
    if body is not base:
        body.set("gravcomp", "1")
    for geom in body.findall("geom"):
        if geom.get("group") == "3":
            # contype 0: the arm's parts never collide with each other (the hand and finger
            # hulls overlap). conaffinity 1 on the hand and fingers: objects and the table
            # (contype 1) still collide with them.
            geom.set("contype", "0")
            if body.get("name") in grasping:
                geom.set("conaffinity", "1")
                geom.set("friction", "2.0 0.05 0.01")
                geom.set("condim", "4")
            else:
                geom.set("conaffinity", "0")

# Reverse the finger joints: q' = lower + upper - q, by moving the joint's zero and flipping
# its axis. Both fingers keep the range 0.01081 .. 0.0594641, now closed .. open.
for name, sign in (("hand_right_finger", 1.0), ("hand_left_finger", -1.0)):
    body = next(b for b in base.iter("body") if b.get("name") == name)
    joint = body.find("joint")
    low, high = (float(v) for v in joint.get("range").split())
    x, y, z = (float(v) for v in body.get("pos").split())
    body.set("pos", f"{x:.7g} {y + sign * (low + high):.7g} {z:.7g}")
    joint.set("axis", f"0 {-sign:g} 0")
    joint.set("damping", "20")

# Finger collision: MuJoCo collides with a mesh's convex hull, and a finger is an L (a carriage
# across the hand, then the pad pointing forward). Its hull fills the inside of the L, so the
# open jaw was a 10 cm gap only at the very tips and a wedge behind them that pushed objects
# out as it closed. Replace each finger's collision mesh with boxes, one per slice along the
# approach axis, each the bounds of the mesh's vertices in that slice.
import numpy as np  # noqa: E402
import trimesh  # noqa: E402

SLICES = [-0.011, 0.015, 0.035, 0.055, 0.070, 0.086]  # finger frame x, metres
for name in ("hand_right_finger", "hand_left_finger"):
    body = next(b for b in base.iter("body") if b.get("name") == name)
    mesh_geom = next(g for g in body.findall("geom") if g.get("group") == "3")
    body.remove(mesh_geom)
    # Points on the surface of the visual mesh (the vendor collision mesh is itself a hull).
    mesh = trimesh.load(bench.openyam_package() / "meshes" / f"{name}.obj", force="mesh")
    vertices = np.asarray(trimesh.sample.sample_surface_even(mesh, 40000, seed=0)[0])
    for index, (low, high) in enumerate(zip(SLICES, SLICES[1:], strict=False)):
        part = vertices[(vertices[:, 0] >= low) & (vertices[:, 0] <= high)]
        lo, hi = part.min(axis=0), part.max(axis=0)
        lo[0], hi[0] = low, high
        ET.SubElement(
            body, "geom", name=f"{name}_box{index}", type="box", group="3",
            pos=" ".join(f"{v:.5f}" for v in (lo + hi) / 2), size=" ".join(f"{v:.5f}" for v in (hi - lo) / 2),
            contype="0", conaffinity="1", friction="2.0 0.05 0.01", condim="4", rgba="0.1 0.1 0.1 1",
        )

link6 = next(b for b in base.iter("body") if b.get("name") == "arm_link_6")
# Above the hand (its +z; the hand is 2.9 cm and the fingers 3.4 cm thick), looking along the
# approach (+x), tilted 15 deg toward the fingers.
ET.SubElement(link6, "camera", name="wrist_camera", pos="0.06 0 0.07", xyaxes="0 -1 0 0.259 0 0.966", fovy="60")

actuators = ET.SubElement(root, "actuator")
for index in range(1, 7):
    joint = next(j for j in base.iter("joint") if j.get("name") == f"arm_joint_{index}")
    ET.SubElement(actuators, "position", {"name": f"act{index}", "joint": joint.get("name"),
                                         "class": "openyam_arm_act" if index <= 3 else "openyam_wrist_act",
                                         "ctrlrange": joint.get("range")})
ET.SubElement(actuators, "position", name="gripper", joint="hand_finger_joint1", kp="600", kv="30",
              forcerange="-25 25", ctrlrange="0.01081 0.0594641")

root.find("compiler").attrib.pop("meshdir")  # given at load time (robot_meshdir)
ET.indent(root)
out = bench.SCENE_DIR / "arms" / "openyam.xml"
header = (
    "<!-- OpenYAM for the Tulipulation bench. GENERATED by scripts/build_openyam_arm.py from\n"
    "     dim_description/openyam_single/openyam_single.mjcf.xml: do not edit by hand. -->\n"
)
out.write_text(header + ET.tostring(root, encoding="unicode") + "\n")
print("wrote", out)
