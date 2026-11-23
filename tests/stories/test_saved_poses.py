"""The agent and the project's saved poses (src/tulipulation/poses.py), without DimOS and without the app."""

from __future__ import annotations

from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from tulipulation import poses  # noqa: E402

GROUP = ["arm/joint1", "arm/joint2", "arm/joint3", "arm/joint4", "arm/joint5", "arm/joint6"]
SAVED = [
    {"name": "Over the bin", "joints": [0.1, -0.5, -1.2, 1.3, 0.0, 0.2], "joint_names": GROUP},
    {"name": "Over the block", "joints": [0.3, -0.6, -1.1, 1.2, 0.0, 0.1], "joint_names": GROUP},
    {"name": "Pick ready", "joints": [0.0, -0.9, -0.9, 0.7, 0.0, 0.0], "joint_names": GROUP},
]


def test_a_name_is_found_forgivingly_and_never_guessed():
    for said in ("over the bin", "  Over   the BIN ", "'over the bin'", "over_the_bin", "Over the bin."):
        assert poses.find(said, SAVED)[0]["name"] == "Over the bin", said
    assert poses.find("pick", SAVED)[0]["name"] == "Pick ready", "a unique beginning"
    assert poses.find("block", SAVED)[0]["name"] == "Over the block", "a unique whole word"
    pose, why = poses.find("over the", SAVED)
    assert pose is None and "more than one" in why and "'Over the bin'" in why and "'Over the block'" in why, why
    pose, why = poses.find("next to the cup", SAVED)
    assert pose is None and why == "no saved pose is called 'next to the cup'"
    assert poses.find("", SAVED) == (None, "no name was given")
    # Home, as the panel lists it
    home = {"name": GROUP, "position": [0.0, -0.62, -1.2, 1.33, 0.0, 0.0]}
    listed = poses.with_home(SAVED, home)
    assert listed[0]["name"] == "Home" and listed[0]["home"] and poses.find("home", listed)[0]["joints"] == home["position"]


def test_the_joints_go_in_the_planning_groups_order():
    # the page saves joints in the order its joint states arrive, with their names
    shuffled = {"name": "Shuffled", "joints": [6, 5, 4, 3, 2, 1], "joint_names": list(reversed(GROUP))}
    assert poses.in_order(shuffled, GROUP) == [1, 2, 3, 4, 5, 6]
    # names without the robot's prefix still match
    short = {"name": "Short", "joints": [1, 2, 3, 4, 5, 6], "joint_names": [n.split("/")[1] for n in GROUP]}
    assert poses.in_order(short, GROUP) == [1, 2, 3, 4, 5, 6]
    # an old pose without names: taken as it is when the count fits, refused when not
    assert poses.in_order({"name": "Old", "joints": [1, 2, 3, 4, 5, 6]}, GROUP) == [1, 2, 3, 4, 5, 6]
    for wrong in ({"name": "Seven", "joints": [1, 2, 3, 4, 5, 6, 7]}, {"name": "Other arm", "joints": [1] * 7, "joint_names": [f"xarm/joint{i}" for i in range(1, 8)]}):
        try:
            poses.in_order(wrong, GROUP)
        except ValueError as error:
            assert wrong["name"] in str(error)
        else:
            raise AssertionError(f"{wrong['name']} was accepted")


def test_saving_follows_the_panels_rules():
    tip = {"x": 0.3, "y": 0.0, "z": 0.2, "roll": 180.0, "pitch": -45.0, "yaw": 0.0}
    new, said = poses.save(SAVED, "  ready to place ", GROUP, [0.1] * 6, tip)
    assert said == "saved the pose 'ready to place'" and new[-1] == {"name": "ready to place", "joints": [0.1] * 6, "joint_names": GROUP, "tip": tip} and len(new) == 4
    assert len(SAVED) == 3, "the list it was given is not changed"
    refused, why = poses.save(SAVED, "over the BIN", GROUP, [0.2] * 6, tip)
    assert refused is None and "already saved" in why and "'Over the bin'" in why
    replaced, said = poses.save(SAVED, "over the BIN", GROUP, [0.2] * 6, tip, replace=True)
    assert said == "replaced the saved pose 'over the BIN'" and len(replaced) == 3 and replaced[0]["joints"] == [0.2] * 6
    assert poses.save(SAVED, "home", GROUP, [0.0] * 6, tip)[0] is None and poses.save(SAVED, "  ", GROUP, [0.0] * 6, tip)[0] is None


