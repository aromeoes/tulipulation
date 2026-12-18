"""DimOS's heuristic grasp, told what the object stands on.

HeuristicGraspModule puts the gripper by the low and the high end of the object's points. Those are only the
points the camera saw: from above that is the top face, with or without a strip of a side face, depending on the
mask the segmentation model drew. With the models on a CPU the mask of the 35 mm block is its top face alone
(1 cm of height instead of 2.3 cm with the same models on a GPU, measured 2026-11-19), the "low end" is then 3 cm
up, and the fingers close on the block's top edge or above it: "closed on nothing", or "Pick complete" with the
block left on the table.

An object that stands on something reaches down to it. This module asks the scene registration for the scene
around the object (the same depth picture, the call PickAndPlaceModule makes for its contact check), takes the
height of what is next to the object's outline as the surface it stands on, and hands the stock heuristic the
object's points together with their shadow on that surface. Everything else is the stock module's code. Nothing
comes from the simulator: only the camera's depth picture.

More than one grasp (2026-11-24): on the real B601 a cup at 0.51 m was out of reach from above (joints 2 and 3 at
their limits from 0.48 m on), while the owner took it by teleop with the gripper pointing forward. So beside the
stock top-down grasp the provider offers grasps at 45 degrees from vertical and horizontal ones, approaching from
the arm's side (from the base's direction, and 25 degrees either way; also at 70 degrees), with the finger pads around the object's
body at mid-height, the fingertips clear of the table and the palm clear of the object's near side, and only where
the object fits between the open fingers. They are ranked by the planner's own inverse kinematics (the grasp and
its pre-grasp pose 10 cm back both reachable), the top-down one first when it is reachable. When none is reachable
there is no candidate, and `standing()` says so (the agent then says the thing is out of reach).
"""

from __future__ import annotations

import math
from typing import Any, Protocol

import numpy as np

from dimos.core.core import rpc
from dimos.manipulation.grasping.heuristic_grasp import HeuristicGraspModule, HeuristicGraspModuleConfig
from dimos.msgs.geometry_msgs.Pose import Pose
from dimos.msgs.geometry_msgs.Quaternion import Quaternion
from dimos.msgs.geometry_msgs.Vector3 import Vector3
from dimos.msgs.manipulation_msgs.GraspCandidate import GraspCandidate
from dimos.msgs.manipulation_msgs.GraspCandidateArray import GraspCandidateArray
from dimos.msgs.sensor_msgs.PointCloud2 import PointCloud2
from dimos.spec.utils import Spec
from dimos.utils.logging_config import setup_logger

logger = setup_logger()

#: The band around the object's outline where the surface is looked for, metres.
NEAR, FAR = 0.008, 0.04
#: Fewer scene points than this in the band: the surface is not known, and the stock answer stands.
ENOUGH = 12
#: A surface further below the object's lowest seen point than this is not what it stands on (it hangs or is held).
DEEPEST = 0.25


def support_height(points: np.ndarray, scene: np.ndarray) -> float | None:
    """The height of the surface next to an object: `points` are the object's, `scene` the scene's, same frame,
    z up, metres. None when it cannot be told."""
    centre = np.median(points[:, :2], axis=0)
    reach = float(np.quantile(np.linalg.norm(points[:, :2] - centre, axis=1), 0.95))
    away = np.linalg.norm(scene[:, :2] - centre, axis=1)
    low = float(np.quantile(points[:, 2], 0.05))
    band = scene[(away > reach + NEAR) & (away < reach + FAR) & (scene[:, 2] < low) & (scene[:, 2] > low - DEEPEST)]
    if len(band) < ENOUGH:
        return None
    # neighbours taller than the surface are in the band too: the surface is the low part of it
    return float(np.quantile(band[:, 2], 0.25))


