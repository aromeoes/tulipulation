"""Story T4 (headset teleop), everything short of a headset: the WebXR page is served over HTTPS, and controller
poses and buttons sent the way the headset's page sends them (LCM messages on the module's websocket) move the
simulated arm, work the gripper and drive the episode recorder."""

from __future__ import annotations

import json
import math
import ssl
import threading
import time
import urllib.request

import pytest
from websockets.sync.client import connect

from conftest import OUT, SCREENS, api, cut_wait, open_project, point, rotation_between, scene_rect, story_project, wait_until

#: The teleop page's port of the Desktop under test, as its app says it (8453 unless that Desktop was started with
#: TULIPULATION_HEADSET_PORT): never another Desktop's, whose teleop page may be driving a real arm.
def port() -> int:
    return int(api("GET", "host")["headset_port"])


class Controller:
    """Stands in for the headset page: sends the right (and left) controller's pose and buttons at 50 Hz."""

    def __init__(self) -> None:
        from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
        from dimos.msgs.sensor_msgs.Joy import Joy

        self.PoseStamped, self.Joy = PoseStamped, Joy
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        self.ws = connect(f"wss://127.0.0.1:{port()}/ws", ssl=context)
        self.position = [0.0, 1.2, -0.3]   # WebXR space: x right, y up, z toward the user
        self.orientation = [0.0, 0.0, 0.0, 1.0]
        self.grip, self.trigger, self.b, self.left_y = 0.0, 0.0, 0, 0
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        while self.running:
            for hand in ("right", "left"):
                pose = self.PoseStamped(frame_id=hand, position=list(self.position), orientation=list(self.orientation))
                self.ws.send(pose.lcm_encode())
                right = hand == "right"
                buttons = [int(self.trigger > 0.5 and right), int(self.grip > 0.5 and right), 0, 0, 0, self.b if right else self.left_y, 0]
                joy = self.Joy(frame_id=hand, axes=[0.0, 0.0, self.trigger if right else 0.0, self.grip if right else 0.0], buttons=buttons)
                self.ws.send(joy.lcm_encode())
            time.sleep(0.02)

    def glide(self, delta, seconds=2.0):
        start = list(self.position)
        steps = int(seconds / 0.02)
        for i in range(1, steps + 1):
            self.position = [start[k] + delta[k] * i / steps for k in range(3)]
            time.sleep(0.02)

    def press(self, attribute: str, seconds: float = 0.4) -> None:
        setattr(self, attribute, 1)
        time.sleep(seconds)
        setattr(self, attribute, 0)
        time.sleep(0.4)

    def close(self) -> None:
        self.running = False
        self.thread.join(timeout=2)
        self.ws.close()


def tip(dimos):
    return dimos.rpc("manipulationmodule", "door_status")["tip"]


@pytest.fixture(scope="module")
def headset(page, dimos):
    project = story_project()
    open_project(page, dimos, project)
    if not api("GET", f"projects/{project['id']}").get("headset"):
        page.click('[data-tab="vr"]')
        page.click("#vr-start")   # turns it on and restarts the project
        page.wait_js("!tulip.ready", 20)
    cut_wait(page, "tulip.ready && Object.values(tulip.modsAll()).includes('ArmTeleopModule')", 400, "the project with headset teleop")
    page.click('[data-tab="vr"]')
    yield page
    page.click('[data-tab="kb"]')


def test_T4_headset_page_is_served_over_https(headset, dimos):
    page = headset
    url = page.wait_js("document.getElementById('vr-url').textContent", 15, "the headset address")
    assert url.startswith("https://") and url.endswith(f":{port()}/teleop"), url
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(f"https://127.0.0.1:{port()}/teleop", context=context, timeout=10) as response:
        body = response.read().decode()
    assert response.status == 200 and "xr" in body.lower()
    page.wait_js("document.getElementById('vr-state-txt').textContent === 'Waiting for a headset'", 10)
    page.shot(SCREENS / "headset-waiting.png")
    point(page, "#vr-url", 3.0, "open this in the headset")
    point(page, "#vr-state", 2.5, "connection state")


