# syntax=docker/dockerfile:1.7
# Tulipulation in simulation: DimOS + DimOS Desktop + the app + its zenoh hub, in one image.
# Build, run, ports and volumes: docs/docker.md.
#
# Layers go from what changes least to what changes most. The app's code is copied in the last
# layers, so an app change rebuilds seconds of work, not the Python environment.

ARG CUDA_IMAGE=nvidia/cuda:12.8.1-runtime-ubuntu24.04@sha256:ebef3c171eeef0298e4eb2e4be843105edf3b8b0ac45e0b43acee358e8046867
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.1@sha256:4a1f3666816dafadd20ceb71eac9a7d56d7ef30279f7d64048519ab901ada336
ARG NIX_IMAGE=nixos/nix:2.28.3@sha256:e623d73af9cac82d1b50784c83e0cf2a4b83bfd2cfe8d5b67809a2fc94e043ac

# DimOS main of 2026-12-03 (gateway API 9.4.0): the commit the app is ported to (README.md, "The DimOS it runs on").
# It has no tag, so it is fetched by its id.
ARG DIMOS_REPO=https://github.com/dimensionalOS/dimos
ARG DIMOS_COMMIT=c1ff37f8208929d41d4164aaefc927a7ec4efbff

FROM ${UV_IMAGE} AS uv

# ── DimOS's native recorder (dimos-memory-recorder) ──────────────────────────────────────────
# DimOS builds it with `nix build path:.` at the first launch (RustRecorderConfig.build_command).
# Here the same command runs at image build, and only the result's closure goes into the image:
# no nix at run time.
FROM ${NIX_IMAGE} AS recorder
ARG DIMOS_REPO
ARG DIMOS_COMMIT
RUN git init -q /src && git -C /src remote add origin "${DIMOS_REPO}" \
    && git -C /src fetch -q --depth 1 origin "${DIMOS_COMMIT}" \
    && git -C /src checkout -q --detach FETCH_HEAD \
    && test "$(git -C /src rev-parse HEAD)" = "${DIMOS_COMMIT}"
WORKDIR /src/dimos/experimental/memory/rust
# DimOS's public binary cache (the key is the one Desktop's installer trusts, docs/install.md).
RUN nix --extra-experimental-features 'nix-command flakes' \
        --option extra-substituters https://dimensionalos.cachix.org \
        --option extra-trusted-public-keys 'dimensionalos.cachix.org-1:20ynj6TjpoD3qTxkdNoeHtgs2G2pNvgAq1EQYLTHJXI=' \
        build -L path:. \
    && mkdir -p /out/nix/store \
    && cp -a $(nix-store -qR ./result) /out/nix/store/ \
    && readlink ./result > /out/result-path \
    && test -x "$(cat /out/result-path)/bin/dimos-memory-recorder"

# ── the image ────────────────────────────────────────────────────────────────────────────────
FROM ${CUDA_IMAGE} AS base

ENV DEBIAN_FRONTEND=noninteractive

