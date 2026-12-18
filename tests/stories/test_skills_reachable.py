"""Every skill of every module the app composes can be reached by the agent.

DimOS's MCP server calls a skill at "<class name>/<skill>"; a module answers at its instance name (or its class
name when it has none). A module that is deployed under an instance name different from its class name therefore
serves no skill at all: the agent's call waits for 120 s and fails. That happened on 2026-11-20 to scene
registration's detect and describe_picture. No app is needed: the blueprints are built and read."""

from __future__ import annotations

import inspect
import os
from pathlib import Path
import sys
import tempfile
import time

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("TULIPULATION_STATE", tempfile.mkdtemp(prefix="tulip-skills-check-"))

generator = pytest.importorskip("tulipulation.generator")

MOUNT = {"parent": "gripper", "fwd": -10.5, "left": 0, "up": 7.5, "tilt": 20, "pan": 0, "roll": 0}
BASE = {"id": "p", "name": "P", "arm": "b601", "cameras": [{"type": "oak", "mount": MOUNT}], "task": "t", "features": {}, "perception": {}}
VARIANTS = {
    "simulated, camera trusted": {"trust_mount": True},
    "simulated, picture only": {"trust_mount": False},
    "camera only": {"trust_mount": False, "real": {"connection": "mock", "can_port": None, "camera": "oak", "camera_only": True}},
    "mock connection": {"trust_mount": False, "real": {"connection": "mock", "can_port": None, "camera": None}},
}


def skills_of(cls) -> list[str]:
    return [name for name in dir(cls) if hasattr(inspect.getattr_static(cls, name, None), "__skill__")]


@pytest.mark.parametrize("variant", list(VARIANTS))
def test_every_skill_is_served_where_the_agent_calls_it(variant, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-not-a-key-for-an-offline-check")
    extra = dict(VARIANTS[variant])
    if "real" in extra:
        extra["real"] = {**extra["real"], "confirmed_at": time.time()}
    blueprint = generator.build({**BASE, **extra})
    seen = {}
    for atom in blueprint.blueprints:
        names = skills_of(atom.module)
        if not names:
            continue
        # the MCP server's address (the class's name), and the module's own (its instance name when it has one)
        called_at, served_at = atom.module.__name__, atom.instance_name or atom.module.__name__
        seen[served_at] = names
        assert called_at == served_at, f"{variant}: the agent calls {names} at '{called_at}/...' and the module answers at '{served_at}/...'"
    # the tools the agent is told to use for "What do you see?" are among them
    listed = {name for names in seen.values() for name in names}
    assert {"detect", "describe_picture"} <= listed if variant != "mock connection" else True, (variant, sorted(listed))
    if variant == "simulated, camera trusted":
        assert {"scan_objects", "pick_object", "object_positions", "describe_picture"} <= listed, sorted(listed)


def test_scene_registration_is_the_apps_under_the_stock_name():
    # the name of the DimOS module the app extended until #5204; what it extends now is DimOS's localize
    from dimos.manipulation.manipulation_localize import ManipulationLocalize as Stock

    from tulipulation import perception_tester as pt

    assert pt.SceneRegistration.__name__ == "ObjectSceneRegistrationModule" and issubclass(pt.SceneRegistration, Stock) and pt.SceneRegistration is not Stock
    blueprint = generator.build({**BASE, "trust_mount": True})
    atoms = [a for a in blueprint.blueprints if a.module.__name__ == "ObjectSceneRegistrationModule"]
    assert len(atoms) == 1 and atoms[0].module is pt.SceneRegistration and atoms[0].instance_name is None
