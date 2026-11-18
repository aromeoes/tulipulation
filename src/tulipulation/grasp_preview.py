"""Ask the grasp provider for its proposals for one scanned object, without moving the arm.

DimOS's pick skill asks the grasp provider (HeuristicGraspModule) for ranked proposals, hands them to the planner
module to show, and moves at once. To look at them first, this module does only the first two steps, with the same
calls PickAndPlaceModule makes: the object's points from the scene registration, `propose_grasps` of the provider,
`show_grasp_proposals` of the planner. Nothing here invents or changes a proposal.
"""

from __future__ import annotations

from typing import Any

from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.manipulation.grasping.grasp_gen_spec import GraspGenSpec
from dimos.manipulation.manipulation_spec import ManipulationSpec
from dimos.msgs.manipulation_msgs.GraspCandidateArray import GraspCandidateArray
from dimos.perception.experimental.object_scene_registration_spec import ObjectSceneRegistrationSpec


class GraspPreview(Module):
    _scene: ObjectSceneRegistrationSpec
    _grasp_generator: GraspGenSpec
    _manipulation: ManipulationSpec

    @rpc
    def preview_grasps(self, object_id: str) -> dict[str, Any]:
        """The provider's proposals for a scanned object, shown through the planner; returns how many."""
        pointcloud = self._scene.get_object_pointcloud_by_object_id(object_id)
        if pointcloud is None:
            return {"ok": False, "count": 0, "error": f"object {object_id} has no points in the latest scan"}
        candidates = self._grasp_generator.propose_grasps(pointcloud)
        self._manipulation.show_grasp_proposals(candidates)
        return {
            "ok": True,
            "count": len(candidates.candidates),
            "frame": candidates.header.frame_id,
            "grasps": [
                {
                    "rank": rank,
                    "score": float(c.score),
                    "position": [float(c.pose.position.x), float(c.pose.position.y), float(c.pose.position.z)],
                    "orientation": [float(c.pose.orientation.x), float(c.pose.orientation.y), float(c.pose.orientation.z), float(c.pose.orientation.w)],
                }
                for rank, c in enumerate(candidates.candidates)
            ],
        }

    @rpc
    def clear_grasps(self) -> bool:
        self._manipulation.show_grasp_proposals(GraspCandidateArray())
        return True
