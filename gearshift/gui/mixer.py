"""The Mixer page: a Mixer tab (Master, Game, Chat, Media, Aux, Mic, ChatMix, apps dragged
between channels, level meters, streamer mode) and one tab per channel (parametric EQ,
presets, spatial audio on Game and Media, noise suppression and gate on Mic)."""
from __future__ import annotations

import array
import copy
import math
import shutil
import time

from PySide6.QtCore import QMimeData, QObject, QPointF, QProcess, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
                               QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QSlider, QStackedWidget, QVBoxLayout, QWidget)

from .. import mixer as MX
from ..config import DEFAULT_CONFIG
from ..paths import BUNDLED
from .theme import ACCENT, LINE, MUTED, PANEL_2, TEXT

OUTPUTS = MX.OUTPUTS
TABS = ("mixer",) + MX.CHANNELS
LABELS = {"master": "MASTER", "game": "GAME", "chat": "CHAT", "media": "MEDIA", "aux": "AUX", "mic": "MIC",
          "mixer": "MIXER"}
STREAM_COLOR = "#FFD400"
COLORS = {"master": TEXT, "game": "#00B4FF", "chat": "#3DFF6E", "media": "#FF8A00", "aux": "#B14DFF",
          "mic": "#FF3DAE", "mixer": ACCENT}
HINTS = {"master": "Every output channel", "game": "Everything you haven't sorted",
         "chat": "Discord, TeamSpeak, Mumble", "media": "Music, videos, browser", "aux": "Anything else",
         "mic": "What apps hear from you"}
TYPE_NAMES = {"peaking": "Peak", "lowshelf": "Low shelf", "highshelf": "High shelf", "lowpass": "Low pass",
              "highpass": "High pass", "notch": "Notch"}
MIME = "application/x-gearshift-app"


def _label(text, obj=None):
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    return l


def mixer_settings(config: dict) -> dict:
    m = config.setdefault("mixer", copy.deepcopy(DEFAULT_CONFIG["mixer"]))
    for k, v in DEFAULT_CONFIG["mixer"].items():
        m.setdefault(k, copy.deepcopy(v))
    return m


def channel(config: dict, ch: str) -> dict:
    c = mixer_settings(config)["channels"].setdefault(ch, {})
    for k, v in MX.channel_settings({}, ch).items():
        c.setdefault(k, v)
    return c


def preset_text(config: dict, ch: str) -> tuple[str | None, bool]:
    """(preset name, changed since it was picked)."""
    c = channel(config, ch)
    name = c.get("preset") or "Flat"
    presets = MX.all_presets(mixer_settings(config), ch)
    if name not in presets:
        return None, True
    return name, MX.bands(c.get("eq")) != MX.bands(presets[name])


def fill_presets(combo: QComboBox, config: dict, ch: str):
    name, changed = preset_text(config, ch)
    combo.blockSignals(True)
    combo.clear()
    if name is None or changed:
        combo.addItem(f"{name} (changed)" if name else "Custom", None)
    for n in MX.all_presets(mixer_settings(config), ch):
        combo.addItem(n, n)
    combo.setCurrentIndex(0 if (name is None or changed) else combo.findData(name))
    combo.blockSignals(False)


def use_preset(config: dict, ch: str, name: str):
    c = channel(config, ch)
    c["preset"] = name
    c["eq"] = copy.deepcopy(MX.all_presets(mixer_settings(config), ch)[name])


# ====================================================================== mixer tab


class AppList(QListWidget):
    """Apps in one channel. Drag an app onto another channel to send it there."""
    dropped = Signal(str, str)           # app, channel
    menu_wanted = Signal(str, object)    # app, global position

    def __init__(self, ch: str | None):
        super().__init__()
        self.channel = ch
        self.setDragEnabled(True)
        self.setAcceptDrops(ch is not None)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDrop if ch else QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.setStyleSheet(f"QListWidget {{ background: transparent; border: 1px dashed {LINE}; border-radius: 4px; }}"
                           "QListWidget::item { padding: 6px 4px; }")

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(MIME, items[0].data(Qt.UserRole).encode())
        return md

    def supportedDropActions(self):
        return Qt.CopyAction | Qt.MoveAction

    def dragEnterEvent(self, e):
        if self.channel and e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        if not (self.channel and e.mimeData().hasFormat(MIME)):
            e.ignore()
            return
        app = bytes(e.mimeData().data(MIME)).decode()
        e.setDropAction(Qt.CopyAction)
        e.accept()
        self.dropped.emit(app, self.channel)

    def _menu(self, pos):
        item = self.itemAt(pos)
        if item:
            self.menu_wanted.emit(item.data(Qt.UserRole), self.viewport().mapToGlobal(pos))


