"""Blueprints DimOS discovers (entry points `dimos.blueprints`)."""

import os
from pathlib import Path

from tulipulation import host
from tulipulation.generator import build
from tulipulation.project import load_active

host.report_only()

_active = load_active()
# The agent's API key: read from the project's key file (mode 0600, written by the app's server) into this
# process's environment, where the agent's model client looks for it. Never on a command line, never logged.
# A deployment can name one key file for every project (OPENAI_API_KEY_FILE): Desktop does not hand OPENAI_API_KEY
# itself down to the processes it starts, a file name it does.
_key_file = _active.get("key_file") or os.environ.get("OPENAI_API_KEY_FILE")
if _key_file and not os.environ.get("OPENAI_API_KEY"):
    try:
        _key = Path(_key_file).read_text().strip()
    except OSError:
        _key = ""
    if _key:
        os.environ["OPENAI_API_KEY"] = _key

#: The open project's blueprint: `dimos run tulipulation.project`.
project = build(_active)
