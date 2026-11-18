# Tulipulation in Docker (simulation)

One image runs what `desktop/run.sh start` runs: the app's own DimOS Desktop, the DimOS gateway it starts, the zenoh
hub, and the app. Written and tested on 2026-11-18 on `omarchy` (20 cores, RTX 3070 Ti, Docker 29.7.2), **without a
GPU in the container**: that host has no nvidia-container-toolkit yet. Everything about the GPU below is marked as
not checked.

## What is in the image

| Part | Version | Where | How it gets there |
|---|---|---|---|
| Base | `nvidia/cuda:12.8.1-runtime-ubuntu24.04` (digest pinned) | | matches torch 2.7.1+cu128 from DimOS's lock file |
| DimOS | tag `desktop-gateway-v8.5.1`, commit `2f26c136` (checked at build) | `/opt/dimos` | `git clone`, then `uv sync --frozen` with the extras of the manual install (manipulation, mapping, apriltag, cuda, learning), Python 3.12.15, uv 0.13.1 |
| DimOS data | `xarm_grasp_sim`, `models_yoloe` | `/opt/dimos/data` | DimOS's own loader (git LFS) at build |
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
docker compose up -d --build                                              # with a GPU (needs nvidia-container-toolkit)
docker compose -f docker-compose.yml -f docker-compose.cpu.yml up -d --build   # without
# then http://127.0.0.1:5575/?app=tulipulation
docker compose logs -f        # the entrypoint's lines start with "tulipulation:"
docker compose down           # stops and removes the container; the volumes stay
```

Plain Docker, the same thing:

```bash
# (run once on omarchy without --gpus: healthy after 5 s, page 200, exit code 0 on stop)
docker build -t tulipulation .
docker network create tulipulation-net
docker run -d --name tulipulation --network tulipulation-net --gpus all \
  --shm-size 2g --ulimit memlock=-1:-1 --stop-timeout 60 \
  -p 127.0.0.1:5575:5575 -v tulipulation-data:/data -v tulipulation-cache:/cache tulipulation
```

| Measured on omarchy | |
|---|---|
| First build, nothing cached, `nice -n 15` | 744 s (12 min 24 s): Python environment 123 s, recorder 81 s (in parallel), apt 35 s, DimOS data 27 s, writing and unpacking the image 481 s |
| Rebuild after a change in the app or the entrypoint | 2 to 3 s |
| Image size | 8.9 GB compressed; about 17.5 GB unpacked (Python environment 13 GB, CUDA base 3.1 GB). `docker images` shows 26.6 GB because Docker's containerd store counts both |
| Start to healthy | about 5 s, also on empty volumes |
| Project launch (B601, one camera), no GPU | 25 to 30 s |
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
| `OPENAI_API_KEY` or `OPENAI_API_KEY_FILE` | empty | The agent's key for every project. Empty: a project can carry its own (pasted in the page, kept in the data volume, mode 0600) |
| `TULIP_MUJOCO_GL` | `auto` | `egl`, `osmesa`, or `auto`: EGL if a context can be made, else OSMesa |
| `TULIP_RENDER_THREADS` | `4` | Threads of the software renderer when no GPU is visible |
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
| `tulipulation-data` | `/data` | `desktop-home/` (config.yaml, secrets.yaml, `data/apps/tulipulation/projects`, `recordings/`, `datasets/`, Desktop's state), `logs/dimos` | 370 MB after the tests |
| `tulipulation-cache` | `/cache` | `home/.cache/dimos/robot_assets` (arm models, fetched at the first launch of each arm), Hugging Face models (`HF_HOME=/cache/huggingface`, OWLv2), `ultralytics/mobileclip_blt.ts` (572 MB) | 1.2 GB after the tests (no perception model was loaded) |

The recorder writes about 11 MB/s into the data volume while a project runs (build-notes, problem 11). The session
file is deleted at the next launch.

`/opt/dimos/mobileclip_blt.ts` is a link into the cache volume, because ultralytics downloads that file into the
working folder. Whether the download follows the link was not checked (perception did not run).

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

| | |
|---|---|
| Host needs | NVIDIA driver (omarchy has 610.57) and **nvidia-container-toolkit**. NVIDIA's documented setup is `nvidia-ctk runtime configure --runtime=docker` and a Docker restart, which restarts every container on the host. Docker 29 finds GPUs through CDI, so `nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml` may be enough without the restart (inferred from the error message below, not checked) |
| Run with | `--gpus all`, or the `deploy.resources.reservations.devices` block that `docker-compose.yml` already has |
| The image sets | `NVIDIA_VISIBLE_DEVICES=all`, `NVIDIA_DRIVER_CAPABILITIES=all`. "graphics" is what gives MuJoCo EGL on the GPU; "compute" is torch |
| Memory | build-notes: the detector and the segmenter fit in 8 GB; the optional "watch" feature's moondream model does not fit beside them |

**Not checked, because the toolkit is missing on omarchy:** that torch sees the GPU in the container, that MuJoCo's
EGL picks the NVIDIA device (the image has both the NVIDIA and the Mesa EGL vendor files; `MUJOCO_EGL_DEVICE_ID`
chooses if it picks wrong), perception, calibration, pick and place, the agent. `docker run --gpus all` fails today
with "failed to discover GPU vendor from CDI: no known GPU vendor found".

### Without a GPU

The container starts and the bench runs, slowly. MuJoCo draws the cameras with llvmpipe (EGL worked in software; OSMesa
is the second choice), and DimOS's simulation loop waits for every picture.

| Measured without a GPU (8 CPUs allowed) | |
|---|---|
| One 640x480 colour + depth picture | 85 ms with 4 threads, 58 ms with 8, 264 ms with 1 (a GPU: a few ms) |
| Pictures in the page | 2.5 to 2.8 a second |
| Keyboard jog | the arm moves in the right direction, 10 mm in 12 s: some 20 to 30 times slower than real time |
| A planned move (`go_home`, 7 s long) | still settling after 60 s |
| CPU and memory | about 3 cores busy and 2.6 GB while a project runs (idle: under 1 % and 240 MB). Without `TULIP_RENDER_THREADS` llvmpipe starts a thread per core and the host's load went to 16 |

Good enough to see that a deployment is alive. Not usable for teleoperation or recording. Perception on the CPU was
not tried.

## Checks

The story checks drive the page in a Chromium, which is not in the app's image. `docker/Dockerfile.tests` adds one
(Playwright's pinned build) on top of the image:

```bash
docker build -f docker/Dockerfile.tests -t tulipulation-tests .
# a short end-to-end check that does not depend on the simulation's speed
docker run --rm --network container:<app container> --shm-size 1g \
  --entrypoint /opt/dimos/.venv/bin/python tulipulation-tests docker/smoke_check.py
