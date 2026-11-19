"""The agent as a new user meets it, on each arm: a fresh project, not calibrated, calibrate from the notice,
then the usual requests and some free ones. Everything said and done goes to tests/out/agent_walk_<arm>.json
with the simulator's truth beside it, to be read by a person. Uses the OpenAI key from the keyring (never printed).

    <venv python> tests/manual/agent_walk.py [b601 xarm7 openyam]
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "stories"))

from browser import Browser  # noqa: E402
from conftest import APP, OUT, SCREENS, Dimos, api, calibrate_through_page, call, open_project  # noqa: E402
from test_slice3 import chat, in_bin, keyring_key  # noqa: E402

REQUESTS = [
    "What do you see?",
    "Where is the red can?",
    "Pick up the block",
    "Put it in the bin",
    "Open the gripper",
    "Go home",
    "What can you do?",
    "Pick up the screwdriver",
]


def main() -> int:
    key = keyring_key()
    if not key:
        print("no key in the keyring")
        return 1
    dimos = Dimos()
    with Browser.launch() as browser:
        page = browser.open(APP, 1440, 900)
        page.wait_js("!!window.tulip", 30)
        made: list[str] = []
        for arm in sys.argv[1:] or ["b601", "xarm7", "openyam"]:
            log: dict = {"arm": arm, "turns": []}
            project = api("POST", "projects", {"name": f"Walk {arm} {int(time.time()) % 100000}", "arm": arm, "cameras": [{"type": "oak"}]})
            made.append(project["id"])
            api("POST", f"projects/{project['id']}/key", {"api_key": key})
            page.goto(APP)
            open_project(page, dimos, project)
            page.wait_js("tulip.mods().agent && !document.getElementById('chat').hidden", 60, "the agent")
            log["notice"] = page.js("!document.getElementById('calib-need').hidden && document.getElementById('calib-need-txt').textContent")
            blind = chat(page, dimos, "What do you see?", seconds=120)
            log["blind"] = {"calls": blind["calls"], "answer": blind["answer"]}
            t0 = time.time()
            try:
                result = calibrate_through_page(page, 0, opener="#calib-need-go")
                log["calibration"] = {"seconds": round(time.time() - t0), "error_mm": result.get("error_mm"), "message": result.get("message")}
            except Exception as error:
                log["calibration"] = {"failed": str(error)[:300]}
                (OUT / f"agent_walk_{arm}.json").write_text(json.dumps(log, indent=1))
                continue
            page.wait_js("tulip.ready && tulip.mods().agent && tulip.mods().pick", 180, "the run with the seeing skills")
            page.pump(3.0)
            for text in REQUESTS:
                before = dimos.bodies()
                t0 = time.time()
                try:
                    reply = chat(page, dimos, text, seconds=360)
                except Exception as error:
                    log["turns"].append({"ask": text, "error": str(error)[:300]})
                    continue
                time.sleep(2.5)
                after = dimos.bodies()
                entries = reply["entries"]
                log["turns"].append({
                    "ask": text, "seconds": round(time.time() - t0),
                    "calls": [f"{e['tool']}({json.dumps(e.get('args'))[:120]})" for e in entries if e["kind"] == "call"],
                    "results": [e["text"][:240] for e in entries if e["kind"] == "result"],
                    "checks": [e["text"] for e in dimos.rpc("agentchat", "chat_since", 0)["entries"] if e["kind"] == "check"][-2:],
                    "answer": reply["answer"][:700],
                    "truth": {name: {"moved_cm": round(100 * sum((after[name][i] - before[name][i]) ** 2 for i in range(3)) ** 0.5, 1), "z": round(after[name][2], 3), "in_bin": in_bin(after[name])} for name in ("block35", "box_tall", "can_small") if name in after},
                    "gripper": {k: round(v, 4) for k, v in dimos.joints().items() if "joint" not in k},
                })
                (OUT / f"agent_walk_{arm}.json").write_text(json.dumps(log, indent=1))
            page.shot(SCREENS / f"agent-walk-{arm}.png")
            print(arm, "done", flush=True)
        dimos.stop()
        # take the walk's own projects away again (their answers are in tests/out)
        import cleanup
        from conftest import wait_until
        wait_until(lambda: not dimos.active().get("running"), 60, "the last project to stop")
        for project_id in made:
            cleanup.remove_project(project_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