class Strip(QWidget):
    """One channel on the Mixer tab: device, preset, volume, mute and (outputs) apps."""

    def __init__(self, ch: str):
        super().__init__()
        self.ch = ch
        self.setObjectName("panel")
        self.setMinimumWidth(170)
        l = QVBoxLayout(self); l.setContentsMargins(14, 14, 14, 14); l.setSpacing(8)
        self.title = QPushButton(LABELS[ch]); self.title.setObjectName("flat")
        self.title.setStyleSheet(f"font-size:17px; font-weight:700; letter-spacing:2px; color:{COLORS[ch]};"
                                 "padding:2px 0;")
        if ch == "master":
            self.title.setEnabled(False)
        else:
            self.title.setToolTip(f"Open the {LABELS[ch].title()} tab: equalizer and more")
            self.title.setCursor(Qt.PointingHandCursor)
        l.addWidget(self.title)
        hint = _label(HINTS[ch], "muted"); hint.setWordWrap(True)
        l.addWidget(hint)
        self.device = QComboBox(); self.device.setMinimumWidth(10)
        self.device.setToolTip("Output for every channel" if ch == "master" else
                               "Input device" if ch == "mic" else "Output device of this channel")
        l.addWidget(self.device)
        self.preset = QComboBox(); self.preset.setMinimumWidth(10); self.preset.setToolTip("Equalizer preset")
        l.addWidget(self.preset)
        self.preset.setVisible(ch != "master")
        row = QHBoxLayout(); row.setSpacing(10)
        self.meter = LevelMeter(COLORS[ch]); self.meter.setFixedHeight(150)
        self.meter.setToolTip("Level")
        self.slider = QSlider(Qt.Vertical); self.slider.setRange(0, 100); self.slider.setFixedHeight(150)
        self.slider.setStyleSheet(f"QSlider::sub-page:vertical {{ background: {LINE}; }}"
                                  f"QSlider::add-page:vertical {{ background: {COLORS[ch]}; border-radius: 2px; }}")
        self.slider.setToolTip("Your volume")
        # streamer mode: a second slider for what the stream gets
        self.stream_box = QWidget()
        sb = QVBoxLayout(self.stream_box); sb.setContentsMargins(0, 0, 0, 0); sb.setSpacing(4)
        self.stream_slider = QSlider(Qt.Vertical); self.stream_slider.setRange(0, 100)
        self.stream_slider.setFixedHeight(126)
        self.stream_slider.setStyleSheet(f"QSlider::sub-page:vertical {{ background: {LINE}; }}"
                                         f"QSlider::add-page:vertical {{ background: {STREAM_COLOR}; "
                                         "border-radius: 2px; }")
        self.stream_slider.setToolTip("Stream volume: what \u201cStream (Gearshift)\u201d gets")
        self.stream_mute = QPushButton("\u2715"); self.stream_mute.setCheckable(True)
        self.stream_mute.setFixedSize(28, 30)
        self.stream_mute.setStyleSheet(f"QPushButton {{ padding:0; font-size:12px; }}"
                                       f"QPushButton:checked {{ background:{STREAM_COLOR}; color:#1a1400; "
                                       f"border-color:{STREAM_COLOR}; }}")
        self.stream_mute.setToolTip("Mute on stream")
        sb.addWidget(self.stream_slider, 0, Qt.AlignHCenter); sb.addWidget(self.stream_mute, 0, Qt.AlignHCenter)
        self.stream_box.setVisible(False)
        side = QVBoxLayout(); side.setSpacing(8)
        self.value = _label("100%", "big"); self.value.setStyleSheet("font-size:28px;")
        self.stream_value = _label("", "muted")
        self.stream_value.setStyleSheet(f"color:{STREAM_COLOR}; font-weight:700;")
        self.stream_value.setVisible(False)
        self.note = _label("", "muted"); self.note.setWordWrap(True)
        self.mute = QPushButton("MUTE"); self.mute.setCheckable(True)
        side.addWidget(self.value); side.addWidget(self.stream_value); side.addWidget(self.note)
        side.addStretch(1); side.addWidget(self.mute)
        row.addWidget(self.meter); row.addWidget(self.slider); row.addWidget(self.stream_box); row.addLayout(side, 1)
        l.addLayout(row)
        if ch in OUTPUTS:
            l.addWidget(_label("APPS", "h2"))
            self.apps = AppList(ch)
            self.apps.setMinimumHeight(90)
            l.addWidget(self.apps, 1)
        else:
            self.apps = None
            l.addStretch(1)

    def show_volume(self, c: dict):
        self.slider.blockSignals(True); self.slider.setValue(int(c["volume"])); self.slider.blockSignals(False)
        self.value.setText(f"{int(c['volume'])}%")
        self.mute.blockSignals(True); self.mute.setChecked(bool(c["mute"])); self.mute.blockSignals(False)
        self.value.setStyleSheet(f"font-size:28px; color:{MUTED if c['mute'] else TEXT};")
        self.stream_slider.blockSignals(True); self.stream_slider.setValue(int(c["stream_volume"]))
        self.stream_slider.blockSignals(False)
        self.stream_mute.blockSignals(True); self.stream_mute.setChecked(bool(c["stream_mute"]))
        self.stream_mute.blockSignals(False)
        self.show_stream_value(c)

    def show_stream_value(self, c: dict):
        self.stream_value.setText("STREAM " + ("MUTED" if c["stream_mute"] else f"{int(c['stream_volume'])}%"))

    def set_streamer(self, on: bool):
        self.stream_box.setVisible(on)
        self.stream_value.setVisible(on)


# ====================================================================== level meters

METER_FLOOR = -60.0


class LevelMeter(QWidget):
    """A thin level bar (dBFS) that falls back slowly, like a hardware meter."""

    def __init__(self, color: str, vertical: bool = True, lo: float = METER_FLOOR, hi: float = 0.0):
        super().__init__()
        self.color, self.vertical = QColor(color), vertical
        self.lo, self.hi = lo, hi
        self.db = METER_FLOOR
        self.threshold = None            # dB mark (the noise gate's)
        self._t = time.monotonic()
        if vertical:
            self.setFixedWidth(8)
        else:
            self.setFixedHeight(10)

    def set_level(self, db: float):
        now = time.monotonic()
        fallen = self.db - 30.0 * (now - self._t)          # 30 dB a second
        self._t = now
        new = max(min(self.lo, METER_FLOOR), min(0.0, max(db, fallen)))
        if abs(new - self.db) > 0.2:
            self.db = new
            self.update()

    def _frac(self, db):
        return max(0.0, min(1.0, (db - self.lo) / (self.hi - self.lo)))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(LINE))
        p.drawRoundedRect(r, 3, 3)
        f = self._frac(self.db)
        if f > 0:
            p.setBrush(self.color)
            if self.vertical:
                p.drawRoundedRect(QRectF(r.left(), r.bottom() - r.height() * f, r.width(), r.height() * f), 3, 3)
            else:
                p.drawRoundedRect(QRectF(r.left(), r.top(), r.width() * f, r.height()), 3, 3)
        if self.threshold is not None and not self.vertical:
            x = r.left() + r.width() * self._frac(self.threshold)
            p.setPen(QPen(QColor(TEXT), 2))
            p.drawLine(QPointF(x, r.top() - 1), QPointF(x, r.bottom() + 1))


class MeterFeed(QObject):
    """Levels from PipeWire: one small `pw-record` (8 kHz, mono, 16 bit) per node, read as it
    comes. Runs only while the Mixer page is on screen.

    What pw-record writes to stdout depends on its version: raw samples (1.0), or with
    libsndfile a Sun .au stream, big-endian after a header (newer ones, unless --raw). The
    first bytes tell which."""
    level = Signal(str, float)            # key, peak dBFS

    def __init__(self):
        super().__init__()
        self.available = bool(shutil.which("pw-record"))
        self.procs: dict[str, tuple] = {}  # key -> (QProcess, target)
        self.streams: dict[str, dict] = {}  # key -> how to read its bytes

    def want(self, targets: dict):
        """key -> (node name, is a sink) or None. Starts, restarts and stops recorders."""
        if not self.available:
            return
        for key in list(self.procs):
            proc, target = self.procs[key]
            if targets.get(key) != target or proc.state() == QProcess.NotRunning:
                self._end(key)
        for key, target in targets.items():
            if target and key not in self.procs:
                self._start(key, target)

    def stop(self):
        for key in list(self.procs):
            self._end(key)

    def _start(self, key, target):
        name, sink = target
        props = f"{{ node.name = gearshift_meter_{key} media.name = \"Gearshift meter\" " \
                f"stream.capture.sink = {'true' if sink else 'false'} }}"
        proc = QProcess(self)
        self.streams[key] = {"head": b"", "skip": None, "swap": False, "rest": b""}
        proc.readyReadStandardOutput.connect(lambda k=key, p=proc: self._read(k, p))
        proc.start("pw-record", ["--target", name, "--rate", "8000", "--channels", "1", "--format", "s16",
                                 "--latency", "40ms", "-P", props, "-"])
        self.procs[key] = (proc, target)

    def _end(self, key):
        self.streams.pop(key, None)
        proc, _ = self.procs.pop(key)
        proc.readyReadStandardOutput.disconnect()
        proc.kill()
        proc.waitForFinished(500)

    def _read(self, key, proc):
        st = self.streams.setdefault(key, {"head": b"", "skip": None, "swap": False, "rest": b""})
        data = bytes(proc.readAllStandardOutput())
        if st["skip"] is None:                 # not sure yet what kind of stream this is
            st["head"] += data
            head = st["head"]
            if len(head) < 24:
                return
            if head[:4] == b".snd":            # Sun .au: big-endian, header size at bytes 4..8
                st["skip"], st["swap"] = int.from_bytes(head[4:8], "big"), True
            elif head[:4] == b"RIFF":          # WAV: little-endian, find the data chunk
                i = head.find(b"data")
                if i < 0:
                    return
                st["skip"] = i + 8
            else:
                st["skip"] = 0
            data, st["head"] = head, b""
        if st["skip"]:
            cut = min(st["skip"], len(data))
            data, st["skip"] = data[cut:], st["skip"] - cut
        data = st["rest"] + data
        n = len(data) // 2 * 2
        data, st["rest"] = data[:n], data[n:]
        if not data:
            return
        a = array.array("h", data)
        if st["swap"]:
            a.byteswap()
        peak = max(max(a), -min(a)) / 32768.0
        self.level.emit(key, 20 * math.log10(peak) if peak > 0 else METER_FLOOR)


