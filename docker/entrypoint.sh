#!/usr/bin/env bash
# Tulipulation in a container: starts what desktop/run.sh starts (the zenoh hub and the app's own
# DimOS Desktop), stays in the foreground, and stops everything cleanly on SIGTERM.
#
# Environment (all optional; docs/docker.md has the full table):
#   TULIP_PORT            port of the page and the gateways (default 5575)
#   TULIP_SHELL_PORT      port of Desktop's shell tool (default TULIP_PORT + 1)
#   TULIP_DATA_DIR        projects, recordings, datasets, Desktop's state (default /data, a volume)
#   TULIP_CACHE_DIR       model and asset caches (default /cache, a volume)
#   TULIP_PASSWORD[_FILE] Desktop's own login for other machines (12+ characters). Without it there
#                         is no login: publish the port only where you trust every caller.
#   OPENAI_API_KEY[_FILE] the agent's key; projects can also carry their own
#   TULIP_MUJOCO_GL       egl | osmesa | auto (default auto: egl if it works here, else osmesa)
#   TULIP_RENDER_THREADS  threads of the software renderer when there is no GPU (default: half the cores, 2 to 4)
#   TULIP_SIM_CAMERA_HZ, TULIP_SIM_SHADOWS   camera pictures a second and shadows in them. Default with a GPU:
#                         the blueprint's (30, on). Without: 2 and 0, so that the simulation keeps up
#   TULIP_ICE_SERVERS, TULIP_ICE_RELAY_ONLY, TULIP_CF_TURN_KEY_ID, TULIP_CF_TURN_TOKEN_FILE
#                         WebRTC settings of Desktop's zenoh-gateway (live topics and video)
#   TULIP_HUB_PORT, TULIP_SCOUT_ADDR   the zenoh hub's port and the private scouting group
# Secrets are never printed: no `set -x` here, and nothing below echoes a key or a password.
set -euo pipefail

DATA="${TULIP_DATA_DIR:-/data}"
CACHE="${TULIP_CACHE_DIR:-/cache}"
PORT="${TULIP_PORT:-5575}"
SHELL_PORT="${TULIP_SHELL_PORT:-$((PORT + 1))}"
HUB_PORT="${TULIP_HUB_PORT:-7477}"
SCOUT="${TULIP_SCOUT_ADDR:-224.0.0.224:7476}"
DIMOS_DIR="${TULIP_DIMOS_DIR:-/opt/dimos}"
APP_DIR=/opt/tulipulation
DESKTOP_BIN=/opt/desktop/dimos-desktop
PY="$DIMOS_DIR/.venv/bin/python"
HOME_DIR="$DATA/desktop-home"
BASE="http://127.0.0.1:$PORT"
export TULIP_PORT="$PORT" TULIP_SHELL_PORT="$SHELL_PORT" TULIP_HUB_PORT="$HUB_PORT" TULIP_DIMOS_DIR="$DIMOS_DIR"

log() { printf 'tulipulation: %s\n' "$*"; }
die() { printf 'tulipulation: %s\n' "$*" >&2; exit 1; }

