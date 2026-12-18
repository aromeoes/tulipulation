#!/usr/bin/env bash
# Start / stop Tulipulation's own DimOS Desktop (a separate home, port 5575, plain processes, no systemd unit).
#   desktop/run.sh start | stop | status
# Never touches ~/.dimos, the Desktop on port 5555 or any systemd unit. Never run `dimos-desktop setup --home`.
set -euo pipefail
HOME_DIR="${TULIP_DESKTOP_HOME:-/home/tule/dimos/dim-playground/desktop-home}"
HERE="$(cd "$(dirname "$0")" && pwd)"
SCOUT="${TULIP_SCOUT_ADDR:-224.0.0.224:7476}"   # private zenoh scouting group of this app's DimOS processes
HUB_PORT="${TULIP_HUB_PORT:-7477}"
# The DimOS checkout this home runs: config.yaml's dimos.dir (the home's own dimos/ when it names none).
DIMOS_DIR="$(awk '/^dimos:/{f=1;next} /^[^[:space:]#]/{f=0} f&&/^[[:space:]]+dir:/{print $2;exit}' "$HOME_DIR/config.yaml" 2>/dev/null || true)"
DIMOS_DIR="${DIMOS_DIR:-$HOME_DIR/dimos}"
PY="$DIMOS_DIR/.venv/bin/python"
pid_alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
case "${1:-status}" in
  start)
    mkdir -p "$HOME_DIR/desktop/logs"
    if ! pid_alive "$HOME_DIR/hub.pid"; then
      # a hub that was just stopped may still hold its port for a moment: a start right after a stop waits for it
      for _ in 1 2 3 4 5 6 7 8 9 10; do if ss -ltn 2>/dev/null | grep -q ":$HUB_PORT "; then sleep 1; else break; fi; done
      setsid nohup "$PY" -I "$HERE/zenoh_hub.py" "$HUB_PORT" "$SCOUT" "$(grep -E '^\s+namespace:' "$HOME_DIR/config.yaml" | head -1 | awk '{print $2}')" >> "$HOME_DIR/desktop/logs/hub.log" 2>&1 < /dev/null &
      echo $! > "$HOME_DIR/hub.pid"
    fi
    if ! pid_alive "$HOME_DIR/desktop.pid"; then
      cd "$HOME_DIR"
      # ZENOH_SCOUT_ADDR is inherited by the dimos gateway and by every blueprint it launches.
      ZENOH_SCOUT_ADDR="$SCOUT" PATH="$HOME/.local/bin:$PATH" setsid nohup "$HOME_DIR/desktop/bin/dimos-desktop" serve --home "$HOME_DIR" --no-service \
        >> "$HOME_DIR/desktop/logs/service.log" 2>&1 < /dev/null &
      # dimos-desktop re-executes itself: the real pid is whoever listens on the port
      port="$(grep -E '^\s+port:' "$HOME_DIR/config.yaml" | head -1 | awk '{print $2}')"
      for _ in $(seq 1 40); do
        pid="$(ss -ltnpH "sport = :$port" 2>/dev/null | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2 || true)"   # nothing listens yet: not an error
        [ -n "$pid" ] && break; "$PY" -c 'import time; time.sleep(0.5)'
      done
      echo "${pid:?Desktop did not start, see $HOME_DIR/desktop/logs/service.log}" > "$HOME_DIR/desktop.pid"
    fi
    echo "hub pid $(cat "$HOME_DIR/hub.pid"), desktop pid $(cat "$HOME_DIR/desktop.pid")"
    ;;
  stop)
    port="$(grep -E '^\s+port:' "$HOME_DIR/config.yaml" | head -1 | awk '{print $2}')"
    # A project that runs and was not launched with this shell's token (TULIP_CHECKS_TOKEN) is a person's: stopping
    # the Desktop would end their session. A person at the machine says so: desktop/run.sh stop --anyway
    if [ "${2:-}" != "--anyway" ]; then
      up="$(curl -s -m 10 "http://127.0.0.1:$port/gateways/dimos/active" || true)"
      whose="$(curl -s -m 10 "http://127.0.0.1:$port/apps/tulipulation/api/run" || true)"
      if printf '%s' "$up" | grep -Eq '"running": *true|"phase": *"starting"'; then
        if [ -z "${TULIP_CHECKS_TOKEN:-}" ] || ! printf '%s' "$whose" | grep -Fq "\"launched_by\": \"${TULIP_CHECKS_TOKEN}\""; then
          echo "refused: the app is in use by someone else (a project is running that this shell did not launch). Nothing was stopped. To stop it anyway: desktop/run.sh stop --anyway" >&2
          exit 3
        fi
      fi
    fi
    curl -s -m 20 -X POST "http://127.0.0.1:$port/gateways/dimos/active/stop" -H 'content-type: application/json' -d '{}' >/dev/null || true
    for f in desktop.pid hub.pid; do
      if pid_alive "$HOME_DIR/$f"; then pid="$(cat "$HOME_DIR/$f")"; kill -TERM "$pid" 2>/dev/null || true; fi
      rm -f "$HOME_DIR/$f"
    done
    # Desktop leaves its dimos gateway running (a separate process): stop this home's. It is told by the home it was
    # started for (DIMOS_HOME in its environment), never by its DimOS checkout: two homes may run the same one.
    for pid in $(pgrep -u "$(id -u)" -f "experimental.gateway --dimos-dir" || true); do
      if { tr '\0' '\n' < "/proc/$pid/environ"; } 2>/dev/null | grep -Fxq "DIMOS_HOME=$HOME_DIR"; then kill -TERM "$pid" 2>/dev/null || true; fi
    done
    ;;
  status)
    for f in desktop.pid hub.pid; do if pid_alive "$HOME_DIR/$f"; then echo "$f $(cat "$HOME_DIR/$f") running"; else echo "$f not running"; fi; done
    ;;
esac
