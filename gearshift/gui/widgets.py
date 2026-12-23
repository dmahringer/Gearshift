"""Custom painted widgets: device art, icons, DPI track, colour picker, key capture."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QLineEdit, QListWidget, QListWidgetItem, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..paths import BUNDLED, WINDOWS
from .theme import ACCENT, LINE, MUTED, PANEL_2, TEXT

# ------------------------------------------------------------------ icons


def icon(name: str, color: str = TEXT, size: int = 26) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(2, 2)
    pen = QPen(QColor(color), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.NoBrush)
    s = size
    c = QPointF(s / 2, s / 2)
    if name == "light":      # bulb
        p.drawEllipse(QPointF(s / 2, s * 0.4), s * 0.24, s * 0.24)
        p.drawLine(QPointF(s * 0.4, s * 0.7), QPointF(s * 0.6, s * 0.7))
        p.drawLine(QPointF(s * 0.42, s * 0.82), QPointF(s * 0.58, s * 0.82))
    elif name == "assign":   # plus in a square
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 4, 4)
        p.drawLine(QPointF(s / 2, s * 0.32), QPointF(s / 2, s * 0.68))
        p.drawLine(QPointF(s * 0.32, s / 2), QPointF(s * 0.68, s / 2))
    elif name == "dpi":      # crosshair
        p.drawEllipse(c, s * 0.28, s * 0.28)
        for a in range(4):
            ang = a * math.pi / 2
            p.drawLine(c + QPointF(math.cos(ang) * s * 0.18, math.sin(ang) * s * 0.18),
                       c + QPointF(math.cos(ang) * s * 0.42, math.sin(ang) * s * 0.42))
    elif name == "audio":    # headphones
        p.drawArc(QRectF(s * 0.2, s * 0.18, s * 0.6, s * 0.6), 0, 180 * 16)
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.5, s * 0.14, s * 0.26), 3, 3)
        p.drawRoundedRect(QRectF(s * 0.7, s * 0.5, s * 0.14, s * 0.26), 3, 3)
        p.drawLine(QPointF(s * 0.2, s * 0.48), QPointF(s * 0.2, s * 0.5))
        p.drawLine(QPointF(s * 0.8, s * 0.48), QPointF(s * 0.8, s * 0.5))
    elif name == "back":
        p.drawLine(QPointF(s * 0.62, s * 0.25), QPointF(s * 0.38, s / 2))
        p.drawLine(QPointF(s * 0.38, s / 2), QPointF(s * 0.62, s * 0.75))
    elif name == "gear":
        p.drawEllipse(c, s * 0.14, s * 0.14)
        for a in range(8):
            ang = a * math.pi / 4
            p.drawLine(c + QPointF(math.cos(ang) * s * 0.24, math.sin(ang) * s * 0.24),
                       c + QPointF(math.cos(ang) * s * 0.36, math.sin(ang) * s * 0.36))
        p.drawEllipse(c, s * 0.26, s * 0.26)
    elif name == "reset":    # circular arrow
        p.drawArc(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56), 100 * 16, 290 * 16)
        p.drawLine(QPointF(s * 0.45, s * 0.22), QPointF(s * 0.34, s * 0.13))
        p.drawLine(QPointF(s * 0.45, s * 0.22), QPointF(s * 0.35, s * 0.32))
    elif name == "menu":
        for y in (0.3, 0.5, 0.7):
            p.drawLine(QPointF(s * 0.22, s * y), QPointF(s * 0.78, s * y))
    elif name == "chevron":
        p.drawLine(QPointF(s * 0.3, s * 0.4), QPointF(s / 2, s * 0.6))
        p.drawLine(QPointF(s / 2, s * 0.6), QPointF(s * 0.7, s * 0.4))
    elif name == "logo":     # Gearshift mark: a gear-tooth ring with a shift arrow
        p.setPen(QPen(QColor(ACCENT), 2.2))
        p.drawArc(QRectF(s * 0.15, s * 0.15, s * 0.7, s * 0.7), 60 * 16, 300 * 16)
        p.drawLine(QPointF(s * 0.5, s * 0.5), QPointF(s * 0.82, s * 0.18))
        p.drawLine(QPointF(s * 0.82, s * 0.18), QPointF(s * 0.62, s * 0.2))
        p.drawLine(QPointF(s * 0.82, s * 0.18), QPointF(s * 0.8, s * 0.38))
    p.end()
    return QIcon(pm)


# ------------------------------------------------------------------ battery


class BatteryBadge(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.info = None
        self.setFixedSize(96, 18)

    def set_info(self, info):
        self.info = info
        self.setVisible(bool(info and (info.get("percent") is not None or info.get("charging"))))
        self.update()

    def paintEvent(self, _):
        if not self.info:
            return
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        known = self.info.get("percent") is not None
        pct = self.info.get("percent") or 0
        col = QColor("#FF5A5A") if known and pct <= 15 else QColor(TEXT)
        p.setPen(QPen(QColor(MUTED), 1.2)); p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(1, 4, 22, 11), 2, 2)
        p.fillRect(QRectF(23, 7, 2, 5), QColor(MUTED))
        p.fillRect(QRectF(3, 6, 18 * pct / 100, 7), col)
        p.setPen(col)
        f = QFont(self.font()); f.setPointSizeF(8.5); p.setFont(f)
        if not known:       # charging, and the mouse only tells its voltage: no honest number
            label = "⚡ Charging"
        else:
            label = f"{pct}%" + (" ⚡" if self.info.get("charging") else "")
        p.drawText(QRectF(29, 0, 67, 18), Qt.AlignVCenter, label)


# ------------------------------------------------------------------ DPI track


class DpiTrack(QWidget):
    """Horizontal DPI scale with draggable level markers; click a marker to make it the default."""
    changed = Signal(list, int)     # levels, default index
    dragging = Signal(int)          # live dpi while dragging

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lo, self.hi, self.step = 100, 25600, 50
        self.snap = int                 # nearest DPI the sensor can do
        self.levels: list[int] = [800, 1600, 3200]
        self.default = 1
        self.shift: int | None = None
        self._drag = None
        self.setMinimumHeight(110)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)

    def set_range(self, lo, hi, step, snap=int):
        self.lo, self.hi, self.step, self.snap = lo, hi, max(1, step), snap
        self.update()

    def set_levels(self, levels, default, shift=None):
        self.levels, self.default, self.shift = list(levels), default, shift
        self.update()

    # square-root scale: low DPI values (where people actually play) get more room
    def _x(self, dpi):
        f = ((max(dpi, self.lo) - self.lo) / max(1, self.hi - self.lo)) ** 0.5
        return 30 + (self.width() - 60) * f

    def _dpi(self, x):
        f = max(0.0, min(1.0, (x - 30) / max(1, self.width() - 60)))
        v = self.lo + f * f * (self.hi - self.lo)
        v = round(v / self.step) * self.step
        return self.snap(max(self.lo, min(self.hi, v)))

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        y = 60
        p.setPen(QPen(QColor(LINE), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(30, y), QPointF(self.width() - 30, y))
        f = QFont(self.font()); f.setPointSizeF(8); p.setFont(f)
        p.setPen(QColor(MUTED))
        for dpi in [self.lo] + [t for t in (800, 1600, 3200, 6400, 12800, 25600) if self.lo < t < self.hi] + [self.hi]:
            x = self._x(dpi)
            p.drawLine(QPointF(x, y + 10), QPointF(x, y + 14))
            p.drawText(QRectF(x - 30, y + 16, 60, 14), Qt.AlignCenter, f"{int(dpi):,}")
        if self.shift:
            x = self._x(self.shift)
            p.setPen(QPen(QColor("#FFB020"), 2)); p.setBrush(QColor("#FFB020"))
            p.drawPolygon([QPointF(x, y + 6), QPointF(x - 6, y + 16), QPointF(x + 6, y + 16)])
        for i, dpi in enumerate(self.levels):
            x = self._x(dpi)
            is_def = i == self.default
            col = QColor(ACCENT) if is_def else QColor(TEXT)
            p.setPen(QPen(QColor("#0E0F11"), 2)); p.setBrush(col)
            p.drawEllipse(QPointF(x, y), 9 if is_def else 7, 9 if is_def else 7)
            p.setPen(col)
            f.setPointSizeF(9); f.setBold(is_def); p.setFont(f)
            p.drawText(QRectF(x - 40, y - 38, 80, 16), Qt.AlignCenter, f"{dpi:,}")
            f.setBold(False)

    def _hit(self, pos):
        for i, dpi in enumerate(self.levels):
            if abs(pos.x() - self._x(dpi)) < 11 and abs(pos.y() - 60) < 14:
                return i
        return None

    def mousePressEvent(self, ev):
        i = self._hit(ev.position())
        if i is not None:
            self._drag = (i, ev.position().x(), False)

    def mouseMoveEvent(self, ev):
        self.setCursor(Qt.PointingHandCursor if self._hit(ev.position()) is not None else Qt.ArrowCursor)
        if self._drag:
            i, x0, moved = self._drag
            if moved or abs(ev.position().x() - x0) > 3:
                self.levels[i] = self._dpi(ev.position().x())
                self._drag = (i, x0, True)
                self.dragging.emit(self.levels[i])
                self.update()

    def mouseReleaseEvent(self, ev):
        if self._drag:
            i, _, moved = self._drag
            self._drag = None
            if not moved:
                self.default = i
            # keep the default pointing at the same marker after sorting
            val = self.levels[self.default]
            order = sorted(range(len(self.levels)), key=lambda k: self.levels[k])
            self.levels = [self.levels[k] for k in order]
            self.default = self.levels.index(val)
            self.update()
            self.changed.emit(self.levels, self.default)


# ------------------------------------------------------------------ colour picker


class ColorField(QWidget):
    """Hue (x) / saturation (y) spectrum, like a lighting colour field."""
    picked = Signal(QColor)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.color = QColor(ACCENT)
        self.setMinimumSize(240, 150)
        self._cache = None

    def set_color(self, c: QColor):
        self.color = QColor(c); self.update()

    def resizeEvent(self, _):
        self._cache = None

    def _render(self):
        pm = QPixmap(self.size()); pm.fill(Qt.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0, 0, self.width(), self.height())
        hue = QLinearGradient(r.topLeft(), r.topRight())
        for i in range(7):
            hue.setColorAt(i / 6, QColor.fromHsvF((i / 6) % 1.0, 1, 1))
        path = QPainterPath(); path.addRoundedRect(r, 6, 6)
        p.setClipPath(path)
        p.fillRect(r, hue)
        white = QLinearGradient(r.topLeft(), r.bottomLeft())
        white.setColorAt(0, QColor(255, 255, 255, 0)); white.setColorAt(1, QColor(255, 255, 255, 255))
        p.fillRect(r, white)
        p.end()
        return pm

    def paintEvent(self, _):
        if self._cache is None or self._cache.size() != self.size():
            self._cache = self._render()
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, self._cache)
        h, s, _, _ = self.color.getHsvF()
        x = max(0.0, h) * self.width(); y = (1 - s) * self.height()
        p.setPen(QPen(Qt.white, 2.5)); p.setBrush(self.color)
        p.drawEllipse(QPointF(x, y), 8, 8)

    def _pick(self, pos):
        h = max(0.0, min(0.999, pos.x() / max(1, self.width())))
        s = max(0.0, min(1.0, 1 - pos.y() / max(1, self.height())))
        self.color = QColor.fromHsvF(h, s, 1.0)
        self.update(); self.picked.emit(self.color)

    def mousePressEvent(self, ev):
        self._pick(ev.position())

    def mouseMoveEvent(self, ev):
        if ev.buttons():
            self._pick(ev.position())


class Swatch(QWidget):
    clicked = Signal(QColor)

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(LINE), 1)); p.setBrush(self.color)
        p.drawEllipse(QRectF(2, 2, 22, 22))

    def mousePressEvent(self, _):
        self.clicked.emit(self.color)


# ------------------------------------------------------------------ key capture


def evdev_name(scancode: int) -> str | None:
    """Qt on Linux reports nativeScanCode = evdev keycode + 8 (XKB), layout-independent."""
    from ..evdev_lite import ecodes as e
    if WINDOWS:                                 # there it is the keyboard's scan code
        from ..scancodes import code_from
        n = e.KEY.get(code_from(0, scancode, bool(scancode & 0x100)))
    else:
        n = e.KEY.get(scancode - 8)
    return n[0] if isinstance(n, (list, tuple)) else n


def pretty_key(name: str) -> str:
    if name.startswith("SPY_") and name[4:].isdigit():    # reported by the button spy (0x8110)
        return f"Button {name[4:]}"
    if "_0x" in name:                                   # no Linux name: mouse button number
        code = int(name.split("_0x", 1)[1], 16)
        if 0x110 <= code <= 0x11F:
            return f"Button {code - 0x110 + 1}"
        return f"Button {code:#x}"
    btn_n = {"BTN_FORWARD": 6, "BTN_BACK": 7, "BTN_TASK": 8}
    if name in btn_n:
        return f"Button {btn_n[name]}"
    if name.startswith("BTN_") and name[4:].isdigit():  # BTN_0..BTN_9
        return f"Extra button {int(name[4:]) + 1}"
    n = name.replace("KEY_", "").replace("BTN_", "")
    if n.startswith("KP"):                              # number pad
        sign = {"SLASH": "/", "ASTERISK": "*", "MINUS": "-", "PLUS": "+", "DOT": ".", "EQUAL": "="}
        return "Num " + sign.get(n[2:], n[2:].title())
    return {"LEFTCTRL": "Ctrl", "RIGHTCTRL": "RCtrl", "LEFTSHIFT": "Shift", "RIGHTSHIFT": "RShift",
            "LEFTALT": "Alt", "RIGHTALT": "AltGr", "LEFTMETA": "Win" if WINDOWS else "Super", "PLAYPAUSE": "Play/Pause",
            "NEXTSONG": "Next track", "PREVIOUSSONG": "Previous track", "VOLUMEUP": "Volume up",
            "VOLUMEDOWN": "Volume down", "RIGHTMETA": "RWin" if WINDOWS else "RSuper", "COMPOSE": "Menu", "SYSRQ": "Print",
            "KBDILLUMTOGGLE": "Brightness", "MUTE": "Mute", "SIDE": "Back", "EXTRA": "Forward",
            "ESC": "Esc", "CAPSLOCK": "Caps Lock", "SCROLLLOCK": "Scroll Lock", "NUMLOCK": "Num Lock",
            "PAGEUP": "Page Up", "PAGEDOWN": "Page Down", "102ND": "ISO key (left of Z)",
            "GRAVE": "`", "MINUS": "-", "EQUAL": "=", "LEFTBRACE": "[", "RIGHTBRACE": "]", "BACKSLASH": "\\",
            "SEMICOLON": ";", "APOSTROPHE": "'", "COMMA": ",", "DOT": ".", "SLASH": "/",
            "LEFT": "Left", "RIGHT": "Right", "MIDDLE": "Middle"}.get(n, n.title() if len(n) > 1 else n)


class KeyCapture(QLineEdit):
    """Press a key combo; shows e.g. 'Ctrl + Shift + S', emits evdev names.

    With use_service(call), keys of the keyboards Gearshift manages are recorded by the
    service while this field has focus. The service grabs those keyboards, so a recorded
    shortcut such as Alt+F4 or Super is not also run by the desktop. Other keyboards still
    come in through Qt as before."""
    captured = Signal(list)
    recording_changed = Signal(bool)
    POLL_MS = 50

    def __init__(self, parent=None):
        super().__init__(parent)
        self.idle_text = "Press ● RECORD to start"
        self.setPlaceholderText(self.idle_text)
        self.armed = False                  # recording only between start() and stop()
        self._stopping = False
        self.stop_after_combo = False
        self.setReadOnly(True)
        self._held: list[str] = []
        self._combo: list[str] = []
        self.sticky: list[str] = []         # modifiers switched on with ModifierBar
        self._call = None
        self.service_recording = False
        self._poll = QTimer(self); self._poll.setInterval(self.POLL_MS)
        self._poll.timeout.connect(self._poll_service)

    # ---------------------------------------------------------------- service
    def use_service(self, call) -> None:
        """call(cmd, **args) -> dict | None, e.g. Store.call."""
        self._call = call

    def start_service(self) -> bool:
        if not self._call or self.service_recording:
            return self.service_recording
        r = self._call("record_start") or {}
        self.service_recording = bool(r.get("ok"))
        if self.service_recording:
            self._poll.start()
            self.setToolTip("")
        else:
            if "error" in r:            # a service from before 0.7.0 doesn't know record_start
                why = "the service is older than this window, restart " + (
                    "Gearshift" if BUNDLED else "it: systemctl --user restart gearshiftd")
            else:
                why = r.get("reason") or "the service isn't running"
            self.setToolTip("Shortcuts you press here also reach the desktop: " + why)
            self.setPlaceholderText("⚠ Shortcuts also reach the desktop: " + why)
        return self.service_recording

    def stop_service(self) -> None:
        if self.service_recording:
            self._poll.stop()
            self.service_recording = False
            self._poll_service()            # keys released just before recording stopped
            if self._call:
                self._call("record_stop")

    def _poll_service(self):
        r = self._call("record_poll") if self._call else None
        if not r:
            return
        for ev in r.get("events", []):
            if not self.armed:
                break
            (self._down if ev.get("down") else self._up)(ev["name"], ev.get("t"))
        if not r.get("recording", True) and self.service_recording:
            self._poll.stop(); self.service_recording = False

    # ---------------------------------------------------------------- start / stop
    def start(self) -> None:
        """Start recording (the ● RECORD button). Keys go to this field until stop():
        Esc, Enter and Tab are recorded too, so stopping is a click, never a key."""
        if self.armed:
            return
        self.armed = True
        self._held = []
        self.setPlaceholderText("Recording… click ■ STOP to finish")
        self.setFocus()
        self.start_service()                # may replace the placeholder with a warning
        self.recording_changed.emit(True)

    def stop(self) -> None:
        if not self.armed or self._stopping:
            return
        self._stopping = True               # the last poll below can complete a combo and call stop()
        try:
            self.stop_service()
        finally:
            self._stopping = False
        self.armed = False
        self._held = []
        self.setPlaceholderText(self.idle_text)
        self.recording_changed.emit(False)

    def focusOutEvent(self, ev):
        self.stop()                         # clicking anywhere else ends recording too
        super().focusOutEvent(ev)

    def hideEvent(self, ev):
        self.stop()                         # dialog closed or tab switched
        super().hideEvent(ev)

    # ---------------------------------------------------------------- keys
    def keyPressEvent(self, ev):
        if not self.armed:
            ev.ignore()                     # not recording: Esc closes the dialog, Tab moves on
            return
        if ev.isAutoRepeat():
            return
        n = evdev_name(ev.nativeScanCode())
        if n:
            self._down(n, None)

    def keyReleaseEvent(self, ev):
        if not self.armed:
            ev.ignore()
            return
        if ev.isAutoRepeat():
            return
        n = evdev_name(ev.nativeScanCode())
        if n:
            self._up(n, None)

    def _down(self, n: str, t: float | None):
        if n not in self._held:
            if not self._held:
                self._combo = []
            self._held.append(n)
            self._combo.append(n)
            self._show()

    def _up(self, n: str, t: float | None):
        if n in self._held:
            self._held.remove(n)
        if not self._held and self._combo:
            self.captured.emit(self.keys())
            if self.stop_after_combo:
                self.stop()

    def _show(self):
        self.setText(" + ".join(pretty_key(k) for k in self.keys()))

    def set_sticky(self, mods: list[str]) -> None:
        """Modifiers to add to whatever key is pressed. Lets you record Super+L by switching
        Super on and pressing only L, so the desktop never sees the shortcut."""
        self.sticky = list(mods)
        self._show()
        if self.keys():
            self.captured.emit(self.keys())

    def keys(self) -> list[str]:
        """The last recorded combination (evdev names)."""
        return [m for m in self.sticky if m not in self._combo] + self._combo

    def set_key(self, key: str) -> None:
        """Take a key as if it had been pressed (picked from a list)."""
        self.stop()
        self._combo = [key]
        self._show()
        self.captured.emit(self.keys())

    def reset(self):
        self.stop()
        self._held, self._combo, self.sticky = [], [], []
        self.clear()


def record_button(capture: "KeyCapture", idle: str = "● RECORD", busy: str = "■ STOP"):
    """The one way to start and stop a KeyCapture. Never takes focus, so clicking STOP
    doesn't end the recording through focus-out before it has seen the click."""
    from PySide6.QtWidgets import QPushButton
    b = QPushButton(idle); b.setCheckable(True); b.setFocusPolicy(Qt.NoFocus)
    b.clicked.connect(lambda on: capture.start() if on else capture.stop())

    def show(on):
        b.setChecked(on); b.setText(busy if on else idle)
    capture.recording_changed.connect(show)
    return b


