"""The episode recorder: DimOS's CollectionModule with every stream of the bench connected.

`CollectionModule` records the streams its profile names (colour pictures, joint state,
joint commands) and, like any `RustRecorder`, every other input port declared on the class
that is wired: depth, camera info, the teleop commands, the simulator's object poses, and
tf (`record_tf`). It records the whole run into one SQLite file (the session); the app's
server cuts each saved episode out of it into a file of its own (server/episodes.py).
"""

from __future__ import annotations

from pathlib import Path

from dimos.core.coordination.blueprints import Blueprint
from dimos.core.stream import In
from dimos.imitation.collection.profile import CollectionProfile
from dimos.imitation.collection.recorder import CollectionModule
from dimos.imitation.dataprep.schema import FeatureSpec
from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
from dimos.msgs.geometry_msgs.TwistStamped import TwistStamped
from dimos.teleop.webxr.controller_types import Buttons
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image
from dimos.msgs.sensor_msgs.JointState import JointState
from dimos.msgs.std_msgs.Float32 import Float32
from dimos.msgs.tf2_msgs.TFMessage import TFMessage


class BenchRecorder(CollectionModule):
    depth_image: In[Image]
    camera_info: In[CameraInfo]
    cam1_camera_info: In[CameraInfo]
    cam2_camera_info: In[CameraInfo]
    cam3_camera_info: In[CameraInfo]
    # headset teleop, when the project has it: the controller pose the arm follows, and the buttons
    right_cartesian_command: In[PoseStamped]
    # on the real OpenYAM the headset's task hands the tip's pose to the connection, whose learned controller moves
    # the arm to it; the joint command is then only a hold. The pose that was asked is part of the episode.
    ee_pose_command: In[PoseStamped]
    teleop_buttons: In[Buttons]
    ee_twist_command: In[TwistStamped]
    gripper_command: In[Float32]
    body_poses: In[TFMessage]


def bench_recorder(joints: list[str], recording: Path, *, robot_type: str, cameras: int = 1, picture_shape: tuple[int, int, int] = (480, 640, 3),
                   action_stream: str = "coordinator_joint_command") -> Blueprint:
    """The recorder blueprint. `recording` is a new directory; it must not exist yet.
    `picture_shape`: (height, width, channels) of the cameras' colour pictures: the simulated cameras' by default.
    `action_stream`: where the coordinator's intended joint positions are. With a hardware adapter (the simulated
    bench) that is `coordinator_joint_command`; with a connection module (the real arm) the coordinator sends them
    to the connection instead, on the stream the blueprint names `arm_position_command`."""
    state = FeatureSpec(
        stream="coordinator_joint_state",
        message_type=JointState,
        field="position",
        dtype="float32",
        shape=(len(joints),),
        names=joints,
    )
    names = ("wrist", "cam1", "cam2", "cam3")
    pictures = {
        f"observation.images.{names[index]}": FeatureSpec(
            stream="color_image" if index == 0 else f"{names[index]}_color_image",
            message_type=Image,
            field="data",
            dtype="video",
            shape=tuple(picture_shape),
            names=["height", "width", "channels"],
        )
        for index in range(cameras)
    }
    profile = CollectionProfile(
        metadata={"name": f"tulipulation-{robot_type}", "robot_type": robot_type},
        observations={**pictures, "observation.state": state},
        # The coordinator's intended position commands, as DimOS's OpenYAM collection does.
        actions={
            "action": state.model_copy(
                update={
                    "stream": action_stream,
                    "source_kind": "joint_position_updates",
                },
                deep=True,
            )
        },
    )
    return BenchRecorder.blueprint(
        input_types=profile.input_types(),
        recording_schema=profile.to_schema(),
        format="sqlite",
        recording=recording,
        instance_name="recorder",
        record_tf=True,
        # Depth is float32 metres: JPEG (the default for images) would destroy it.
        stream_codecs={"depth_image": "lz4+lcm"},
    )