def test_T4_controller_moves_the_arm_gripper_and_episodes(headset, dimos):
    page = headset
    project = page.js("tulip.state().project")
    dimos.rpc("manipulationskills", "go_init")
    time.sleep(2.0)
    results = {}
    controller = Controller()
    try:
        time.sleep(1.0)
        page.wait_js("document.getElementById('vr-state-txt').textContent === 'Headset connected'", 10)
        page.shot(SCREENS / "headset-connected.png")
        point(page, "#vr-state", 2.5, "headset connected")
        # without the grip nothing follows
        start = tip(dimos)
        controller.glide([0.0, 0.0, -0.06], 1.0)
        controller.glide([0.0, 0.0, 0.06], 1.0)
        assert math.dist(tip(dimos)["position"], start["position"]) < 0.005, "the arm moved without the grip held"
        # grip held: the arm follows the controller
        controller.grip = 1.0
        time.sleep(0.6)
        point(page, scene_rect(page, "arm") or "#mainbox", 2.5, "grip held: the arm follows the controller")
        moves = {}
        for name, delta in (("left", [-0.06, 0.0, 0.0]), ("right", [0.06, 0.0, 0.0]), ("down", [0.0, -0.05, 0.0]), ("up", [0.0, 0.05, 0.0])):
            before = tip(dimos)["position"]
            controller.glide(delta, 2.0)
            # the arm follows at its own speed (the simulated B601 turns its first joints at 0.2 rad/s): it is
            # measured once it has come to rest, not after a fixed second (from the start pose of 2026-11-20 the
            # arm was still on its way back from "left" when "right" was read)
            after = tip(dimos)["position"]
            for _ in range(16):
                time.sleep(0.5)
                now = tip(dimos)["position"]
                if math.dist(now, after) < 0.0004:
                    break
                after = now
            moves[name] = [round((after[i] - before[i]) * 100, 2) for i in range(3)]
        results["moves_cm"] = moves
        assert moves["left"][1] > 1.5 and moves["right"][1] < -1.5, f"left / right did not follow: {moves}"
        assert moves["down"][2] < -1.5 and moves["up"][2] > 1.0, f"down / up did not follow: {moves}"
        # rotation: turning the controller about its vertical axis turns the hand
        q0 = tip(dimos)["orientation"]
        for i in range(1, 51):
            half = math.radians(25) * i / 50 / 2
            controller.orientation = [0.0, math.sin(half), 0.0, math.cos(half)]
            time.sleep(0.02)
        time.sleep(1.2)
        axis, angle = rotation_between(q0, tip(dimos)["orientation"])
        results["rotation"] = {"axis": [round(v, 2) for v in axis], "deg": round(angle, 1)}
        assert angle > 10, f"the hand turned only {angle:.1f} degrees"
        # the trigger works the gripper
        opened = dimos.joints()["arm/finger_left"]
        controller.trigger = 1.0
        time.sleep(2.0)
        point(page, "#pose", 2.5, "trigger: the gripper closes")
        squeezed = dimos.joints()["arm/finger_left"]
        controller.trigger = 0.0
        time.sleep(2.0)
        released = dimos.joints()["arm/finger_left"]
        results["gripper_m"] = [opened, squeezed, released]
        assert abs(squeezed - opened) > 0.01 and abs(released - opened) < 0.006, f"trigger: {results['gripper_m']}"
        controller.grip = 0.0
        time.sleep(0.5)
        # letting go of the grip: the arm stays
        still = tip(dimos)["position"]
        controller.glide([0.05, 0.0, 0.0], 1.0)
        assert math.dist(tip(dimos)["position"], still) < 0.005
        # B starts and stops an episode; the app follows and saves it
        count = len(api("GET", f"projects/{project}/episodes")["episodes"])
        controller.press("b")
        wait_until(lambda: dimos.rpc("episodes", "get_status")["state"] == "recording", 5, "B to start an episode")
        page.wait_js("tulip.state().recording && document.getElementById('band-what').textContent === 'RECORDING'", 6)
        point(page, "#band", 2.5, "B: an episode starts")
        controller.grip = 1.0
        controller.glide([-0.04, 0.0, 0.0], 1.5)
        controller.grip = 0.0
        controller.press("b")
        wait_until(lambda: dimos.rpc("episodes", "get_status")["state"] == "idle", 5, "B to stop the episode")
        saved = wait_until(lambda: len(api("GET", f"projects/{project}/episodes")["episodes"]) == count + 1 and api("GET", f"projects/{project}/episodes")["episodes"][-1], 20, "the headset episode to be saved")
        assert saved["note"] == "recorded from the headset" and saved["exists"] and saved["duration"] > 1.5
        point(page, "#rlist .rrow", 2.5, "B again: saved")
        # Y discards
        discarded = dimos.rpc("episodes", "get_status")["episodes_discarded"]
        controller.press("b")
        wait_until(lambda: dimos.rpc("episodes", "get_status")["state"] == "recording", 5, "B to start")
        controller.press("left_y")
        wait_until(lambda: dimos.rpc("episodes", "get_status")["state"] == "idle", 5, "Y to discard")
        assert dimos.rpc("episodes", "get_status")["episodes_discarded"] == discarded + 1
        time.sleep(2.5)
        assert len(api("GET", f"projects/{project}/episodes")["episodes"]) == count + 1 and not page.js("tulip.state().recording")
    finally:
        controller.close()
        (OUT / "T4_injected.json").write_text(json.dumps(results, indent=1))
    page.wait_js("document.getElementById('vr-state-txt').textContent === 'Waiting for a headset'", 10)
