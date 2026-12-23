"""Recording keys through the service (issue #11): the keys must not reach the desktop."""
import os, sys, time
from types import SimpleNamespace

import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift.evdev_lite import ecodes as e

import gearshift.remap as R
from gearshift.hidpp import manager as M
from tests.test_remap import make
from tests import test_keyboard as TK


class FakeHook:
    made, closed = [], []

    def __init__(self, uid, paths, remapper):
        self.uid, self.r, self.record_target = uid, remapper, False
        self.written = []
        self.clone = SimpleNamespace(write_event=self.written.append)
        FakeHook.made.append(uid)

    _event = R.DeviceHook._event

    def close(self):
        FakeHook.closed.append(self.uid)


def ev(code, value, t=100.0):
    return SimpleNamespace(type=e.EV_KEY, code=code, value=value, sec=int(t), usec=int((t % 1) * 1e6))


def test_recorded_keys_are_swallowed_and_hook_removed(monkeypatch):
    FakeHook.made, FakeHook.closed = [], []
    monkeypatch.setattr(R, "DeviceHook", FakeHook)
    r, _ = make()
    assert r.record_start({"kb": ["/dev/input/event5"]})
    h = r.hooks["kb"]
    h._event(ev(e.KEY_LEFTALT, 1, 100.0)); h._event(ev(e.KEY_F4, 1, 100.25))
    h._event(ev(e.KEY_F4, 2, 100.5))                    # autorepeat: ignored
    h._event(ev(e.KEY_F4, 0, 100.75)); h._event(ev(e.KEY_LEFTALT, 0, 101.0))
    assert h.written == [] and r.out.log == []          # nothing reached the desktop
    got = r.record_take()
    assert [(x["name"], x["down"]) for x in got] == [("KEY_LEFTALT", True), ("KEY_F4", True),
                                                     ("KEY_F4", False), ("KEY_LEFTALT", False)]
    assert abs(got[1]["t"] - got[0]["t"] - 0.25) < 1e-3
    assert r.record_take() == []
    r.configure("kb", ["/dev/input/event5"], {}, {})    # a profile switch keeps the recording hook
    assert "kb" in r.hooks
    r.record_stop()
    assert "kb" not in r.hooks and FakeHook.closed == ["kb"] and r.recording is None


def test_recording_reuses_a_profile_hook(monkeypatch):
    FakeHook.made, FakeHook.closed = [], []
    monkeypatch.setattr(R, "DeviceHook", FakeHook)
    r, _ = make()
    r.configure("kb", ["/dev/input/event5"], {"KEY_F1": {"type": "key", "keys": ["KEY_A"]}}, {})
    assert r.record_start({"kb": ["/dev/input/event5"]}) and FakeHook.made == ["kb"]
    r.hooks["kb"]._event(ev(e.KEY_F1, 1))
    assert r.out.log == []                              # the F1 remap doesn't fire while recording
    r.record_stop()
    assert "kb" in r.hooks and not r.hooks["kb"].record_target and FakeHook.closed == []
    r.hooks["kb"]._event(ev(e.KEY_F1, 1))
    assert r.out.log == [(e.KEY_A, 1)]


def test_daemon_record_ipc_and_expiry(monkeypatch):
    FakeHook.made, FakeHook.closed = [], []
    monkeypatch.setattr(R, "DeviceHook", FakeHook)
    dm, kb, rx = TK.setup(monkeypatch)
    monkeypatch.setattr(M, "evdev_nodes_for", lambda p: ["/dev/input/event5"])
    rx.awake[1] = True
    dm.rescan(force=True)
    uid = next(iter(dm.mgr.devices))
    assert dm.handle({"cmd": "record_start"})["ok"]
    dm.remapper.hooks[uid]._event(ev(e.KEY_LEFTMETA, 1))
    r = dm.handle({"cmd": "record_poll"})
    assert r["recording"] and r["events"][0]["name"] == "KEY_LEFTMETA"
    dm.record_until = time.time() - 1                   # the GUI went away without stopping
    dm._expire_spy()
    assert dm.remapper.recording is None and uid not in dm.remapper.hooks
    assert dm.handle({"cmd": "record_poll"}) == {"events": [], "recording": False}


