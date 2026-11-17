"""Episode recorder for the bench: DimOS's CollectionModule with every stream connected.

`CollectionModule` records the streams its profile names (here colour, joint state, joint
commands) and, like any `RustRecorder`, every other input port declared on the class that
is wired. The extra ports below add depth, camera info, the teleop commands and the
simulator's true object poses; `record_tf=True` adds tf.
"""

from __future__ import annotations

from pathlib import Path

from dimos.core.coordination.blueprints import Blueprint
from dimos.core.stream import In
from dimos.imitation.collection.profile import CollectionProfile
from dimos.imitation.collection.recorder import CollectionModule
from dimos.imitation.dataprep.schema import FeatureSpec
from dimos.msgs.geometry_msgs.TwistStamped import TwistStamped
from dimos.msgs.sensor_msgs.CameraInfo import CameraInfo
from dimos.msgs.sensor_msgs.Image import Image
from dimos.msgs.sensor_msgs.JointState import JointState
from dimos.msgs.std_msgs.Float32 import Float32
from dimos.msgs.tf2_msgs.TFMessage import TFMessage

SPIKE_DIR = Path(__file__).resolve().parents[1]
#: Built with nix from <dimos>/dimos/experimental/memory/rust into the spike's cache (see README).
RECORDER_BINARY = SPIKE_DIR / ".cache" / "recorder" / "bin" / "dimos-memory-recorder"


class BenchRecorder(CollectionModule):
    depth_image: In[Image]
    camera_info: In[CameraInfo]
    ee_twist_command: In[TwistStamped]
    gripper_command: In[Float32]
    body_poses: In[TFMessage]


def bench_recorder(
    joints: list[str], recording: Path, *, robot_type: str, format: str = "mcap"
) -> Blueprint:
    """The recorder blueprint. `recording` is a new directory; it must not exist yet."""
    state = FeatureSpec(
        stream="coordinator_joint_state",
        message_type=JointState,
        field="position",
        dtype="float32",
        shape=(len(joints),),
        names=joints,
    )
    profile = CollectionProfile(
        metadata={"name": f"tulipulation-{robot_type}", "robot_type": robot_type},
        observations={
            "observation.images.wrist": FeatureSpec(
                stream="color_image",
                message_type=Image,
                field="data",
                dtype="video",
                shape=(480, 640, 3),
                names=["height", "width", "channels"],
            ),
            "observation.state": state,
        },
        # The coordinator's intended position commands, as DimOS's OpenYAM collection does.
        actions={
            "action": state.model_copy(
                update={
                    "stream": "coordinator_joint_command",
                    "source_kind": "joint_position_updates",
                },
                deep=True,
            )
        },
    )
    return BenchRecorder.blueprint(
        input_types=profile.input_types(),
        recording_schema=profile.to_schema(),
        format=format,
        recording=recording,
        instance_name="recorder",
        record_tf=True,
        # Depth is float32 metres: JPEG (the default for images) would destroy it.
        stream_codecs={"depth_image": "lz4+lcm"},
        executable=str(RECORDER_BINARY),
        source_dir=None,
        build_command=None,
    )
