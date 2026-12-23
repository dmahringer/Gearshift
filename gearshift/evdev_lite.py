"""Just enough of evdev/uinput for Gearshift, with no compiled dependency.

python-evdev needs a C compiler to install, which immutable distros (Bazzite,
SteamOS, Silverblue) don't have. This talks to the kernel directly with ioctl.
Only the parts Gearshift uses are implemented.
"""
from __future__ import annotations

import os
import struct
import types

try:
    import fcntl
except ImportError:      # Windows: only the key names (ecodes) are used there
    fcntl = None

from ._codes import CODES

# ------------------------------------------------------------------ ecodes
ecodes = types.SimpleNamespace(**CODES)
ecodes.ecodes = dict(CODES)


def _reverse(prefixes):
    out: dict[int, object] = {}
    for n, v in sorted(CODES.items()):
        if n.startswith(prefixes):
            if v in out:
                prev = out[v]
                out[v] = (prev if isinstance(prev, list) else [prev]) + [n]
            else:
                out[v] = n
    return out


ecodes.KEY = _reverse(("KEY_",))
ecodes.BTN = _reverse(("BTN_",))
ecodes.keys = {**ecodes.KEY, **ecodes.BTN}

EV_SYN, EV_KEY, EV_REL, EV_MSC, EV_LED = (CODES[n] for n in ("EV_SYN", "EV_KEY", "EV_REL", "EV_MSC", "EV_LED"))

# ------------------------------------------------------------------ ioctl numbers
_IOC_WRITE, _IOC_READ = 1, 2


def _IOC(d, t, nr, size):
    return (d << 30) | (size << 16) | (ord(t) << 8) | nr


EVIOCGRAB = _IOC(_IOC_WRITE, "E", 0x90, 4)
def EVIOCGBIT(ev, length): return _IOC(_IOC_READ, "E", 0x20 + ev, length)
def EVIOCGNAME(length): return _IOC(_IOC_READ, "E", 0x06, length)
EVIOCGID = _IOC(_IOC_READ, "E", 0x02, 8)

UI_DEV_CREATE = _IOC(0, "U", 1, 0)
UI_DEV_DESTROY = _IOC(0, "U", 2, 0)
UI_DEV_SETUP = _IOC(_IOC_WRITE, "U", 3, 92)        # struct uinput_setup
UI_SET_BIT = {"EV": 100, "KEY": 101, "REL": 102, "MSC": 104, "LED": 105}


def UI_SET(kind): return _IOC(_IOC_WRITE, "U", UI_SET_BIT[kind], 4)


_EVENT = struct.Struct("llHHi")      # struct input_event: timeval, type, code, value
_MAX = {EV_KEY: 0x2FF, EV_REL: 0x0F, EV_MSC: 0x07, EV_LED: 0x0F}


class InputEvent:
    __slots__ = ("sec", "usec", "type", "code", "value")

    def __init__(self, sec, usec, type, code, value):
        self.sec, self.usec, self.type, self.code, self.value = sec, usec, type, code, value

    def __repr__(self):
        return f"InputEvent(type={self.type}, code={self.code}, value={self.value})"


def _bits(buf: bytes) -> list[int]:
    return [i * 8 + b for i, byte in enumerate(buf) for b in range(8) if byte & (1 << b)]


class InputDevice:
    def __init__(self, path: str):
        self.path = path
        if fcntl is None:
            raise OSError("evdev is Linux only")
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        buf = bytearray(256)
        try:
            n = fcntl.ioctl(self.fd, EVIOCGNAME(256), buf)
            self.name = bytes(buf[:max(0, n - 1)]).decode("utf-8", "replace")
        except OSError:
            self.name = ""
        self.info = struct.unpack("HHHH", fcntl.ioctl(self.fd, EVIOCGID, bytes(8)))

    def capabilities(self) -> dict[int, list[int]]:
        types_ = _bits(fcntl.ioctl(self.fd, EVIOCGBIT(0, 4), bytes(4)))
        caps = {}
        for t in types_:
            if t in _MAX:
                size = _MAX[t] // 8 + 1
                caps[t] = _bits(fcntl.ioctl(self.fd, EVIOCGBIT(t, size), bytes(size)))
        return caps

    def read(self):
        try:
            data = os.read(self.fd, _EVENT.size * 64)
        except BlockingIOError:
            return []
        if not data:
            raise OSError("device gone")
        return [InputEvent(*_EVENT.unpack_from(data, o)) for o in range(0, len(data) - _EVENT.size + 1, _EVENT.size)]

    def write(self, type_, code, value):
        os.write(self.fd, _EVENT.pack(0, 0, type_, code, value))

    def grab(self):
        fcntl.ioctl(self.fd, EVIOCGRAB, 1)

    def ungrab(self):
        fcntl.ioctl(self.fd, EVIOCGRAB, 0)

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class UInput:
    """A virtual input device. events: {EV_KEY: [codes], EV_REL: [...], ...}"""

    def __init__(self, events: dict[int, list[int]], name="Gearshift virtual device",
                 vendor=0x046D, product=0x0000):
        self.fd = os.open("/dev/uinput", os.O_RDWR | os.O_NONBLOCK)
        kinds = {EV_KEY: "KEY", EV_REL: "REL", EV_MSC: "MSC", EV_LED: "LED"}
        for t, codes in events.items():
            if t not in kinds or not codes:
                continue
            fcntl.ioctl(self.fd, UI_SET("EV"), t)
            for c in codes:
                fcntl.ioctl(self.fd, UI_SET(kinds[t]), c)
        setup = struct.pack("HHHH80sI", 0x03, vendor, product, 1, name.encode()[:79], 0)
        fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
        fcntl.ioctl(self.fd, UI_DEV_CREATE)

    @classmethod
    def from_device(cls, *devices: InputDevice, name="Gearshift device"):
        merged: dict[int, set] = {}
        for d in devices:
            for t, codes in d.capabilities().items():
                merged.setdefault(t, set()).update(codes)
        return cls({t: sorted(c) for t, c in merged.items()}, name=name)

    def write(self, type_, code, value):
        os.write(self.fd, _EVENT.pack(0, 0, type_, code, value))

    def write_event(self, ev: InputEvent):
        self.write(ev.type, ev.code, ev.value)

    def syn(self):
        self.write(EV_SYN, 0, 0)

    def read(self):
        """Events the system sends *to* the virtual device (e.g. caps-lock LED)."""
        try:
            data = os.read(self.fd, _EVENT.size * 16)
        except BlockingIOError:
            return []
        return [InputEvent(*_EVENT.unpack_from(data, o)) for o in range(0, len(data) - _EVENT.size + 1, _EVENT.size)]

    def close(self):
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        except OSError:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass
