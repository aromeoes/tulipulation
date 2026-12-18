# Tulipulation in Docker (simulation)

One image runs what `desktop/run.sh start` runs: the app's own DimOS Desktop, the DimOS gateway it starts, the zenoh
hub, and the app. Written and tested on 2026-11-18 on `omarchy` (20 cores, RTX 3070 Ti 8 GB, Docker 29.7.2), in two
rounds: first without a GPU in the container, then with the GPU after nvidia-container-toolkit 1.20.1 was installed
(NVIDIA driver 615.78.08, CDI spec in `/etc/cdi/nvidia.yaml`). Each number below says which round it is from.

**2026-12-18: the image runs DimOS `main` at `c1ff37f820`** (2026-12-03, gateway API 9.4.0), the commit the app is
ported to (`README.md`, "The DimOS it runs on"), with the `yolo` extra. Until then it pinned `desktop-gateway-v8.5.1`,
which lacks two modules the app imports (`dimos.manipulation.manipulation_localize`,
`dimos.simulation.engines.mujoco_arm_connection`), so every project launch failed. The open OpenYAM pull requests the
Legion's DimOS has on top of that commit are not in the image: they are the real arm's fixes (gains, gravity model,
learned controller) and a jog fix, and the image is simulation only. Before the change, on the Legion without Docker:
the image's steps (fetch by commit id, `uv sync --frozen` with uv 0.13.1, the data step; the recorder's build is in
DimOS's binary cache), then `entrypoint.sh` in a network, PID and mount namespace of its own with no GPU, and
`docker/smoke_check.py` against it: 8 of 8 steps passed (B601 project running 167 s after the click on empty caches,
joints and camera pictures in the page, the jog moved the arm, stop). The measurements below are from the image on the
old tag (2026-11-18) unless a line says otherwise.

## What is in the image

| Part | Version | Where | How it gets there |
|---|---|---|---|
| Base | `nvidia/cuda:12.8.1-runtime-ubuntu24.04` (digest pinned) | | matches torch 2.7.1+cu128 from DimOS's lock file |
| DimOS | `main` at commit `c1ff37f820` (2026-12-03, gateway API 9.4.0; checked at build) | `/opt/dimos` | `git fetch` of that commit by its id (it has no tag), then `uv sync --frozen` with the extras of the manual install (manipulation, mapping, apriltag, cuda, learning, yolo), Python 3.12.15, uv 0.13.1 |
| DimOS data | `xarm_grasp_sim` | `/opt/dimos/data` | DimOS's own loader (git LFS) at build. The YOLO-E weights are no data set on this DimOS: Ultralytics downloads them at their first use, into the cache volume |
| Recorder | `dimos-memory-recorder` | `/nix/store` (72 MB, no nix in the image) | DimOS's own build command (`nix build path:.`) in a build stage; only its closure is copied |
| Desktop | v0.2.279 (sha256 checked) | `/opt/desktop/dimos-desktop` | the binary `install.sh` downloads; `setup` is not run (no boot service) |
| App | this repository | `/opt/tulipulation` | copied last; `uv pip install -e` into DimOS's environment; linked into the Desktop home at start |
| Rendering | libglvnd + NVIDIA EGL vendor file, Mesa EGL and OSMesa (llvmpipe) | | apt |

