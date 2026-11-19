# Tulipulation on omarchy, behind the sign-in gate

https://tulipulation.dimensional.garden. Started by hand with Docker Compose on 2026-11-18 (not through Coolify).

```
browser -> Cloudflare -> Worker garden-gate (members of dimensionalOS only) -> tunnel tulipulation-omarchy
        -> container cloudflared -> http://tulipulation:5575 (the app container) on the walled bridge br-tulip
```

| On omarchy | What |
|---|---|
| `~/tulipulation-deploy/docker-compose.yml` | A copy of `docker-compose.yml` in this folder |
| `~/tulipulation-deploy/secrets/openai_api_key` | The agent's key. Folder 700, file 600, owner `tule` (uid 1000, the uid the container runs as, so the file needs no wider mode). Given to the container as a Compose secret and read through `OPENAI_API_KEY_FILE` |
| `~/tulipulation-cloudflared/` | `cert.pem`, `<tunnel id>.json` (uid 65532) and `config.yml`, made from `cloudflared-config.yml` here with the tunnel's id filled in |
| `~/tulipulation-build/src/` | The source tree the image is built from (copied from the Legion; omarchy has no access to the repository) |
| Containers | `tulipulation-prod-tulipulation-1` (image `tulipulation:latest`), `tulipulation-prod-cloudflared-1` (cloudflared 2026.11.0, pinned by digest) |
| Volumes | `tulipulation-data-prod` (projects, recordings: new and empty), `tulipulation-cache` (models and assets, 20 GB, reused from the tests) |
| Network | `tulipulation-wall`: bridge `br-tulip`, 10.79.0.0/24, no IPv6. The host's firewall lets it reach the internet and nothing else. No port is published |

Settings that differ from the repository's generic compose file: no `ports:`, no `TULIP_PASSWORD` (the gate is the
door), public DNS (the wall closes the host's resolver), STUN for viewers outside, memory limit 24 GB, 4096 pids, the
GPU as a CDI device.

## Commands (on omarchy)

```bash
cd ~/tulipulation-deploy
docker compose ps                         # state
docker compose logs -f tulipulation       # "tulipulation: GPU: ..." and "ready" at start
docker compose logs cloudflared | grep "Registered tunnel connection"
docker compose stop                       # stop both (the site answers 502/530 behind the gate)
docker compose start                      # start again
docker compose down                       # remove the containers and the network; the volumes stay
docker compose up -d                      # create and start
docker compose stop cloudflared           # close the site, keep the app running
```

Update to a new version of the app, from the Legion:

```bash
cd ~/dimos/dim-playground/tulipulation-docker        # the branch to deploy, checked out
rsync -a --delete --exclude .git --exclude spike --exclude docs/screens --exclude tests/out ./ tule@omarchy:tulipulation-build/src/
ssh tule@omarchy 'cd ~/tulipulation-build/src && nice -n 15 docker build -t tulipulation:latest . \
  && cp deploy/omarchy/docker-compose.yml ~/tulipulation-deploy/ && cd ~/tulipulation-deploy && docker compose up -d'
```

A change in the app's code rebuilds in seconds. `up -d` replaces the app container (a running project is stopped
first, cleanly); projects and recordings are in the volume.

Replace the OpenAI key (the value never appears on a command line):

```bash
secret-tool lookup service openai key OPENAI_API_KEY | ssh tule@omarchy 'umask 077; cat > ~/tulipulation-deploy/secrets/openai_api_key'
ssh tule@omarchy 'cd ~/tulipulation-deploy && docker compose up -d --force-recreate tulipulation'
```

Checks have to run from a container on the same network, or in the app container's network namespace:

```bash
C=tulipulation-prod-tulipulation-1
docker run --rm --network container:$C --device nvidia.com/gpu=all -e TULIP_TEST_GPU=1 --shm-size 2g \
  --entrypoint /opt/dimos/.venv/bin/python tulipulation-tests docker/smoke_check.py
# it makes a project "Story bench": remove it afterwards
docker exec $C rm -rf /data/desktop-home/data/apps/tulipulation/projects/story-bench
```

## What was checked on 2026-11-18

| Check | Result |
|---|---|
| App container | healthy; `GPU: NVIDIA GeForce RTX 3070 Ti, 8192 MiB; MuJoCo renders with egl`; `agent: a key is set in the environment`; the key is not in `docker inspect` |
| Forwarder | listens on 10.79.0.2:5575, the address on `br-tulip` |
| Tunnel | 4 connections registered (QUIC, eze01 and eze02) |
| Requests shaped as the gate sends them (`Host`, `Origin`, `Referer`, `X-Forwarded-*` of the public name), from a container on the network | `/healthz` 200, `/` 200, `/apps/tulipulation/` 200, the app's API 200, `gateways/dimos/active` 200, `POST gateways/dimos/active/stop` 409 "nothing running" (it reached the gateway), `/zenoh-gateway/zenoh-gateway/ice` 200 with the STUN server, `POST /zenoh-gateway/offer` reaches the SDP parser (500 "SdpInvalidSyntax" for a junk offer; 401 without a Referer, which is Desktop's rule for telling which app calls), SSE `/api/events` streams. Desktop does not look at Host or Origin: nothing had to be changed in the ingress or the forwarder |
| The page in a browser on the network, loaded under the name `tulipulation.dimensional.garden` | loads; the live link connects; the gateway offers a public (STUN) candidate |
| Long-lived streams | The app's page uses none besides WebRTC (no WebSocket, no SSE in `frontend/`). Desktop's own SSE works; its shell WebSocket was not tried |
| From outside, signed out | page request: 302 to the sign-in; API, `/healthz`, signalling, with or without a forged `X-Forwarded-User`: 401 with the gate's own JSON |
| Smoke check inside the deployment | 8 of 8: project up in 20 s, 10 pictures a second in the page, jog moves the arm, stop. The blueprint has the `PicturePreview` module. Project stopped and removed afterwards: the project list is empty |
| The wall, from inside the app container | closed (timeout): 100.113.153.115:22 and :443, 100.123.173.11:22, :443 and :8000, 172.17.0.1:22 and :53, 10.79.0.1:22, :53, :80 and :443, 192.168.1.1:80, 192.168.1.59:22 and :80, 10.78.0.5:8080, 10.78.0.2:80, 172.17.0.2:80. Open: 1.1.1.1:443. Names resolve |
| Into the container | a container on Docker's default bridge: no answer. **The host itself: 200 on 10.79.0.2:5575 and :5576.** A process on omarchy can open Desktop without the gate |
| Idle cost | 270 MB of memory, under 1 % CPU, no GPU memory until a project runs (then 0.85 GB; 2.7 GB with perception) |

## What only a signed-in browser can show

Live data and camera pictures in a member's browser from outside (through STUN: it fails behind a symmetric NAT or
where UDP is blocked, and then the panels stay empty), agent chat with the key, cloud upload, the headset page
(port 8453 is not routed by the tunnel).
