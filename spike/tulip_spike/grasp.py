"""Top-down grasp on the highest part of an object.

DimOS's `HeuristicGraspModule` (and seeed-arm-web's centred variant) close the jaws around
the whole object at mid-height. The B601's jaws open 57 mm and the duck's body is 64 mm
wide, so that grasp lands the fingers on the duck. Its head is 46 mm wide: this module
aims at the top slice of the object's points instead (the head), with the fingertips at
the slice's lower end so they stay clear of what is below.
"""

from __future__ import annotations

import math

import numpy as np

from dimos.core.core import rpc
from dimos.manipulation.grasping.heuristic_grasp import (
    HeuristicGraspModule,
    HeuristicGraspModuleConfig,
)
from dimos.msgs.geometry_msgs.Pose import Pose
from dimos.msgs.geometry_msgs.Quaternion import Quaternion
from dimos.msgs.geometry_msgs.Vector3 import Vector3
from dimos.msgs.manipulation_msgs.GraspCandidate import GraspCandidate
from dimos.msgs.manipulation_msgs.GraspCandidateArray import GraspCandidateArray
from dimos.msgs.sensor_msgs.PointCloud2 import PointCloud2
from dimos.msgs.std_msgs.Header import Header


class TopGraspModuleConfig(HeuristicGraspModuleConfig):
    # Height of the slice under the object's top that the jaws close on, metres.
    top_slice: float = 0.03


class TopGraspModule(HeuristicGraspModule):
    config: TopGraspModuleConfig

    @rpc
    def propose_grasps(self, object_pointcloud: PointCloud2) -> GraspCandidateArray:
        points = object_pointcloud.points_f32()
        high_z = float(np.quantile(points[:, 2], 0.98))
        low_z = high_z - self.config.top_slice
        top = points[points[:, 2] >= low_z]
        # 2nd to 98th percentile: the slice's extent without stray points.
        low, high = np.quantile(top[:, :2], [0.02, 0.98], axis=0)
        x, y = (low + high) / 2
        pose = Pose(
            Vector3(float(x), float(y), self._tip_height(low_z, high_z)),
            Quaternion.from_euler(Vector3(-math.pi, 0.0, self._narrow_axis_yaw(top[:, :2]))),
        )
        return GraspCandidateArray(
            Header(float(object_pointcloud.ts), object_pointcloud.frame_id),
            [GraspCandidate(pose, score=1.0)],
        )
