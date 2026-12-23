"""Button assignments, macros and press-to-select on Windows.

Linux hands Gearshift one input device at a time; Windows has no such thing without a
kernel driver. What it has instead:

  * low-level hooks see every key and mouse button and can hold one back. They run only
    while the active profile assigns an ordinary key or one of the five buttons Windows
    knows, or while keys are being recorded. They can't tell devices apart, so such an
    assignment also applies to the same button of another mouse or keyboard.
  * everything else (G6 and up, G-keys, M-keys) arrives over HID++ straight from the
    device, as on Linux, and never comes near the hooks.
  * SendInput types the result. Our own input is marked, so the hooks let it through.
  * raw input tells which device a press came from (for press-to-select), but not in time
    to hold it back.

Windows drops a hook that answers slowly, and the pointer waits for it on every move, so
the hook only decides; actions run on a worker thread.
"""
from __future__ import annotations

import ctypes
import logging
import queue
import re
import threading
import time
from ctypes import wintypes as w

from .evdev_lite import ecodes as e
from .remap import Remapper, name_of
from .scancodes import EXT, SCAN_OF, VK_OF, code_from

log = logging.getLogger(__name__)

STANDARD_BUTTONS = ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA"]
MARK = 0x47534654        # dwExtraInfo of our own input

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_INPUT, WM_QUIT, WM_APP = 0x00FF, 0x0012, 0x8000
LLKHF_EXTENDED = 0x01
ALTGR_CTRL = 0x21D       # the left Ctrl Windows makes up in front of AltGr (German layout ...)
MOUSE_MESSAGES = {0x201: ("BTN_LEFT", 1), 0x202: ("BTN_LEFT", 0), 0x204: ("BTN_RIGHT", 1),
                  0x205: ("BTN_RIGHT", 0), 0x207: ("BTN_MIDDLE", 1), 0x208: ("BTN_MIDDLE", 0)}
X_MESSAGES = {0x20B: 1, 0x20C: 0}

# code -> (flag down, flag up, mouseData)
MOUSE_FLAGS = {e.BTN_LEFT: (0x02, 0x04, 0), e.BTN_RIGHT: (0x08, 0x10, 0), e.BTN_MIDDLE: (0x20, 0x40, 0),
               e.BTN_SIDE: (0x80, 0x100, 1), e.BTN_EXTRA: (0x80, 0x100, 2)}
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 1, 2, 8


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _INPUTUNION)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", w.DWORD), ("scanCode", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", w.POINT), ("mouseData", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", w.USHORT), ("usUsage", w.USHORT), ("dwFlags", w.DWORD), ("hwndTarget", w.HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", w.DWORD), ("dwSize", w.DWORD), ("hDevice", w.HANDLE), ("wParam", w.WPARAM)]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [("usFlags", w.USHORT), ("pad", w.USHORT), ("usButtonFlags", w.USHORT), ("usButtonData", w.USHORT),
                ("ulRawButtons", w.ULONG), ("lLastX", w.LONG), ("lLastY", w.LONG), ("ulExtraInformation", w.ULONG)]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", w.USHORT), ("Flags", w.USHORT), ("Reserved", w.USHORT), ("VKey", w.USHORT),
                ("Message", w.UINT), ("ExtraInformation", w.ULONG)]


class _RAWUNION(ctypes.Union):
    _fields_ = [("mouse", RAWMOUSE), ("keyboard", RAWKEYBOARD)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("data", _RAWUNION)]


_user32 = None


