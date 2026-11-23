"""The address of one recording in the Dimensional console (frontend/cloud.js, recordingLink), without the app.

The pattern is DimOS's own: its command prints "<console>/console/data?open=<upload id>" after an upload
(dimos/cloud/cli.py). The page builds it only from what came back for the upload: the id the cloud gave and the
console's data page that DimOS's gateway derives from the cloud's address."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess

import pytest

REPO = Path(__file__).resolve().parents[2]


def recording_link(data_page, upload_id):
    source = (REPO / "frontend" / "cloud.js").read_text()
    function = re.search(r"  function recordingLink\(dataPage, uploadId\) \{.*?\n  \}\n", source, re.S).group(0)
    script = function + f"\nprocess.stdout.write(JSON.stringify(recordingLink({json.dumps(data_page)}, {json.dumps(upload_id)})));"
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_link_is_dimos_own_address_of_one_upload():
    assert recording_link("https://console.dimensional.org/console/data", "5e111047b0a142f3bff697aa3ebe0f14") == "https://console.dimensional.org/console/data?open=5e111047b0a142f3bff697aa3ebe0f14"
    assert recording_link("https://console.staging.dimensional.org/console/data/", "u 0/x") == "https://console.staging.dimensional.org/console/data/?open=u%200%2Fx"
    # nothing is made up: without an id, without a data page, or with a page of another shape there is no such address
    assert recording_link("https://console.dimensional.org/console/data", None) is None
    assert recording_link(None, "abc") is None and recording_link("not a url", "abc") is None
    assert recording_link("https://example.invalid/recordings", "abc") is None


def test_it_is_the_pattern_dimos_prints_after_an_upload():
    """If DimOS changes how its own command addresses an upload in the console, this says so."""
    dimos = pytest.importorskip("dimos")
    cli = (Path(dimos.__file__).parent / "cloud" / "cli.py").read_text()
    assert "/console/data?open={quote(r['upload_id'], safe='')}" in cli, "DimOS's command no longer prints console/data?open=<upload id>"


def test_the_server_keeps_what_the_cloud_answered_with_the_episode():
    api = (REPO / "server" / "api.py").read_text()
    assert 'item["cloud"] = {"upload_id": str(given["upload_id"])[:80]' in api and 'item.pop("cloud", None)' in api
    recs = (REPO / "frontend" / "recs.js").read_text()
    assert "tulip.cloud.of(e.path, e.cloud)" in recs and "if (cs.state === 'done') tulip.cloud.view(e.path, e.cloud); else tulip.cloud.upload(e.path);" in recs