System packages are DimOS's list (`docs/installation/ubuntu.md`) plus the OpenGL libraries, `tini`, `socat`,
`iproute2`, `procps`, `python3` (the app's server). Everything runs as user `tulip` (uid 1000), not root.

`tulipulation/host.py` (DimOS must not change the host at start) comes with the app package and needs nothing extra:
there is no `sudo` in the image, and the compose file gives the limits DimOS checks for (`memlock`, `/dev/shm`).

## Build and run

```bash
docker compose up -d --build                                              # with the GPU, as a CDI device (see "GPU")
docker compose -f docker-compose.yml -f docker-compose.cpu.yml up -d --build   # without
# then http://127.0.0.1:5575/?app=tulipulation
docker compose logs -f        # the entrypoint's lines start with "tulipulation:"
docker compose down           # stops and removes the container; the volumes stay
```

Plain Docker, the same thing:

```bash
# (run once on omarchy without the --device line: healthy after 5 s, page 200, exit code 0 on stop)
docker build -t tulipulation .
docker network create tulipulation-net
docker run -d --name tulipulation --network tulipulation-net --device nvidia.com/gpu=all \
  --shm-size 2g --ulimit memlock=-1:-1 --stop-timeout 60 \
  -p 127.0.0.1:5575:5575 -v tulipulation-data:/data -v tulipulation-cache:/cache tulipulation
```

| Measured on omarchy | |
|---|---|
| First build, nothing cached, `nice -n 15` | 744 s (12 min 24 s): Python environment 123 s, recorder 81 s (in parallel), apt 35 s, DimOS data 27 s, writing and unpacking the image 481 s |
| Rebuild after a change in the app or the entrypoint | 2 to 3 s |
| Image size | 8.9 GB compressed; about 17.5 GB unpacked (Python environment 13 GB, CUDA base 3.1 GB). `docker images` shows 26.6 GB because Docker's containerd store counts both |
| Start to healthy | about 5 s, also on empty volumes |
| Project launch (B601, one camera) | 25 to 40 s, with or without the GPU |
| `docker stop` | 1.9 s with a project running, 0.7 s idle; exit code 0 |

The CUDA `runtime` base repeats libraries that torch's wheels already carry. `--build-arg CUDA_IMAGE=nvidia/cuda:12.8.1-base-ubuntu24.04`
would save about 3 GB. Not tried.

## Variables

| Variable | Default | What |
|---|---|---|
| `TULIP_PORT` | `5575` | Port of the page, the app's API, the gateways and the WebRTC signalling, inside the container |
| `TULIP_SHELL_PORT` | `TULIP_PORT + 1` | Desktop's shell tool (its installer terminal). The app does not use it; not published by default |
| `TULIP_DATA_DIR` | `/data` | Projects, episodes, recordings, datasets, Desktop's config and state, logs |
| `TULIP_CACHE_DIR` | `/cache` | Model and asset caches (also the processes' `HOME`) |
| `TULIP_PASSWORD` or `TULIP_PASSWORD_FILE` | empty | Desktop's own login, 12 characters or more. See "Who may open it" |
| `OPENAI_API_KEY` or `OPENAI_API_KEY_FILE` | empty | The agent's key for every project. Empty: a project can carry its own (pasted in the page, kept in the data volume, mode 0600). The blueprint reads the key from the file: Desktop does not pass `OPENAI_API_KEY` itself to what it launches, so a plain variable is put into a file in `/dev/shm` by the entrypoint (the `_FILE` form was checked on AWS, the plain form was not) |
| `TULIP_MUJOCO_GL` | `auto` | `egl`, `osmesa`, or `auto`: EGL if a context can be made, else OSMesa |
| `TULIP_RENDER_THREADS` | half the cores, 2 to 4 | Threads of the software renderer when no GPU is visible |
| `TULIP_SIM_CAMERA_HZ` | with a GPU: unset (the blueprint's 30). Without: `5` | Camera pictures a second, shared between a project's cameras (whole numbers, at least 1 per camera) |
| `TULIP_SIM_SHADOWS` | with a GPU: unset (shadows). Without: `0` | `0`: the bench's lights cast no shadows in the camera pictures. See "Without a GPU" |
| `TULIP_ICE_SERVERS` | empty | JSON list of STUN / TURN servers in the browser's `RTCIceServer` shape, for example `[{"urls":["stun:stun.cloudflare.com:3478"]}]` |
| `TULIP_ICE_RELAY_ONLY` | `0` | `1`: every connection goes through TURN |
| `TULIP_CF_TURN_KEY_ID`, `TULIP_CF_TURN_TOKEN_FILE` | empty | Cloudflare TURN: Desktop mints credentials per connection (the token is read from the file) |
| `TULIP_HUB_PORT`, `TULIP_SCOUT_ADDR` | `7477`, `224.0.0.224:7476` | The zenoh hub's loopback port and the private scouting group, as in `desktop/run.sh` |

Compose only: `TULIP_PUBLISH` (host address to publish on, default `127.0.0.1`) and `TULIP_HOST_PORT` (default `5575`).

Nothing secret is in the image or the repository. The entrypoint never prints a key or a password, takes the password
out of the environment before it starts Desktop (Desktop keeps a salted hash in `secrets.yaml`), and hands the
password to Desktop on stdin. A value given as a plain variable is still visible in `docker inspect`; use the `_FILE`
form with a Docker secret to avoid that.

## Volumes

| Volume | Mounted at | Holds | Size seen |
|---|---|---|---|
| `tulipulation-data` | `/data` | `desktop-home/` (config.yaml, secrets.yaml, `data/apps/tulipulation/projects`, `recordings/`, `datasets/`, Desktop's state), `logs/dimos` | 4.6 GB after the GPU tests (most of it recordings and the last session) |
| `tulipulation-cache` | `/cache` | `home/.cache/dimos/robot_assets` (arm models, fetched at the first launch of each arm, 1.1 GB), `home/.cache/dimos/isolated-python` and `home/.cache/uv` (Python environments DimOS makes at run time, about 18 GB between them), Hugging Face models (`HF_HOME=/cache/huggingface`, OWLv2, 0.6 GB), `ultralytics/mobileclip_blt.ts` (0.6 GB) | 20 GB after the GPU tests |

The recorder writes about 11 MB/s into the data volume while a project runs (build-notes, problem 11). The session
file is deleted at the next launch.

`/opt/dimos/mobileclip_blt.ts` is a link into the cache volume, because ultralytics downloads that file into the
working folder. Checked: the download followed the link and the file is in the volume.

## Networking

The container has its own network namespace on its own bridge (`tulipulation-net`). Host networking is not needed and
not used.

### Ports

| Port | Protocol | Publish? | What |
|---|---|---|---|
| 5575 (`TULIP_PORT`) | TCP | **yes, the only one** | The page, the app's API, the dimos gateway, Desktop's API, and the signalling of the live link (`POST /zenoh-gateway/offer`, plain HTTP) |
| 5576 | TCP | no | Desktop's shell tool. Not used by the app |
| an ephemeral UDP port per browser connection | UDP | cannot be published | The live link itself (WebRTC). See below |
| 8453 | TCP (HTTPS, self-signed) | only for headset teleop | DimOS's WebXR page, when a project turns the headset on. Not tested here |
| 7477, 9995, zenoh scouting on `lo` | | no | The hub, the agent's MCP server, DimOS's bus: loopback inside the container |

### How topics and video reach the browser

Checked in Desktop's docs, in the source of the zenoh-gateway Desktop embeds (`dimensionalOS/zenoh-gateway`, 0.5.x),
and with a browser:

- Every live topic (joint states, tf, camera pictures, the jog commands going back) travels over **WebRTC**: data
  channels, and H.264 video tracks for image topics. There is no websocket or HTTP fallback. Not WebTransport.
- Signalling is one HTTP request on the page's own origin (`POST /zenoh-gateway/offer`; the answer carries all of the
  gateway's candidates). It passes any HTTP reverse proxy.
- The media is **UDP, peer to peer**. For each browser connection the gateway binds a UDP socket on a port the kernel
  picks (`0.0.0.0:0` and `127.0.0.1:0`). zenoh-gateway can pin a port range (`udp_ports`), but Desktop 0.2.279 has no
  setting for it: its `zenoh_gateway:` keys are `enabled`, `hardware_encode`, `ice_servers`, `relay_only`,
  `cloudflare_turn`, `turn_ttl`, `external_port` and two encoder timeouts.
- So in a container on a bridge the gateway's own candidates are `172.18.0.2:<port>` and `127.0.0.1:<port>`, which
  only the Docker host can reach. A browser anywhere else needs a STUN or TURN server (`TULIP_ICE_SERVERS`, or
  Cloudflare TURN).

| Browser is | ICE servers | Result | Checked how |
|---|---|---|---|
| on the Docker host, port on `127.0.0.1` | none | connected, to the gateway's bridge address `172.18.0.2` | Chromium in the host's network namespace |
| on another machine, HTTP only (an SSH tunnel to the port) | none | page loads; the live link stays in "checking" for good | Chromium on the Legion; the answer listed only `172.18.0.2` and `127.0.0.1` |
| the same | `stun:stun.cloudflare.com:3478` | **connected**, public address to public address, 8 kB received in the first seconds | the same; the two machines are on different internet connections |
| any, through TURN (`TULIP_CF_TURN_*` or a `turn:` entry) | TURN | should connect from anywhere, also where UDP is blocked (TURN over TCP 443) | **not checked** (no TURN account at hand) |

What this means for public hosting:

- **An HTTP-only reverse proxy or a Cloudflare tunnel is enough for the page and the signalling, and never for the
  live data.** The SSH tunnel above is the same situation: HTTP gets through, UDP does not.
- With a STUN server set, the browser and the container find each other directly through both NATs. No UDP port is
  published; the container only sends outbound UDP. It worked for the one pair of networks tried. It fails when either
  side is behind a symmetric NAT or a network that blocks UDP (some offices, some mobile carriers). The browser then
  shows the page with dead panels.
- TURN is the dependable answer for strangers on the internet. Desktop has Cloudflare TURN built in (set
  `TULIP_CF_TURN_KEY_ID` and mount the API token as a file) and takes any `turn:` server in `TULIP_ICE_SERVERS`.
  Camera video then goes through the relay and is billed by it.
- With direct connections the browser learns the host's public address, and the host learns the browser's.

Not checked: a real domain behind Traefik or Cloudflare (only the SSH tunnel, which also changes the port the browser
sees), HTTPS at the proxy, TURN, more than one browser at a time from outside.

### Who may open it

Desktop's page includes a terminal. Desktop itself only has two states: loopback only, or every address with a
password.

| `TULIP_PASSWORD` | What the container does | Login |
|---|---|---|
| empty (default) | Desktop stays on the loopback. A TCP forwarder (`socat`) listens on the container's own address and passes connections to it, so Desktop sees every caller as local (as with an SSH tunnel) | **none**. Publish only on `127.0.0.1`, a tailnet address, or behind a proxy that authenticates |
| set | The entrypoint sets it through Desktop's API (`POST /api/auth/network` from the loopback) and restarts Desktop, which then listens on `0.0.0.0`. Other machines get a login page (HTTP 401 until then; `/healthz` stays open) | Desktop's own |

Both were tested: without a password the page answers 200; with one, 401 without the session cookie, 200 after
`POST /api/auth/login`, 401 for a wrong password. Removing the variable puts Desktop back on the loopback at the next
start. The health check runs inside the container on the loopback and works in both modes.

The forwarder listens on the addresses the container has when it starts. A network attached later
(`docker network connect`) is not covered until a restart.

### Isolation from another DimOS on the host

DimOS RPC over zenoh is not separated by domain, and DimOS peers find each other by multicast on the loopback
(build-notes, problem 1). In the container that loopback is the container's own. Checked on omarchy with the
`microduck-world` and `galaxea-world` stacks running on the host:

| Check | Result |
|---|---|
| Multicast memberships for the scouting group `224.0.0.224` | host: on `lo` only; container: on its own `lo` only |
| UDP to `224.0.0.224:7446`, `:7476` and LCM's `239.255.76.67:7667` on the bridge, heard from the host side, project running | none in 8 to 15 s each |
| The same groups heard inside the container on `eth0` | none |
| A zenoh peer started inside the container on the default group, every interface | 1 peer (the container's own Desktop), keys only under `dimos-domains/tulipulation-sim/` and the container's Desktop namespace. Nothing of the host's |
| The same peer on the private group (control) | 11 peers, the app's topics |
| Host units (`microduck-world`, `microduck-world-gateway`, `galaxea-world`, `galaxea-gateway`) before and after | same state, start time, PID and restart count (0) |
| `microduck-world`'s own log during the tests | three "sim loop behind real time" warnings in one 30 s window (11 camera renders skipped). The log has 205 of them over the past weeks; whether the tests' CPU load caused these three is not known |

Not done: a zenoh peer on the host looking for the container. It would have joined the live stacks' bus.

## GPU

The host needs the NVIDIA driver and **nvidia-container-toolkit**. There are two ways to hand the GPU to a container,
and which one works depends on how the toolkit was set up:

| Form | Plain Docker | Compose | Works when |
|---|---|---|---|
| **CDI device** (what `docker-compose.yml` uses) | `--device nvidia.com/gpu=all` | `devices: ["nvidia.com/gpu=all"]` on the service | A CDI spec exists (`nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`). Nothing in Docker's configuration changes and Docker is not restarted. **This is omarchy's setup** |
| NVIDIA runtime | `--gpus all` | `deploy.resources.reservations.devices` with `driver: nvidia` | Docker's runtime was configured (`nvidia-ctk runtime configure --runtime=docker`) and Docker was restarted, which restarts every container on the host |

On omarchy `--gpus all` fails with "AMD CDI spec not found" (before the toolkit was installed: "failed to discover GPU
vendor from CDI: no known GPU vendor found"). For a host set up the other way, replace the `devices:` line in the
compose file with:

```yaml
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
```

The CDI spec lists the driver's files by version. After a driver update on the host, generate it again, or the
container will not start.

The image sets `NVIDIA_VISIBLE_DEVICES=all` and `NVIDIA_DRIVER_CAPABILITIES=all` (they matter for the runtime form;
the CDI spec carries everything by itself). It has both the NVIDIA and the Mesa EGL vendor files; MuJoCo picked the
NVIDIA device without help (`MUJOCO_EGL_DEVICE_ID` chooses, should it ever pick wrong).

| Measured on omarchy with the GPU (RTX 3070 Ti, 8 GB) | |
|---|---|
| Entrypoint | `GPU: NVIDIA GeForce RTX 3070 Ti, 8192 MiB; MuJoCo renders with egl` |
| torch | `2.7.1+cu128`, `cuda.is_available()` true |
| MuJoCo's EGL context | vendor "NVIDIA Corporation", renderer "NVIDIA GeForce RTX 3070 Ti/PCIe/SSE2" (llvmpipe without the GPU) |
| One 640x480 colour + depth picture | 2.9 ms (85 ms in software) |
| Simulation speed | real time: a 6.0 s planned move has settled 7.2 s after the call. Keyboard jog: 1.8 to 3.4 cm per 2.5 s key hold, as on the Legion |
| Camera | 30 pictures a second published in the container; about 10 a second drawn in the page for one camera, 8 in 3 s each for three (the same limit as on the Legion: raw pictures through the gateway) |
| GPU memory of the container | 844 MiB with a project running; 2.7 GB with perception loaded (OWLv2 and the segmenter). The host's other DimOS stack held about 0.95 GB; the whole card peaked at 4.4 GB of 8 |
| CPU | about 1.3 cores with a project running and no page open |
| Calibration (H5) | 12 views, reprojection 0.38 px; 0.8 mm and 0.2 degrees from the simulator's truth |
| Pick (V5, no agent) | `scan_objects` finds the bench's things, `pick_object` on the block: "Pick complete" in 18 s, then `place_at` over the bin |

The "watch" project setting loads a 3.9 GB moondream model on top. It was left off.

### Without a GPU

The entrypoint finds no GPU (`nvidia-smi` missing or failing), says so in its "GPU:" line, and sets the simulator
up so that it keeps up: `TULIP_SIM_MODE=software`, `TULIP_SIM_SHADOWS=0`, `TULIP_SIM_CAMERA_HZ=5` (it was 2 until the
simulation made up the time each picture takes, `src/tulipulation/sim_keep_time.py`, 2026-11-19), and half the cores
for Mesa's software renderer. With a GPU none of this is set and the bench runs as the blueprint has it. The choice is
made at every container start, so a machine that gets a GPU later needs only a restart. The app's `api/state` answers
`"sim": {"gpu": false, "camera_hz": 5.0}`, `BenchSim.sim_clock` (an RPC) returns simulated and wall seconds, and
`BenchSim.sim_status` says how many physics steps were made up and the real-time factor since the start.

Why these two settings. DimOS's MuJoCo engine draws every camera picture inside its physics loop and does not make up
the time. Measured on an AWS t3.xlarge (4 vCPUs, llvmpipe), B601, one wrist camera:

| One 640x480 picture | Colour | Depth |
|---|---|---|
| As the scene is (two lights casting shadows, 4096 shadow maps, 508,000 mesh faces) | 436 ms | 27 ms |
| The lights cast no shadows | 65 ms | 27 ms |
| No shadows and no multisampling | 55 ms | 22 ms |
| No shadows, no multisampling, 320x240 | 51 ms | 17 ms |
| As the scene is, 320x240 | 434 ms | 19 ms |
| Shadow map 512 instead of 4096 | 267 ms | 27 ms |
| No shadows, by render threads 1 / 2 / 3 / 4 | 96 / 73 / 65 / 64 ms | 43 / 29 / 27 / 27 ms |

The shadow maps are the cost. Size and depth are not: the picture is bound by the meshes, not by its pixels. With
shadows on, no rate, size or depth setting helped. The engine alone, real-time factor (simulated seconds per second),
shadows on:

| Pictures a second asked | 640x480 | 424x240 | 320x240 | 640x480 without depth |
|---|---|---|---|---|
| 30 | 0.003 | 0.003 | 0.004 | 0.004 |
| 10 | 0.003 | 0.004 | 0.004 | 0.004 |
| 5 | 0.003 | 0.004 | 0.004 | 0.004 |
| 2 | 0.003 | 0.004 | 0.022 | 0.004 |

(1.7 to 2.0 pictures a second came out at every point, whatever was asked.)

The whole app on that machine, browser on another computer, 2.5 s key holds:

| Setting | Real-time factor | Pictures a second in the page | B601 jog per 2.5 s hold |
|---|---|---|---|
| Before: 30 a second, shadows | 0.003 | 0.7 | joints moved under 0.001 rad: nothing to see |
| 2 a second, shadows on | 0.003 | | joints 0.005 rad |
| Shadows off, 30 a second | 0.015 | 6.3 | 0.2 to 0.3 cm |
| Shadows off, 5 a second | 0.29 | 5.0 | 1.8 to 3.1 cm |
| **Shadows off, 2 a second (the automatic choice)** | **0.65 to 0.70** | **2.0** | **1.9 to 3.5 cm** (GPU: 1.8 to 3.4) |
| Shadows off, 1 a second | 0.80 | 1.0 | not measured |

At 2 a second the xArm7 ran at 0.76 (13 cm per hold) and the OpenYAM at 0.80 (6 to 12 cm). The jog covers the same
distance as on a GPU because the coordinator moves the target in wall time and the simulated arm follows a little
late. For 0.8 on the B601 set `TULIP_SIM_CAMERA_HZ=1`.

What is different without a GPU:

| | |
|---|---|
| Camera pictures | 5 a second instead of 30 (the page drew about 10), and without shadows. 640x480 and depth are kept. It was 2 a second until 2026-11-19 |
| Several cameras | They share the 5 pictures a second, each gets at least 1. With the time made up (below) the simulation keeps real time as long as the pictures of one second take under a second to draw |
| Speed | Real time, since 2026-11-19: the physics steps that came due while a picture was drawn are made up after it (`src/tulipulation/sim_keep_time.py`). Not yet measured on the AWS machine in the app; the scaffold of the same logic ran there at 1.0 with 5 pictures a second. On the Legion, with every picture made to take 120 ms: 1.00, with 70 percent of the steps made up. Before: about 0.7 at 2 pictures a second |
| Recording | Episodes hold 2 pictures a second. DimOS's dataset preparation wants 30: such episodes are for looking at, not for training (export not tried) |
| Scan (OWLv2 and the segmenter on the CPU) | 23 to 26 s a scan; the four things of the bench were found within 1 cm of the simulator's truth. Container memory 5.5 GB with perception loaded (3.0 GB without) |
| Pick | Did not work in the first test: six `pick_object` calls, none lifted the block (gripper closed short, "IK failed", "Pick complete" with the block on the table), also at real time. **Cause found and fixed on 2026-11-19, on the Legion with the models on the CPU** (see "Picking without a GPU" below). Not yet repeated on the AWS machine |
| Calibration (H5) | Not tried without a GPU |
| Story checks T1 and V2 | They read the simulator's camera frame from tf, which comes with the pictures: at 2 a second they failed ("no tf for wrist_camera_truth_optical_frame"). Their pose readings now wait until two in a row agree; both pass at 5 pictures a second of 120 ms each on the Legion (`tests/stories/test_no_gpu.py`). T2 passed before |
| CPU | 1.4 to 1.6 cores with a project and the agent running; 3.4 while a scan runs |

Making up the time (2026-11-19). The stock engine's loop is: one physics step, the due pictures, sleep what is left of
the step. A picture that takes 100 ms holds up 50 steps and the loop never runs them. `sim_keep_time.py` is a subclass
of the stock engine that, after the pictures of a step, runs the steps that came due meanwhile: the same hooks,
controls and joint-state update as a stock step, without pictures and without sleeping. It never makes up more than
half a second (after a longer stall simulated time moves on) and counts what it did (`BenchSim.sim_status`). It is built
only when `TULIP_SIM_SHADOWS=0` or `TULIP_SIM_MODE=software` is set, or when a run asks for it itself (the project
setting `software_sim`, which the checks use on a machine with a GPU); otherwise the stock engine is built exactly as
before. What is lost is smoothness inside the time of one picture: the arm moves in steps of that length in the 3D
view (the page smooths between joint states), not speed.

### Picking without a GPU

Reproduced on the Legion by hiding the GPU from the models (`CUDA_VISIBLE_DEVICES=""` for the run, set through the
project's `software_sim` setting; `tests/manual/software_mode.py`). Before the fix, B601, the block:

| Run | Picks that lifted the block | What was said |
|---|---|---|
| Models on the GPU, pictures as fast as they come | 3 of 3 (a fourth try was refused: the script had not put the block down) | "Pick complete" |
| Models on the GPU, every picture made to take 120 or 250 ms, time made up or not | 3 of 3, 4 of 4 | "Pick complete" |
| Models on the CPU, 4 cores, 120 ms pictures | 0 of 4 | once "Closed the gripper ... on nothing"; twice "Pick complete" with the fingers fully closed and the block on the table; the fourth refused because the module believed it held the block |
| Models on the CPU, 4 cores, pictures as fast as they come | 0 of 4 | three times closed on nothing, once no path |
| Models on the CPU, all 24 cores | 0 of 2 | closed on nothing |

So it is neither the picture rate nor a time limit: it is what the models return on a CPU. The block is found in
the same place, but the points DimOS keeps for it (the mask from the OWLv2 box and the YOLO-E segmenter) are the
block's top face alone on the CPU (1.0 cm tall) and the top with a strip of a side face on the GPU (2.3 cm), from
the same scene and code. Which of the two models differs was not separated. DimOS's heuristic grasp provider takes the object's low end from those points and keeps the
fingertips 5 mm above it: with the top face alone the tool tip went to z = 3.5 cm, the top of the 3.5 cm block,
instead of 1.5 cm. The fingers closed on the block's top edge or above it. The scan itself was better on the CPU
(3 mm from the simulator's truth instead of 9 mm), which is why the earlier test saw nothing wrong with it.

The fix is in what the grasp is given, not in the simulator: `standing_grasp.py`, a subclass of the stock provider,
asks DimOS's scene registration for the scene's points (the call the pick skill makes for its contact check), takes
the height of what lies next to the object's outline as the surface it stands on, and hands the stock code the
object's points together with their shadow on that surface. The grasp is then at 5 mm above the table whichever
mask came back. After the fix:

| Run | Picks that lifted the block | The others |
|---|---|---|
| Models on the CPU, all cores | 2 of 4 | 2: "The planner found no path ... IK failed" |
| Models on the CPU, 4 cores, 120 ms pictures, time made up, the B601's new wrist mount | 3 of 4 | 1: the same |
| Models on the GPU, as always, the B601's new wrist mount | 4 of 4 | |

The remaining failures are DimOS's inverse kinematics finding no solution for the pre-grasp pose, which also
happens with a GPU on this arm (about 1 in 4 in the runs of 2026-11-18) and is not a matter of the server.
What DimOS would need: its heuristic grasp should take the object's low end from the surface the object stands on
(the scene's points beside it), not from the object's own visible points, which from above are its top.
A second weakness was seen and not isolated: in two of the failed picks the skill said "Pick complete" with the
fingers fully closed. DimOS takes three equal gripper readings 50 ms apart as "settled"; with pictures of 120 ms
and more the readings stand still that long while the jaws are still travelling. It did not happen again after the
fix (the jaws now stop on the block), so nothing was changed for it.

On a host with more cores the cost per picture is lower (omarchy, 20 cores: 85 ms for colour and depth even with the
shadows), but the rule is the same.

## Checks

The story checks drive the page in a Chromium, which is not in the app's image. `docker/Dockerfile.tests` adds one
(Playwright's pinned build) on top of the image:

```bash
docker build -f docker/Dockerfile.tests -t tulipulation-tests .
# the story checks. Needs the app container to have the GPU (they expect real time)
docker run --rm --network container:<app> --volumes-from <app> -e HOME=/cache/home --shm-size 2g \
  --device nvidia.com/gpu=all -e TULIP_TEST_GPU=1 \
  tulipulation-tests -k "not A2 and not A3 and not A4 and not A5 and not other_arm and not test_C1 and not test_C2 and not test_C3 and not E8"
# a short end-to-end check that does not depend on the simulation's speed (works without a GPU)
docker run --rm --network container:<app> --shm-size 1g \
  --entrypoint /opt/dimos/.venv/bin/python tulipulation-tests docker/smoke_check.py
# does a browser on THIS machine get the live link of a container elsewhere?
python docker/webrtc_probe.py http://<host>:<port>      # needs chromium and the websockets package
```

The checks container shares the app container's network namespace (it reaches Desktop on the loopback, no login) and
its volumes (some checks read the app's files).

**Give the checks' browser the GPU** (`--device nvidia.com/gpu=all -e TULIP_TEST_GPU=1`). Without it the page's 3D
view is drawn by SwiftShader on about 10 cores, the host's load went to 20, and the page fell behind: it missed
heartbeats, Desktop's zenoh-gateway fired the jog publisher's deadman, and every later key press did nothing
("publisher ... is tripped (deadman fired: heartbeat); create a new publisher" in the page's console). Six checks
failed that way and all of them passed with the browser on the GPU. This is also a gap in the page: once its jog
publisher is tripped, only a reload brings the keyboard back. A person's browser with a slow or sleeping tab could hit it.

The agent checks (A2 to A5, and the other-arms check) read an OpenAI key from the Legion's keyring. They were not run.

## Test record (omarchy, 2026-11-18)

### With the GPU (CDI device, compose file as committed)

| What | Result | How |
|---|---|---|
| Container starts with the GPU | passed | `docker compose up`, entrypoint's GPU line, healthy |
| torch sees CUDA, MuJoCo renders on NVIDIA EGL | passed | see "GPU" |
| Simulation at real time, camera rate | passed | see "GPU" |
| `docker/smoke_check.py` | 8 of 8 passed | project up in 28 s, 10 pictures a second in the page |
| Story checks, keyless selection (30 checks) | **28 passed, 2 failed** in 15.5 min | browser on the GPU |
| ... passed | | H5 calibration; the open-page-follows check; T4 headset page and injected controller (2); V4, V5 (scan, grasp proposals, pick and place by RPC); P4 (2), S1, S2, V1, V2, V3, T1, T2, S4; E1 to E7; T3; H1/H3/H4 form, P1/P3/P2/P5, V1/H6/H7 three cameras and mounts, S5 (B601, xArm7, OpenYAM), H2 every arm |
| ... `test_T5_save_a_pose_and_go_back` | failed in the full run, passed twice alone | right after T3 the saved pose is in the page but not yet in the project file the check reads. Not diagnosed |
| ... `test_H3_arm_cards_show_the_model_and_sway_on_hover` | failed with the browser on the GPU, passed with SwiftShader | it compares pixel hashes of a canvas before and after a hover; the GPU's picture is not bit-identical |
| The same selection with the browser on SwiftShader (29 checks, H5 run separately and passed) | 23 passed, 6 failed | T1, T2, S4, E2, T5, H2: the tripped jog publisher described under "Checks" |
| Agent (A2 to A5), other-arms check | **not run** | need an OpenAI key |
| Cloud (C1 to C3), LeRobot export (E8) | **not run** | cloud login state; E8 downloads a LeRobot environment |
| The host's DimOS units before and after | identical: state, start time, PID, restart count | `microduck-world` logged 4 "sim loop behind real time" warnings (6 camera renders skipped), all while the checks' browser ran on SwiftShader; none in the 15 minutes with the browser on the GPU |
| `docker compose down` | 3.2 s | |

### Without a GPU (first round, CPU override)

| What | Result | How |
|---|---|---|
| Image builds | passed | `docker build`, 744 s |
| Container starts, health check | passed | healthy after about 5 s, compose and plain `docker run` |
| Desktop up, app page served | passed | `GET /healthz` 200, `GET /apps/tulipulation/` 200, page loads in Chromium |
| A simulated project launches | passed | `tulipulation.project` running after 25 to 32 s |
| Joint states stream to the page | passed | 7 joints, last message 28 ms old |
| Camera picture arrives | passed | 640x480, about 2.5 pictures a second (software rendering) |
| Keyboard jog moves the arm | passed, slowly | Q held 12 s: about 600 twists sent, DimOS reports the joints moved, tip rose 10 mm |
| Stop | passed | through the gateway; `docker stop` 1.9 s, exit code 0, nothing killed |
| Data survives a restart | passed | projects listed again after the container was recreated |
| Stock story checks, slice 1 | 5 passed, 4 failed | failed on speed: V2, T1, T2, S4 |
| Login mode (`TULIP_PASSWORD`) | passed | 401 without the cookie, 200 after login, 401 for a wrong password |
| Live link from the Docker host, from another machine with and without STUN | see "Networking" | `docker/webrtc_probe.py` |
| No cross-talk with the host's DimOS stacks | passed | see "Isolation" |
| Coolify, a real domain, TURN | **not attempted** | |

## Deploying with Coolify

Not tried. Coolify 4.7.5 runs on omarchy now; nothing was deployed through it. What the files are built for:

| Setting | Value |
|---|---|
| Build pack | **Docker Compose**, file `docker-compose.yml`. It carries what a plain Dockerfile deploy would need as custom options: the GPU device, `shm_size: 2gb`, `memlock`, the two volumes, the 60 s stop grace period |
| Build | On the server, from the repository (private: Coolify needs a GitHub App or a deploy key). 12 minutes the first time, about 18 GB of disk. The image `tulipulation:latest` and the build cache are already on omarchy |
| GPU | The `devices: ["nvidia.com/gpu=all"]` line in the compose file (CDI). Whether Coolify keeps that line when it rewrites the compose file was not checked: after the first deploy, look for the entrypoint's "GPU:" line in the logs. With the Dockerfile build pack instead: custom Docker options `--device nvidia.com/gpu=all --shm-size=2g --ulimit memlock=-1:-1`. Do not use `--gpus all` on this host |
| Volumes | `tulipulation-data` -> `/data`, `tulipulation-cache` -> `/cache` (named in the compose file; they exist on omarchy with the test projects and 20 GB of caches, so a deploy that keeps the names starts warm) |
| Disk | image 17.5 GB, cache volume 20 GB after every arm and perception ran once, data volume grows with saved episodes only: the recorder's session of a running project is kept to its last minute and has a ceiling (`TULIP_SESSION_LIMIT_GB`, default 10; `docs/session-limit.md`), and its folder is removed when the project stops |
| Health check | In the image (`HEALTHCHECK`) and in the compose file: `/usr/local/bin/tulip-healthcheck`. From outside, `GET /healthz` on 5575 answers 200 without a login |
| Domain | Point the service's domain at container port 5575. Coolify's proxy carries the page and the signalling. The `ports:` line can go when a domain is used |
| Environment | `TULIP_PASSWORD` (set one for anything public), `OPENAI_API_KEY`, optionally `TULIP_SESSION_LIMIT_GB` (the ceiling of a running project's recording session, default 10), and for viewers outside the host `TULIP_ICE_SERVERS` or the Cloudflare TURN pair. Mark them as secrets in Coolify |
| Live video for remote viewers | Needs STUN or TURN, whatever the proxy is. See "Networking" |
| GPU memory | 0.85 GB idle project, 2.7 GB with perception, beside the 0.95 GB of the host's other stack. Leave the "watch" setting off (3.9 GB more) |
| After a driver update on the host | regenerate the CDI spec before restarting the container |

The forwarder (no-password mode) listens on the addresses the container has at start, so Coolify's proxy network must
be attached when the container starts, which is what a compose deploy does.

On omarchy, `ufw` dropped a port published on the Tailscale address in the first round (it answered on omarchy
itself and timed out from the Legion). Reaching the container over the tailnet without Coolify's proxy needs a
firewall rule from the owner.

## Open points

| | |
|---|---|
| Jog publisher | A page that misses heartbeats loses its keyboard jog until reload (see "Checks"). Fix belongs in `frontend/app.js`: make a new publisher when the old one is tripped |
| T5 in the full run | Fails after T3, passes alone. Not diagnosed |
| Agent | Works on the AWS machine with the key given as a file: a launched project has the agent modules and one question was answered in 5 s. Desktop does not pass `OPENAI_API_KEY` to the blueprint; the blueprint reads the file `OPENAI_API_KEY_FILE` names |
| TURN | Configuration is written into Desktop's config (`api/zenoh-gateway` reports the server count); no connection through a relay was made |
| Coolify | Not deployed. Open: whether it keeps `devices:`, and how it treats the fixed volume and network names |
| Software rendering | About 0.7 of real time with the automatic settings (see "Without a GPU"). Picking did not work there and was not resolved |
| Desktop updates | The image pins Desktop 0.2.279 and DimOS `c1ff37f820` (gateway API 9.4.0) |
| First launch needs the internet | Arm models, run-time Python environments and perception models are fetched into the cache volume (20 GB in the end). The page also loads three.js, dim-app and fonts from CDNs in the browser |
| Image size | 8.9 GB compressed. The `base` CUDA image and leaving out unused extras would shrink it |