def user32():
    """user32 with the signatures we use: ctypes would cut 64-bit handles to an int."""
    global _user32
    if _user32 is None:
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, w.WPARAM, w.LPARAM)
        for name, res, args in (
                ("SendInput", w.UINT, [w.UINT, ctypes.POINTER(INPUT), ctypes.c_int]),
                ("SetWindowsHookExW", w.HANDLE, [ctypes.c_int, u.HOOKPROC, w.HINSTANCE, w.DWORD]),
                ("UnhookWindowsHookEx", w.BOOL, [w.HANDLE]),
                ("CallNextHookEx", LRESULT, [w.HANDLE, ctypes.c_int, w.WPARAM, w.LPARAM]),
                ("GetMessageW", ctypes.c_int, [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]),
                ("PeekMessageW", w.BOOL, [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]),
                ("DispatchMessageW", LRESULT, [ctypes.POINTER(w.MSG)]),
                ("PostThreadMessageW", w.BOOL, [w.DWORD, w.UINT, w.WPARAM, w.LPARAM]),
                ("CreateWindowExW", w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]),
                ("DestroyWindow", w.BOOL, [w.HWND]),
                ("RegisterRawInputDevices", w.BOOL, [ctypes.POINTER(RAWINPUTDEVICE), w.UINT, w.UINT]),
                ("GetRawInputData", w.UINT, [w.HANDLE, w.UINT, w.LPVOID, ctypes.POINTER(w.UINT), w.UINT]),
                ("GetRawInputDeviceInfoW", w.UINT, [w.HANDLE, w.UINT, w.LPVOID, ctypes.POINTER(w.UINT)])):
            fn = getattr(u, name)
            fn.restype, fn.argtypes = res, args
        _user32 = u
    return _user32


# ---------------------------------------------------------------------- output
class SendInputOutput:
    """Types and clicks, like the virtual devices on Linux. Scan codes, because many games
    don't look at virtual keys."""

    def __init__(self):
        self._warned: set[int] = set()

    @staticmethod
    def build(code: int, value: int) -> INPUT | None:
        if code in MOUSE_FLAGS:
            down, up, data = MOUSE_FLAGS[code]
            i = INPUT(type=0)
            i.u.mi = MOUSEINPUT(0, 0, data, down if value else up, 0, MARK)
            return i
        flags = 0 if value else KEYEVENTF_KEYUP
        if code in VK_OF:
            vk = VK_OF[code]
            ki = KEYBDINPUT(vk, 0, flags | (KEYEVENTF_EXTENDEDKEY if vk >= 0xA6 else 0), 0, MARK)
        elif code in SCAN_OF:
            scan = SCAN_OF[code]
            ki = KEYBDINPUT(0, scan & 0xFF, flags | KEYEVENTF_SCANCODE |
                            (KEYEVENTF_EXTENDEDKEY if scan & EXT else 0), 0, MARK)
        else:
            return None
        i = INPUT(type=1)
        i.u.ki = ki
        return i

    def key(self, code: int, value: int) -> None:
        i = self.build(code, value)
        if i is None:
            if code not in self._warned:
                self._warned.add(code)
                log.warning("Windows has no key for %s", name_of(code) or code)
            return
        if not user32().SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT)):
            log.debug("Windows refused %s (a program run as administrator is in front?)", name_of(code))


