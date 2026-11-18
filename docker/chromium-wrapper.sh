#!/bin/sh
# "chromium" for the story checks inside the checks image (docker/Dockerfile.tests).
chrome="$(ls -d /opt/ms-playwright/chromium-*/chrome-linux*/chrome | head -1)"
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
