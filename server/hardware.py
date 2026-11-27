"""Which arms and cameras are plugged into this machine.

Read-only and passive: USB ids and names from sysfs, device node names from /dev, network
interface names from /sys/class/net. Nothing is opened: no serial port, no CAN interface, no
camera. A match says "a device with this id is plugged in", not that it works.
"""

from __future__ import annotations

from pathlib import Path

#: usb "vendor:product" -> what it is. Sources: seeed-b601-dm-adapter/README.md (the B601-DM's Damiao USB-CAN
#: bridge enumerates as HDSC CDC, 2e88:4603), Luxonis (Movidius MyriadX: 2485 unbooted, f63b booted),
#: Intel RealSense and Orbbec product ids from their SDKs.
USB = {
    "2e88:4603": ("arm", "b601", "Damiao USB-CAN bridge (HDSC CDC)"),
    # the OpenYAM's bus: a gs_usb / candleLight USB-CAN adapter (MKS CANable 2.0 and others), a SocketCAN interface
    "1d50:606f": ("arm", "openyam", "gs_usb USB-CAN adapter (CANable / candleLight)"),
    "03e7:2485": ("camera", "oak", "Luxonis OAK (Movidius MyriadX)"),
    "03e7:f63b": ("camera", "oak", "Luxonis OAK (booted)"),
    "8086:0b3a": ("camera", "d435i", "Intel RealSense D435i"),
    "8086:0b5b": ("camera", "d405", "Intel RealSense D405"),
    "2bc5:0670": ("camera", "gemini2", "Orbbec Gemini 2"),
}
#: Built-in laptop cameras are not offered as project cameras.
IGNORED_VIDEO = ("integrated", "ir camera", "facetime")


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def scan(sys_root: Path = Path("/sys"), dev_root: Path = Path("/dev")) -> dict:
    devices = []
    seen = set()
    for node in sorted((sys_root / "bus/usb/devices").glob("*")):
        vendor, product = _read(node / "idVendor"), _read(node / "idProduct")
        if not vendor:
            continue
        ident = f"{vendor}:{product}"
        if (ident, node.name) in seen:
            continue
        seen.add((ident, node.name))
        devices.append({"usb": ident, "bus": node.name, "manufacturer": _read(node / "manufacturer"), "product": _read(node / "product"), "match": USB.get(ident)})
    serial = sorted(p.name for p in dev_root.glob("ttyACM*")) + sorted(p.name for p in dev_root.glob("ttyUSB*"))
    by_id = sorted(p.name for p in (dev_root / "serial/by-id").glob("*")) if (dev_root / "serial/by-id").is_dir() else []
    can = sorted(p.name for p in (sys_root / "class/net").glob("can*"))
    video = []
    for node in sorted((sys_root / "class/video4linux").glob("video*")):
        name = _read(node / "name")
        video.append({"node": node.name, "name": name})
    arms: dict[str, dict] = {}
    cameras: dict[str, dict] = {}
    for device in devices:
        if not device["match"]:
            continue
        kind, ident, label = device["match"]
        (arms if kind == "arm" else cameras)[ident] = {"found": True, "how": f"USB {device['usb']} {label}"}
    # Any other CAN interface means an OpenYAM may be connected; it cannot be told apart without talking to it.
    if can and "openyam" not in arms:
        arms.setdefault("openyam", {"found": False, "how": f"CAN interface {', '.join(can)} present; the arm on it is not identified"})
    # Any other USB video device counts as a generic USB camera.
    known_products = {d["product"].lower() for d in devices if d["match"]}
    extra = [v for v in video if v["name"] and not any(word in v["name"].lower() for word in IGNORED_VIDEO) and v["name"].lower() not in known_products]
    if extra:
        cameras.setdefault("uvc", {"found": True, "how": f"video device {extra[0]['node']} ({extra[0]['name']})", "node": extra[0]["node"]})
    return {"arms": arms, "cameras": cameras, "usb": devices, "serial": serial, "serial_by_id": by_id, "can": can, "video": video}


def _usb_id_above(device: Path) -> str:
    """The "vendor:product" of the USB device a sysfs device sits on (it, or one of its parents), or ""."""
    for parent in [device, *device.parents][:6]:
        ident = f"{_read(parent / 'idVendor')}:{_read(parent / 'idProduct')}"
        if ident != ":":
            return ident
    return ""


def can_interface_of(usb_id: str, sys_root: Path = Path("/sys")) -> str | None:
    """The SocketCAN interface (e.g. "can0") of the plugged-in USB-CAN adapter with this "vendor:product".
    Read from sysfs only: the interface is not opened."""
    for node in sorted((sys_root / "class/net").glob("can*")):
        try:
            device = (node / "device").resolve()
        except OSError:
            continue
        if _usb_id_above(device) == usb_id:
            return node.name
    return None


def can_link(interface: str) -> dict:
    """Whether a SocketCAN interface is up, and its bitrate and bus state, as `ip -details` reports them (iproute2,
    read-only: no root needed, nothing is sent). {"up": bool, "bitrate": int | None, "state": str | None}."""
    import json
    import subprocess

    try:
        out = subprocess.run(["ip", "-json", "-details", "link", "show", interface], capture_output=True, text=True, timeout=5, check=True).stdout
        link = json.loads(out)[0]
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {"up": False, "bitrate": None, "state": None}
    data = (link.get("linkinfo") or {}).get("info_data") or {}
    return {
        "up": "UP" in (link.get("flags") or []) and link.get("operstate") != "DOWN",
        "bitrate": (data.get("bittiming") or {}).get("bitrate"),
        "state": data.get("state"),
    }


def video_device(node: str | None, dev_root: Path = Path("/dev")) -> str | None:
    """A stable path for a video device node such as "video2": its /dev/v4l/by-id link for the capture interface
    ("-video-index0"; the name stays the same across replugs, the number may not), else /dev/<node>. Not opened."""
    if not node:
        return None
    target = dev_root / node
    by_id = dev_root / "v4l/by-id"
    if by_id.is_dir():
        for link in sorted(by_id.glob("*-video-index0")):
            try:
                if link.resolve() == target.resolve():
                    return str(link)
            except OSError:
                continue
    return str(target) if target.exists() else None


def serial_port_of(usb_id: str, sys_root: Path = Path("/sys"), dev_root: Path = Path("/dev")) -> str | None:
    """The serial device node of the plugged-in USB device with this "vendor:product", e.g. /dev/ttyACM0.
    Read from sysfs only: the port is not opened."""
    for node in sorted((sys_root / "class/tty").glob("ttyACM*")) + sorted((sys_root / "class/tty").glob("ttyUSB*")):
        try:
            device = (node / "device").resolve()
        except OSError:
            continue
        for parent in [device, *device.parents][:6]:
            if f"{_read(parent / 'idVendor')}:{_read(parent / 'idProduct')}" == usb_id:
                path = dev_root / node.name
                return str(path) if path.exists() else None
    return None