def test_the_list_says_names_home_and_joints():
    text = poses.listing(poses.with_home(SAVED[:1], {"name": GROUP, "position": [0.0] * 6}))
    assert text.splitlines()[0] == "Saved poses of this project:" and "- Home (Home: DimOS's home pose of the arm): joints [0.000, 0.000" in text and "- Over the bin: joints [0.100, -0.500, -1.200, 1.300, 0.000, 0.200] rad" in text
    assert poses.listing([]) == "No poses are saved in this project."
    roll, pitch, yaw = poses.rpy_degrees(0.0, 0.0, 0.0, 1.0)
    assert (round(roll), round(pitch), round(yaw)) == (0, 0, 0)
    roll, pitch, yaw = poses.rpy_degrees(1.0, 0.0, 0.0, 0.0)
    assert round(abs(roll)) == 180


# ───────── the module's tools, with a stand-in for DimOS's manipulation module and for the app's server ─────────
import json  # noqa: E402
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402


class Project:
    """The app's server for one project: GET answers it, PUT {poses} stores them (as update_project does)."""

    def __init__(self, saved):
        self.data, self.puts = {"id": "p", "poses": saved}, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps(outer.data).encode()
                self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(body)

            def do_PUT(self):
                got = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.puts.append(got); outer.data.update(got)
                self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(b"{}")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/apps/tulipulation/api/projects/p"


class Manipulation:
    """What the module asks of DimOS's manipulation module (ManipulationSpec), recorded."""

    def __init__(self, joints, plan_ok=True):
        self.plans, self.executed, self.plan_ok = [], 0, plan_ok
        self.joints = joints

    def list_planning_groups(self):
        return (SimpleNamespace(id="arm", joint_names=tuple(GROUP)),)

    def get_state(self):
        js = SimpleNamespace(name=list(reversed(GROUP)), position=list(reversed(self.joints)))
        home = SimpleNamespace(name=list(GROUP), position=[0.0, -0.62, -1.2, 1.33, 0.0, 0.0])
        tip = SimpleNamespace(position=SimpleNamespace(x=0.3, y=0.0, z=0.2), orientation=SimpleNamespace(x=1.0, y=0.0, z=0.0, w=0.0))
        return SimpleNamespace(groups={"arm": SimpleNamespace(joints=js, end_effector_pose=tip, joint_presets={"home": home})})

    def plan_to_joints(self, targets):
        self.plans.append({k: (list(v.name), list(v.position)) for k, v in targets.items()})
        return SimpleNamespace(succeeded=self.plan_ok, status=SimpleNamespace(name="SUCCESS" if self.plan_ok else "NO_PATH"), message="" if self.plan_ok else "blocked")

    def execute(self, blocking=True):
        self.executed += 1
        return SimpleNamespace(succeeded=True, status=SimpleNamespace(name="SUCCEEDED"), message="")


@pytest.fixture()
def tools():
    module = pytest.importorskip("tulipulation.saved_poses")
    project = Project([dict(p) for p in SAVED])
    manipulation = Manipulation([0.11, -0.51, -1.21, 1.31, 0.01, 0.21])
    m = object.__new__(module.SavedPoses)
    object.__setattr__(m, "config", SimpleNamespace(project_api=project.url))
    object.__setattr__(m, "manipulation", manipulation)
    yield m, project, manipulation
    project.server.shutdown()


