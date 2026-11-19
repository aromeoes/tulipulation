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
"""

from __future__ import annotations

from typing import Any

import numpy as np

from dimos.core.core import rpc
from dimos.manipulation.grasping.heuristic_grasp import HeuristicGraspModule
from dimos.msgs.manipulation_msgs.GraspCandidateArray import GraspCandidateArray
from dimos.msgs.sensor_msgs.PointCloud2 import PointCloud2
from dimos.perception.experimental.object_scene_registration_spec import ObjectSceneRegistrationSpec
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


class StandingGrasp(HeuristicGraspModule):
    _scene: ObjectSceneRegistrationSpec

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
        return super().propose_grasps(cloud if cloud is not None else object_pointcloud)

    def _standing_on(self, cloud: PointCloud2) -> PointCloud2 | None:
        points = cloud.points_f32()
        if points.ndim != 2 or len(points) < 3:
            return None
        scene = self._scene.get_full_scene_pointcloud()
        if scene is None or scene.frame_id != cloud.frame_id:
            self._standing["why"] = "no scene points in the object's frame"
            return None
        low = float(np.quantile(points[:, 2], 0.05))
        surface = support_height(points, scene.points_f32())
        self._standing.update(seen_low=round(low, 4), surface=None if surface is None else round(surface, 4))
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
