#!/usr/bin/env bash
# Run a spike script with seeed-arm-web's DimOS (main 6dfbb4f) and its virtualenv, headless.
#   ./run.sh scripts/smoke.py [args]      output also goes to logs/<script>.log
# Nothing is installed into that virtualenv: the spike's code is found through PYTHONPATH.
set -euo pipefail
SPIKE="$(cd "$(dirname "$0")" && pwd)"
DIMOS="${DIMOS_DIR:-/home/tule/dimos/seeed-arm-web/dimos}"
script="$1"; shift
name="$(basename "$script" .py)${LOG_TAG:+_$LOG_TAG}"
mkdir -p "$SPIKE/logs"
cd "$DIMOS"  # DimOS resolves data/ and native module paths from its checkout
export DIMOS_RUN_LOG_DIR="${DIMOS_RUN_LOG_DIR:-$SPIKE/logs/dimos}"
MUJOCO_GL=egl PYTHONUNBUFFERED=1 exec "$DIMOS/.venv/bin/python" "$SPIKE/$script" "$@" 2>&1 | tee "$SPIKE/logs/$name.log"