# ---------------------------------------------------------------------- hooks and raw input
class InputThread:
    """The thread with the message loop that hooks and raw input need. What should run is
    set with want(); the hooks are gone again as soon as nobody wants them."""

    def __init__(self, on_key=None, on_button=None, on_raw=None):
        """on_key(code, down, time_ms, altgr_ctrl) and on_button(name, down) return True to
        hold the event back; on_raw(device_name, name) reports a press."""
        self.on_key, self.on_button, self.on_raw = on_key, on_button, on_raw
        self.wanted = {"key": False, "mouse": False, "raw": False}
        self.active: dict[str, object] = {}
        self._lock = threading.Lock()
        self._thread = None
        self._tid = 0
        self._names: dict[int, str] = {}

    def want(self, wait: float = 0, **what: bool) -> bool:
        """Returns whether everything asked for is running (wait: seconds to give it)."""
        with self._lock:
            if all(self.wanted[k] == v for k, v in what.items()) and not wait:
                return all(bool(self.active.get(k)) for k, v in what.items() if v)
            self.wanted.update(what)
            if any(self.wanted.values()) and (self._thread is None or not self._thread.is_alive()):
                ready = threading.Event()
                self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True, name="input")
                self._thread.start()
                ready.wait(2)
            if self._tid:
                user32().PostThreadMessageW(self._tid, WM_APP, 0, 0)
        end = time.monotonic() + wait
        while True:
            if all(bool(self.active.get(k)) == v for k, v in what.items()):
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.01)

    def close(self) -> None:
        self.want(wait=1, key=False, mouse=False, raw=False)
        if self._tid:
            user32().PostThreadMessageW(self._tid, WM_QUIT, 0, 0)

    def _run(self, ready) -> None:
        u = user32()
        # HOOKPROCs must stay referenced while Windows may call them
        self._procs = {"key": u.HOOKPROC(self._key_proc), "mouse": u.HOOKPROC(self._mouse_proc)}
        msg = w.MSG()
        u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)       # creates the message queue
        k = ctypes.WinDLL("kernel32")
        # the pointer waits for the mouse hook: answer before anything else gets to run
        k.GetCurrentThread.restype = w.HANDLE
        k.SetThreadPriority.argtypes = [w.HANDLE, ctypes.c_int]
        k.SetThreadPriority(k.GetCurrentThread(), 15)          # THREAD_PRIORITY_TIME_CRITICAL
        self._tid = k.GetCurrentThreadId()
        ready.set()
        try:
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_APP and not msg.hWnd:
                    self._sync()
                elif msg.message == WM_INPUT:
                    self._raw(msg.lParam)
                    u.DispatchMessageW(ctypes.byref(msg))      # lets Windows free the data
                else:
                    u.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._tid = 0
            self.wanted = dict.fromkeys(self.wanted, False)
            self._sync()

    def _sync(self) -> None:
        u = user32()
        for kind, hook_id in (("key", WH_KEYBOARD_LL), ("mouse", WH_MOUSE_LL)):
            if self.wanted[kind] and not self.active.get(kind):
                h = u.SetWindowsHookExW(hook_id, self._procs[kind], None, 0)
                if not h:
                    log.error("cannot install the %s hook: %s", kind, ctypes.WinError(ctypes.get_last_error()))
                self.active[kind] = h
            elif not self.wanted[kind] and self.active.get(kind):
                u.UnhookWindowsHookEx(self.active.pop(kind))
        if self.wanted["raw"] and not self.active.get("raw"):
            hwnd = u.CreateWindowExW(0, "STATIC", "Gearshift input", 0, 0, 0, 0, 0, w.HWND(-3), None, None, None)
            devs = (RAWINPUTDEVICE * 2)(RAWINPUTDEVICE(1, 2, 0x100, hwnd), RAWINPUTDEVICE(1, 6, 0x100, hwnd))
            if hwnd and u.RegisterRawInputDevices(devs, 2, ctypes.sizeof(RAWINPUTDEVICE)):
                self.active["raw"] = hwnd
            else:
                log.warning("press-to-select: no raw input: %s", ctypes.WinError(ctypes.get_last_error()))
                if hwnd:
                    u.DestroyWindow(hwnd)
        elif not self.wanted["raw"] and self.active.get("raw"):
            devs = (RAWINPUTDEVICE * 2)(RAWINPUTDEVICE(1, 2, 1, None), RAWINPUTDEVICE(1, 6, 1, None))
            u.RegisterRawInputDevices(devs, 2, ctypes.sizeof(RAWINPUTDEVICE))
            u.DestroyWindow(self.active.pop("raw"))
            self._names.clear()

    def _key_proc(self, n, wp, lp):
        if n == 0:
            try:
                k = KBDLLHOOKSTRUCT.from_address(lp)
                if k.dwExtraInfo != MARK:
                    fake = k.scanCode == ALTGR_CTRL
                    code = e.KEY_LEFTCTRL if fake else code_from(k.vkCode, k.scanCode, bool(k.flags & LLKHF_EXTENDED))
                    if code and self.on_key(code, wp in (WM_KEYDOWN, WM_SYSKEYDOWN), k.time, fake):
                        return 1
            except Exception:
                log.exception("keyboard hook")
        return user32().CallNextHookEx(None, n, wp, lp)

    def _mouse_proc(self, n, wp, lp):
        if n == 0 and wp != 0x200:                             # moves pass straight through
            try:
                ev = MOUSE_MESSAGES.get(wp)
                if ev or wp in X_MESSAGES:
                    m = MSLLHOOKSTRUCT.from_address(lp)
                    if m.dwExtraInfo != MARK:
                        name, down = ev or ("BTN_SIDE" if m.mouseData >> 16 == 1 else "BTN_EXTRA", X_MESSAGES[wp])
                        if self.on_button(name, bool(down)):
                            return 1
            except Exception:
                log.exception("mouse hook")
        return user32().CallNextHookEx(None, n, wp, lp)

    def _device_name(self, handle) -> str:
        if not handle:
            return ""                                          # typed by a program
        if handle not in self._names:
            size = w.UINT(0)
            u = user32()
            u.GetRawInputDeviceInfoW(handle, 0x20000007, None, ctypes.byref(size))
            buf = ctypes.create_unicode_buffer(size.value + 1)
            u.GetRawInputDeviceInfoW(handle, 0x20000007, buf, ctypes.byref(size))
            self._names[handle] = buf.value
        return self._names[handle]

    def _raw(self, lparam) -> None:
        r, size = RAWINPUT(), w.UINT(ctypes.sizeof(RAWINPUT))
        got = user32().GetRawInputData(lparam, 0x10000003, ctypes.byref(r), ctypes.byref(size),
                                       ctypes.sizeof(RAWINPUTHEADER))
        if got in (0, 0xFFFFFFFF):
            return
        names = raw_presses(r)
        if names:
            device = self._device_name(r.header.hDevice)
            for n in names:
                self.on_raw(device, n)