class ChatMixBar(QWidget):
    """Game <-> Chat balance. The Arctis Nova Pro's dial moves it too."""
    moved = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        l = QHBoxLayout(self); l.setContentsMargins(18, 10, 18, 10); l.setSpacing(14)
        l.addWidget(_label("CHATMIX", "h2"))
        g = _label("GAME", "h2"); g.setStyleSheet(f"color:{COLORS['game']};")
        c = _label("CHAT", "h2"); c.setStyleSheet(f"color:{COLORS['chat']};")
        self.slider = QSlider(Qt.Horizontal); self.slider.setRange(-100, 100); self.slider.setMinimumWidth(320)
        self.slider.setStyleSheet(f"QSlider::sub-page:horizontal {{ background: {COLORS['game']}; }}"
                                  f"QSlider::add-page:horizontal {{ background: {COLORS['chat']}; }}")
        self.slider.valueChanged.connect(self.moved)
        self.value = _label("", "muted"); self.value.setMinimumWidth(170)
        self.reset = QPushButton("CENTER"); self.reset.clicked.connect(lambda: self.slider.setValue(0))
        l.addWidget(g); l.addWidget(self.slider, 1); l.addWidget(c); l.addWidget(self.value); l.addWidget(self.reset)

    def set_position(self, pos: int, dial: bool):
        self.slider.blockSignals(True); self.slider.setValue(pos); self.slider.blockSignals(False)
        game, chat = MX.chatmix_split(pos)
        self.value.setText(f"Game {game}% \u00b7 Chat {chat}%" + ("  (dial)" if dial else ""))
        self.slider.setEnabled(not dial)
        self.reset.setEnabled(not dial)
        self.slider.setToolTip("Set by the ChatMix dial on the base station" if dial else
                               "Turns Game down towards Chat, or Chat down towards Game")


class MixerTab(QWidget):
    open_channel = Signal(str)

    def __init__(self):
        super().__init__()
        l = QVBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(12)
        row = QHBoxLayout(); row.setSpacing(10)
        self.strips: dict[str, Strip] = {}
        for ch in ("master",) + MX.CHANNELS:
            s = Strip(ch)
            row.addWidget(s, 1)
            self.strips[ch] = s
            if ch != "master":
                s.title.clicked.connect(lambda _=False, c=ch: self.open_channel.emit(c))
        l.addLayout(row, 1)
        self.chatmix = ChatMixBar()
        l.addWidget(self.chatmix)
        self.streamer_box = QWidget(); self.streamer_box.setObjectName("panel")
        sl = QHBoxLayout(self.streamer_box); sl.setContentsMargins(18, 10, 18, 10); sl.setSpacing(14)
        self.streamer = QCheckBox("STREAMER MODE")
        self.streamer.setStyleSheet("font-weight:700; letter-spacing:2px;")
        self.streamer_note = _label("", "muted"); self.streamer_note.setWordWrap(True)
        sl.addWidget(self.streamer); sl.addWidget(self.streamer_note, 1)
        l.addWidget(self.streamer_box)
        self.other_box = QWidget()
        ol = QHBoxLayout(self.other_box); ol.setContentsMargins(0, 0, 0, 0); ol.setSpacing(12)
        ol.addWidget(_label("PLAYING ELSEWHERE", "h2"))
        self.other = AppList(None); self.other.setFlow(QListWidget.LeftToRight); self.other.setFixedHeight(44)
        ol.addWidget(self.other, 1)
        self.other_box.setToolTip("Apps that picked an output themselves. Drag one onto a channel to bring it in.")
        l.addWidget(self.other_box)


# ====================================================================== channel tabs


class EqGraph(QWidget):
    """The EQ curve with a handle per band: drag to change frequency and gain, scroll to
    change the width (Q), click to pick a band."""
    changed = Signal()
    selected = Signal(int)
    LO, HI, TOP = 20.0, 20000.0, 15.0

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(240)
        self.bands = MX.flat_bands()
        self.color = QColor(ACCENT)
        self.sel = 0
        self._drag = None

    def _area(self) -> QRectF:
        return QRectF(self.rect()).adjusted(44, 14, -14, -26)

    def x_of(self, f):
        a = self._area()
        return a.left() + a.width() * math.log10(f / self.LO) / math.log10(self.HI / self.LO)

    def f_of(self, x):
        a = self._area()
        t = min(1.0, max(0.0, (x - a.left()) / a.width()))
        return self.LO * (self.HI / self.LO) ** t

    def y_of(self, db):
        a = self._area()
        return a.center().y() - a.height() / 2 * max(-1.0, min(1.0, db / self.TOP))

    def db_of(self, y):
        a = self._area()
        return (a.center().y() - y) / (a.height() / 2) * self.TOP

    def handle(self, i) -> QPointF:
        b = self.bands[i]
        has_gain = b["type"] in ("peaking", "lowshelf", "highshelf")
        return QPointF(self.x_of(b["freq"]), self.y_of(b["gain"] if has_gain else 0.0))

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        a = self._area()
        p.fillRect(self.rect(), QColor(PANEL_2))
        small = QFont(); small.setPointSize(8); p.setFont(small)
        for f in (20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000):
            x = self.x_of(f)
            p.setPen(QPen(QColor(LINE), 1))
            p.drawLine(QPointF(x, a.top()), QPointF(x, a.bottom()))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(x - 20, a.bottom() + 4, 40, 16), Qt.AlignCenter,
                       f"{f // 1000}k" if f >= 1000 else str(f))
        for db in (-12, -6, 0, 6, 12):
            y = self.y_of(db)
            p.setPen(QPen(QColor(LINE), 1.5 if db == 0 else 1))
            p.drawLine(QPointF(a.left(), y), QPointF(a.right(), y))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(0, y - 8, 38, 16), Qt.AlignRight | Qt.AlignVCenter, f"{db:+d}" if db else "0")
        n = 240
        freqs = [self.LO * (self.HI / self.LO) ** (i / (n - 1)) for i in range(n)]
        path = QPainterPath()
        for i, (f, db) in enumerate(zip(freqs, MX.response(self.bands, freqs))):
            pt = QPointF(self.x_of(f), self.y_of(db))
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        fill = QPainterPath(path)
        fill.lineTo(QPointF(a.right(), self.y_of(0))); fill.lineTo(QPointF(a.left(), self.y_of(0)))
        c = QColor(self.color); c.setAlpha(40)
        p.fillPath(fill, c)
        p.setPen(QPen(self.color, 2.2)); p.drawPath(path)
        for i, b in enumerate(self.bands):
            pt = self.handle(i)
            on = b.get("on", True)
            r = 10 if i == self.sel else 8
            p.setPen(QPen(QColor(TEXT) if i == self.sel else self.color, 2))
            p.setBrush(QColor(self.color) if on and i == self.sel else QColor(PANEL_2))
            p.drawEllipse(pt, r, r)
            p.setPen(QColor("#001018") if on and i == self.sel else QColor(TEXT if on else MUTED))
            p.drawText(QRectF(pt.x() - r, pt.y() - r, 2 * r, 2 * r), Qt.AlignCenter, str(i + 1))

    def _hit(self, pos) -> int | None:
        best = None
        for i in range(len(self.bands)):
            d = (self.handle(i) - QPointF(pos)).manhattanLength()
            if d < 18 and (best is None or d < best[0]):
                best = (d, i)
        return best[1] if best else None

    def mousePressEvent(self, e):
        i = self._hit(e.position())
        if i is not None:
            self.sel = i
            self._drag = i
            self.selected.emit(i)
            self.update()

    def mouseMoveEvent(self, e):
        if self._drag is None:
            return
        b = self.bands[self._drag]
        b["freq"] = float(round(max(MX.FREQ_MIN, min(MX.FREQ_MAX, self.f_of(e.position().x())))))
        if b["type"] in ("peaking", "lowshelf", "highshelf"):
            b["gain"] = round(max(-MX.DB, min(MX.DB, self.db_of(e.position().y()))) * 2) / 2
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, _):
        self._drag = None

    def wheelEvent(self, e):
        i = self._hit(e.position())
        i = self.sel if i is None else i
        b = self.bands[i]
        step = 1.1 if e.angleDelta().y() > 0 else 1 / 1.1
        b["q"] = round(max(MX.Q_MIN, min(MX.Q_MAX, b["q"] * step)), 2)
        self.sel = i
        self.selected.emit(i)
        self.update()
        self.changed.emit()


