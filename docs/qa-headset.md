# Owner QA: headset teleop (story T4)

Status: **built, ready for owner QA**. Tested without a headset: the WebXR page is served over HTTPS, and controller
poses and buttons sent the way the headset page sends them move the simulated B601, work its gripper and drive the
recorder (`tests/stories/test_headset.py`, numbers in `tests/out/T4_injected.json`). Not tested: a real Quest.

Which path: **DimOS's local WebXR teleop** (`dimos/teleop/webxr`, `ArmTeleopModule`, the one the `teleop-webxr-*` and
Quest collection blueprints use). Hosted teleop and the teleop broker are not used and nothing connects to them.

| What | Value |
|---|---|
| Address for the Quest | `https://legion-omarchy.tailca0707.ts.net:8453/teleop` (the Headset tab shows it; port 8453 because 8443 is taken on this machine) |
| Arm follows | the **right** controller, while its **grip** is held (position and rotation) |
| Gripper | right **trigger**: squeeze closes, release opens |
| Episodes | right **B**: start / stop (the app saves it as "Episode N", note "recorded from the headset"); left **Y**: discard |

## Steps

| # | Do | Expect |
|---|---|---|
| 1 | `cd ~/dimos/dim-playground/tulipulation-app && desktop/run.sh start`, open `http://127.0.0.1:5575/?app=tulipulation` (from the Mac: `ssh -N -L 5575:127.0.0.1:5575 tule@legion-omarchy`, then `http://localhost:5575/?app=tulipulation`) | Tulipulation, Open project |
| 2 | Open a project (for example "Story bench", B601). Teleop panel, **Headset** tab, **Turn on headset teleop** | The project restarts (about 30 s). The tab shows the address and "Waiting for a headset" |
| 3 | The Quest must reach port 8453 of the Legion. On the tailnet: if the page does not load, allow the port once in your own terminal: `sudo ufw allow in on tailscale0 to any port 8453 proto tcp` (I did not change the firewall) | |
| 4 | In the Quest browser open the address. The page uses DimOS's self-signed certificate: choose Advanced, Proceed (once). Optional, for no warning: `tailscale cert --cert-file ~/dimos/dim-playground/desktop-home/dimos/assets/teleop_certs/cert.pem --key-file ~/dimos/dim-playground/desktop-home/dimos/assets/teleop_certs/key.pem legion-omarchy.tailca0707.ts.net`, then turn headset teleop off and on | DimOS's teleop page |
| 5 | Press the page's button to enter VR | The Headset tab says "Headset connected" |
| 6 | Hold the right grip and move your hand slowly | The arm in the 3D view and the wrist picture follow. Check: left / right, up / down, forward / back go the right way |
| 7 | Still holding the grip, turn your wrist | The gripper turns the same way |
| 8 | Squeeze and release the right trigger | The gripper closes and opens |
| 9 | Let go of the grip and move your hand | The arm stays where it is |
| 10 | Press B, do something, press B again | The band says RECORDING, then an episode appears in Recordings for the current task |
| 11 | Press B, then Y on the left controller | Recording stops and no episode is added |
| 12 | Press E-STOP in the app while holding the grip | The arm holds; nothing moves until Clear E-STOP |
| 13 | Repeat 2 to 9 with a project on the xArm7 and one on the OpenYAM (New project, choose the arm) | Same behaviour (not run by me with injected data for these two arms) |

## Known

| Item | Detail |
|---|---|
| The B601 lags | Its first three joints turn at 0.2 rad/s. In the injected test a 6 cm hand move in 2 s gave 3.5 cm, 5 cm down gave 3.6 cm. Move slowly |
| Rotation | 25 degrees asked, 24.9 measured |
| Zero pose button | Not configured (`zero_button` unset) |
| Keyboard while in VR | The headset has priority over the keyboard jog and over planned moves while the grip is held |