MODIFIERS = [("KEY_LEFTCTRL", "CTRL"), ("KEY_LEFTSHIFT", "SHIFT"), ("KEY_LEFTALT", "ALT"), ("KEY_LEFTMETA", "SUPER")]


KEY_LIST = [
    ("Navigation", ["INSERT", "DELETE", "HOME", "END", "PAGEUP", "PAGEDOWN", "UP", "DOWN", "LEFT", "RIGHT"]),
    ("Function keys", [f"F{i}" for i in range(1, 25)]),
    ("Number pad", ["NUMLOCK", *(f"KP{i}" for i in range(10)), "KPSLASH", "KPASTERISK", "KPMINUS", "KPPLUS",
                    "KPENTER", "KPDOT", "KPEQUAL"]),
    ("System", ["ESC", "SYSRQ", "SCROLLLOCK", "PAUSE", "CAPSLOCK", "COMPOSE"]),
    ("Editing", ["TAB", "ENTER", "BACKSPACE", "SPACE"]),
    ("Modifiers", ["LEFTCTRL", "LEFTSHIFT", "LEFTALT", "LEFTMETA", "RIGHTCTRL", "RIGHTSHIFT", "RIGHTALT",
                   "RIGHTMETA"]),
    ("Letters", [chr(c) for c in range(ord("A"), ord("Z") + 1)]),
    ("Numbers", [str(i) for i in range(10)]),
    ("Symbols", ["GRAVE", "MINUS", "EQUAL", "LEFTBRACE", "RIGHTBRACE", "BACKSLASH", "SEMICOLON", "APOSTROPHE",
                 "COMMA", "DOT", "SLASH", "102ND"]),
]