class SpeakerLayout(QWidget):
    """The virtual speakers around your head. Drag one to move it (its pair follows)."""
    moved = Signal(str, int)          # "front" | "side" | "rear", degrees
    SPOTS = (("FL", "front", 1), ("FR", "front", -1), ("SL", "side", 1), ("SR", "side", -1),
             ("RL", "rear", 1), ("RR", "rear", -1))

    def __init__(self):
        super().__init__()
        self.setFixedSize(240, 240)
        self.sp = MX.spatial_settings({})
        self.color = QColor(ACCENT)
        self._drag = None

    def _pos(self, az: float) -> QPointF:
        c, r = QPointF(self.width() / 2, self.height() / 2), self.width() / 2 - 26
        a = math.radians(az)
        return QPointF(c.x() - r * math.sin(a), c.y() - r * math.cos(a))

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        r = self.width() / 2 - 4
        p.setPen(Qt.NoPen); p.setBrush(QColor(PANEL_2)); p.drawEllipse(c, r, r)
        p.setPen(QPen(QColor(LINE), 1)); p.setBrush(Qt.NoBrush); p.drawEllipse(c, r - 22, r - 22)
        # the head, looking up
        p.setPen(QPen(QColor(TEXT), 1.5)); p.setBrush(QColor(LINE))
        p.drawEllipse(c, 16, 18)
        nose = QPainterPath(); nose.moveTo(c.x() - 5, c.y() - 16); nose.lineTo(c.x(), c.y() - 25)
        nose.lineTo(c.x() + 5, c.y() - 16)
        p.drawPath(nose)
        p.drawEllipse(QPointF(c.x() - 17, c.y()), 3, 6); p.drawEllipse(QPointF(c.x() + 17, c.y()), 3, 6)
        small = QFont(); small.setPointSize(7); small.setBold(True); p.setFont(small)
        on = self.isEnabled() and self.sp["on"]
        spots = [("C", 0.0)] + [(n, side * self.sp[key]) for n, key, side in self.SPOTS]
        for name, az in spots:
            pt = self._pos(az)
            p.setPen(QPen(self.color if on else QColor(MUTED), 1.5))
            p.setBrush(QColor(self.color).darker(250) if on else QColor(PANEL_2))
            p.drawRoundedRect(QRectF(pt.x() - 13, pt.y() - 11, 26, 22), 5, 5)
            p.setPen(QColor(TEXT if on else MUTED))
            p.drawText(QRectF(pt.x() - 13, pt.y() - 11, 26, 22), Qt.AlignCenter, name)

    def _hit(self, pos):
        for name, key, side in self.SPOTS:
            if (self._pos(side * self.sp[key]) - QPointF(pos)).manhattanLength() < 20:
                return key, side
        return None

    def mousePressEvent(self, e):
        self._drag = self._hit(e.position())

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        key, side = self._drag
        c = QPointF(self.width() / 2, self.height() / 2)
        d = e.position() - c
        az = math.degrees(math.atan2(-d.x(), -d.y())) * side        # this side's angle
        lo, hi = MX.ANGLE_RANGE[key]
        value = int(max(lo, min(hi, round(az))))
        if value != self.sp[key]:
            self.sp[key] = value
            self.update()
            self.moved.emit(key, value)

    def mouseReleaseEvent(self, _):
        self._drag = None


