"""Raw HID reports over Linux hidraw, or HIDAPI on macOS and Windows.

HID++ reports:
  short      0x10  7 bytes   [0x10, dev, feat, fn<<4|swid, p0, p1, p2]
  long       0x11  20 bytes  [0x11, dev, feat, fn<<4|swid, p0..p15]
  very long  0x12  64 bytes
"""
from __future__ import annotations

import os
import re
import select
import sys
import threading
import time
from dataclasses import dataclass

REPORT_SHORT = 0x10
REPORT_LONG = 0x11
REPORT_VLONG = 0x12
REPORT_SIZES = {REPORT_SHORT: 7, REPORT_LONG: 20, REPORT_VLONG: 64}

LOGITECH_VID = 0x046D
TRACE = bool(os.environ.get("GEARSHIFT_TRACE"))


def _trace(direction: str, path: str, data: bytes) -> None:
    import sys
    print(f"{direction} {os.path.basename(path)}  {data.hex(' ')}", file=sys.stderr)


@dataclass
class HidrawInfo:
    path: str            # Linux device node or HIDAPI path (Windows: one per collection, joined)
    vid: int
    pid: int
    name: str
    interface: int       # USB interface number (-1 if unknown, e.g. Bluetooth)
    bus: str             # "usb" | "bluetooth" | ...
    supports_hidpp: bool  # report descriptor declares 0x10/0x11 reports
    sysdev: str = ""      # sysfs HID device directory
    dj_parent: str = ""   # for a device paired to a receiver: the receiver's sysfs HID dir
    long_only: bool = False  # declares 0x11 but no 0x10 reports (headsets): never send short ones


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _report_descriptor(sysdev: str) -> bytes:
    try:
        with open(os.path.join(sysdev, "report_descriptor"), "rb") as f:
            return f.read()
    except OSError:
        return b""


def _descriptor_has_hidpp(sysdev: str) -> bool:
    """HID++ capable interfaces declare vendor reports 0x10 / 0x11 (Report ID item 0x85)."""
    desc = _report_descriptor(sysdev)
    return b"\x85\x10" in desc or b"\x85\x11" in desc


def _descriptor_long_only(sysdev: str) -> bool:
    """Wireless headsets declare only the long report: a short one written there is refused."""
    desc = _report_descriptor(sysdev)
    return b"\x85\x11" in desc and b"\x85\x10" not in desc


_HID_DIR = re.compile(r"^[0-9A-F]{4}:[0-9A-F]{4}:[0-9A-F]{4}\.[0-9A-F]{4}$")


def _dj_parent(sysdev: str) -> str:
    """hid-logitech-dj creates one HID device per paired device *inside* the receiver's HID dir."""
    parent = os.path.dirname(sysdev)
    return parent if _HID_DIR.match(os.path.basename(parent)) else ""


def enumerate_hidraw(vendor: int = LOGITECH_VID) -> list[HidrawInfo]:
    if sys.platform == "darwin":
        from .macos import enumerate_devices
        return enumerate_devices(vendor)
    if sys.platform == "win32":
        from .windows import enumerate_devices
        return enumerate_devices(vendor)
    out: list[HidrawInfo] = []
    base = "/sys/class/hidraw"
    if not os.path.isdir(base):
        return out
    for node in sorted(os.listdir(base)):
        sysdev = os.path.realpath(os.path.join(base, node, "device"))
        uevent = _read(os.path.join(sysdev, "uevent"))
        props = dict(l.split("=", 1) for l in uevent.splitlines() if "=" in l)
        hid_id = props.get("HID_ID", "")  # e.g. 0003:0000046D:0000C547
        try:
            bus_s, vid_s, pid_s = hid_id.split(":")
            vid, pid = int(vid_s, 16), int(pid_s, 16)
        except ValueError:
            continue
        if vendor and vid != vendor:
            continue
        bus = {"0003": "usb", "0005": "bluetooth"}.get(bus_s, bus_s)
        iface = -1
        intf_path = os.path.dirname(sysdev)
        num = _read(os.path.join(intf_path, "bInterfaceNumber"))
        if num:
            iface = int(num, 16)
        out.append(HidrawInfo(
            path=f"/dev/{node}", vid=vid, pid=pid,
            name=props.get("HID_NAME", "Unknown"), interface=iface, bus=bus,
            supports_hidpp=_descriptor_has_hidpp(sysdev),
            sysdev=sysdev, dj_parent=_dj_parent(sysdev), long_only=_descriptor_long_only(sysdev),
        ))
    return out