# First line: DimOS's own list (docs/installation/ubuntu.md, "Manual installation"; pre-commit left
# out, it is a development tool). Second: OpenGL without a display. libglvnd finds the NVIDIA EGL
# driver the container toolkit mounts; Mesa's EGL and OSMesa (llvmpipe) are the fallback without
# a GPU. Third: what the entrypoint uses.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git g++ portaudio19-dev git-lfs libturbojpeg libgl1 libegl1 libglib2.0-0 libsndfile1 libusb-1.0-0 libgfortran5 pkg-config \
        libglvnd0 libgles2 libopengl0 libegl-mesa0 libglx-mesa0 libgl1-mesa-dri libosmesa6 \
        tini socat iproute2 procps python3 \
    && rm -rf /var/lib/apt/lists/*

# The NVIDIA EGL vendor file, for hosts whose container toolkit does not mount one.
RUN mkdir -p /usr/share/glvnd/egl_vendor.d \
    && printf '{\n    "file_format_version" : "1.0.0",\n    "ICD" : {\n        "library_path" : "libEGL_nvidia.so.0"\n    }\n}\n' \
        > /usr/share/glvnd/egl_vendor.d/10_nvidia.json

COPY --from=uv /uv /uvx /usr/local/bin/

# One unprivileged user runs everything (Desktop's page has a terminal). ubuntu:24.04 ships a
# user "ubuntu" with id 1000: it becomes "tulip".
RUN usermod --login tulip --home /home/tulip --move-home ubuntu \
    && groupmod --new-name tulip ubuntu \
    && mkdir -p /opt/dimos /opt/tulipulation /opt/desktop /opt/python /data /cache \
    && chown tulip:tulip /opt/dimos /opt/tulipulation /opt/desktop /opt/python /data /cache

USER tulip
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_LINK_MODE=copy \
    UV_NO_PROGRESS=1

# ── DimOS at the commit the app was built against, with its Python environment ───────────────
ARG DIMOS_REPO
ARG DIMOS_COMMIT
ARG PYTHON_VERSION=3.12.15
RUN export GIT_LFS_SKIP_SMUDGE=1 \
    && git init -q /opt/dimos && git -C /opt/dimos remote add origin "${DIMOS_REPO}" \
    && git -C /opt/dimos fetch -q --depth 1 origin "${DIMOS_COMMIT}" \
    && git -C /opt/dimos checkout -q --detach FETCH_HEAD \
    && test "$(git -C /opt/dimos rev-parse HEAD)" = "${DIMOS_COMMIT}"
WORKDIR /opt/dimos
# The extras of the manual install (README.md, "Install the app"); versions come from DimOS's uv.lock
# (torch 2.7.1+cu128 among them). yolo: Ultralytics, for the YOLO-E masks and detector (AGPL-3.0,
# so DimOS keeps it out of its other extras).
RUN --mount=type=cache,target=/home/tulip/.cache/uv,uid=1000,gid=1000 \
    uv python install "${PYTHON_VERSION}" \
    && uv sync --frozen --python "${PYTHON_VERSION}" \
        --extra manipulation --extra mapping --extra apriltag --extra cuda --extra learning --extra yolo \
        --no-default-groups

# The DimOS data set the bench needs (git LFS, fetched and unpacked by DimOS's own loader), so a
# first launch does not download it. The YOLO-E weights are no longer a data set: Ultralytics
# downloads them at their first use, into the cache volume.
RUN .venv/bin/python -c "from dimos.utils.data import get_data; [print(get_data(n)) for n in ('xarm_grasp_sim',)]" \
    && rm -rf .git/lfs/objects

# The recorder, where DimOS looks for it (so it is not built at launch).
COPY --from=recorder /out/nix/store /nix/store
COPY --from=recorder /out/result-path /tmp/recorder-result-path
RUN ln -s "$(cat /tmp/recorder-result-path)" dimos/experimental/memory/rust/result \
    && test -x dimos/experimental/memory/rust/result/bin/dimos-memory-recorder

# What DimOS writes into its own checkout at run time goes to the volumes instead.
RUN rm -rf logs && ln -s /data/logs/dimos logs \
    && ln -s /cache/ultralytics/mobileclip_blt.ts mobileclip_blt.ts

# ── DimOS Desktop, the version the app uses ──────────────────────────────────────────────────
# What install.sh downloads (dimensionalOS/dimos-desktop-releases), without `setup`: no boot
# service, no PATH change. The entrypoint runs `serve --home <dir> --no-service`.
ARG DESKTOP_VERSION=v0.2.279
ARG DESKTOP_SHA256=2bd1248b72c6c69fd39fd2cc409d177265501deb67964044b2dfcdcd73831b92
RUN curl -fsSL -o /opt/desktop/dimos-desktop \
        "https://github.com/dimensionalOS/dimos-desktop-releases/releases/download/${DESKTOP_VERSION}/dimos-desktop-x86_64-unknown-linux-gnu" \
    && echo "${DESKTOP_SHA256}  /opt/desktop/dimos-desktop" | sha256sum -c - \
    && chmod +x /opt/desktop/dimos-desktop

# ── the app (changes often: last) ────────────────────────────────────────────────────────────
FROM base AS runtime
COPY --chown=tulip:tulip pyproject.toml README.md /opt/tulipulation/
COPY --chown=tulip:tulip src /opt/tulipulation/src
# The blueprint package into DimOS's environment, editable, as the manual install does.
RUN --mount=type=cache,target=/home/tulip/.cache/uv,uid=1000,gid=1000 \
    uv pip install --python /opt/dimos/.venv/bin/python -e /opt/tulipulation
COPY --chown=tulip:tulip dimos.yaml icon.svg flake.nix flake.lock /opt/tulipulation/
COPY --chown=tulip:tulip dev-result /opt/tulipulation/dev-result
COPY --chown=tulip:tulip server /opt/tulipulation/server
COPY --chown=tulip:tulip frontend /opt/tulipulation/frontend
COPY --chown=tulip:tulip desktop /opt/tulipulation/desktop
COPY --chown=tulip:tulip tools /opt/tulipulation/tools
COPY --chown=tulip:tulip tests /opt/tulipulation/tests
# the container's own checks (docs/docker.md, "Checks")
COPY --chown=tulip:tulip docker/smoke_check.py docker/webrtc_probe.py /opt/tulipulation/docker/
# Desktop starts <app>/result/bin/dimos-app-server; dev-result runs server/main.py from the tree.
RUN ln -sfn dev-result /opt/tulipulation/result

COPY --chown=root:root --chmod=755 docker/entrypoint.sh /usr/local/bin/tulip-entrypoint
COPY --chown=root:root --chmod=755 docker/healthcheck.sh /usr/local/bin/tulip-healthcheck
COPY --chown=root:root --chmod=644 docker/configure.py /usr/local/lib/tulip-configure.py

# NVIDIA_DRIVER_CAPABILITIES: "graphics" is what gives MuJoCo EGL on the GPU.
ENV HOME=/cache/home \
    TULIP_DATA_DIR=/data \
    TULIP_CACHE_DIR=/cache \
    TULIP_PORT=5575 \
    NVIDIA_VISIBLE_DEVICES=all \
    NVIDIA_DRIVER_CAPABILITIES=all \
    PYTHONUNBUFFERED=1

WORKDIR /opt/tulipulation
VOLUME ["/data", "/cache"]
EXPOSE 5575/tcp
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 CMD ["/usr/local/bin/tulip-healthcheck"]
# tini reaps the processes Desktop and DimOS leave behind and hands SIGTERM to the entrypoint alone,
# which stops things in order (the running blueprint first).
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/tulip-entrypoint"]
