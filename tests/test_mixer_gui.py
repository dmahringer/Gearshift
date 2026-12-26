"""Mixer page: channels, apps dragged between them, volume, mute and EQ."""
import math
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from gearshift.gui import app as A
from gearshift.gui import mixer as M
from gearshift.gui.demo import DemoClient


@pytest.fixture
def window(tmp_path, monkeypatch):
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(tmp_path))
    qa = QApplication.instance() or QApplication([])
    qa.setQuitOnLastWindowClosed(False)
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    client = DemoClient()
    w = A.MainWindow(client)
    w.show()
    w.go_mixer()
    w.mixer.refresh()
    return w, client


def apps_in(page, ch):
    lst = page.mixer.strips[ch].apps
    return [lst.item(i).data(Qt.UserRole) for i in range(lst.count())]


def test_mixer_tab(window):
    w, client = window
    p = w.mixer
    assert w.stack.currentWidget() is p and w.mixer_btn.isChecked()
    assert p.stack.currentWidget() is p.mixer
    assert list(p.mixer.strips) == ["master", "game", "chat", "media", "aux", "mic"]
    assert apps_in(p, "game") == ["cs2"] and apps_in(p, "chat") == ["discord"]
    assert apps_in(p, "media") == ["firefox", "spotify"] and apps_in(p, "aux") == ["obs"]   # obs isn't playing
    assert p.mixer.other_box.isVisibleTo(p) and p.mixer.other.count() == 1
    s = p.mixer.strips
    assert s["master"].device.currentText() == "Default output (G733 Gaming Headset)"
    assert s["game"].device.currentText() == "Same as Master" and s["media"].device.currentText() == "Speakers"
    assert s["mic"].device.currentText().startswith("Default input")
    assert s["mic"].device.findText("Line In") >= 0 and s["mic"].device.findText("Speakers") < 0
    assert s["game"].preset.currentText() == "Footsteps" and s["mic"].preset.currentText() == "Clear voice"
    assert s["mic"].preset.findText("Footsteps") < 0
    assert not s["master"].preset.isVisibleTo(p) and s["aux"].mute.isChecked()