def raw_presses(r: RAWINPUT) -> list[str]:
    """Names of what one raw input event pressed (releases and moves: nothing)."""
    if r.header.dwType == 0:
        f, data = r.data.mouse.usButtonFlags, r.data.mouse.usButtonData
        names = [n for bit, n in ((1, "BTN_LEFT"), (4, "BTN_RIGHT"), (0x10, "BTN_MIDDLE")) if f & bit]
        if f & 0x40:
            names.append("BTN_SIDE" if data == 1 else "BTN_EXTRA")
        return names
    if r.header.dwType == 1:
        k = r.data.keyboard
        if k.Flags & 1 or k.VKey == 0xFF:                      # released, or part of a fake sequence
            return []
        code = code_from(k.VKey, k.MakeCode, bool(k.Flags & 2))
        return [name_of(code)] if code else []
    return []


# ---------------------------------------------------------------------- which device is it?
def input_ids(info, kind: str) -> list[str]:
    """What takes the place of the evdev nodes: enough to recognize the device's raw input."""
    if kind in ("keyboard", "numpad"):
        return [f"{info.vid:04x}:{info.pid:04x}:keyboard"]
    return [] if kind in ("headset", "receiver") else [f"{info.vid:04x}:{info.pid:04x}:mouse"]


def button_names_for(ids: list[str]) -> list[str]:
    return list(STANDARD_BUTTONS) if any(i.endswith(":mouse") for i in ids) else []


# \\?\HID#VID_046D&PID_C539&MI_01... or, over Bluetooth, ..._VID&02046d_PID&b342...
_IDS = re.compile(r"VID[_&][0-9A-F]*?([0-9A-F]{4})[_&]+PID[_&]([0-9A-F]{4})", re.I)


def matches(device_name: str, button: str, ids: list[str]) -> bool:
    m = _IDS.search(device_name)
    kind = "mouse" if button.startswith("BTN_") else "keyboard"
    return bool(m) and f"{m[1]}:{m[2]}:{kind}".lower() in ids


class WindowsButtonSpy:
    """Same job as remap.ButtonSpy: reports presses without taking them over."""

    def __init__(self, on_press):
        self.on_press = on_press
        self.devs: dict[str, list[str]] = {}
        self.input = InputThread(on_raw=self._raw)

    def watch(self, uid: str, ids: list[str]) -> None:
        self.devs[uid] = ids
        self.input.want(raw=True)

    def unwatch_all(self) -> None:
        self.devs.clear()
        self.input.want(raw=False)

    def _raw(self, device_name: str, name: str) -> None:
        for uid, ids in list(self.devs.items()):
            if matches(device_name, name, ids):
                self.on_press(uid, name)
                return


