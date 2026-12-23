import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from gearshift.config import Config
from gearshift.hidpp import features as F
from gearshift.hidpp.device import FeatureMissing, HidppDevice, HidppError
from tests.fake_device import FakeMouse


@pytest.fixture
def mouse():
    fake = FakeMouse()
    return fake, HidppDevice(fake, 0xFF)


def test_ping_and_name(mouse):
    fake, dev = mouse
    assert dev.ping() == (4, 2)
    assert F.device_name(dev) == "G502 X PLUS"
    assert F.device_kind(dev) == "mouse"


def test_packet_layout(mouse):
    fake, dev = mouse
    dev.ping()
    pkt = fake.sent[-1]
    assert pkt[0] == 0x10 and len(pkt) == 7          # short report
    assert pkt[1] == 0xFF and pkt[2] == 0 and pkt[3] == 0x1A


def test_feature_table(mouse):
    _, dev = mouse
    table = dev.list_features()
    assert table[0x2201] == 4 and table[0x8100] == 7
    assert not dev.has(0x8071)
    with pytest.raises(FeatureMissing):
        dev.call(0x8071, 0)


def test_battery(mouse):
    _, dev = mouse
    b = F.battery(dev)
    assert b.percent == 76 and not b.charging


def test_dpi_range_and_host_mode(mouse):
    fake, dev = mouse
    caps = F.dpi_caps(dev)
    assert (caps.min, caps.step, caps.max) == (100, 50, 25600)
    assert caps.clamp(1234) == 1250 and caps.clamp(99999) == 25600
    with pytest.raises(HidppError):         # onboard mode -> busy
        F.set_dpi(dev, 800)
    F.set_onboard_mode(dev, F.HOST_MODE)
    F.set_dpi(dev, 800)
    assert F.get_dpi(dev) == 800


def test_report_rate(mouse):
    _, dev = mouse
    assert F.report_rates(dev) == [125, 250, 500, 1000]
    F.set_report_rate(dev, 500)
    assert F.get_report_rate(dev) == 500


def test_lighting(mouse):
    fake, dev = mouse
    zones = F.light_zones(dev)
    assert [z.location for z in zones] == ["primary", "logo"]
    assert zones[0].effects == {0x0000: 0, 0x0001: 1, 0x0003: 2, 0x000A: 3}
    F.set_zone_effect(dev, zones[1], F.EFFECT_BREATHE, (255, 0, 128), 4000, 80)
    zone, idx, *params = fake.effects_set[-1]
    assert (zone, idx) == (1, 3)
    assert params[:7] == [255, 0, 128, 0x0F, 0xA0, 0, 80]
    assert len(fake.sent[-1]) == 20                   # long report


def test_receiver_slot_routing():
    fake = FakeMouse(index=1)
    assert HidppDevice(fake, 1).ping() == (4, 2)
    with pytest.raises(HidppError):
        HidppDevice(fake, 2).ping()


def test_bolt_slot_retries_wakeup_with_long_reports():
    from gearshift.hidpp.manager import DeviceManager
    from gearshift.hidpp.transport import REPORT_LONG, HidrawInfo

    class SleepingBoltMouse(FakeMouse):
        ping_attempts = 0

        def request(self, data, match, timeout=1.0):
            assert data[0] == REPORT_LONG and len(data) == 20
            if data[2:4] == b"\x00\x1a":
                self.ping_attempts += 1
                if self.ping_attempts == 1:
                    return None
            return super().request(data, match, timeout)

    mouse = SleepingBoltMouse(index=1)
    receiver = HidrawInfo("bolt", 0x046D, 0xC548, "Bolt receiver", 2, "usb", True)
    found = DeviceManager()._probe(mouse, receiver, 1)
    assert found and found.dpi_caps
    assert mouse.ping_attempts == 2


def test_profile_matching():
    with tempfile.TemporaryDirectory() as d:
        c = Config(os.path.join(d, "c.json"))
        c.data["profiles"]["CS2"] = {"apps": ["steam_app_*", "cs2*"], "devices": {
            "c547:01": {"dpi_levels": [400, 800]}}}
        c.data["profiles"]["Blender"] = {"apps": ["title:.* - Blender"], "devices": {}}
        c.save()
        c = Config(os.path.join(d, "c.json"))
        assert c.profile_for("steam_app_730", "x") == "CS2"
        assert c.profile_for("cs2", "") == "CS2"
        assert c.profile_for("blender", "scene.blend - Blender") == "Blender"
        assert c.profile_for("kitty", "zsh") == "Desktop"
        assert c.device_settings("CS2", "c547:01")["dpi_levels"] == [400, 800]
        assert c.device_settings("CS2", "other")["dpi_levels"] == [800, 1600, 3200]
        c.data["locked_profile"] = "Blender"
        assert c.profile_for("steam_app_1", "") == "Blender"


def test_dj_child_node_answers_with_slot_index():
    """Real-world: G502 Lightspeed on hidraw4 answers as device 1 to a 0xFF request."""
    fake = FakeMouse(index=1, dj=True, name="G502")
    dev = HidppDevice(fake, 0xFF)
    assert dev.ping() == (4, 2)
    assert F.device_name(dev) == "G502"
    assert F.dpi_caps(dev).max == 25600


def test_receiver_with_paired_node_is_skipped(monkeypatch):
    from gearshift.hidpp import manager as M
    from gearshift.hidpp.transport import HidrawInfo
    rx = "/sys/devices/pci0000:00/usb1/1-2/1-2:1.2/0003:046D:C539.0003"
    infos = [HidrawInfo("/dev/hidraw2", 0x46d, 0xc539, "Logitech USB Receiver", 2, "usb", True, rx, ""),
             HidrawInfo("/dev/hidraw4", 0x46d, 0x407f, "Logitech G502", -1, "usb", True,
                        rx + "/0003:046D:407F.0005", rx)]
    monkeypatch.setattr(M, "enumerate_hidraw", lambda: infos)
    fakes = {"/dev/hidraw4": FakeMouse(index=1, dj=True, name="G502 LIGHTSPEED")}
    opened = []

    class T:
        def __new__(cls, path):
            opened.append(path)
            return fakes[path]
    monkeypatch.setattr(M, "HidrawTransport", T)
    monkeypatch.setattr(M, "evdev_nodes_for", lambda p: [])
    devs = M.DeviceManager().scan()
    assert opened == ["/dev/hidraw4"]
    assert [(d.uid, d.name) for d in devs] == [("407f:ff", "G502 LIGHTSPEED")]
