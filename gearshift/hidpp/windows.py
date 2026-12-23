"""Device reports on Windows, through HIDAPI.

Windows splits one HID interface into a device per top-level collection, and Logitech puts
the short (0x10) and the long (0x11) HID++ reports into collections of their own. So the
pieces of an interface are found by their path, opened together and used as one connection.

Only vendor collections are opened. They are shared, need no administrator rights, and
Windows keeps the keyboard and mouse collections to itself.
"""
from __future__ import annotations

import ctypes
import logging
import queue
import re
import threading

from .transport import LOGITECH_VID, REPORT_LONG, REPORT_SHORT, REPORT_VLONG, HidrawInfo

log = logging.getLogger(__name__)

HIDPP_PAGES = (0xFF00, 0xFF43)
HIDPP_USAGES = {0x01: REPORT_SHORT, 0x02: REPORT_LONG, 0x04: REPORT_VLONG}   # low byte of the usage
SEPARATOR = "|"            # joins the collection paths of one interface; never part of a path
_lock = threading.Lock()   # HIDAPI's enumerate and open share global state


def interface_key(path: str) -> str:
    r"""What the collections of one interface have in common:
    \\?\HID#VID_046D&PID_C539&MI_02&Col01#7&2f3a1b&0&0000#{4d1e55b2-...}
    \\?\HID#VID_046D&PID_C539&MI_02&Col02#7&2f3a1b&0&0001#{4d1e55b2-...}
    Two receivers of the same model differ in the instance part (7&2f3a1b&0)."""
    parts = path.lower().split("#")
    if len(parts) < 3:
        return path.lower()
    return re.sub(r"&col[0-9a-f]+$", "", parts[1]) + "#" + parts[2].rpartition("&")[0]


def group_collections(entries: list[dict]) -> list[HidrawInfo]:
    """HIDAPI's list of collections -> one entry per interface with vendor reports."""
    groups: dict[str, list[dict]] = {}
    for e in entries:
        if not e["path"]:
            continue
        logitech = e["vendor_id"] == LOGITECH_VID
        if (e["usage_page"] in HIDPP_PAGES) if logitech else (e["usage_page"] >= 0xFF00):
            groups.setdefault(interface_key(e["path"].decode("utf-8", "replace")), []).append(e)
    out = []
    for es in groups.values():
        es.sort(key=lambda e: e["path"])
        first, hidpp = es[0], es[0]["vendor_id"] == LOGITECH_VID
        reports = {HIDPP_USAGES.get(e["usage"] & 0xFF) for e in es}
        if hidpp and not reports & {REPORT_SHORT, REPORT_LONG}:
            continue
        out.append(HidrawInfo(
            path=SEPARATOR.join(e["path"].decode("utf-8", "replace") for e in es),
            vid=first["vendor_id"], pid=first["product_id"], name=first["product_string"] or "Unknown",
            interface=first["interface_number"],
            bus={1: "usb", 2: "bluetooth"}.get(first.get("bus_type"), "unknown"),
            supports_hidpp=hidpp, long_only=hidpp and REPORT_SHORT not in reports))
    return sorted(out, key=lambda i: i.path)


def enumerate_devices(vendor: int) -> list[HidrawInfo]:
    import hid
    with _lock:
        entries = hid.enumerate(vendor)
    return group_collections(entries)


def snapshot() -> tuple:
    """The HID interfaces present right now, without opening any of them: cheap enough to
    look for plugged and unplugged devices every few seconds."""
    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]
    hid_class = GUID(0x4D1E55B2, 0xF16F, 0x11CF, (ctypes.c_ubyte * 8)(0x88, 0xCB, 0, 0x11, 0x11, 0, 0, 0x30))
    cfg = ctypes.WinDLL("cfgmgr32")
    size = ctypes.c_ulong()
    for _ in range(3):       # the list can grow between the two calls
        if cfg.CM_Get_Device_Interface_List_SizeW(ctypes.byref(size), ctypes.byref(hid_class), None, 0):
            break
        buf = ctypes.create_unicode_buffer(size.value + 1)
        if cfg.CM_Get_Device_Interface_ListW(ctypes.byref(hid_class), None, buf, size, 0) == 0:
            return tuple(sorted(p for p in buf[:size.value].split("\0") if p))
    raise OSError("could not list HID devices")


class HidConnection:
    """The vendor collections of one interface as a single connection."""

    def __init__(self, path: str, hidpp: bool):
        import hid
        self._in: queue.Queue = queue.Queue()
        self._closing = False
        self._readers: list = []
        self._writers: list = []
        self._threads: list[threading.Thread] = []
        self._route: dict[int, object] = {}       # report id -> the handle that takes it
        usages = {}
        if hidpp:
            with _lock:
                usages = {e["path"]: e["usage"] & 0xFF for e in hid.enumerate(LOGITECH_VID)}
        try:
            for p in path.split(SEPARATOR):
                raw = p.encode("utf-8")
                # A handle each for reading and writing: HIDAPI handles are not thread safe
                r, w = hid.device(), hid.device()
                with _lock:
                    r.open_path(raw)
                    self._readers.append(r)
                    w.open_path(raw)
                    self._writers.append(w)
                for rid in self._report_ids(w, HIDPP_USAGES.get(usages.get(raw))):
                    self._route.setdefault(rid, w)
        except Exception:
            self.close()
            raise
        self.long_only = hidpp and REPORT_SHORT not in self._route
        for r in self._readers:
            t = threading.Thread(target=self._read_loop, args=(r,), daemon=True, name="hid read")
            self._threads.append(t)
            t.start()

    @staticmethod
    def _report_ids(dev, by_usage: int | None) -> set[int]:
        """The report ids of a collection: from its usage for HID++, else its descriptor."""
        if by_usage:
            return {by_usage}
        try:
            desc = bytes(dev.get_report_descriptor())
        except Exception:
            return set()
        return {desc[i + 1] for i in range(len(desc) - 1) if desc[i] == 0x85}

    def _read_loop(self, dev) -> None:
        try:
            while not self._closing:
                data = dev.read(64, timeout_ms=100)
                if data:
                    self._in.put(bytes(data))
        except (OSError, ValueError) as ex:
            self._in.put(ex)

    def read(self) -> bytes:
        try:
            data = self._in.get(timeout=0.1)
        except queue.Empty:
            return b""
        if isinstance(data, Exception):
            raise OSError(f"HID device disconnected ({data})")
        return data

    def write(self, data: bytes) -> None:
        dev = self._route.get(data[0]) or self._writers[0]
        # Windows wants whole reports, so HIDAPI may count more bytes than we handed over
        if dev.write(data) < len(data):
            raise OSError(dev.error() or "could not send HID report")

    def close(self) -> None:
        self._closing = True
        for t in self._threads:
            t.join(2)
        for d in self._readers + self._writers:
            d.close()
