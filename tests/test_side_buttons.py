"""Back and Forward are only shown on mice that have them. Input nodes can't tell:
a receiver's declares 16 buttons, Windows always assumes five."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

from gearshift.hidpp import features as F
from gearshift.hidpp.device import HidppDevice
from tests.fake_device import FakeG502, FakeMouse

BOTH = ["BTN_SIDE", "BTN_EXTRA"]
FIVE = ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE"] + BOTH


def side(features=(), cids=(), buttons=0, mouse=None):
    m = mouse or FakeMouse()
    if not mouse:
        m.features = [0x0000, 0x0001, 0x0005, *features]
        m.cids, m.button_count = list(cids), buttons
    found = F.side_buttons(HidppDevice(m, m.index))
    assert m.mode == 1 and not m.spy_on              # asking changes nothing
    return found


@pytest.mark.parametrize("fid", [0x1B00, 0x1B04])
def test_office_mouse_lists_its_controls(fid):
    assert side([fid], [0x50, 0x51, 0x52]) == []
    assert side([fid], [0x50, 0x51, 0x52, 0x53, 0x56]) == BOTH
    assert side([fid], [0x52, 0x53]) == ["BTN_SIDE"]


def test_gaming_mouse_counts_its_buttons():
    assert side([0x8100], buttons=6) == BOTH
    assert side([0x8100], buttons=3) == []
    assert side(mouse=FakeG502(index=1)) == BOTH
    # a control list without the main buttons is incomplete: go by the count
    assert side([0x1B04, 0x8100], [0xC4], buttons=6) == BOTH


def test_mouse_that_does_not_say():
    assert side() == []


def test_list_and_drawing(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gearshift.gui.art import DeviceArt
    from gearshift.gui.pages import button_list

    def shown(**kw):
        dev = {"name": "Wireless Mouse", "kind": "mouse", "button_names": FIVE, "side_buttons": [], **kw}
        names = button_list(dev, set())
        for listed in (True, False):                 # Assignments page, other pages
            art = DeviceArt(interactive=True)
            art.resize(400, 500); art.set_device(dev)
            if listed:
                art.set_buttons(names)
            art.grab()
            drawn = {n for n, _ in art.hits}
            assert drawn == set(art.anchors) and drawn & set(BOTH) == set(names) & set(BOTH)
            if listed:
                assert drawn == set(names)
        return names

    assert shown() == FIVE[:3]
    assert shown(side_buttons=BOTH) == FIVE
    assert shown(seen_buttons=["BTN_SIDE"]) == FIVE[:4]      # it was pressed, so it exists