def test_drop_sends_and_remembers(window):
    w, client = window
    p = w.mixer
    lst = p.mixer.strips["aux"].apps
    md = QMimeData(); md.setData(M.MIME, b"cs2")
    ev = QDropEvent(QPointF(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
    lst.dropEvent(ev)
    assert w.store.config["mixer"]["apps"]["cs2"] == "aux"
    w.store._flush()
    p.refresh()
    assert "cs2" in apps_in(p, "aux") and apps_in(p, "game") == []
    assert client.config["mixer"]["apps"]["cs2"] == "aux"
    p.move("cs2", None)                     # forget: back to Game
    assert "cs2" not in w.store.config["mixer"]["apps"]


def test_volume_device_preset_chatmix(window):
    w, client = window
    p = w.mixer
    s = p.mixer.strips
    m = w.store.config["mixer"]
    s["media"].slider.setValue(30)
    s["game"].mute.setChecked(True)
    assert m["channels"]["media"]["volume"] == 30 and m["channels"]["game"]["mute"] is True
    i = s["chat"].device.findText("Speakers"); s["chat"].device.setCurrentIndex(i); s["chat"].device.activated.emit(i)
    assert m["channels"]["chat"]["device"] == "alsa_output.pci-0000_0c_00.4.analog-stereo"
    i = s["master"].device.findText("G733 (Gearshift EQ)"); s["master"].device.setCurrentIndex(i)
    s["master"].device.activated.emit(i)
    assert m["output"] == "gearshift_eq_sn_0ab57330"
    i = s["aux"].preset.findText("Bass boost"); s["aux"].preset.setCurrentIndex(i); s["aux"].preset.activated.emit(i)
    assert m["channels"]["aux"]["preset"] == "Bass boost" and m["channels"]["aux"]["eq"][0]["gain"] == 6
    p.mixer.chatmix.slider.setValue(40)
    assert m["chatmix"] == 40 and s["game"].note.text() == "ChatMix 60%"
    p.enabled.setChecked(False)
    assert m["enabled"] is False and not p.stack.isEnabled()


def test_channel_tab_eq_presets_spatial(window):
    w, client = window
    p = w.mixer
    s = p.mixer.strips
    s["chat"].title.click()                         # a channel's name opens its tab
    t = p.channels["chat"]
    assert p.stack.currentWidget() is t and p.tab_btns["chat"].isChecked()
    assert t.preset.currentText() == "Voice clarity" and not t.revert.isEnabled() and not t.delete.isEnabled()
    t._select(5)
    t.gain.setValue(4.5)
    m = w.store.config["mixer"]
    assert m["channels"]["chat"]["eq"][5]["gain"] == 4.5
    assert t.preset.currentText() == "Voice clarity (changed)" and t.revert.isEnabled()
    assert s["chat"].preset.currentText() == "Voice clarity (changed)"
    t.type.setCurrentIndex(t.type.findData("notch"))
    assert m["channels"]["chat"]["eq"][5]["type"] == "notch" and not t.gain.isEnabled()
    assert t.save_preset("My chat")
    assert m["presets"]["My chat"]["bands"][5]["type"] == "notch" and t.preset.currentText() == "My chat"
    assert t.delete.isEnabled() and s["game"].preset.findText("My chat") >= 0
    assert s["mic"].preset.findText("My chat") < 0
    t.delete_preset("My chat")
    assert "My chat" not in m["presets"]
    t.revert.click() if t.revert.isEnabled() else None
    # dragging a point on the curve
    g = t.graph
    g.resize(800, 300)
    g.mousePressEvent(type("E", (), {"position": lambda self: g.handle(2)})())
    g.mouseMoveEvent(type("E", (), {"position": lambda self: QPointF(g.x_of(150), g.y_of(6))})())
    g.mouseReleaseEvent(None)
    b = m["channels"]["chat"]["eq"][2]
    assert abs(b["freq"] - 150) < 2 and b["gain"] == 6.0 and t.band_btns.checkedId() == 2
    assert all(p.channels[c].spatial is None for c in ("chat", "aux", "mic"))
    # spatial audio on Game and Media
    p.show_tab("media")
    sp = p.channels["media"].spatial
    assert not sp.on.isChecked() and not sp.mode_btns["speaker"].isEnabled()
    sp.on.setChecked(True)
    assert m["channels"]["media"]["spatial"]["on"] is True and sp.mode_btns["speaker"].isEnabled()
    sp.mode_btns["speaker"].click()
    assert m["channels"]["media"]["spatial"]["mode"] == "speaker"
    sp.sliders["immersion"][0].setValue(80)
    sp.sliders["distance"][0].setValue(60)
    sp.layout_view.moved.emit("side", 100)
    got = m["channels"]["media"]["spatial"]
    assert got["immersion"] == 80 and got["distance"] == 60 and got["side"] == 100
    sp.reset.click()
    assert m["channels"]["media"]["spatial"]["side"] == 90
    p.show_tab("game")
    g = p.channels["game"].spatial
    assert g.on.isChecked() and g.mode_btns["headphone"].isChecked() and g.sliders["immersion"][0].value() == 30


def test_mic_processing_panel(window):
    w, client = window
    p = w.mixer
    p.show_tab("mic")
    mic = p.channels["mic"].mic
    assert mic.suppress.isChecked() and mic.gate.isChecked() and mic.threshold.value() == -48
    assert mic.suppress.isEnabled() and "RNNoise" in mic.suppress_note.text()
    m = w.store.config["mixer"]
    mic.threshold.setValue(-30)
    assert m["channels"]["mic"]["processing"]["threshold"] == -30 and mic.meter.threshold == -30
    mic.gate.setChecked(False)
    assert m["channels"]["mic"]["processing"]["gate"] is False and not mic.threshold.isEnabled()
    assert mic.meter.threshold is None
    mic.suppress.setChecked(False)
    assert m["channels"]["mic"]["processing"]["suppress"] is False
    # no plugin installed: say how to get it, and don't offer it
    mic.set_suppressor(False)
    assert not mic.suppress.isEnabled() and "noise-suppression-for-voice" in mic.suppress_note.text()
    assert not mic.listen.isChecked() and not mic.listen_volume.isEnabled()
    mic.listen.setChecked(True)
    mic.listen_volume.setValue(70)
    assert m["channels"]["mic"]["processing"]["listen"] is True
    assert m["channels"]["mic"]["processing"]["listen_volume"] == 70 and mic.listen_value.text() == "70%"
    # the demo's levels reach the mic meter while the Mic tab is open
    assert mic.meter.db == -24
    assert p.channels["game"].mic is None


def test_streamer_mode_and_meters(window):
    w, client = window
    p = w.mixer
    s = p.mixer.strips
    assert not s["game"].stream_box.isVisibleTo(s["game"])
    p.mixer.streamer.setChecked(True)
    m = w.store.config["mixer"]
    assert m["streamer"] is True and s["game"].stream_box.isVisibleTo(s["game"])
    assert "Stream (Gearshift)" in p.mixer.streamer_note.text()
    assert s["media"].stream_mute.isChecked() and s["media"].stream_value.text() == "STREAM MUTED"
    assert s["mic"].stream_slider.value() == 90
    s["chat"].stream_slider.setValue(40)
    assert m["channels"]["chat"]["stream_volume"] == 40 and m["channels"]["chat"]["volume"] == 80
    assert s["chat"].stream_value.text() == "STREAM 40%"
    s["game"].stream_mute.setChecked(True)
    assert m["channels"]["game"]["stream_mute"] is True
    p.mixer.streamer.setChecked(False)
    assert m["streamer"] is False and not s["game"].stream_box.isVisibleTo(s["game"])
    # meters: each strip shows its channel, master the loudest output
    assert s["game"].meter.db == -9 and s["master"].meter.db == -9 and s["aux"].meter.db == -60


def test_meter_feed_reads_levels(monkeypatch):
    from gearshift.gui import mixer as GM
    feed = GM.MeterFeed()
    got = []
    feed.level.connect(lambda k, db: got.append((k, round(db, 1))))

    class P:
        def __init__(self, *chunks):
            self.chunks = list(chunks)

        def readAllStandardOutput(self):
            return self.chunks.pop(0)
    # raw little-endian samples (pw-record 1.0)
    raw = GM.array.array("h", [0] * 12 + [16384, -8192]).tobytes()
    p = P(raw[:10], raw[10:])
    feed._read("game", p)
    feed._read("game", p)
    assert got == [("game", -6.0)]
    # a Sun .au stream (newer pw-record writes one to stdout): header, then big-endian samples
    got.clear()
    samples = GM.array.array("h", [1000, -32767 // 4, 0, 5])
    samples.byteswap()
    au = (b".snd" + (32).to_bytes(4, "big") + b"\xff" * 4 + (3).to_bytes(4, "big") +
          (8000).to_bytes(4, "big") + (1).to_bytes(4, "big") + b"\0" * 8) + samples.tobytes()
    p = P(au[:7], au[7:33], au[33:])        # split anywhere, even mid-sample
    for _ in range(3):
        feed._read("chat", p)
    assert got and max(db for _, db in got) == round(20 * math.log10((32767 // 4) / 32768), 1)
    assert all(db < -10 for _, db in got)