# the story checks (they expect real time: run them with a GPU)
docker run --rm --network container:<app container> --shm-size 1g tulipulation-tests -k slice1
# does a browser on THIS machine get the live link of a container elsewhere?
python docker/webrtc_probe.py http://<host>:<port>      # needs chromium and the websockets package
```

The checks container shares the app container's network namespace, so it reaches Desktop on the loopback.

## Test record (omarchy, 2026-11-18, no GPU in the container)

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
| Stock story checks, slice 1 | 5 passed, 4 failed | passed: P4 (start progress), S1, S2, V1, V3. Failed on speed limits only: V2, T1, T2, S4 (the arm moves too slowly without a GPU). `test_P4_a_failure_says_what_failed` edits the data folder at a path of the Legion and cannot run here |
| Login mode (`TULIP_PASSWORD`) | passed | 401 without the cookie, 200 after login, 401 for a wrong password |
| Live link from the Docker host, from another machine with and without STUN | see "Networking" | `docker/webrtc_probe.py` |
| No cross-talk with the host's DimOS stacks | passed | see "Isolation" |
| GPU: torch, EGL on the GPU | **not attempted** | no nvidia-container-toolkit on the host |
| Perception, calibration, pick and place | **not attempted** | need the GPU (and a calibration run that is far too slow in software) |
| Agent | **not attempted** | no key was given to the container. Checked only: the environment of the blueprint process is inherited from the container (`MUJOCO_GL`, `ZENOH_SCOUT_ADDR`), so `OPENAI_API_KEY` would be too (inferred) |
| Headset teleop, cloud upload, LeRobot export, the other arms | **not attempted** | |
| Coolify, a real domain, TURN | **not attempted** | |

## Deploying with Coolify

Not tried: there is no Coolify on omarchy yet. What the files are built for:

| Setting | Value |
|---|---|
| Build pack | **Docker Compose**, file `docker-compose.yml`. It carries what a plain Dockerfile deploy would need as custom options: the GPU, `shm_size: 2gb`, `memlock`, the two volumes, the 60 s stop grace period |
| Build | On the server, from the repository (private: Coolify needs a GitHub App or a deploy key). 12 minutes the first time, about 18 GB of disk |
| GPU | The `deploy.resources.reservations.devices` block in the compose file. The host needs nvidia-container-toolkit first. With the Dockerfile build pack instead: custom Docker options `--gpus all --shm-size=2g --ulimit memlock=-1:-1` |
| Volumes | `tulipulation-data` -> `/data`, `tulipulation-cache` -> `/cache` (named in the compose file) |
| Health check | In the image (`HEALTHCHECK`) and in the compose file: `/usr/local/bin/tulip-healthcheck`. From outside, `GET /healthz` on 5575 answers 200 without a login |
| Domain | Point the service's domain at container port 5575. Coolify's proxy carries the page and the signalling. The `ports:` line can go when a domain is used |
| Environment | `TULIP_PASSWORD` (set one for anything public), `OPENAI_API_KEY`, and for viewers outside the host `TULIP_ICE_SERVERS` or the Cloudflare TURN pair. Mark them as secrets in Coolify |
| Live video for remote viewers | Needs STUN or TURN, whatever the proxy is. See "Networking" |

On omarchy, `ufw` drops the published port for other machines today: a port published on the Tailscale address
(`TULIP_PUBLISH=100.123.173.11`) answered on omarchy itself and timed out from the Legion. Reaching it over the
tailnet without Coolify's proxy needs a firewall rule from the owner.

## Open points

| | |
|---|---|
| GPU path | Nothing on the GPU was run. First thing to check after the toolkit is installed: the entrypoint's "GPU:" log line, then the story checks |
| TURN | Configuration is written into Desktop's config (`api/zenoh-gateway` reports the server count); no connection through a relay was made |
| Software rendering | 20 to 30 times slower than real time. A lower camera rate or size for GPU-less runs would need a change in the app's blueprint |
| Desktop updates | The image pins 0.2.279 and DimOS `desktop-gateway-v8.5.1`. Desktop logs that this pair is "not a matching set" for two catalog routes the app does not use (the same on the Legion) |
| First launch needs the internet | Arm models are fetched into the cache volume (1.1 GB for the B601), perception models later. The page also loads three.js, dim-app and fonts from CDNs in the browser |
| Image size | 8.9 GB compressed. The `base` CUDA image and leaving out unused extras would shrink it |