# ── folders ──────────────────────────────────────────────────────────────────────────────────
[ -w "$DATA" ] || die "$DATA is not writable by uid $(id -u): mount a volume there (or chown the bind mount to $(id -u))"
[ -w "$CACHE" ] || die "$CACHE is not writable by uid $(id -u): mount a volume there (or chown the bind mount to $(id -u))"
export HOME="$CACHE/home"
mkdir -p "$HOME" "$CACHE/ultralytics" "$DATA/logs/dimos" "$HOME_DIR/apps" "$HOME_DIR/desktop/logs" "$HOME_DIR/recordings"
# The model caches DimOS's perception fills on first use (kept in the cache volume).
export HF_HOME="${HF_HOME:-$CACHE/huggingface}"
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
# The app, installed into this Desktop home the way the manual install does it: a link.
ln -sfn "$APP_DIR" "$HOME_DIR/apps/tulipulation"
# Leftovers of a container that was killed: sockets and pid files of processes that are gone.
rm -f "$HOME_DIR"/desktop/sockets/*.sock "$HOME_DIR"/desktop/sockets/*.pgid "$HOME_DIR"/*.pid 2>/dev/null || true

# ── secrets from files (docker / compose secrets) ────────────────────────────────────────────
read_secret() { # read_secret NAME: if NAME_FILE names a readable file and NAME is empty, export NAME from it
    local name="$1" file_var="$1_FILE" file
    file="${!file_var:-}"
    if [ -z "${!name:-}" ] && [ -n "$file" ]; then
        [ -r "$file" ] || die "$file_var names $file, which cannot be read"
        export "$name=$(tr -d '\r\n' < "$file")"
    fi
    return 0
}
read_secret OPENAI_API_KEY
read_secret TULIP_PASSWORD
PASSWORD="${TULIP_PASSWORD:-}"
unset TULIP_PASSWORD TULIP_PASSWORD_FILE   # Desktop keeps a salted hash; no child needs the password
[ -n "$PASSWORD" ] && export TULIP_LOGIN=1 || export TULIP_LOGIN=0
if [ -n "${OPENAI_API_KEY:-}" ]; then
    # Desktop does not hand OPENAI_API_KEY down to the dimos gateway and the blueprints it launches
    # (seen: the variable is in Desktop's and the app server's environment, not in theirs); a file
    # name it does, and the blueprint reads the key from the file OPENAI_API_KEY_FILE names. A key
    # given as a plain variable therefore goes into a file in memory (/dev/shm, mode 600).
    if [ -z "${OPENAI_API_KEY_FILE:-}" ]; then
        ( umask 077; printf '%s' "$OPENAI_API_KEY" > /dev/shm/tulip-openai-key )
        export OPENAI_API_KEY_FILE=/dev/shm/tulip-openai-key
    fi
    log "agent: a key is set in the environment"
else
    unset OPENAI_API_KEY; log "agent: no key in the environment (a project can carry its own)"
fi
if [ -n "$PASSWORD" ] && [ "${#PASSWORD}" -lt 12 ]; then die "TULIP_PASSWORD needs at least 12 characters"; fi

# ── how MuJoCo renders the cameras ───────────────────────────────────────────────────────────
gl_works() { MUJOCO_GL="$1" timeout 90 "$PY" -c 'import mujoco; c = mujoco.GLContext(64, 64); c.make_current(); c.free()' >/dev/null 2>&1; }
GL="${TULIP_MUJOCO_GL:-auto}"
if [ "$GL" = auto ]; then
    if gl_works egl; then GL=egl; elif gl_works osmesa; then GL=osmesa; else GL=egl; log "rendering: neither EGL nor OSMesa gave a context; cameras will fail"; fi
fi
export MUJOCO_GL="$GL"
# The simulator's settings follow from what is here (src/tulipulation/bench_sim.py reads them at each launch):
#   TULIP_SIM_MODE       gpu | software: what was found. The app's state endpoint reports it.
#   TULIP_SIM_CAMERA_HZ  camera pictures a second, shared between a project's cameras
#   TULIP_SIM_SHADOWS    0: the lights cast no shadows in the camera pictures
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
    export TULIP_SIM_MODE=gpu
    # as the blueprint has them (30 pictures a second, shadows) unless the variables say otherwise
    [ -n "${TULIP_SIM_CAMERA_HZ:-}" ] || unset TULIP_SIM_CAMERA_HZ
    [ -n "${TULIP_SIM_SHADOWS:-}" ] || unset TULIP_SIM_SHADOWS
    log "GPU: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1); MuJoCo renders with $GL"
else
    # Drawn in software, a camera picture is drawn inside the physics loop and the simulation waits
    # for it. Measured on 4 vCPUs (docs/docker.md, "Without a GPU"): 436 ms a picture with the
    # shadow maps of the bench's two lights, 65 ms without; 30 pictures a second asked for. So here:
    # no shadows and 2 pictures a second, which leaves the simulation at about 0.7 of real time.
    export TULIP_SIM_MODE=software
    export TULIP_SIM_CAMERA_HZ="${TULIP_SIM_CAMERA_HZ:-5}"   # 5 with the simulation making up the time each picture takes (sim_keep_time.py); it was 2 before that
    export TULIP_SIM_SHADOWS="${TULIP_SIM_SHADOWS:-0}"
    # Mesa's software renderer starts one thread per core. Half the cores (2 to 4) draw a picture
    # about as fast and leave the rest for DimOS.
    cores="$(nproc 2>/dev/null || echo 4)"; threads=$(( cores / 2 )); [ "$threads" -lt 2 ] && threads=2; [ "$threads" -gt 4 ] && threads=4
    export LP_NUM_THREADS="${TULIP_RENDER_THREADS:-${LP_NUM_THREADS:-$threads}}"
    log "GPU: none visible. MuJoCo renders with $GL in software ($LP_NUM_THREADS threads): $TULIP_SIM_CAMERA_HZ camera pictures a second, shadows $([ "$TULIP_SIM_SHADOWS" = 0 ] && echo off || echo on); perception runs on the CPU (slow)"
fi

# ── Desktop's config ─────────────────────────────────────────────────────────────────────────
"$PY" -I /usr/local/lib/tulip-configure.py "$HOME_DIR"

# ── processes ────────────────────────────────────────────────────────────────────────────────
HUB_PID=""
FORWARD_PIDS=()
STOPPING=0

desktop_up() { curl -fsS -m 3 -o /dev/null "$BASE/healthz" 2>/dev/null; }
# Desktop re-executes itself and starts the dimos gateway detached, so neither is found by `$!`.
pids_of() { # pids_of <command name starts with> <text on its command line>
    ps -eo pid=,comm=,args= | awk -v name="$1" -v text="$2" 'index($2, name) == 1 && index($0, text) { print $1 }'
}
# every process but tini (1), this script, and the helpers of the very line that asks (its
# subshell and the commands of its pipe)
others() {
    ps -eo pid=,ppid=,comm= | awk -v self="$$" '
        $1 == 1 || $1 == self { next }
        $3 == "bash" && $2 == self { next }
        $3 == "ps" || $3 == "awk" || $3 == "xargs" || $3 == "sleep" || $3 == "sort" || $3 == "uniq" || $3 == "tr" { next }
        { print $1 }'
}
namespace() { awk '/^zenoh:/ { z = 1; next } /^[^ ]/ { z = 0 } z && $1 == "namespace:" { print $2; exit }' "$HOME_DIR/config.yaml" 2>/dev/null || true; }

start_hub() {
    "$PY" -I "$APP_DIR/desktop/zenoh_hub.py" "$HUB_PORT" "$SCOUT" "$(namespace)" &
    HUB_PID=$!
}

start_desktop() {
    # ZENOH_SCOUT_ADDR is inherited by the dimos gateway and by every blueprint it launches: they
    # scout on the private group, where only the hub listens (docs/build-notes.md, problem 1).
    (cd "$HOME_DIR" && ZENOH_SCOUT_ADDR="$SCOUT" DESKTOP_NO_UPDATE_CHECK=1 exec "$DESKTOP_BIN" serve --home "$HOME_DIR" --no-service) &
    local i
    for i in $(seq 1 120); do
        desktop_up && return 0
        sleep 0.5
    done
    return 1
}

stop_desktop() {
    local pid i
    for pid in $(pids_of dimos-desktop " serve "); do kill -TERM "$pid" 2>/dev/null || true; done
    for i in $(seq 1 40); do [ -z "$(pids_of dimos-desktop " serve ")" ] && return 0; sleep 0.25; done
    for pid in $(pids_of dimos-desktop " serve "); do kill -KILL "$pid" 2>/dev/null || true; done
}

# Without Desktop's password, Desktop listens on the loopback only (it refuses anything wider).
# A plain TCP forwarder on the container's other addresses is then the way in: to Desktop the
# caller is local, as with an SSH tunnel (Desktop's docs, "Reaching it"). There is no login.
start_forwarders() {
    local address port
    for address in $(ip -4 -o addr show scope global | awk '{ split($4, a, "/"); print a[1] }'); do
        for port in "$PORT" "$SHELL_PORT"; do
            socat "TCP4-LISTEN:$port,bind=$address,fork,reuseaddr,nodelay" "TCP4:127.0.0.1:$port,nodelay" &
            FORWARD_PIDS+=($!)
        done
        log "forwarding $address:$PORT (and :$SHELL_PORT) to Desktop on the loopback: no login"
    done
}

# With TULIP_PASSWORD, Desktop itself listens on every address and asks other machines to log in.
# Its API takes the password from a caller on the loopback; it keeps a salted hash in secrets.yaml.
set_password() {
    local body
    body="$(PASSWORD="$PASSWORD" "$PY" -I -c 'import json, os; print(json.dumps({"enabled": True, "password": os.environ["PASSWORD"]}))')"
    # the body goes in on stdin, so the password is on no command line
    printf '%s' "$body" | curl -fsS -m 20 -o /dev/null -X POST "$BASE/api/auth/network" -H 'content-type: application/json' --data-binary @- || return 1
}

shutdown() {
    [ "$STOPPING" = 1 ] && return 0
    STOPPING=1
    trap '' TERM INT
    log "stopping"
    # 1. the running blueprint, through the dimos gateway (as desktop/run.sh stop does)
    if desktop_up; then curl -s -m 25 -o /dev/null -X POST "$BASE/gateways/dimos/active/stop" -H 'content-type: application/json' -d '{}' || true; fi
    # 2. the forwarders, Desktop, its dimos gateway (Desktop leaves it running), the hub
    local pid i
    for pid in "${FORWARD_PIDS[@]:-}"; do [ -n "$pid" ] && kill -TERM "$pid" 2>/dev/null || true; done
    stop_desktop
    for pid in $(pids_of python "experimental.gateway"); do kill -TERM "$pid" 2>/dev/null || true; done
    [ -n "$HUB_PID" ] && kill -TERM "$HUB_PID" 2>/dev/null || true
    # 3. whatever is left (a blueprint that did not stop, the app's server): TERM after 2 s, KILL after 12 s
    for i in $(seq 1 48); do
        [ -z "$(others)" ] && break
        [ "$i" = 8 ] && { others | xargs -r kill -TERM 2>/dev/null || true; }
        sleep 0.25
    done
    if [ -n "$(others)" ]; then
        log "still running after 12 s, killed: $(others | xargs -r ps -o comm= -p 2>/dev/null | sort | uniq -c | tr -s ' \n' ' ')"
        others | xargs -r kill -KILL 2>/dev/null || true
    fi
    log "stopped"
}
trap 'shutdown; exit 0' TERM INT

start_hub
start_desktop || { log "Desktop did not answer on $BASE/healthz"; shutdown; exit 1; }

# On a new data volume Desktop has just chosen its zenoh namespace: the hub must copy that
# namespace's dimos gateway events, so it starts again with it.
if ! ps -o args= -p "$HUB_PID" 2>/dev/null | grep -qF -- "$(namespace)"; then
    kill -TERM "$HUB_PID" 2>/dev/null || true; wait "$HUB_PID" 2>/dev/null || true
    start_hub
fi

if [ -n "$PASSWORD" ]; then
    if set_password; then
        # Desktop now restarts to listen on every address: sometimes it re-executes itself,
        # sometimes it just exits (it expects a service manager). Either way it is stopped and
        # started again here, so the outcome is the same every time.
        sleep 0.5
        stop_desktop
        start_desktop || { log "Desktop did not come back after the password was set"; shutdown; exit 1; }
        ss -ltnH "sport = :$PORT" 2>/dev/null | grep -q "0\.0\.0\.0:$PORT" || { log "Desktop did not open port $PORT on every address"; shutdown; exit 1; }
        log "Desktop listens on every address, port $PORT; other machines log in with the password"
    else
        log "Desktop did not take the password (POST /api/auth/network failed)"; shutdown; exit 1
    fi
else
    start_forwarders
fi
unset PASSWORD

# The first request for the app's page starts the app's server.
curl -fsS -m 30 -o /dev/null "$BASE/apps/tulipulation/" || log "the app's page did not answer yet"
log "ready: http://<host>:$PORT/?app=tulipulation"

# ── foreground: watch, until a signal or a failure ───────────────────────────────────────────
misses=0
while :; do
    sleep 5 &
    wait $! || true
    [ "$STOPPING" = 1 ] && break
    if ! kill -0 "$HUB_PID" 2>/dev/null; then log "the zenoh hub exited"; shutdown; exit 1; fi
    if desktop_up; then misses=0; else misses=$((misses + 1)); fi
    if [ "$misses" -ge 6 ]; then log "Desktop stopped answering"; shutdown; exit 1; fi
done