class SpatialPanel(QWidget):
    """Spatial audio of Game or Media: on/off, headphone or speaker mode, tuning and where
    the virtual speakers stand."""
    changed = Signal(bool)            # True: commit now, False: save soon (a slider moving)

    def __init__(self, ch: str):
        super().__init__()
        self.ch = ch
        self.sp = MX.spatial_settings({})
        self.setObjectName("panel")
        l = QVBoxLayout(self); l.setContentsMargins(18, 14, 18, 14); l.setSpacing(10)
        head = QHBoxLayout(); head.setSpacing(0)
        self.on = QCheckBox("SPATIAL AUDIO")
        self.on.setStyleSheet("font-size:15px; font-weight:700; letter-spacing:2px;")
        self.on.toggled.connect(lambda v: self._set("on", bool(v), True))
        head.addWidget(self.on); head.addStretch(1)
        self.modes = QButtonGroup(self)
        self.mode_btns = {}
        for mode, text in (("headphone", "HEADPHONE MODE"), ("speaker", "SPEAKER MODE")):
            b = QPushButton(text); b.setCheckable(True)
            b.clicked.connect(lambda _=False, m=mode: self._set("mode", m, True))
            self.modes.addButton(b); head.addWidget(b); self.mode_btns[mode] = b
        l.addLayout(head)
        body = QHBoxLayout(); body.setSpacing(28)
        self.layout_view = SpeakerLayout(); self.layout_view.color = QColor(COLORS[ch])
        self.layout_view.moved.connect(lambda k, v: self._set(k, v, False))
        left = QVBoxLayout(); left.addWidget(self.layout_view)
        self.reset = QPushButton("RESET POSITIONS"); self.reset.clicked.connect(self._reset)
        left.addWidget(self.reset, 0, Qt.AlignHCenter)
        body.addLayout(left)
        right = QVBoxLayout(); right.setSpacing(8)
        right.addWidget(_label("TUNING", "h2"))
        self.mode_note = _label("", "muted"); self.mode_note.setWordWrap(True)
        right.addWidget(self.mode_note)
        self.sliders = {}
        for key, left_text, right_text in (("immersion", "Performance", "Immersion"), ("distance", "Near", "Far")):
            row = QHBoxLayout(); row.setSpacing(12)
            a = _label(left_text, "muted"); a.setMinimumWidth(90)
            sl = QSlider(Qt.Horizontal); sl.setRange(0, 100)
            sl.valueChanged.connect(lambda v, k=key: self._set(k, int(v), False))
            b = _label(right_text, "muted"); b.setMinimumWidth(80)
            val = _label("", "muted"); val.setMinimumWidth(40)
            row.addWidget(a); row.addWidget(sl, 1); row.addWidget(b); row.addWidget(val)
            right.addLayout(row)
            self.sliders[key] = (sl, val)
        right.addWidget(_label("Performance keeps sounds dry and sharp, best for hearing where footsteps come from. "
                               "Immersion adds the room around you, for story games and films. Distance moves the "
                               "speakers away from you. Drag a speaker on the left to move it.", "muted"))
        right.itemAt(right.count() - 1).widget().setWordWrap(True)
        right.addStretch(1)
        body.addLayout(right, 1)
        l.addLayout(body)

    def load(self, sp: dict):
        self.sp = dict(sp)
        self.layout_view.sp = self.sp
        for w in [self.on] + [s for s, _ in self.sliders.values()]:
            w.blockSignals(True)
        self.on.setChecked(self.sp["on"])
        for key, (sl, val) in self.sliders.items():
            sl.setValue(self.sp[key]); val.setText(str(self.sp[key]))
        for w in [self.on] + [s for s, _ in self.sliders.values()]:
            w.blockSignals(False)
        self.mode_btns[self.sp["mode"]].setChecked(True)
        self._show()

    def _show(self):
        on = self.sp["on"]
        for w in list(self.mode_btns.values()) + [self.reset] + [s for s, _ in self.sliders.values()]:
            w.setEnabled(on)
        self.layout_view.update()
        self.mode_note.setText(
            f"\u201c{LABELS[self.ch].title()} (Gearshift)\u201d becomes a 7.1 output that games and films can play "
            "surround into. " + ("Headphone mode places the speakers around your head: each one reaches the far ear "
                                 "a little later and duller, the ones behind you duller still."
                                 if self.sp["mode"] == "headphone" else
                                 "Speaker mode folds the 7.1 down for two speakers in front of you."))

    def _set(self, key, value, now: bool):
        self.sp[key] = value
        if key in self.sliders:
            self.sliders[key][1].setText(str(value))
        self._show()
        self.changed.emit(now)

    def _reset(self):
        for k in ("front", "side", "rear"):
            self.sp[k] = MX.SPATIAL_DEFAULT[k]
        self.layout_view.sp = self.sp
        self._show()
        self.changed.emit(True)


class MicPanel(QWidget):
    """The Mic channel's processing: noise suppression (RNNoise) and a noise gate, with the
    microphone's level to set the gate by."""
    changed = Signal(bool)            # True: commit now, False: save soon (a slider moving)

    def __init__(self):
        super().__init__()
        self.pr = dict(MX.MIC_DEFAULT)
        self.setObjectName("panel")
        l = QVBoxLayout(self); l.setContentsMargins(18, 14, 18, 14); l.setSpacing(10)
        big = "font-size:15px; font-weight:700; letter-spacing:2px;"
        self.suppress = QCheckBox("NOISE SUPPRESSION"); self.suppress.setStyleSheet(big)
        self.suppress.toggled.connect(lambda v: self._set("suppress", bool(v), True))
        l.addWidget(self.suppress)
        self.suppress_note = _label("", "muted"); self.suppress_note.setWordWrap(True)
        self.suppress_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(self.suppress_note)
        l.addSpacing(6)
        self.gate = QCheckBox("NOISE GATE"); self.gate.setStyleSheet(big)
        self.gate.toggled.connect(lambda v: self._set("gate", bool(v), True))
        l.addWidget(self.gate)
        row = QHBoxLayout(); row.setSpacing(12)
        row.addWidget(_label("Opens at", "muted"))
        self.threshold = QSlider(Qt.Horizontal); self.threshold.setRange(*MX.GATE_RANGE)
        self.threshold.valueChanged.connect(lambda v: self._set("threshold", int(v), False))
        self.value = _label("", "muted"); self.value.setMinimumWidth(70)
        row.addWidget(self.threshold, 1); row.addWidget(self.value)
        l.addLayout(row)
        mrow = QHBoxLayout(); mrow.setSpacing(12)
        mrow.addWidget(_label("Your mic", "muted"))
        # the same scale as the slider above it, so the mark sits under the handle
        self.meter = LevelMeter(COLORS["mic"], vertical=False, lo=MX.GATE_RANGE[0], hi=MX.GATE_RANGE[1])
        mrow.addWidget(self.meter, 1)
        mrow.addSpacing(82)
        l.addLayout(mrow)
        note = _label("Talk normally, then move the gate just below where your voice peaks: quieter sounds "
                      "(keyboard, fans, breathing) are cut, closing over the 10 dB below the mark.", "muted")
        note.setWordWrap(True)
        l.addWidget(note)
        l.addSpacing(6)
        lrow = QHBoxLayout(); lrow.setSpacing(12)
        self.listen = QCheckBox("LISTEN TO MY MIC"); self.listen.setStyleSheet(big)
        self.listen.toggled.connect(lambda v: self._set("listen", bool(v), True))
        lrow.addWidget(self.listen); lrow.addSpacing(18)
        self.listen_volume = QSlider(Qt.Horizontal); self.listen_volume.setRange(0, 100)
        self.listen_volume.valueChanged.connect(lambda v: self._set("listen_volume", int(v), False))
        self.listen_value = _label("", "muted"); self.listen_value.setMinimumWidth(70)
        lrow.addWidget(self.listen_volume, 1); lrow.addWidget(self.listen_value)
        l.addLayout(lrow)
        lnote = _label("Hear yourself as others do, after noise suppression, gate and EQ, on Chat's output. "
                       "Turn the headset's own sidetone off while you use it: that one is the raw mic.", "muted")
        lnote.setWordWrap(True)
        l.addWidget(lnote)

    def load(self, pr: dict, suppressor: bool):
        self.pr = dict(pr)
        ws = (self.suppress, self.gate, self.threshold, self.listen, self.listen_volume)
        for w in ws:
            w.blockSignals(True)
        self.suppress.setChecked(self.pr["suppress"])
        self.gate.setChecked(self.pr["gate"])
        self.threshold.setValue(self.pr["threshold"])
        self.listen.setChecked(self.pr["listen"])
        self.listen_volume.setValue(self.pr["listen_volume"])
        for w in ws:
            w.blockSignals(False)
        self.set_suppressor(suppressor)
        self._show()

    def set_suppressor(self, found: bool):
        self.suppress.setEnabled(found or self.pr["suppress"])
        self.suppress_note.setText(
            "Removes steady and background noise from your voice with RNNoise, a small neural network, "
            "on your own PC." if found else
            "Needs the RNNoise plugin. Arch: pacman -S noise-suppression-for-voice. Elsewhere (Bazzite, "
            "Fedora...): download linux-rnnoise.zip from github.com/werman/noise-suppression-for-voice/releases "
            "and copy ladspa/librnnoise_ladspa.so into ~/.ladspa. Then switch the mixer off and on.")

    def _show(self):
        self.threshold.setEnabled(self.pr["gate"])
        self.value.setText(f"{self.pr['threshold']} dB")
        self.listen_volume.setEnabled(self.pr["listen"])
        self.listen_value.setText(f"{self.pr['listen_volume']}%")
        self.meter.threshold = self.pr["threshold"] if self.pr["gate"] else None
        self.meter.update()

    def _set(self, key, value, now: bool):
        self.pr[key] = value
        self._show()
        self.changed.emit(now)