class _LinuxHidConnection:
    long_only = False

    def __init__(self, path: str):
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def read(self) -> bytes:
        ready, _, _ = select.select([self.fd], [], [], 0.1)
        if not ready:
            return b""
        data = os.read(self.fd, 64)
        if not data:
            raise OSError("HID device disconnected")
        return data

    def write(self, data: bytes) -> None:
        if os.write(self.fd, data) != len(data):
            raise OSError("could not send HID report")

    def close(self) -> None:
        os.close(self.fd)


class HidrawTransport:
    """Thread-safe request/response over one HID interface.

    A reader thread demultiplexes incoming packets: answers to pending
    requests go to the waiter, everything else (notifications) goes to
    the registered listeners.
    """

    def __init__(self, path: str, report_ids=None):
        """report_ids: the first bytes of the packets to keep (default: the HID++ reports).
        Other vendors' devices (SteelSeries) use their own report ids on the same kind of node."""
        self.path = path
        self.report_ids = frozenset(report_ids if report_ids is not None else REPORT_SIZES)
        if sys.platform == "darwin":
            from .macos import HidConnection
            self._connection = HidConnection(path, hidpp=report_ids is None)
        elif sys.platform == "win32":
            from .windows import HidConnection
            self._connection = HidConnection(path, hidpp=report_ids is None)
        else:
            self._connection = _LinuxHidConnection(path)
        self.long_only = self._connection.long_only
        self._lock = threading.Lock()
        self._pending: dict[tuple, list] = {}
        self._cond = threading.Condition()
        self._listeners: list = []
        self._closed = False
        self._thread = threading.Thread(target=self._reader, daemon=True, name=f"hidraw:{path}")
        self._thread.start()

    # -- io -------------------------------------------------------------
    def write(self, data: bytes) -> None:
        if TRACE:
            _trace(">>", self.path, data)
        with self._lock:
            if self._closed:
                raise OSError("HID device disconnected")
            self._connection.write(data)

    def add_listener(self, fn) -> None:
        self._listeners.append(fn)

    def _reader(self) -> None:
        try:
            while not self._closed:
                data = self._connection.read()
                if data and data[0] in self.report_ids:
                    self._dispatch(data)
        except OSError:
            pass  # device unplugged
        finally:
            with self._cond:
                self._closed = True
                self._cond.notify_all()
            with self._lock:
                self._connection.close()

    def _dispatch(self, pkt: bytes) -> None:
        if TRACE:
            _trace("<<", self.path, pkt)
        with self._cond:
            for key, slot in self._pending.items():
                if slot[0] is None and key[0](pkt):
                    slot[0] = pkt
                    self._cond.notify_all()
                    return
        for fn in list(self._listeners):
            try:
                fn(pkt)
            except Exception:  # listener bugs must not kill the reader
                import logging
                logging.getLogger(__name__).exception("listener failed")

    def request(self, data: bytes, match, timeout: float = 1.0) -> bytes | None:
        """Send `data`, wait for the first packet where match(pkt) is true."""
        key = (match, time.monotonic_ns())
        slot = [None]
        with self._cond:
            self._pending[key] = slot
        try:
            self.write(data)
            deadline = time.monotonic() + timeout
            with self._cond:
                while slot[0] is None and not self._closed:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    self._cond.wait(left)
            return slot[0]
        finally:
            with self._cond:
                self._pending.pop(key, None)

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()
