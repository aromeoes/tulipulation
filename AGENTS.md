# Working on Tulipulation

A DimOS Desktop app (`dimos.yaml`): a static page (`frontend/`), a standard-library Python server (`server/`) and a
DimOS package (`src/tulipulation/`) whose blueprint generator builds each project's run (`tulipulation.project`).
Setting it up, the real OpenYAM, calibration and pick and place: `README.md`.

| Change | Where | Then |
|---|---|---|
| The page | `frontend/*.js`, `frontend/index.html` | reload the page (a running arm keeps running) |
| The app's API | `server/api.py` | restart the app's server (`tools/gw.py app-restart`) |
| What a run is made of | `src/tulipulation/generator.py` and its modules | close the project and open it again |
| Real hardware | `docs/real-hardware.md` says what runs at each moment | keep it up to date with what was measured |

| Check | Command |
|---|---|
| Offline (no Desktop needed for most) | `<DimOS checkout>/.venv/bin/python -m pytest tests/stories -q -p no:cacheprovider`, from `tests/stories`, with `PYTHONPATH=<repo>/src` (the checkout is `dimos.dir` in the Desktop home's `config.yaml`) |
| Live, in a browser | the story checks drive headless Chromium (`tests/stories/browser.py`) against the running app |

Rules:
- **The real arm moves only on a person's say-so.** Connecting it is the page's press-and-hold. Tests and tools use
  the simulation or DimOS's mock connection unless a person is at the arm and asked for it.
- **Never send on the CAN bus** except `tools/openyam_motors.py` (read-parameter requests only).
- **Before stopping a real run, send the arm Home:** stopping switches the motors off and the arm drops.
- `desktop/run.sh stop` refuses while a person's project runs; do not override it for them.
- UI text: the theme's CSS tokens only, no em dashes.
