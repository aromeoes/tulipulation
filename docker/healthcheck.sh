#!/usr/bin/env bash
# Healthy: Desktop answers, and it serves the app's page (so the app's server runs too).
# Called from inside the container, on the loopback, where Desktop asks for no password.
set -euo pipefail
base="http://127.0.0.1:${TULIP_PORT:-5575}"
curl -fsS -m 4 -o /dev/null "$base/healthz"
curl -fsS -m 6 -o /dev/null "$base/apps/tulipulation/"