def test_daemon_without_keyboards_says_no(monkeypatch):
    dm, kb, rx = TK.setup(monkeypatch)
    assert dm.handle({"cmd": "record_start"}) == {"ok": False, "reason": "no Logitech keyboard is connected"}


def test_daemon_says_why_a_grab_failed(monkeypatch):
    def denied(uid, paths, remapper):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(R, "DeviceHook", denied)
    dm, kb, rx = TK.setup(monkeypatch)
    monkeypatch.setattr(M, "evdev_nodes_for", lambda p: ["/dev/input/event5"])
    rx.awake[1] = True
    dm.rescan(force=True)
    r = dm.handle({"cmd": "record_start"})
    assert not r["ok"] and "/dev/input/event5" in r["reason"] and "Permission denied" in r["reason"]


def test_mouse_clicks_on_a_shared_receiver_still_work_while_recording(monkeypatch):
    """Keyboard and mouse on one receiver share its input nodes. Recording must not eat the
    click on STOP (it did, so a macro recording could not be stopped)."""
    FakeHook.made, FakeHook.closed = [], []
    monkeypatch.setattr(R, "DeviceHook", FakeHook)
    r, _ = make()
    r.record_start({"kb": ["/dev/input/event5"]})
    h = r.hooks["kb"]
    click = ev(e.BTN_LEFT, 1); move = SimpleNamespace(type=e.EV_REL, code=0, value=3, sec=1, usec=0)
    h._event(ev(e.KEY_A, 1)); h._event(click); h._event(move)
    assert [x["name"] for x in r.record_take()] == ["KEY_A"]
    assert h.written == [click, move]                   # the click and the movement reach the desktop


def test_usb_root_stops_at_the_device_not_the_hub():
    hub = "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-2"
    assert M._usb_root(hub + "/1-2.3/1-2.3:1.2/0003:046D:C541.0008/hidraw/hidraw3") == hub + "/1-2.3"
    assert M._usb_root(hub + "/1-2.3/1-2.3:1.2") == hub + "/1-2.3"
    assert M._usb_root(hub + "/1-2:1.2/0003:046D:C541.0008") == hub     # no hub: as before
    deep = hub + "/1-2.4/1-2.4.1/1-2.4.1:1.0/0003:046D:C539.0009/hidraw/hidraw5"
    assert M._usb_root(deep) == hub + "/1-2.4/1-2.4.1"


@pytest.mark.skipif(sys.platform == "win32", reason="walks Linux's /sys with its path separators")
def test_keyboard_nodes_exclude_a_mouse_behind_the_same_hub(tmp_path, monkeypatch):
    """The Bazzite case: keyboard and mouse receivers on two ports of one (built-in) hub."""
    import glob as G, os as O
    hub = "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-2"
    links = {"/sys/class/hidraw/hidraw3/device": hub + "/1-2.3/1-2.3:1.2/0003:046D:C541.0008",
             "/sys/class/input/event5/device": hub + "/1-2.3/1-2.3:1.0/0003:046D:C541.0006/input/input5",
             "/sys/class/input/event7/device": hub + "/1-2.4/1-2.4:1.0/0003:046D:C539.0009/input/input7"}
    monkeypatch.setattr(M.os.path, "realpath", lambda p: links.get(p, p))
    monkeypatch.setattr(M.glob, "glob", lambda pat: ["/sys/class/input/event5", "/sys/class/input/event7"])
    monkeypatch.setattr(M, "_dj_parent", lambda p: None)
    assert M.evdev_nodes_for("/dev/hidraw3") == ["/dev/input/event5"]
