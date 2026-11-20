# Tulipulation

DimOS Desktop app for arm manipulation: projects, a simulated bench, teleop (keyboard, planner, headset), episodes,
the DimOS agent. Every project runs in simulation; a Seeed B601-DM project can also run on the real arm,
or with its real camera only and no arm driven (`docs/real-hardware.md`).

| Read | For |
|---|---|
| `docs/stories-status.md` | which user stories pass, with the check and evidence for each |
| `docs/build-notes.md` | how it is put together, how to run it and its checks, decisions, problems found in DimOS and Desktop |
| `docs/qa-headset.md`, `docs/qa-cloud.md` | steps for the owner's tests with a Quest and with Dimensional Cloud |
| `docs/session-limit.md` | the recorder's session: why it is kept to the last minute, its 10 GB ceiling, what was measured, what depth costs |
| `docs/real-hardware.md` | running a project on the real arm: what it is made of, what the arm does at each moment, the checklist |
| `spike/README.md` | the step-0 spike: what the simulated bench can do with stock DimOS |
| `docs/docker.md` | the Docker image (simulation): build, run, variables, volumes, ports, GPU, Coolify, what was tested |

| Path | What |
|---|---|
| `dimos.yaml`, `icon.svg`, `flake.nix` | the Desktop app |
| `frontend/` | the page (Paper design) |
| `server/` | the app's server (Python, standard library) |
| `src/tulipulation/` | the DimOS package: bench scene, arms, blueprint generator (`tulipulation.project`) |
| `desktop/` | start / stop the app's own Desktop (`desktop/run.sh start`) and its zenoh hub |
| `tests/stories/` | the story checks |
| `Dockerfile`, `docker-compose.yml`, `docker/` | the image, its entrypoint and its checks |

Run: `desktop/run.sh start`, then `http://127.0.0.1:5575/?app=tulipulation`. Stop: `desktop/run.sh stop`.
