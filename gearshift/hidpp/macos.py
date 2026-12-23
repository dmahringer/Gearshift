"""Shared access to device reports through HIDAPI's macOS IOKit backend."""
from __future__ import annotations

import ctypes
import threading

import hid

from .transport import LOGITECH_VID, HidrawInfo

_lock = threading.Lock()
_api = None


def _shared_api():
    global _api
    if _api is None:
        # cython-hidapi has no wrapper for this setting. Initialize first since
        # HIDAPI's default on Darwin is to seize the device from the OS.
        lib = ctypes.CDLL(hid.__file__)
        lib.hid_init.argtypes = []
        lib.hid_init.restype = ctypes.c_int
        lib.hid_darwin_set_open_exclusive.argtypes = [ctypes.c_int]
        lib.hid_darwin_set_open_exclusive.restype = None
        lib.hid_error.argtypes = [ctypes.c_void_p]
        lib.hid_error.restype = ctypes.c_wchar_p
        if lib.hid_init() != 0:
            raise OSError("HIDAPI could not initialize IOKit")
        lib.hid_darwin_set_open_exclusive(0)
        _api = lib
    return _api


def enumerate_devices(vendor: int) -> list[HidrawInfo]:
    with _lock:
        _shared_api()
        entries = hid.enumerate(vendor)
    devices = {}
    for entry in entries:
        vid = entry["vendor_id"]
        # IOKit can list the same interface once per top-level collection.
        # Only Logitech's vendor collections are candidates for HID++.
        hidpp = vid == LOGITECH_VID and entry["usage_page"] in (0xFF00, 0xFF43)
        if not entry["path"] or (vid == LOGITECH_VID and not hidpp):
            continue
        path = entry["path"].decode("utf-8")
        devices[path] = HidrawInfo(
            path=path, vid=vid, pid=entry["product_id"], name=entry["product_string"] or "Unknown",
            interface=entry["interface_number"],
            bus={1: "usb", 2: "bluetooth"}.get(entry["bus_type"], "unknown"),
            supports_hidpp=hidpp,
        )
    return sorted(devices.values(), key=lambda device: device.path)


class HidConnection:
    def __init__(self, path: str, hidpp: bool):
        self.device = hid.device()
        self.long_only = False
        with _lock:
            lib = _shared_api()
            try:
                self.device.open_path(path.encode("utf-8"))
            except OSError as ex:
                detail = lib.hid_error(None) or str(ex)
                raise OSError(f"{detail}. Check Gearshift's Input Monitoring access in System Settings.") from ex
        if hidpp:
            try:
                descriptor = bytes(self.device.get_report_descriptor())
                short = b"\x85\x10" in descriptor
                long = b"\x85\x11" in descriptor
                if not (short or long):
                    raise OSError("interface does not declare HID++ reports")
                self.long_only = long and not short
            except Exception:
                self.close()
                raise

    def read(self) -> bytes:
        return bytes(self.device.read(64, timeout_ms=100))

    def write(self, data: bytes) -> None:
        if self.device.write(data) != len(data):
            raise OSError(self.device.error() or "could not send HID report")

    def close(self) -> None:
        self.device.close()