def text(result) -> str:
    return str(getattr(result, "content", None) or getattr(result, "message", None) or result)


def test_the_tools_read_the_poses_when_called_and_move_by_dimos_plan(tools):
    m, project, manipulation = tools
    listed = m.list_saved_poses()
    assert "- Home (Home" in listed and "- Over the bin: joints [0.100, -0.500" in listed and "Pick ready" in listed
    # a pose saved after the launch (in the panel, a moment ago) is known at once
    project.data["poses"].append({"name": "Next to the box", "joints": list(reversed([0.5, -0.4, -1.0, 1.1, 0.0, 0.3])), "joint_names": list(reversed(GROUP))})
    assert "Next to the box" in m.list_saved_poses()
    said = text(m.go_to_saved_pose("next to the BOX"))
    assert "at the saved pose 'Next to the box'" in said, said
    # DimOS's plan, to the pose's joints in the planning group's order, the arm group only (the gripper is left as it is)
    assert manipulation.plans[-1] == {"arm": (GROUP, [0.5, -0.4, -1.0, 1.1, 0.0, 0.3])} and manipulation.executed == 1
    # Home is the arm's home preset
    m.go_to_saved_pose("home")
    assert manipulation.plans[-1]["arm"][1] == [0.0, -0.62, -1.2, 1.33, 0.0, 0.0]


def test_an_unknown_or_ambiguous_name_moves_nothing_and_answers_with_the_list(tools):
    m, project, manipulation = tools
    for name, why in (("over the cup", "no saved pose is called 'over the cup'"), ("over the", "more than one saved pose begins with 'over the'")):
        said = text(m.go_to_saved_pose(name))
        assert said.startswith(f"Not moved: {why}") and "Saved poses of this project:" in said and "- Over the bin" in said, said
    assert manipulation.plans == [] and manipulation.executed == 0
    # no plan: said, nothing executed
    manipulation.plan_ok = False
    said = text(m.go_to_saved_pose("pick"))
    assert "Not moved: no plan to 'Pick ready' (NO_PATH: blocked)" in said and manipulation.executed == 0, said


def test_saving_where_the_arm_is_goes_to_the_project_with_the_panels_rules(tools):
    m, project, manipulation = tools
    said = m.save_current_pose("  ready to place ")
    assert said == "Saved the pose 'ready to place'; it is in the Poses panel.", said
    stored = project.puts[-1]["poses"][-1]
    assert stored["name"] == "ready to place" and stored["joint_names"] == GROUP and stored["joints"] == [0.11, -0.51, -1.21, 1.31, 0.01, 0.21], stored
    assert stored["tip"]["x"] == 0.3 and round(abs(stored["tip"]["roll"])) == 180, stored["tip"]
    assert len(project.data["poses"]) == 4 and "ready to place" in m.list_saved_poses()
    refused = m.save_current_pose("Over the BIN")
    assert refused.startswith("Not saved: a pose called 'Over the bin' is already saved") and len(project.puts) == 1, refused
    assert m.save_current_pose("Over the BIN", replace=True).startswith("Replaced the saved pose") and len(project.data["poses"]) == 4
    assert m.save_current_pose("Home").startswith("Not saved: Home is the arm's own home pose")


def test_the_tools_are_in_every_blueprint_and_the_agent_is_told_of_them():
    generator = pytest.importorskip("tulipulation.generator")
    from tulipulation import arms, prompts, turns

    assert "go_to_saved_pose" in turns.MOVES, "the chat's status line and who-has-the-arm count it as a movement"
    for variant in ("simulation", "real"):
        source = (REPO / "src" / "tulipulation" / "generator.py").read_text()
        assert source.count("_saved_poses(project),") == 2
    text_ = " ".join(prompts.system_prompt(arms.spec("b601"), look_for=["red can"]).split())
    assert "call list_saved_poses first; if one of them is meant, call go_to_saved_pose with its name" in text_ and "never make up joint values" in text_
    assert "call save_current_pose with the name" in text_
