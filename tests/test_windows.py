"""The Windows port. The logic is tested everywhere; hooks, IPC and window detection only on Windows."""
import os, sys, threading, time
from types import SimpleNamespace
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from gearshift import scancodes, winput as W
from gearshift.evdev_lite import ecodes as e
from gearshift.hidpp import manager as M, windows as H
from gearshift.hidpp.transport import HidrawInfo, HidrawTransport

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
GUID = "#{4d1e55b2-f16f-11cf-88cb-001111000030}"


def col(path, page, usage, vid=0x46D, pid=0xC539, iface=2, bus=1):
    return {"path": (path + GUID).encode(), "vendor_id": vid, "product_id": pid, "usage_page": page, "usage": usage,
            "product_string": "USB Receiver", "interface_number": iface, "bus_type": bus}


SHORT = r"\\?\HID#VID_046D&PID_C539&MI_02&Col01#7&2f3a1b&0&0000"
LONG = r"\\?\HID#VID_046D&PID_C539&MI_02&Col02#7&2f3a1b&0&0001"
OTHER = r"\\?\HID#VID_046D&PID_C539&MI_02&Col01#7&99aa11&0&0000"


# ---------------------------------------------------------------- HID collections
def test_collections_of_one_interface_become_one_device():
    got = H.group_collections([
        col(LONG, 0xFF00, 2), col(SHORT, 0xFF00, 1), col(OTHER, 0xFF00, 1),
        col(r"\\?\HID#VID_046D&PID_C539&MI_01&Col01#7&1&0&0000", 0x01, 0x02),      # its mouse: not ours to open
        col(r"\\?\HID#VID_046D&PID_0AB5&MI_03#8&5&0&0000", 0xFF43, 0x0202, pid=0x0AB5, iface=3)])
    assert [i.path.count("|") for i in got] == [0, 1, 0]
    headset, rx, _second_receiver = got
    assert headset.long_only and headset.interface == 3
    assert rx.path == SHORT + GUID + "|" + LONG + GUID and not rx.long_only and rx.supports_hidpp


def fake_hid(monkeypatch, collections):
    """hid module whose handles record what is written and hand out what is queued."""
    log, inbox = [], {}

    class Device:
        def open_path(self, p):
            self.p = p.decode()

        def read(self, _n, timeout_ms=0):
            q = inbox.setdefault(self.p, [])
            if q:
                v = q.pop(0)
                if isinstance(v, Exception):
                    raise v
                return list(v)
            time.sleep(0.005)
            return []

        def write(self, data):
            log.append((self.p, bytes(data)))
            return len(data)

        def get_report_descriptor(self):
            return [0x85, 0x06, 0x85, 0x07]

        def error(self):
            return ""

        def close(self):
            pass
    monkeypatch.setitem(sys.modules, "hid", SimpleNamespace(device=Device, enumerate=lambda vid: collections))
    return log, inbox


def test_reports_go_to_their_collection_and_answers_come_back(monkeypatch):
    log, inbox = fake_hid(monkeypatch, [col(SHORT, 0xFF00, 1), col(LONG, 0xFF00, 2)])
    monkeypatch.setattr(sys, "platform", "win32")
    t = HidrawTransport(SHORT + GUID + "|" + LONG + GUID)
    assert not t.long_only
    answer = bytes([0x11, 1, 0, 0x1A, 4, 2] + [0] * 14)
    threading.Timer(0.1, lambda: inbox.setdefault(LONG + GUID, []).append(answer)).start()
    assert t.request(bytes([0x10, 1, 0, 0x1A, 0, 0, 0]), lambda p: p[3] == 0x1A, timeout=3) == answer
    t.write(bytes([0x11] + [0] * 19))
    assert [(p.split("&Col")[1][:2], d[0]) for p, d in log] == [("01", 0x10), ("02", 0x11)]
    inbox[SHORT + GUID] = [OSError("read error")]              # unplugged
    end = time.time() + 2
    while not t.closed and time.time() < end:
        time.sleep(0.01)
    assert t.closed


# ---------------------------------------------------------------- keys
def test_scan_codes():
    for code, scan in scancodes.SCAN_OF.items():
        assert scancodes.code_from(0, scan & 0xFF, bool(scan & scancodes.EXT)) == code
    assert scancodes.code_from(0x0D, 0x1C, True) == e.KEY_KPENTER
    assert scancodes.code_from(0x13, 0x45, False) == e.KEY_PAUSE
    assert scancodes.code_from(0x90, 0x45, True) == e.KEY_NUMLOCK
    assert scancodes.code_from(0xAD, 0, True) == e.KEY_MUTE


def test_every_ready_made_command_can_be_typed():
    pytest.importorskip("PySide6")
    from gearshift.gui import pages
    for _, keys in pages.COMMANDS:
        assert all(W.SendInputOutput.build(e.ecodes[k], 1) for k in keys)
    for _, a in pages.SYSTEM:
        if "key" in a or "button" in a:
            assert W.SendInputOutput.build(e.ecodes[a.get("key") or a["button"]], 1)


