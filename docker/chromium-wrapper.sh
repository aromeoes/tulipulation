#!/bin/sh
# "chromium" for the story checks inside the checks image (docker/Dockerfile.tests).
# TULIP_CHROMIUM_FLAGS: extra flags, e.g. --host-resolver-rules="MAP <public name>:80 <container ip>:5575"
# to load the page under the name the gate serves it on, from inside the deployment's network.
chrome="$(ls -d /opt/ms-playwright/chromium-*/chrome-linux*/chrome | head -1)"
if [ -n "${TULIP_CHROMIUM_FLAGS:-}" ]; then eval "set -- \"\$@\" $TULIP_CHROMIUM_FLAGS"; fi
if [ "${TULIP_TEST_GPU:-0}" = 1 ]; then
    for arg in "$@"; do
        shift
        case "$arg" in
            --enable-unsafe-swiftshader) ;;
            --use-angle=swiftshader) set -- "$@" --use-angle=gl-egl ;;
            *) set -- "$@" "$arg" ;;
        esac
    done
    exec "$chrome" --no-sandbox --disable-dev-shm-usage --ignore-gpu-blocklist --enable-gpu "$@"
fi
exec "$chrome" --no-sandbox --disable-dev-shm-usage "$@"
