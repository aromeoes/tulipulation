"""The OAK module opens its device so that a project started again right away still gets its camera
(src/tulipulation/oak_camera.py). Without a camera and without the app.

Seen on 2026-11-22: after a mount change in Camera only the project restarted while the OAK was still coming back on
USB; depthai\'s Device() never returned and the run had no pictures, with no error anywhere."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
import time

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
oak = pytest.importorskip("tulipulation.oak_camera")


def test_it_waits_until_the_camera_is_back_on_usb_and_quiet():
    began = time.time()
    seen = {"n": 0}

    def look():      # gone, back for a moment, gone again, then back for good: as an OAK does after a stop
        seen["n"] += 1
        t = time.time() - began
        return [] if t < 0.4 else [oak.OAK_UNSTARTED] if t < 0.7 else ["f63b"] if t < 1.0 else [oak.OAK_UNSTARTED]

    assert oak.settled(threading.Event(), quiet_s=0.6, within_s=5.0, look=look) is True
    took = time.time() - began
    assert 1.5 < took < 2.5, f"it went on after {took:.1f} s: not after the camera had been quiet for 0.6 s"
    # no OAK on USB at all: it says so in its time and the caller tries anyway
    began = time.time()
    assert oak.settled(threading.Event(), quiet_s=0.5, within_s=1.0, look=lambda: []) is False and time.time() - began < 1.6
    # a stop ends the wait
    stop = threading.Event()
    stop.set()
    assert oak.settled(stop, look=lambda: []) is False


def test_an_opening_that_never_returns_is_given_up_and_said(tmp_path):
    hang = threading.Event()
    with pytest.raises(RuntimeError, match="did not answer in 0 s|did not answer in 1 s"):
        oak.open_within(lambda: hang.wait(30), 0.5)
    hang.set()
    with pytest.raises(RuntimeError, match="X_LINK_DEVICE_NOT_FOUND"):
        oak.open_within(lambda: (_ for _ in ()).throw(ValueError("X_LINK_DEVICE_NOT_FOUND")), 2.0)
    assert oak.open_within(lambda: "device", 2.0) == "device"


def test_the_usb_bus_is_read_as_it_is(tmp_path):
    for name, vendor, product in (("1-1", "03e7", "2485"), ("1-2", "8086", "0b3a"), ("3-1", "03e7", "f63b")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "idVendor").write_text(vendor + "\n")
        (tmp_path / name / "idProduct").write_text(product + "\n")
    assert sorted(oak.oak_on_usb(str(tmp_path))) == ["2485", "f63b"]