def test_raw_input_device_names():
    usb = ["046d:c539:mouse"]
    assert W.matches(r"\\?\HID#VID_046D&PID_C539&MI_01&Col01#7&1&0&0000", "BTN_SIDE", usb)
    assert not W.matches(r"\\?\HID#VID_046D&PID_C539&MI_00#7&1&0&0000", "KEY_A", usb)
    assert not W.matches(r"\\?\HID#VID_1532&PID_C539&MI_01#7&1&0&0000", "BTN_SIDE", usb)
    ble = r"\\?\HID#{00001812-0000-1000-8000-00805f9b34fb}_Dev_VID&02046d_PID&b342_REV&0012_ab#9&1&0&0000"
    assert W.matches(ble, "KEY_A", ["046d:b342:keyboard"])


# ---------------------------------------------------------------- remapping logic
class Out:
    def __init__(self):
        self.log = []

    def key(self, code, value):
        self.log.append((code, value))


@pytest.fixture
def remapper(monkeypatch):
    monkeypatch.setattr(W.InputThread, "want", lambda self, wait=0, **what: self.wanted.update(what) or True)
    monkeypatch.setattr(W.WindowsRemapper, "_output", lambda self: Out())
    r = W.WindowsRemapper({}.get, lambda *a: None)

    def settle():
        done = threading.Event()
        r._work.put((done.set, ()))
        assert done.wait(2)
        return r.out.log
    r.settle = settle
    return r


def key(*names):
    return {"type": "key", "keys": list(names)}


def test_hooks_run_only_while_needed(remapper):
    r = remapper
    assert r.input.wanted == {"key": False, "mouse": False, "raw": False}
    r.configure("m", [], {"BTN_0x118": key("KEY_A"), "BTN_LEFT": {"type": "default"}}, {})
    assert not r.input.wanted["mouse"]                         # G9 comes over HID++
    r.configure("m", [], {"BTN_SIDE": key("KEY_A")}, {})
    assert r.input.wanted["mouse"] and not r.input.wanted["key"]
    assert r._on_button("BTN_SIDE", True)
    r.configure("m", [], {}, {})                               # profile switch while it is held
    assert r.input.wanted["mouse"]
    assert r._on_button("BTN_SIDE", False)
    assert r.settle() == [(e.KEY_A, 1), (e.KEY_A, 0)]          # never left hanging
    r.settle()
    assert not r.input.wanted["mouse"]


def test_only_assigned_buttons_are_held_back(remapper):
    r = remapper
    r.configure("m", [], {"BTN_EXTRA": {"type": "gshift"}, "BTN_SIDE": key("KEY_A")}, {"BTN_SIDE": key("KEY_B")})
    assert not r._on_button("BTN_LEFT", True) and not r._on_button("BTN_LEFT", False)
    assert not r._on_button("BTN_SIDE", False)                 # pressed before the hook was there
    r._on_button("BTN_EXTRA", True)
    assert r._on_button("BTN_SIDE", True) and r._on_button("BTN_SIDE", False)
    r._on_button("BTN_EXTRA", False)
    r._on_button("BTN_SIDE", True); r._on_button("BTN_SIDE", False)
    assert r.settle() == [(e.KEY_B, 1), (e.KEY_B, 0), (e.KEY_A, 1), (e.KEY_A, 0)]


def test_remapped_altgr_takes_its_made_up_ctrl_along(remapper):
    r = remapper
    assert not r._on_key(e.KEY_LEFTCTRL, True, 0, True)
    r.configure("kb", [], {"KEY_RIGHTALT": key("KEY_F13")}, {})
    assert r._on_key(e.KEY_LEFTCTRL, True, 0, True) and r._on_key(e.KEY_RIGHTALT, True, 0, False)
    assert not r._on_key(e.KEY_LEFTCTRL, True, 0, False)       # the real one


def test_recording_swallows_keys(remapper):
    r = remapper
    assert not r._on_key(e.KEY_ENTER, True, 0, False)          # held down before recording starts
    assert r.record_start({})
    assert not r._on_key(e.KEY_ENTER, False, 1, False)         # must still come up
    for code, down, t in ((e.KEY_LEFTALT, True, 1000), (e.KEY_F4, True, 1250), (e.KEY_F4, True, 1300),
                          (e.KEY_F4, False, 1400)):
        assert r._on_key(code, down, t, False)
    assert [(x["name"], x["down"], x["t"]) for x in r.record_take()] == [
        ("KEY_LEFTALT", True, 1.0), ("KEY_F4", True, 1.25), ("KEY_F4", False, 1.4)]
    r.record_stop()
    assert r.input.wanted["key"]                               # Alt is still down
    assert r._on_key(e.KEY_LEFTALT, False, 1500, False)
    r.settle(); r.settle()
    assert not r.input.wanted["key"] and r.out.log == []