class ChannelTab(QWidget):
    """Equalizer, presets and virtual surround of one channel."""

    def __init__(self, page, ch: str):
        super().__init__()
        self.page, self.ch = page, ch
        self._loading = False
        l = QVBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(12)
        head = QHBoxLayout(); head.setSpacing(10)
        head.addWidget(_label("PRESET", "h2"))
        self.preset = QComboBox(); self.preset.setMinimumWidth(220)
        self.preset.activated.connect(self._pick)
        head.addWidget(self.preset)
        self.save = QPushButton("SAVE AS…"); self.save.clicked.connect(self._save_as)
        self.revert = QPushButton("UNDO CHANGES"); self.revert.clicked.connect(self._revert)
        self.delete = QPushButton("DELETE"); self.delete.clicked.connect(self._delete)
        for b in (self.save, self.revert, self.delete):
            head.addWidget(b)
        head.addStretch(1)
        l.addLayout(head)

        box = QWidget(); box.setObjectName("panel")
        bl = QVBoxLayout(box); bl.setContentsMargins(18, 14, 18, 14); bl.setSpacing(10)
        bl.addWidget(_label("EQUALIZER", "h2"))
        self.graph = EqGraph()
        self.graph.color = QColor(COLORS[ch])
        if ch in MX.SPATIAL_CHANNELS or ch == "mic":
            self.graph.setMinimumHeight(190)
        self.graph.changed.connect(self._graph_changed)
        self.graph.selected.connect(self._select)
        bl.addWidget(self.graph, 1)
        bands = QHBoxLayout(); bands.setSpacing(6)
        self.band_btns = QButtonGroup(self)
        for i in range(len(MX.BANDS)):
            b = QPushButton(str(i + 1)); b.setCheckable(True); b.setFixedWidth(40)
            b.clicked.connect(lambda _=False, i=i: self._select(i))
            self.band_btns.addButton(b, i); bands.addWidget(b)
        bands.addSpacing(18)
        self.on = QCheckBox("On"); self.on.toggled.connect(self._edit)
        self.type = QComboBox()
        for k, v in TYPE_NAMES.items():
            self.type.addItem(v, k)
        self.type.currentIndexChanged.connect(self._edit)
        self.freq = QDoubleSpinBox(); self.freq.setRange(MX.FREQ_MIN, MX.FREQ_MAX); self.freq.setDecimals(0)
        self.freq.setSuffix(" Hz"); self.freq.setMinimumWidth(110); self.freq.valueChanged.connect(self._edit)
        self.gain = QDoubleSpinBox(); self.gain.setRange(-MX.DB, MX.DB); self.gain.setSingleStep(0.5)
        self.gain.setSuffix(" dB"); self.gain.valueChanged.connect(self._edit)
        self.q = QDoubleSpinBox(); self.q.setRange(MX.Q_MIN, MX.Q_MAX); self.q.setSingleStep(0.1)
        self.q.setPrefix("Q "); self.q.valueChanged.connect(self._edit)
        for w in (self.on, self.type, self.freq, self.gain, self.q):
            bands.addWidget(w)
        bands.addStretch(1)
        bl.addLayout(bands)
        bl.addWidget(_label("Drag a point to change its frequency and gain; scroll on it to make it wider or "
                            "narrower.", "muted"))
        l.addWidget(box, 1)

        self.spatial = SpatialPanel(ch) if ch in MX.SPATIAL_CHANNELS else None
        if self.spatial:
            self.spatial.changed.connect(self._spatial)
            l.addWidget(self.spatial)
        self.mic = MicPanel() if ch == "mic" else None
        if self.mic:
            self.mic.changed.connect(self._mic)
            l.addWidget(self.mic)

    @property
    def c(self) -> dict:
        return channel(self.page.store.config, self.ch)

    def load(self):
        self._loading = True
        cfg = self.page.store.config
        fill_presets(self.preset, cfg, self.ch)
        name, changed = preset_text(cfg, self.ch)
        self.revert.setEnabled(bool(name) and changed)
        self.delete.setEnabled(bool(name) and name not in MX.PRESETS[MX.preset_kind(self.ch)])
        self.graph.bands = MX.bands(self.c.get("eq"))
        self.graph.update()
        if self.spatial:
            self.spatial.load(MX.spatial_settings(self.c))
        if self.mic:
            self.mic.load(MX.mic_settings(self.c), bool((self.page.st or {}).get("suppressor")))
        self._loading = False
        self._select(self.graph.sel)

    def _select(self, i):
        self.graph.sel = i
        self.graph.update()
        self.band_btns.button(i).setChecked(True)
        b = self.graph.bands[i]
        was, self._loading = self._loading, True
        self.on.setChecked(b.get("on", True))
        self.type.setCurrentIndex(self.type.findData(b["type"]))
        self.freq.setValue(b["freq"]); self.gain.setValue(b["gain"]); self.q.setValue(b["q"])
        self.gain.setEnabled(b["type"] in ("peaking", "lowshelf", "highshelf"))
        self._loading = was

    def _store(self):
        """Save soon, without redrawing every page for each step of a drag."""
        self.c["eq"] = copy.deepcopy(self.graph.bands)
        cfg = self.page.store.config
        name, changed = preset_text(cfg, self.ch)
        self.revert.setEnabled(bool(name) and changed)
        fill_presets(self.preset, cfg, self.ch)
        fill_presets(self.page.mixer.strips[self.ch].preset, cfg, self.ch)
        self.page.store.save_later()

    def _graph_changed(self):
        self._select(self.graph.sel)
        self._store()

    def _edit(self, *_):
        if self._loading:
            return
        b = self.graph.bands[self.graph.sel]
        b.update({"on": self.on.isChecked(), "type": self.type.currentData(), "freq": self.freq.value(),
                  "gain": self.gain.value(), "q": self.q.value()})
        self.gain.setEnabled(b["type"] in ("peaking", "lowshelf", "highshelf"))
        self.graph.update()
        self._store()

    def _pick(self, _i):
        name = self.preset.currentData()
        if name:
            use_preset(self.page.store.config, self.ch, name)
            self.page.store.commit()

    def _revert(self):
        name, _ = preset_text(self.page.store.config, self.ch)
        if name:
            use_preset(self.page.store.config, self.ch, name)
            self.page.store.commit()

    def _save_as(self):
        name, ok = QInputDialog.getText(self, "Save preset", "Name of the preset:")
        self.save_preset(name if ok else "")

    def save_preset(self, name: str) -> bool:
        name = (name or "").strip()
        if not name:
            return False
        if name in MX.PRESETS[MX.preset_kind(self.ch)]:
            QMessageBox.information(self, "Save preset", "That's the name of a built-in preset: pick another one.")
            return False
        MX.save_preset(mixer_settings(self.page.store.config), name, self.ch, self.graph.bands)
        self.c["preset"] = name
        self.page.store.commit()
        return True

    def _delete(self):
        name, _ = preset_text(self.page.store.config, self.ch)
        if not name or QMessageBox.question(self, "Delete preset", f"Delete the preset \u201c{name}\u201d?") \
                != QMessageBox.Yes:
            return
        self.delete_preset(name)

    def delete_preset(self, name: str):
        m = mixer_settings(self.page.store.config)
        m["presets"].pop(name, None)
        for c in m["channels"].values():
            if c.get("preset") == name:
                c["preset"] = None
        self.page.store.commit()

    def _mic(self, now: bool):
        if self._loading:
            return
        self.c["processing"] = dict(self.mic.pr)
        if now:
            self.page.store.commit()
        else:
            self.page.store.save_later()

    def _spatial(self, now: bool):
        if self._loading:
            return
        self.c["spatial"] = dict(self.spatial.sp)
        if now:
            self.page.store.commit()
        else:
            self.page.store.save_later()


