"""Pick the block with DimOS's skills, move about with it, place it in the bin: where is the block after each step?

    <venv python> tests/manual/pick_hold.py [tries]
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stories"))

from conftest import Dimos  # noqa: E402

PROMPTS = ["blue cube", "brown box", "red can", "black box"]
dimos = Dimos()
for attempt in range(int(sys.argv[1]) if len(sys.argv) > 1 else 2):
    dimos.rpc("mujocosimmodule", "reset")
    time.sleep(1.0)
    dimos.rpc("manipulationskills", "go_home")
    time.sleep(2.5)
    found = dimos.rpc("objectsceneregistrationmodule", "scan_objects", PROMPTS)["metadata"]["objects"] or dimos.rpc("objectsceneregistrationmodule", "scan_objects", PROMPTS)["metadata"]["objects"]
    cube = next(o for o in found if o["name"] == "blue cube")
    out: dict = {"try": attempt}

    def where(label: str) -> None:
        time.sleep(1.2)
        b = dimos.bodies()["block35"]
        out[label] = [round(v, 3) for v in b[:3]]

    out["pick"] = str(dimos.rpc("pickandplacemodule", "pick_object", cube["object_id"]).get("message"))[:120]
    where("after_pick")
    out["fingers"] = {k: round(v, 4) for k, v in dimos.joints().items() if "joint" not in k}
    for step in sys.argv[2:] or ["go_init", "go_home"]:
        if step == "-":
            continue
        if step.startswith("joints:"):   # move_to_joints keeps the gripper as it is
            out[step] = str(dimos.rpc("manipulationskills", "move_to_joints", step[7:]).get("message"))[:60]
        else:
            out[step] = str(dimos.rpc("manipulationskills", step).get("message"))[:60]
        where("after_" + step)
    for z in (0.08, 0.07, 0.09):
        answer = dimos.rpc("pickandplacemodule", "place_at", 0.17, 0.0, z)
        out[f"place_{z}"] = str(answer.get("message"))[:150]
        if "Place complete" in out[f"place_{z}"]:
            break
    where("after_place")
    print(json.dumps(out), flush=True)