# ---------------------------------------------------------------- extra buttons over HID++
def test_extra_mouse_buttons_keep_their_linux_names(monkeypatch):
    monkeypatch.setattr(M, "WINDOWS", True)
    g = M.GDevice("u", "G502", "mouse", None, HidrawInfo("p", 0x46D, 0xC539, "rx", 2, "usb", True), True)
    monkeypatch.setattr(M.F, "spy_mapping", lambda hid, n: list(range(1, n + 1)))
    g.button_names = W.button_names_for(W.input_ids(g.hidraw, g.kind))
    g.spy_mapping = [0] * 11
    g.refresh_spy()
    assert g.spy_only == ["BTN_FORWARD", "BTN_BACK", "BTN_TASK", "BTN_0x118", "BTN_0x119", "BTN_0x11a"]


def test_g502_extra_button_through_the_daemon(monkeypatch, remapper):
    """Profile with G9 assigned: the mouse's button spy runs, G9 types, and exit stops the spy."""
    from gearshift import daemon as D
    from tests import test_buttonspy as TB
    monkeypatch.setattr(D, "WINDOWS", True)
    monkeypatch.setattr(M, "WINDOWS", True)
    monkeypatch.setattr(W, "WindowsRemapper", lambda macro, special: remapper)
    dm, mouse = TB.setup(monkeypatch)
    dm.mgr.scan()
    TB.assign(dm, {"BTN_0x118": key("KEY_A")})
    assert mouse.mode == 2 and mouse.spy_on and not remapper.input.wanted["mouse"]
    dm._on_hidpp(mouse.spy_event(1 << 8))
    dm._on_hidpp(mouse.spy_event(0))
    assert remapper.settle() == [(e.KEY_A, 1), (e.KEY_A, 0)]
    assert dm.last_press["name"] == "BTN_0x118"
    dm.restore_devices()
    assert mouse.mode == 1 and not mouse.spy_on


# ---------------------------------------------------------------- the real thing
@windows_only
def test_service_wants_its_token(tmp_path, monkeypatch):
    from gearshift import ipc
    path = str(tmp_path / "service.json")
    srv, token, lock = ipc.windows_listen(path)
    assert ipc.windows_service_running(path)
    with pytest.raises(RuntimeError):
        ipc.windows_listen(path)
    results = []

    def serve():
        for _ in range(2):
            c, _ = srv.accept()
            with c, c.makefile("rwb") as f:
                results.append(ipc.token_ok(c, f, token))
                if results[-1]:
                    f.readline(); f.write(b'{"ok": true}\n'); f.flush()
    threading.Thread(target=serve, daemon=True).start()
    assert ipc.Client(path).call("status") == {"ok": True}
    import socket
    s = socket.create_connection(srv.getsockname()); s.sendall(b'{"cmd": "status"}\n')
    s.settimeout(5)
    try:
        assert s.recv(10) == b""
    except ConnectionError:
        pass
    assert results == [True, False]
    ipc.windows_unlisten(path, lock)
    assert not ipc.windows_service_running(path)


@windows_only
def test_hid_snapshot_and_enumeration():
    assert isinstance(H.snapshot(), tuple)
    assert H.enumerate_devices(0x46D) == []


@windows_only
def test_foreground_app():
    from gearshift.winapps import WindowsBackend, exe_name
    assert exe_name(os.getpid()) == os.path.basename(sys.executable).lower()
    assert isinstance(WindowsBackend().windows(), list)


@windows_only
def test_hooks_replace_real_input():
    """Input from 'outside' (not marked as ours) goes in, the assigned key comes out."""
    import ctypes
    seen = []

    class Watcher(W.InputThread):               # installed first, so it only gets what the remapper lets through
        def _key_proc(self, n, wp, lp):
            k = W.KBDLLHOOKSTRUCT.from_address(lp)
            seen.append((k.vkCode, wp in (W.WM_KEYDOWN, W.WM_SYSKEYDOWN)))
            return W.user32().CallNextHookEx(None, n, wp, lp)

        def _mouse_proc(self, n, wp, lp):
            if wp != 0x200:
                seen.append((wp, None))
            return W.user32().CallNextHookEx(None, n, wp, lp)

    def physical(code, value):
        i = W.SendInputOutput.build(code, value)
        (i.u.mi if i.type == 0 else i.u.ki).dwExtraInfo = 0
        assert W.user32().SendInput(1, ctypes.byref(i), ctypes.sizeof(i)) == 1
        time.sleep(0.1)

    watch = Watcher()
    assert watch.want(wait=3, key=True, mouse=True)
    r = W.WindowsRemapper({}.get, lambda *a: None)
    try:
        r.configure("m", [], {"BTN_SIDE": key("KEY_F13"), "KEY_F14": key("KEY_F15")}, {})
        assert r.input.want(wait=3, key=True, mouse=True)
        for code in (e.BTN_SIDE, e.KEY_F14, e.KEY_F16):
            physical(code, 1); physical(code, 0)
        time.sleep(0.3)
        assert seen == [(0x7C, True), (0x7C, False), (0x7E, True), (0x7E, False), (0x7F, True), (0x7F, False)]
        seen.clear()
        assert r.record_start({})
        physical(e.KEY_LEFTMETA, 1); physical(e.KEY_LEFTMETA, 0)
        assert [x["name"] for x in r.record_take()] == ["KEY_LEFTMETA"] * 2 and seen == []
        r.record_stop()
    finally:
        r.close(); watch.close()