#: How far back from the grasp the pick starts its approach (PickAndPlaceModule's pregrasp_offset), metres.
PREGRASP = 0.10
#: The approach directions beside the one from the base, degrees.
SIDEWAYS = (0.0, 25.0, -25.0)
#: Room left between the object and each open finger, and between the palm and the object, metres.
MARGIN = 0.005
#: The palm above an object's top when a grasp reaches over it to put the pads at its axis, metres.
PALM_OVER = 0.01
#: The least of the object's body above the pads (their middle), for them to close on it, metres.
PAD_ROOM = 0.015


class ReachSpec(Spec, Protocol):
    """The planner's reach test (planner.PlannerDoor.door_reach)."""

    def door_reach(self, poses: list[dict[str, Any]]) -> list[bool]: ...


class SceneObjectsSpec(Spec, Protocol):
    """The latest scan's objects with their names and places (scene_facts.SceneFacts)."""

    def scene_facts(self) -> list[dict[str, Any]]: ...


class StandingGraspConfig(HeuristicGraspModuleConfig):
    #: the project, as the app's server serves it: its taught grasps (taught_grasp.py) are read at each proposal
    project_api: str = ""
    #: the gripper's full opening between the finger pads, metres
    opening_m: float = 0.10
    #: offer the angled and side grasps as well as the top-down one
    side_grasps: bool = True
    #: the height of what things stand on, world z, when it is known instead of seen: with a camera whose depth comes
    #: from the table (table_depth.py) every thing's points lie on one plane above it, so its foot is not in the
    #: scene's depth; the fingertips then keep clear of this height, not of that plane (2.5 cm up: on the real OpenYAM
    #: on 2026-11-27 that left a flat charger out of reach of the pads)
    support_z: float | None = None


def frame(approach: np.ndarray, closing: np.ndarray) -> Quaternion:
    """The tool tip's orientation for a grasp: tool z along the approach, tool y along the fingers' closing."""
    z = approach / np.linalg.norm(approach)
    y = closing - z * float(np.dot(closing, z))
    y /= np.linalg.norm(y)
    x = np.cross(y, z)
    w, xx, yy, zz = _wxyz(np.column_stack([x, y, z]))
    return Quaternion(xx, yy, zz, w)


def _wxyz(m: np.ndarray) -> tuple[float, float, float, float]:
    from scipy.spatial.transform import Rotation

    qx, qy, qz, qw = Rotation.from_matrix(m).as_quat()
    return float(qw), float(qx), float(qy), float(qz)


def around(points: np.ndarray, low: float, high: float, aim: dict[str, float], opening: float) -> list[tuple[str, Pose]]:
    """The angled and side grasps of an object standing between heights `low` and `high` (world frame, z up, the
    arm's base at the origin), best first: from the base's direction, then turned to either side; each 45 degrees
    from vertical, then horizontal. Only those where the object fits between the open fingers."""
    pad_behind = float(aim.get("pad_behind_tcp") or 0.0)
    reach = float(aim.get("fingertip_reach") or 0.0)
    palm = float(aim.get("palm_behind_tcp") or pad_behind + 0.03)
    centre = np.median(points[:, :2], axis=0)
    out: list[tuple[str, Pose]] = []
    if np.linalg.norm(centre) < 0.05:
        return out
    base = math.atan2(float(centre[1]), float(centre[0]))
    # 70 degrees as well: on the B601 a horizontal grasp's pre-grasp, 10 cm back and as low, is often out of reach
    for tilt, label in ((45.0, "angled"), (70.0, "low"), (90.0, "side")):
        for turn in SIDEWAYS:
            heading = base + math.radians(turn)
            h = np.array([math.cos(heading), math.sin(heading), 0.0])   # horizontal, away from the base
            closing = np.array([h[1], -h[0], 0.0])                       # horizontal, across the approach
            t = math.radians(tilt)
            approach = np.array([h[0] * math.sin(t), h[1] * math.sin(t), -math.cos(t)])
            across = points[:, :2] @ closing[:2]
            if float(across.max() - across.min()) > opening - 2 * MARGIN:
                continue
            # the pads at the object's axis and mid-height. Where the palm would then meet the object's near side, the
            # grasp goes up until the palm passes over its top; only when that leaves the pads no body to close on are
            # they drawn back short of the axis, as before. Fingers closing in front of a round thing's axis squeeze
            # it away: the mate cup on the real OpenYAM, 2026-12-17, pads 1.5 cm short of its axis, slid out of them.
            along = points[:, :2] @ h[:2]
            near = float(along.min())
            axis = float(centre @ h[:2])
            back = palm - pad_behind   # the palm behind the pads, along the approach
            middle = (low + high) / 2.0
            depth, height = axis, middle
            if axis - back * math.sin(t) > near - MARGIN and middle + back * math.cos(t) < high + PALM_OVER:
                height = high + PALM_OVER - back * math.cos(t)
                if height > high - PAD_ROOM:   # no body left between the pads: drawn back short of the axis
                    depth, height = min(axis, near + back * math.sin(t) - MARGIN), middle
            pad = np.array([centre[0], centre[1], height]) + h * (depth - axis)
            tip = pad + approach * pad_behind
            # the fingertips (and the pads' lower edge, 1.5 cm) clear of what the object stands on
            lowest = min(float(tip[2] + approach[2] * reach), float(pad[2]) - 0.015)
            if lowest < low + MARGIN:
                lift = low + MARGIN - lowest
                tip[2] += lift
                if tip[2] - pad_behind * approach[2] > high:   # lifted above the object: no grasp of its body
                    continue
            out.append((f"{label} {turn:+.0f}", Pose(Vector3(*map(float, tip)), frame(approach, closing))))
    return out