# ---------------------------------------------------------------------- remapping
class WindowsRemapper(Remapper):
    """remap.Remapper with hooks instead of grabbed devices."""

    def __init__(self, get_macro, on_special):
        super().__init__(get_macro, on_special)
        self.input = InputThread(on_key=self._on_key, on_button=self._on_button)
        self._held: dict[str, str | None] = {}     # held back while pressed -> uid it acts for
        self._work: queue.Queue = queue.Queue()
        threading.Thread(target=self._worker, daemon=True, name="actions").start()

    def _output(self):
        return SendInputOutput()

    # -- actions never run inside a hook
    def _worker(self) -> None:
        while True:
            fn, args = self._work.get()
            try:
                fn(*args)
            except Exception:
                log.exception("input action")

    def _run(self, uid, a, pressed) -> None:
        if a.get("type") == "gshift":
            super()._run(uid, a, pressed)          # the very next press depends on it
        else:
            self._work.put((super()._run, (uid, a, pressed)))

    # -- what the hooks are needed for
    def configure(self, uid: str, evdev_paths: list[str], assignments: dict, shifted: dict) -> None:
        self.maps[uid] = (assignments or {}, shifted or {})
        self._update_hooks()

    def forget(self, uid: str) -> None:
        self.maps.pop(uid, None)
        self._update_hooks()

    def _update_hooks(self, wait: float = 0) -> bool:
        names = {k for tables in list(self.maps.values()) for t in tables for k, a in list(t.items())
                 if a.get("type", "default") != "default"}
        names |= set(self._held)         # stay until it is let go, or its action would hang
        return self.input.want(wait, key=self.recording is not None or any(n.startswith("KEY_") for n in names),
                               mouse=any(n in STANDARD_BUTTONS for n in names))

    def _owner(self, name: str) -> str | None:
        """The device whose assignment a press of `name` triggers right now."""
        for uid, (normal, shifted) in list(self.maps.items()):
            table = shifted if self.shift.get(uid) and name in shifted else normal
            if table.get(name, {}).get("type", "default") != "default":
                return uid
        return None

    # -- called from the hooks: True holds the event back
    def _on_button(self, name: str, down: bool) -> bool:
        return self._event(name, down)

    def _on_key(self, code: int, down: bool, t: int, altgr_ctrl: bool) -> bool:
        name = name_of(code)
        if altgr_ctrl:           # belongs to the AltGr press right behind it
            return self.recording is not None or self._owner("KEY_RIGHTALT") is not None
        rec = self.recording
        if rec is not None:
            if down and name not in self._held:
                self._held[name] = None
                rec.append({"name": name, "down": True, "t": t / 1000})
                return True
            if not down and name in self._held and self._held[name] is None:
                rec.append({"name": name, "down": False, "t": t / 1000})
        return self._event(name, down)

    def _event(self, name: str, down: bool) -> bool:
        if down:
            if name in self._held:
                return True                        # autorepeat
            uid = self._owner(name)
            if uid is None:
                return False
            self._held[name] = uid
            self.dispatch(uid, name, 1)
            if self.on_press:
                self._work.put((self.on_press, (uid, name)))
            return True
        if name not in self._held:
            return False                           # pressed before we were watching: let it go up
        uid = self._held.pop(name)
        if uid is not None:
            self.dispatch(uid, name, 0)
        self._work.put((self._update_hooks, ()))   # a hook kept only for this press can go
        return True

    # -- recording: every keyboard, since hooks see them all
    def record_start(self, devices: dict) -> bool:
        self.record_errors = []
        self.recording = []
        if self._update_hooks(wait=2):
            return True
        self.recording = None
        self._update_hooks()
        self.record_errors.append("Windows refused the keyboard hook")
        return False

    def record_take(self) -> list[dict]:
        rec, out = self.recording, []
        while rec:                                 # pop: the hook may append meanwhile
            out.append(rec.pop(0))
        return out

    def record_stop(self) -> None:
        self.recording = None
        self._update_hooks()

    def close(self) -> None:
        super().close()
        self.input.close()
        for name, uid in list(self._held.items()):
            if uid is not None:
                self.dispatch(uid, name, 0)
        self._held.clear()
        done = threading.Event()
        self._work.put((done.set, ()))
        done.wait(1)