class KeyList(QWidget):
    """Every key by name, with a search field: for keys the keyboard at hand doesn't have."""
    picked = Signal(str)            # one click
    activated = Signal(str)         # double click

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(6)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search keys, e.g. home, F13, num 5")
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        for group, keys in KEY_LIST:
            head = QListWidgetItem(group.upper()); head.setFlags(Qt.NoItemFlags)
            head.setForeground(QColor(MUTED)); self.list.addItem(head)
            for k in keys:
                it = QListWidgetItem(pretty_key(f"KEY_{k}")); it.setData(Qt.UserRole, f"KEY_{k}")
                self.list.addItem(it)
        lay.addWidget(self.search); lay.addWidget(self.list, 1)
        self.search.textChanged.connect(self._filter)
        self.list.itemClicked.connect(lambda it: self._emit(self.picked, it))
        self.list.itemDoubleClicked.connect(lambda it: self._emit(self.activated, it))

    @staticmethod
    def _emit(signal, it):
        if it.data(Qt.UserRole):
            signal.emit(it.data(Qt.UserRole))

    def _filter(self, text: str):
        """Rows whose name or group contains the text; a group's heading stays with its rows."""
        text = text.strip().lower()
        head, in_group = None, False
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) is None:
                head, in_group = it, text in it.text().lower()
                head.setHidden(True)
                continue
            show = in_group or text in it.text().lower()
            it.setHidden(not show)
            if show:
                head.setHidden(False)

    def clear_choice(self):
        self.list.setCurrentItem(None)
        self.list.clearSelection()


class ModifierBar(QWidget):
    """Toggle buttons for modifiers that a KeyCapture adds to the key you press."""
    changed = Signal(list)

    def __init__(self, capture: "KeyCapture | None" = None, parent=None):
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(6)
        lab = QLabel("Hold:"); lab.setObjectName("muted"); lay.addWidget(lab)
        self.buttons = {}
        for key, text in MODIFIERS:
            b = QPushButton(text); b.setCheckable(True); b.setFocusPolicy(Qt.NoFocus)
            b.setToolTip(f"Add {pretty_key(key)} to the next key, without pressing it. "
                         "For shortcuts the desktop would catch, like Super+L.")
            b.toggled.connect(self._toggled)
            self.buttons[key] = b; lay.addWidget(b)
        lay.addStretch(1)
        if capture is not None:
            self.changed.connect(capture.set_sticky)

    def mods(self) -> list[str]:
        return [k for k, b in self.buttons.items() if b.isChecked()]

    def _toggled(self, _):
        self.changed.emit(self.mods())

    def clear(self):
        for b in self.buttons.values():
            b.blockSignals(True); b.setChecked(False); b.blockSignals(False)
        self.changed.emit([])