# ====================================================================== the page


class MixerPage(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.st: dict = {}
        self._sig = None
        l = QVBoxLayout(self); l.setContentsMargins(36, 18, 36, 18); l.setSpacing(12)

        head = QHBoxLayout(); head.setSpacing(4)
        self.tabs = QButtonGroup(self)
        self.tab_btns = {}
        for i, key in enumerate(TABS):
            b = QPushButton(LABELS[key]); b.setCheckable(True); b.setObjectName("flat")
            b.setStyleSheet(f"QPushButton {{ font-size:14px; font-weight:700; letter-spacing:2px; padding:8px 16px;"
                            f" border-bottom: 2px solid transparent; }}"
                            f"QPushButton:checked {{ color:{COLORS[key]}; border-bottom: 2px solid {COLORS[key]}; }}")
            b.clicked.connect(lambda _=False, k=key: self.show_tab(k))
            self.tabs.addButton(b, i); head.addWidget(b)
            self.tab_btns[key] = b
        head.addStretch(1)
        self.enabled = QCheckBox("Use the mixer"); self.enabled.toggled.connect(self._enable)
        head.addWidget(self.enabled)
        l.addLayout(head)
        self.note = _label("", "muted"); self.note.setWordWrap(True)
        l.addWidget(self.note)

        self.stack = QStackedWidget()
        self.mixer = MixerTab()
        self.mixer.open_channel.connect(self.show_tab)
        self.channels = {ch: ChannelTab(self, ch) for ch in MX.CHANNELS}
        self.stack.addWidget(self.mixer)
        for t in self.channels.values():
            self.stack.addWidget(t)
        l.addWidget(self.stack, 1)

        for ch, s in self.mixer.strips.items():
            s.slider.valueChanged.connect(lambda v, c=ch: self._volume(c, v))
            s.mute.toggled.connect(lambda on, c=ch: self._mute(c, on))
            s.device.activated.connect(lambda _i, c=ch: self._device(c))
            s.preset.activated.connect(lambda _i, c=ch: self._preset(c))
            if s.apps:
                s.apps.dropped.connect(self.move)
                s.apps.menu_wanted.connect(self._app_menu)
        for ch, s in self.mixer.strips.items():
            s.stream_slider.valueChanged.connect(lambda v, c=ch: self._stream_volume(c, v))
            s.stream_mute.toggled.connect(lambda on, c=ch: self._stream_mute(c, on))
        self.mixer.other.menu_wanted.connect(self._app_menu)
        self.mixer.chatmix.moved.connect(self._chatmix)
        self.mixer.streamer.toggled.connect(self._streamer)

        self.meters = MeterFeed()
        self.meters.level.connect(self._level)
        self._levels: dict[str, float] = {}
        self.fall = QTimer(self, interval=100)         # meters fall back when a channel goes quiet
        self.fall.timeout.connect(self._fall)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.refresh)
        store.config_changed.connect(self.load)
        self.show_tab("mixer")

    # ------------------------------------------------------------------ lifecycle
    def show_tab(self, key):
        self.tab_btns[key].setChecked(True)
        self.note.setVisible(key == "mixer" or not self.m["enabled"])
        self.stack.setCurrentWidget(self.mixer if key == "mixer" else self.channels[key])
        if key != "mixer":
            self.channels[key].load()
        self._meters()

    def showEvent(self, ev):
        super().showEvent(ev)
        self.load()
        self.refresh()
        self.timer.start()
        self.fall.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.timer.stop()
        self.fall.stop()
        self.meters.stop()

    def refresh(self):
        st = self.store.call("mixer_status")
        if isinstance(st, dict) and "outputs" in st:
            self.st = st
            self._show_status()

    @property
    def m(self) -> dict:
        return mixer_settings(self.store.config)

    def load(self):
        m = self.m
        self.enabled.blockSignals(True); self.enabled.setChecked(bool(m["enabled"])); self.enabled.blockSignals(False)
        for ch, s in self.mixer.strips.items():
            s.show_volume(channel(self.store.config, ch))
            if ch != "master":
                fill_presets(s.preset, self.store.config, ch)
        cur = self.stack.currentWidget()
        if isinstance(cur, ChannelTab):
            cur.load()
        self._show_status(force=True)

    # ------------------------------------------------------------------ status
    @staticmethod
    def _fill(combo: QComboBox, items: list):
        if [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())] != items:
            combo.blockSignals(True)
            combo.clear()
            for text, data in items:
                combo.addItem(text, data)
            combo.blockSignals(False)

    def _devices(self, ch: str):
        st, m = self.st or {}, self.m
        mic = ch == "mic"
        devs = st.get("inputs" if mic else "outputs") or []
        names = {d["name"]: d["description"] for d in devs}
        chosen = m.get("output") if ch == "master" else channel(self.store.config, ch).get("device")
        used = (st.get("devices") or {}).get("game" if ch == "master" else ch)
        if ch == "master" or mic:
            first = "Default input" if mic else "Default output"
            if used and not chosen and used in names:
                first += f" ({names[used]})"
        else:
            master = m.get("output")
            first = "Same as Master" + (f" ({names.get(master, master)})" if master else "")
        items = [(first, None)] + [(d["description"], d["name"]) for d in devs]
        if chosen and chosen not in names:
            items.append((f"{chosen} (not connected)", chosen))
        combo = self.mixer.strips[ch].device
        self._fill(combo, items)
        combo.setCurrentIndex(max(0, combo.findData(chosen)) if chosen else 0)

    def _show_status(self, force=False):
        st, m = self.st or {}, self.m
        avail = st.get("available", True)
        for ch in self.mixer.strips:
            self._devices(ch)
        on = bool(m["enabled"]) and avail
        self.enabled.setEnabled(avail)
        if not avail:
            self.note.setText("The mixer needs PipeWire, so it is only available on Linux." if BUNDLED else
                              "The mixer needs PipeWire (pipewire, pw-dump, pw-cli and pw-metadata).")
        elif not m["enabled"]:
            self.note.setText("Switch the mixer on to get Game, Chat, Media and Aux outputs and a Mic input, each "
                              "with its own device, volume and equalizer. Works with any headset or speakers.")
        else:
            self.note.setText("Drag apps between channels; Gearshift remembers where each app goes. Apps you "
                              "haven't sorted play in Game. Click a channel's name for its equalizer.")
        self.stack.setEnabled(on)
        streamer = bool(m.get("streamer"))
        can = st.get("can_stream", True)
        self.mixer.streamer.blockSignals(True); self.mixer.streamer.setChecked(streamer)
        self.mixer.streamer.blockSignals(False)
        self.mixer.streamer.setEnabled(can)
        self.mixer.streamer_note.setText(
            "Streamer mode needs pw-link (part of PipeWire's tools)." if not can else
            "A second mix for your audience: each channel gets a yellow STREAM slider, independent of what you "
            "hear. In OBS add an Audio Input Capture and pick \u201cStream (Gearshift)\u201d. The stream gets "
            "every channel before your EQ and spatial audio, and your Mic after its processing."
            if streamer else
            "Stream with a different mix than you hear: turn the game down on stream while you still hear it, "
            "keep music off the VOD.")
        for s in self.mixer.strips.values():
            s.set_streamer(streamer)
        mic = self.channels["mic"].mic
        mic.set_suppressor(bool(st.get("suppressor")))
        self._meters()
        dial = st.get("dial")
        pos = MX.chatmix_pos(dial["game"], dial["chat"]) if dial else int(m.get("chatmix") or 0)
        self.mixer.chatmix.set_position(pos, bool(dial))
        self._chatmix_notes(pos)
        streams = st.get("streams") or []
        apps = m["apps"]
        sig = (tuple((s["app"], s["label"], s.get("channel"), s.get("device")) for s in streams),
               tuple(sorted(apps.items())), on)
        if sig == self._sig and not force:
            return
        self._sig = sig
        playing = {}
        for s in streams:
            playing.setdefault(s["app"], s)
        for ch in OUTPUTS:
            lst = self.mixer.strips[ch].apps
            lst.clear()
            for app, s in playing.items():
                if s.get("channel") == ch:
                    self._add(lst, app, s["label"], s.get("media") or "")
            for app, want in sorted(apps.items()):
                if want == ch and app not in playing:
                    self._add(lst, app, app, "", idle=True)
        other = self.mixer.other
        other.clear()
        for app, s in playing.items():
            if s.get("channel") is None:
                self._add(other, app, f"{s['label']}  \u2192  {s.get('device') or '?'}", "")
        self.mixer.other_box.setVisible(other.count() > 0)

    # ------------------------------------------------------------------ meters
    def _meters(self):
        st, m = self.st or {}, self.m
        targets = {}
        if st.get("demo"):                 # demo mode: made-up levels
            for key, db in {"game": -9, "chat": -16, "media": -12, "aux": -60, "mic": -20, "rawmic": -24}.items():
                self._level(key, db)
            return
        if self.isVisible() and m["enabled"] and st.get("running"):
            targets = {ch: (MX.node_name(ch), ch != "mic") for ch in MX.CHANNELS}
            raw = (st.get("devices") or {}).get("mic")
            if raw and self.stack.currentWidget() is self.channels["mic"]:
                targets["rawmic"] = (raw, False)
        self.meters.want(targets)

    def _level(self, key, db):
        self._levels[key] = db
        if key == "rawmic":
            self.channels["mic"].mic.meter.set_level(db)
            return
        self.mixer.strips[key].meter.set_level(db)
        if key in OUTPUTS:
            self.mixer.strips["master"].meter.set_level(max(self._levels.get(c, METER_FLOOR) for c in OUTPUTS))

    def _fall(self):
        if (self.st or {}).get("demo"):
            return
        for s in self.mixer.strips.values():
            s.meter.set_level(METER_FLOOR)
        self.channels["mic"].mic.meter.set_level(METER_FLOOR)
        self._levels = {k: max(METER_FLOOR, v - 3.0) for k, v in self._levels.items()}

    def _chatmix_notes(self, pos):
        g, c = MX.chatmix_split(pos)
        self.mixer.strips["game"].note.setText(f"ChatMix {g}%" if g < 100 else "")
        self.mixer.strips["chat"].note.setText(f"ChatMix {c}%" if c < 100 else "")

    @staticmethod
    def _add(lst: QListWidget, app: str, text: str, tip: str, idle=False):
        it = QListWidgetItem(text + ("  (not playing)" if idle else ""))
        it.setData(Qt.UserRole, app)
        it.setToolTip(tip or app)
        if idle:
            f = QFont(); f.setItalic(True); it.setFont(f)
            it.setForeground(QColor(MUTED))
        lst.addItem(it)

    # ------------------------------------------------------------------ edits
    def _enable(self, on):
        self.m["enabled"] = bool(on)
        self.store.commit()

    def _device(self, ch):
        value = self.mixer.strips[ch].device.currentData()
        if ch == "master":
            self.m["output"] = value
        else:
            channel(self.store.config, ch)["device"] = value
        self.store.commit()

    def _preset(self, ch):
        name = self.mixer.strips[ch].preset.currentData()
        if name:
            use_preset(self.store.config, ch, name)
            self.store.commit()

    def _volume(self, ch, v):
        channel(self.store.config, ch)["volume"] = int(v)
        self.mixer.strips[ch].value.setText(f"{v}%")
        self.store.save_later()          # live: no need to redraw the page for every step

    def _mute(self, ch, on):
        channel(self.store.config, ch)["mute"] = bool(on)
        self.store.commit()

    def _stream_volume(self, ch, v):
        c = channel(self.store.config, ch)
        c["stream_volume"] = int(v)
        self.mixer.strips[ch].show_stream_value(c)
        self.store.save_later()

    def _stream_mute(self, ch, on):
        c = channel(self.store.config, ch)
        c["stream_mute"] = bool(on)
        self.mixer.strips[ch].show_stream_value(c)
        self.store.commit()

    def _streamer(self, on):
        self.m["streamer"] = bool(on)
        self.store.commit()

    def _chatmix(self, pos):
        self.m["chatmix"] = int(pos)
        self.mixer.chatmix.set_position(int(pos), False)
        self._chatmix_notes(int(pos))
        self.store.save_later()

    def move(self, app: str, ch: str | None):
        """Send an app to a channel (None: back to the default, Game) and remember it."""
        apps = self.m["apps"]
        if ch is None:
            apps.pop(app, None)
        else:
            apps[app] = ch
        for s in (self.st or {}).get("streams") or []:     # show it there right away
            if s["app"] == app:
                s["channel"] = ch or "game"
        self.store.commit()

    def _app_menu(self, app, pos):
        menu = QMenu(self)
        for ch in OUTPUTS:
            a = menu.addAction(f"Send to {LABELS[ch].title()}")
            a.triggered.connect(lambda _=False, c=ch: self.move(app, c))
        if app in self.m["apps"]:
            menu.addSeparator()
            a = menu.addAction("Forget (play in Game)")
            a.triggered.connect(lambda: self.move(app, None))
        menu.exec(pos)