def as_dict(pose: Pose) -> dict[str, Any]:
    o = pose.orientation
    return {"position": [float(pose.position.x), float(pose.position.y), float(pose.position.z)], "orientation": [float(o.x), float(o.y), float(o.z), float(o.w)]}


def back_off(pose: Pose, distance: float) -> Pose:
    """The pre-grasp pose: `distance` back along the approach (as PickAndPlaceModule._offset_pose)."""
    return Pose(pose.position + pose.orientation.rotate_vector(Vector3(0.0, 0.0, -distance)), pose.orientation)


class SceneCloudSpec(Spec, Protocol):
    """Whoever holds the scene's points: DimOS's localize (the perception module, perception_tester.py)."""

    def scene_cloud(self, start: float = -5.0, duration: float = 5.0) -> PointCloud2 | None: ...


class StandingGrasp(HeuristicGraspModule):
    config: StandingGraspConfig
    _scene: SceneCloudSpec
    _reach: ReachSpec | None = None
    _objects: SceneObjectsSpec | None = None

    def _taught(self, points: np.ndarray) -> tuple[str, Any] | None:
        """The taught grasp of the scanned thing these points belong to, for where it stands now: (thing, Pose)."""
        if not self.config.project_api or self._objects is None:
            return None
        import json
        import urllib.request

        from tulipulation import taught_grasp

        centre = np.median(points, axis=0)
        objects = [o for o in self._objects.scene_facts() if np.linalg.norm(np.asarray(o["position"][:2]) - centre[:2]) < 0.05]
        if not objects:
            return None
        seen = min(objects, key=lambda o: float(np.linalg.norm(np.asarray(o["position"][:2]) - centre[:2])))
        with urllib.request.urlopen(self.config.project_api, timeout=5) as answer:
            taught = (json.loads(answer.read()).get("taught_grasps") or {}).get(str(seen["name"]).strip().lower())
        if not taught:
            return None
        position, orientation = taught_grasp.grasp_for(taught, seen["position"])
        return str(seen["name"]).strip().lower(), Pose(Vector3(*position), Quaternion(*orientation))

    _standing: dict[str, Any] | None = None

    @rpc
    def propose_grasps(self, object_pointcloud: PointCloud2) -> GraspCandidateArray:
        self._standing = {"used": False}
        try:
            cloud = self._standing_on(object_pointcloud)
        except Exception as error:   # the stock answer is always available
            logger.warning("Support surface not found; using the object's points alone", error=str(error))
            self._standing["why"] = f"{type(error).__name__}: {error}"
            cloud = None
        used = cloud if cloud is not None else object_pointcloud
        stock = super().propose_grasps(used)
        if not self.config.side_grasps:
            return stock
        try:
            return self._ranked(stock, used)
        except Exception as error:   # the stock answer is always available
            logger.warning("Other grasps not offered", error=str(error))
            self._standing["others_why"] = f"{type(error).__name__}: {error}"
            return stock

    def _ranked(self, stock: GraspCandidateArray, cloud: PointCloud2) -> GraspCandidateArray:
        points = cloud.points_f32().astype(np.float64)
        low, high = (float(v) for v in np.quantile(points[:, 2], [0.02, 0.98]))
        aim = {"pad_behind_tcp": self.config.pad_behind_tcp, "fingertip_reach": self.config.fingertip_reach or 0.0, "palm_behind_tcp": self.config.palm_behind_tcp or 0.0}
        offered = [("top-down", c.pose) for c in stock.candidates] + around(points, low, high, aim, self.config.opening_m)
        try:
            taught = self._taught(points)
        except Exception as error:   # without it, the other grasps still stand
            taught = None
            self._standing["taught_why"] = f"{type(error).__name__}: {error}"
        if taught is not None:
            offered.insert(0, ("taught", taught[1]))
        reach = None
        if self._reach is not None:
            asked = [as_dict(p) for _, p in offered] + [as_dict(back_off(p, PREGRASP)) for _, p in offered]
            try:
                answers = list(self._reach.door_reach(asked))
                reach = [a and b for a, b in zip(answers[: len(offered)], answers[len(offered):], strict=True)]
            except Exception as error:
                self._standing["reach_why"] = f"{type(error).__name__}: {error}"
        self._standing["offered"] = [{"kind": k, "position": as_dict(p)["position"], "reachable": None if reach is None else reach[i]} for i, (k, p) in enumerate(offered)]
        if taught is not None:
            self._standing["taught"] = {"thing": taught[0], "reachable": None if reach is None else bool(reach[0])}
        if reach is None:
            kept = offered
        else:
            kept = [o for o, ok in zip(offered, reach, strict=True) if ok]
            self._standing["unreachable"] = not kept
        return GraspCandidateArray(stock.header, [GraspCandidate(p, score=1.0 - 0.01 * i) for i, (_, p) in enumerate(kept)])

    def _standing_on(self, cloud: PointCloud2) -> PointCloud2 | None:
        points = cloud.points_f32()
        if points.ndim != 2 or len(points) < 3:
            return None
        low = float(np.quantile(points[:, 2], 0.05))
        if self.config.support_z is not None:   # told: the table under a camera without depth
            surface = float(self.config.support_z)
        else:
            scene = self._scene.scene_cloud()   # what the camera saw in the last seconds, merged (DimOS's localize)
            if scene is None or scene.frame_id != cloud.frame_id:
                self._standing["why"] = "no scene points in the object's frame"
                return None
            surface = support_height(points, scene.points_f32())
        self._standing.update(seen_low=round(low, 4), surface=None if surface is None else round(surface, 4), told=self.config.support_z is not None)
        if surface is None or surface > low - 0.004:   # the points already reach the surface
            return None
        import open3d as o3d  # type: ignore[import-untyped]

        shadow = points.copy()
        shadow[:, 2] = surface
        both = o3d.geometry.PointCloud()
        both.points = o3d.utility.Vector3dVector(np.vstack([points, shadow]).astype(np.float64))
        self._standing["used"] = True
        return PointCloud2(both, frame_id=cloud.frame_id, ts=cloud.ts)

    @rpc
    def standing(self) -> dict[str, Any]:
        """What the last proposal took as the surface under the object (for checks and notes)."""
        return dict(self._standing or {})
