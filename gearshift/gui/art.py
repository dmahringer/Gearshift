"""Devices as pictures (see pictures.py) or, without one, as original, generic drawings (not
replicas of any product). Lit with the profile's lighting and clickable for assignments.

Each device is drawn in its own design space (mouse 100x170, keyboard in key
units, headset 200x170) and scaled into the widget.
"""
from __future__ import annotations

import math
import os
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient, QTransform)
from PySide6.QtWidgets import QWidget

from . import pictures
from .theme import ACCENT, MUTED, TEXT
from ..config import key_base
from ..paths import WINDOWS

ANIMATED = {"breathing", "cycle", "pulse", "ripple"}


# ====================================================================== lighting model
class Light:
    """Turns a lighting spec into a colour at time t (and position, for ripple)."""

    def __init__(self, spec: dict | None):
        spec = spec or {}
        self.effect = spec.get("effect", "onboard")
        self.base = QColor(spec.get("color") or ACCENT)
        self.period = max(500, int(spec.get("period", 3000))) / 1000
        self.bright = int(spec.get("brightness", 100)) / 100

    @property
    def animated(self) -> bool:
        return self.effect in ANIMATED

    def color(self, t: float, pos: float = 0.0) -> QColor:
        e = self.effect
        if e == "off":
            return QColor(0, 0, 0, 0)
        if e == "onboard":
            c = QColor(ACCENT); c.setAlphaF(0.55); return c
        if e == "cycle":
            return QColor.fromHsvF((t / self.period) % 1.0, 0.9, max(0.25, self.bright))
        c = QColor(self.base)
        if e == "breathing":
            k = 0.15 + 0.85 * (0.5 - 0.5 * math.cos(2 * math.pi * t / self.period))
            c.setAlphaF(k * self.bright)
        elif e == "pulse":
            ph = (t / self.period) % 1.0
            c.setAlphaF(max(0.1, 1 - ph) ** 2)
        elif e == "ripple":
            ph = ((t / self.period) - pos) % 1.0
            c.setAlphaF(0.15 + 0.85 * max(0.0, 1 - ph * 3))
        return c


# ====================================================================== keyboard layout
def _row(y, keys, x0=0.0):
    out, x = [], x0
    for k in keys:
        if isinstance(k, (int, float)):     # gap
            x += k
            continue
        name, w = (k, 1.0) if isinstance(k, str) else k
        out.append((name, x, y, w, 1.0))
        x += w
    return out


def keyboard_layout(iso: bool, numpad: bool, gkeys: int) -> list[tuple]:
    """[(evdev name, x, y, w, h)] in key units. ISO Enter is a special name."""
    k: list[tuple] = []
    k += _row(0, ["KEY_ESC", 1, "KEY_F1", "KEY_F2", "KEY_F3", "KEY_F4", 0.5, "KEY_F5", "KEY_F6", "KEY_F7",
                  "KEY_F8", 0.5, "KEY_F9", "KEY_F10", "KEY_F11", "KEY_F12", 0.5,
                  "KEY_SYSRQ", "KEY_SCROLLLOCK", "KEY_PAUSE"])
    k += _row(1.5, ["KEY_GRAVE", "KEY_1", "KEY_2", "KEY_3", "KEY_4", "KEY_5", "KEY_6", "KEY_7", "KEY_8",
                    "KEY_9", "KEY_0", "KEY_MINUS", "KEY_EQUAL", ("KEY_BACKSPACE", 2), 0.5,
                    "KEY_INSERT", "KEY_HOME", "KEY_PAGEUP"])
    row_q = [("KEY_TAB", 1.5), "KEY_Q", "KEY_W", "KEY_E", "KEY_R", "KEY_T", "KEY_Y", "KEY_U", "KEY_I",
             "KEY_O", "KEY_P", "KEY_LEFTBRACE", "KEY_RIGHTBRACE"]
    row_q += [1.5] if iso else [("KEY_BACKSLASH", 1.5)]
    k += _row(2.5, row_q + [0.5, "KEY_DELETE", "KEY_END", "KEY_PAGEDOWN"])
    row_a = [("KEY_CAPSLOCK", 1.75), "KEY_A", "KEY_S", "KEY_D", "KEY_F", "KEY_G", "KEY_H", "KEY_J",
             "KEY_K", "KEY_L", "KEY_SEMICOLON", "KEY_APOSTROPHE"]
    row_a += ["KEY_BACKSLASH", 1.25] if iso else [("KEY_ENTER", 2.25)]
    k += _row(3.5, row_a)
    row_z = ([("KEY_LEFTSHIFT", 1.25), "KEY_102ND"] if iso else [("KEY_LEFTSHIFT", 2.25)])
    row_z += ["KEY_Z", "KEY_X", "KEY_C", "KEY_V", "KEY_B", "KEY_N", "KEY_M", "KEY_COMMA", "KEY_DOT",
              "KEY_SLASH", ("KEY_RIGHTSHIFT", 2.75), 1.5, "KEY_UP"]
    k += _row(4.5, row_z)
    k += _row(5.5, [("KEY_LEFTCTRL", 1.25), ("KEY_LEFTMETA", 1.25), ("KEY_LEFTALT", 1.25), ("KEY_SPACE", 6.25),
                    ("KEY_RIGHTALT", 1.25), ("KEY_RIGHTMETA", 1.25), ("KEY_COMPOSE", 1.25),
                    ("KEY_RIGHTCTRL", 1.25), 0.5, "KEY_LEFT", "KEY_DOWN", "KEY_RIGHT"])
    if iso:
        k.append(("ISO_ENTER", 13.75, 2.5, 1.25, 2.0))
    if numpad:
        x = 19.0
        k += _row(1.5, ["KEY_NUMLOCK", "KEY_KPSLASH", "KEY_KPASTERISK", "KEY_KPMINUS"], x)
        k += _row(2.5, ["KEY_KP7", "KEY_KP8", "KEY_KP9"], x) + [("KEY_KPPLUS", x + 3, 2.5, 1, 2)]
        k += _row(3.5, ["KEY_KP4", "KEY_KP5", "KEY_KP6"], x)
        k += _row(4.5, ["KEY_KP1", "KEY_KP2", "KEY_KP3"], x) + [("KEY_KPENTER", x + 3, 4.5, 1, 2)]
        k += _row(5.5, [("KEY_KP0", 2), "KEY_KPDOT"], x)
    if gkeys:
        for i in range(min(gkeys, 5)):
            k.append((f"G{i + 1}", -1.5, 1.5 + i, 1.0, 1.0))
    return k


# keys above the number row that some keyboards light; shown while picking keys to colour
TOP_KEYS = ["KEY_KBDILLUMTOGGLE", "KEY_PREVIOUSSONG", "KEY_PLAYPAUSE", "KEY_NEXTSONG", "KEY_MUTE"]

LEGENDS_US = {
    "KEY_ESC": "Esc", "KEY_GRAVE": "`", "KEY_MINUS": "-", "KEY_EQUAL": "=", "KEY_BACKSPACE": "⌫",
    "KEY_TAB": "Tab", "KEY_LEFTBRACE": "[", "KEY_RIGHTBRACE": "]", "KEY_BACKSLASH": "\\",
    "KEY_CAPSLOCK": "Caps", "KEY_SEMICOLON": ";", "KEY_APOSTROPHE": "'", "KEY_ENTER": "Enter",
    "ISO_ENTER": "↵", "KEY_LEFTSHIFT": "Shift", "KEY_RIGHTSHIFT": "Shift", "KEY_102ND": "\\",
    "KEY_COMMA": ",", "KEY_DOT": ".", "KEY_SLASH": "/", "KEY_LEFTCTRL": "Ctrl", "KEY_RIGHTCTRL": "Ctrl",
    "KEY_LEFTMETA": "◆", "KEY_RIGHTMETA": "Fn", "KEY_LEFTALT": "Alt", "KEY_RIGHTALT": "Alt",
    "KEY_COMPOSE": "☰", "KEY_SPACE": "", "KEY_SYSRQ": "Prt", "KEY_SCROLLLOCK": "Scr", "KEY_PAUSE": "Pse",
    "KEY_INSERT": "Ins", "KEY_HOME": "Home", "KEY_PAGEUP": "PgUp", "KEY_DELETE": "Del", "KEY_END": "End",
    "KEY_PAGEDOWN": "PgDn", "KEY_UP": "↑", "KEY_DOWN": "↓", "KEY_LEFT": "←", "KEY_RIGHT": "→",
    "KEY_NUMLOCK": "Num", "KEY_KPSLASH": "/", "KEY_KPASTERISK": "*", "KEY_KPMINUS": "-", "KEY_KPPLUS": "+",
    "KEY_KPENTER": "↵", "KEY_KPDOT": ".", "KEY_KBDILLUMTOGGLE": "☀", "KEY_PREVIOUSSONG": "⏮",
    "KEY_PLAYPAUSE": "⏯", "KEY_NEXTSONG": "⏭", "KEY_MUTE": "Mute",
}
LEGENDS_DE = {
    **LEGENDS_US, "KEY_Y": "Z", "KEY_Z": "Y", "KEY_GRAVE": "^", "KEY_MINUS": "ß", "KEY_EQUAL": "´",
    "KEY_LEFTBRACE": "Ü", "KEY_RIGHTBRACE": "+", "KEY_SEMICOLON": "Ö", "KEY_APOSTROPHE": "Ä",
    "KEY_BACKSLASH": "#", "KEY_102ND": "<", "KEY_SLASH": "-", "KEY_LEFTCTRL": "Strg", "KEY_RIGHTCTRL": "Strg",
    "KEY_RIGHTALT": "AltGr", "KEY_CAPSLOCK": "⇪", "KEY_DELETE": "Entf", "KEY_INSERT": "Einf",
    "KEY_HOME": "Pos1", "KEY_END": "Ende", "KEY_PAGEUP": "Bild↑", "KEY_PAGEDOWN": "Bild↓", "KEY_SYSRQ": "Druck",
}


def legend(name: str, legends: dict) -> str:
    if name in legends:
        return legends[name]
    if name.startswith("G") and name[1:].isdigit():
        return name
    n = name.replace("KEY_KP", "").replace("KEY_", "")
    return n if len(n) <= 3 else n.title()


def system_layout() -> str:
    """Best guess at the user's keyboard layout ('us', 'de', ...)."""
    env = os.environ.get("XKB_DEFAULT_LAYOUT")
    if env:
        return env.split(",")[0]
    if WINDOWS:
        import ctypes
        language = ctypes.windll.user32.GetKeyboardLayout(0) & 0xFFFF
        # only US-style layouts lack the ISO key; German has its own legends
        return "de" if language & 0x3FF == 0x07 else "us" if language == 0x0409 else "iso"
    for path, key in (("/etc/X11/xorg.conf.d/00-keyboard.conf", "XkbLayout"), ("/etc/vconsole.conf", "KEYMAP"),
                      (os.path.expanduser("~/.config/hypr/hyprland.conf"), "kb_layout"),
                      (os.path.expanduser("~/.config/kxkbrc"), "LayoutList")):
        try:
            with open(path) as f:
                for line in f:
                    if key in line and not line.lstrip().startswith("#"):
                        val = line.split("=", 1)[-1] if "=" in line else line.split(key, 1)[1]
                        val = val.replace('"', "").strip().split(",")[0].split("-")[0]
                        if val:
                            return val.split()[-1].lower()
        except OSError:
            continue
    return "us"


# ====================================================================== the widget
class DeviceArt(QWidget):
    clicked = Signal(str)
    selection_changed = Signal()

    def __init__(self, kind="mouse", parent=None, interactive=False):
        super().__init__(parent)
        self.kind = kind
        self.dev: dict = {}
        self.interactive = interactive
        self.selected: str | None = None
        self.selectable: frozenset[str] = frozenset()   # keys to pick several of (lighting)
        self.selection: set[str] = set()
        self._band: tuple[QPointF, set[str]] | None = None   # drag start, selection it adds to
        self._band_rect = QRectF()
        self.key_colors: dict[str, QColor] = {}   # keys with a colour of their own
        self.marked: dict[str, str] = {}          # button -> short label of its assignment
        self.zone_lights: dict[str, Light] = {}   # "primary"/"logo"/... -> Light
        self.all_light = Light(None)
        self.hits: list[tuple[str, QPainterPath]] = []
        self.anchors: dict[str, QPointF] = {}
        self.buttons: frozenset[str] | None = None     # None: go by what the device reports
        self._hover: str | None = None
        self.layout_name = system_layout()
        self.setMinimumSize(160, 160)
        self.setMouseTracking(interactive)
        self._scaled: dict[int, QPixmap] = {}     # picture at the size it is shown
        pictures.library().changed.connect(self._picture_changed)
        self._t0 = time.monotonic()
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self.update)

    # -------------------------------------------------------------- inputs
    def top_button(self) -> str:
        """The button behind the wheel: G9 (HID button 9) on a G502, button 8 elsewhere."""
        return "BTN_0x118" if "G502" in (self.dev.get("name") or "").upper() else "BTN_TASK"

    def set_device(self, dev: dict):
        self.dev = dev or {}
        self.kind = self.dev.get("kind", self.kind) or "mouse"
        self.buttons = None
        self._picture_changed()

    def set_buttons(self, names):
        """The mouse buttons to draw: those in the list next to the drawing."""
        self.buttons = frozenset(names)
        self.update()

    def has_button(self, name: str) -> bool:
        if self.buttons is not None:
            return name in self.buttons
        if name not in ("BTN_SIDE", "BTN_EXTRA") or "G502" in (self.dev.get("name") or "").upper():
            return True
        return name in self.dev.get("side_buttons", (name,)) or name in self.dev.get("seen_buttons", ())

    def _picture_changed(self):
        self._scaled.clear()
        self.update()

    def set_selectable(self, names):
        """Let the user pick any number of these keys: click, Ctrl/Shift+click, or drag."""
        self.selectable = frozenset(names)
        self.setMouseTracking(self.interactive or bool(self.selectable))
        self.select_keys(())

    def select_keys(self, names):
        self.selection = set(names) & self.selectable
        self.update()
        self.selection_changed.emit()

    def set_glow(self, color: str):           # compatibility: plain fixed colour
        self.set_lighting({"all": {"effect": "fixed", "color": color}})

    def set_lighting(self, lighting: dict | None):
        lighting = lighting or {}
        self.all_light = Light(lighting.get("all"))
        self.zone_lights = {}
        for z in self.dev.get("zones", []):
            spec = lighting.get(str(z["index"]))
            if spec:
                self.zone_lights[z["location"]] = Light(spec)
        primary = next((z["index"] for z in self.dev.get("zones", []) if z["location"] == "primary"), 0)
        painted = (lighting.get("keys") or {}) if key_base(lighting, primary) else {}
        self.key_colors = {k: QColor(c) for k, c in painted.items()}
        self._update_timer()
        self.update()

    def light_for(self, location: str) -> Light:
        return self.zone_lights.get(location) or self.all_light

    def _update_timer(self):
        anim = self.all_light.animated or any(l.animated for l in self.zone_lights.values())
        if anim and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, ev):
        super().showEvent(ev); self._update_timer()

    def hideEvent(self, ev):
        super().hideEvent(ev); self._timer.stop()

    # -------------------------------------------------------------- mouse input
    def _hit(self, pos):
        for name, path in self.hits:
            if path.contains(pos) and (not self.selectable or name in self.selectable):
                return name
        return None

    def mouseMoveEvent(self, ev):
        if self._band:
            start, before = self._band
            self._band_rect = QRectF(start, ev.position()).normalized()
            if max(self._band_rect.width(), self._band_rect.height()) > 5:
                self.selection = before | {n for n, path in self.hits
                                           if n in self.selectable and path.intersects(self._band_rect)}
                self.update()
            return
        if not (self.interactive or self.selectable):
            return
        h = self._hit(ev.position())
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.PointingHandCursor if h else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, ev):
        self._hover = None; self.update()

    def mousePressEvent(self, ev):
        if self.selectable:
            if ev.button() != Qt.LeftButton:
                return
            h = self._hit(ev.position())
            hit = {h} if h else set()
            if ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
                before, self.selection = set(self.selection), self.selection ^ hit
            else:
                before, self.selection = set(), hit
            self._band, self._band_rect = (ev.position(), before), QRectF()
            self.update()
        elif self.interactive:
            h = self._hit(ev.position())
            if h:
                self.clicked.emit(h)

    def mouseReleaseEvent(self, ev):
        if not self.selectable:
            super().mouseReleaseEvent(ev)        # passes it on: the home page's card opens on it
        elif self._band and ev.button() == Qt.LeftButton:
            self._band, self._band_rect = None, QRectF()
            self.update()
            self.selection_changed.emit()

    # -------------------------------------------------------------- painting
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        t = time.monotonic() - self._t0
        self.hits, self.anchors = [], {}
        views = self._views()
        if views:
            self._photo(p, t, views)
        elif self.kind in ("keyboard", "numpad"):
            self._keyboard(p, t)
        elif self.kind == "headset":
            self._headset(p, t)
        else:
            self._mouse(p, t)
        if not self._band_rect.isEmpty():
            fill = QColor(ACCENT); fill.setAlpha(40)
            p.setPen(QPen(QColor(ACCENT), 1)); p.setBrush(fill); p.drawRect(self._band_rect)
        p.end()

    def _fit(self, w, h, margin=0.08):
        """Transform from design space (w x h) into the widget, centred, aspect kept."""
        W, H = self.width(), self.height()
        s = min(W * (1 - 2 * margin) / w, H * (1 - 2 * margin) / h)
        tr = QTransform()
        tr.translate((W - w * s) / 2, (H - h * s) / 2)
        tr.scale(s, s)
        return tr, s

    def _floor(self, p, center: QPointF, rx, ry, color: QColor):
        g = QRadialGradient(center, rx)
        c = QColor(color); c.setAlphaF(min(1.0, color.alphaF()) * 0.55)
        g.setColorAt(0, c); g.setColorAt(1, QColor(0, 0, 0, 0))
        p.save(); p.setPen(Qt.NoPen); p.setBrush(g)
        p.translate(center); p.scale(1, ry / rx); p.translate(-center)
        p.drawEllipse(center, rx, rx); p.restore()

    # ------------------------------------------------------------------ picture
    def _views(self) -> list[pictures.View]:
        """The picture's sides to show; none if it lacks the places this page needs to click."""
        v = pictures.library().views(self.dev)
        front, side = v.get("front"), v.get("side")
        if not front:
            return []
        if not (self.interactive or self.selectable):
            return [front]
        if self.kind in ("keyboard", "numpad"):
            # most pictures are of US boards: other layouts need the drawing for their extra key
            needed = {"KEY_ENTER"} if self.layout_name in ("us", "") else {"KEY_ENTER", "KEY_102ND"}
            return [front] if needed <= front.keys.keys() else []
        # the side shows the thumb buttons
        return [x for x in (side, front) if x and x.buttons]

    def _photo(self, p, t, views: list[pictures.View]):
        kb = self.kind in ("keyboard", "numpad")
        gap = 0.12 * views[0].size.height()
        w = sum(v.size.width() for v in views) + gap * (len(views) - 1)
        h = max(v.size.height() for v in views)
        base, _ = self._fit(w, h, margin=0.04 if kb else 0.08)
        lit = bool(self.dev.get("zones") or self.dev.get("perkey"))
        primary = self.light_for("primary")
        x, bounds = 0.0, QRectF()
        for v in views:
            tr = QTransform.fromTranslate(x, (h - v.size.height()) / 2) * base
            x += v.size.width() + gap
            rect = tr.mapRect(QRectF(QPointF(0, 0), v.size))
            bounds = bounds.united(rect)
            keys = {n: tr.map(area) for n, area in v.keys.items()}
            if lit:
                c = rect.center().x()
                self._floor(p, QPointF(c, rect.bottom() - rect.height() * 0.03),
                            min(rect.width() * 0.6, c, self.width() - c), rect.height() * (0.16 if kb else 0.08), primary.color(t, 0.5))
                # light goes behind the picture, which is see-through where the device lets it out
                p.setPen(Qt.NoPen)
                for location, area in v.lights:
                    p.setBrush(self.light_for(location).color(t)); p.drawPath(tr.map(area))
                for name, path in keys.items():
                    pos = abs(path.boundingRect().center().x() - rect.center().x()) / (rect.width() / 2)   # ripple
                    p.setBrush(self.key_colors.get(name) or primary.color(t, pos)); p.drawPath(path)
            p.drawPixmap(rect.topLeft(), self._scaled_to(v.pixmap, rect))
            for name, path in keys.items():
                self._photo_key(p, name, path)
            for number, pt in v.buttons.items():
                name = None if kb else pictures.button_name(number, self.dev)
                if name and name not in self.anchors:
                    self.anchors[name] = at = tr.map(pt)
                    hit = QPainterPath(); hit.addEllipse(at, 16, 16)
                    self.hits.append((name, hit))
        if not kb:
            for name, pt in self.anchors.items():
                self._marker(p, pt, name, 2.2)
            if len(views) == 1:              # two leave no room; the list beside them says it too
                self._callouts(p, bounds)

    def _scaled_to(self, pixmap: QPixmap, rect: QRectF) -> QPixmap:
        """Scaled once per size: animated lighting repaints 30 times a second."""
        dpr = self.devicePixelRatioF()
        size = (rect.size() * dpr).toSize()
        pm = self._scaled.get(pixmap.cacheKey())
        if pm is None or pm.size() != size:
            pm = pixmap.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            self._scaled[pixmap.cacheKey()] = pm
        return pm

    def _photo_key(self, p, name: str, path: QPainterPath):
        if name in self.selection or name in (self.selected, self._hover):
            color = QColor("#FFFFFF" if name in self.selection else ACCENT)
            fill = QColor(color); fill.setAlpha(50)
            p.setPen(QPen(color, 2)); p.setBrush(fill); p.drawPath(path)
        r = path.boundingRect()
        if name in self.marked:
            d = r.width() * 0.09 if r.width() < r.height() * 1.5 else r.height() * 0.09
            p.setPen(Qt.NoPen); p.setBrush(QColor(ACCENT))
            p.drawEllipse(r.topRight() + QPointF(-2 * d, 2 * d), max(2.5, d), max(2.5, d))
        self.hits.append((name, path))
        self.anchors[name] = r.center()

    def _shadow(self, p, rect: QRectF):
        g = QRadialGradient(rect.center(), rect.width() / 2)
        g.setColorAt(0, QColor(0, 0, 0, 150)); g.setColorAt(1, QColor(0, 0, 0, 0))
        p.save(); p.setPen(Qt.NoPen); p.setBrush(g)
        c = rect.center(); p.translate(c); p.scale(1, rect.height() / rect.width()); p.translate(-c)
        p.drawEllipse(c, rect.width() / 2, rect.width() / 2); p.restore()

    def _marker(self, p, pt: QPointF, name: str, s: float):
        sel, hov = name == self.selected, name == self._hover
        assigned = name in self.marked
        if not (sel or hov or assigned or self.interactive):
            return
        r = max(7.0, 7 * s / 2.2)
        p.save()
        if sel:
            halo = QColor(ACCENT); halo.setAlpha(70)
            p.setPen(Qt.NoPen); p.setBrush(halo); p.drawEllipse(pt, r * 2, r * 2)
        p.setPen(QPen(QColor(ACCENT) if (sel or hov) else QColor(255, 255, 255, 150), 2))
        p.setBrush(QColor(ACCENT) if assigned or sel else QColor(14, 15, 17, 200))
        p.drawEllipse(pt, r, r)
        p.restore()

    # ------------------------------------------------------------------ mouse
    def _mouse(self, p, t):
        tr, s = self._fit(100, 190, margin=0.06)
        primary = self.light_for("primary")
        logo = self.light_for("logo") if any(z["location"] == "logo" for z in self.dev.get("zones", [])) else primary
        cp, cl = primary.color(t), logo.color(t)

        body = QPainterPath()
        body.moveTo(50, 2)
        body.cubicTo(72, 1, 88, 12, 90, 40)
        body.cubicTo(93, 70, 94, 105, 88, 135)
        body.cubicTo(82, 162, 68, 172, 50, 172)
        body.cubicTo(30, 172, 16, 164, 10, 142)
        body.cubicTo(4, 122, 0, 104, 3, 92)          # thumb rest flare
        body.cubicTo(6, 82, 12, 78, 12, 66)          # thumb groove
        body.cubicTo(12, 40, 14, 12, 28, 6)
        body.cubicTo(36, 2, 42, 2, 50, 2)
        bpath = tr.map(body)
        bb = bpath.boundingRect()

        # floor light + shadow
        self._floor(p, QPointF(bb.center().x(), bb.bottom() - bb.height() * 0.06), bb.width() * 0.95,
                    bb.height() * 0.12, cp if cp.alpha() else QColor(0, 0, 0, 0))
        self._shadow(p, QRectF(bb.x() - 4, bb.bottom() - bb.height() * 0.16, bb.width() + 8, bb.height() * 0.2))

        strip = QPainterPath()                       # primary zone: light band across the rear
        strip.moveTo(18, 150); strip.cubicTo(28, 166, 72, 166, 82, 150)
        sp = tr.map(strip)

        # shell
        g = QLinearGradient(bb.topLeft(), bb.bottomRight())
        g.setColorAt(0, QColor("#3A3E46")); g.setColorAt(0.45, QColor("#23262C")); g.setColorAt(1, QColor("#121317"))
        p.setPen(QPen(QColor("#4A4F58"), 1.4)); p.setBrush(g); p.drawPath(bpath)
        hl = QRadialGradient(tr.map(QPointF(38, 70)), 40 * s)
        hl.setColorAt(0, QColor(255, 255, 255, 34)); hl.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(Qt.NoPen); p.setBrush(hl); p.drawPath(bpath)
        if cp.alpha():
            for w, a in ((14, 0.12), (8, 0.3), (3.2, 1.0)):
                c = QColor(cp); c.setAlphaF(cp.alphaF() * a)
                p.setPen(QPen(c, w * s / 2.2, Qt.SolidLine, Qt.RoundCap)); p.setBrush(Qt.NoBrush); p.drawPath(sp)
        else:
            p.setPen(QPen(QColor("#2A2D33"), 3 * s / 2.2, Qt.SolidLine, Qt.RoundCap)); p.setBrush(Qt.NoBrush)
            p.drawPath(sp)
        # rim light on the right edge
        rim = QPainterPath(); rim.moveTo(84, 30); rim.cubicTo(92, 60, 93, 100, 87, 132)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1.6)); p.setBrush(Qt.NoBrush); p.drawPath(tr.map(rim))

        # main buttons
        left = QPainterPath(); left.moveTo(49, 4); left.lineTo(49, 70)
        left.cubicTo(36, 72, 22, 72, 12, 68); left.cubicTo(12, 40, 14, 12, 28, 6); left.cubicTo(36, 2, 42, 3, 49, 4)
        right = QPainterPath(); right.moveTo(51, 4); right.cubicTo(72, 3, 87, 13, 89, 40)
        right.cubicTo(90, 52, 90, 62, 90, 68); right.cubicTo(78, 72, 64, 72, 51, 70); right.closeSubpath()
        for path, name in ((left, "BTN_LEFT"), (right, "BTN_RIGHT")):
            mp = tr.map(path)
            hov = self.interactive and name in (self._hover, self.selected)
            bg = QLinearGradient(mp.boundingRect().topLeft(), mp.boundingRect().bottomLeft())
            bg.setColorAt(0, QColor("#40444D" if not hov else "#4A5568")); bg.setColorAt(1, QColor("#272A30"))
            p.setPen(QPen(QColor("#0B0C0E"), 1.2)); p.setBrush(bg); p.drawPath(mp)
            self.hits.append((name, mp))
        self.anchors["BTN_LEFT"] = tr.map(QPointF(30, 36)); self.anchors["BTN_RIGHT"] = tr.map(QPointF(70, 36))

        # wheel
        wheel = QRectF(44, 14, 12, 30)
        wp = QPainterPath(); wp.addRoundedRect(tr.mapRect(wheel), 5 * s / 2.2, 5 * s / 2.2)
        p.setPen(QPen(QColor("#0B0C0E"), 1.5)); p.setBrush(QColor("#15171B")); p.drawPath(wp)
        inner = tr.mapRect(QRectF(46, 16, 8, 26))
        wg = QLinearGradient(inner.topLeft(), inner.topRight())
        wg.setColorAt(0, QColor("#2B2F36")); wg.setColorAt(0.5, QColor("#5A606B")); wg.setColorAt(1, QColor("#2B2F36"))
        p.setPen(Qt.NoPen); p.setBrush(wg); p.drawRoundedRect(inner, 3 * s / 2.2, 3 * s / 2.2)
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        for i in range(9):
            y = 17.5 + i * 2.8
            p.drawLine(tr.map(QPointF(46.5, y)), tr.map(QPointF(53.5, y)))
        self.hits.append(("BTN_MIDDLE", wp)); self.anchors["BTN_MIDDLE"] = tr.map(QPointF(50, 29))

        # mode button behind the wheel
        top = self.top_button()
        if self.has_button(top):
            mb = QPainterPath()
            mb.addRoundedRect(tr.mapRect(QRectF(45.5, 50, 9, 11)), 2.5 * s / 2.2, 2.5 * s / 2.2)
            p.setPen(QPen(QColor("#0B0C0E"), 1)); p.setBrush(QColor("#2D3037")); p.drawPath(mb)
            self.hits.append((top, mb)); self.anchors[top] = tr.map(QPointF(50, 55.5))

        # side buttons on the thumb side
        for name, y in (("BTN_EXTRA", 74), ("BTN_SIDE", 92)):
            if not self.has_button(name):
                continue
            sb = QPainterPath()
            sb.addRoundedRect(tr.mapRect(QRectF(6, y, 12, 15)), 3 * s / 2.2, 3 * s / 2.2)
            hov = self.interactive and name in (self._hover, self.selected)
            sg = QLinearGradient(tr.map(QPointF(6, y)), tr.map(QPointF(18, y)))
            sg.setColorAt(0, QColor("#4A4F58" if hov else "#3A3E46")); sg.setColorAt(1, QColor("#1E2025"))
            p.setPen(QPen(QColor("#0B0C0E"), 1.2)); p.setBrush(sg); p.drawPath(sb)
            self.hits.append((name, sb)); self.anchors[name] = tr.map(QPointF(12, y + 7.5))

        # emblem (logo zone): a neutral chevron, not any brand's mark
        em = QPainterPath()
        em.moveTo(50, 104); em.lineTo(62, 116); em.lineTo(57, 116); em.lineTo(50, 109); em.lineTo(43, 116)
        em.lineTo(38, 116); em.closeSubpath()
        em2 = QTransform().translate(0, 9).map(em)
        if cl.alpha():
            halo = QRadialGradient(tr.map(QPointF(50, 114)), 22 * s / 2.2 * 2.2)
            hc = QColor(cl); hc.setAlphaF(cl.alphaF() * 0.35)
            halo.setColorAt(0, hc); halo.setColorAt(1, QColor(0, 0, 0, 0))
            p.setPen(Qt.NoPen); p.setBrush(halo); p.drawEllipse(tr.map(QPointF(50, 114)), 22 * s, 22 * s)
        p.setPen(Qt.NoPen); p.setBrush(cl if cl.alpha() else QColor("#2A2D33"))
        p.drawPath(tr.map(em)); p.drawPath(tr.map(em2))

        for name, pt in self.anchors.items():
            self._marker(p, pt, name, s)
        self._callouts(p, bb)

    def _callouts(self, p, bb: QRectF):
        """Labels for assigned buttons, G Hub style: a dot on the device, a line, the action."""
        if not self.marked:
            return
        f = QFont(self.font()); f.setPointSizeF(9); p.setFont(f)
        items = [(n, self.anchors[n]) for n in self.marked if n in self.anchors]
        items.sort(key=lambda it: it[1].y())
        right_x = bb.right() + 24
        left_x = bb.left() - 24
        used_r, used_l = [], []
        for name, pt in items:
            side_right = pt.x() >= bb.center().x() or name in ("BTN_MIDDLE", self.top_button())
            used = used_r if side_right else used_l
            y = pt.y()
            while any(abs(y - u) < 22 for u in used):
                y += 22
            used.append(y)
            x = right_x if side_right else left_x
            p.setPen(QPen(QColor(MUTED), 1))
            p.drawLine(pt, QPointF(x, y))
            text = self.marked[name]
            p.setPen(QColor(TEXT))
            if side_right:
                p.drawText(QRectF(x + 6, y - 10, 220, 20), Qt.AlignLeft | Qt.AlignVCenter, text)
            else:
                p.drawText(QRectF(x - 226, y - 10, 220, 20), Qt.AlignRight | Qt.AlignVCenter, text)

    # ------------------------------------------------------------------ keyboard
    def _keyboard(self, p, t):
        name = (self.dev.get("name") or "").upper()
        perkey = self.dev.get("perkey") or []
        tkl = "TKL" in name or "TENKEYLESS" in name or (perkey and "KEY_KP5" not in perkey)
        gk = self.dev.get("gkeys", 0) or 0
        iso = self.layout_name not in ("us", "")
        legends = LEGENDS_DE if self.layout_name.startswith("de") else LEGENDS_US
        keys = keyboard_layout(iso, not tkl, gk)
        x0 = min(k[1] for k in keys) - 0.6
        x1 = max(k[1] + k[3] for k in keys) + 0.6
        top = [n for n in TOP_KEYS if n in self.selectable]
        keys += [(n, x1 - 2.3 - 1.05 * (len(top) - i), -0.85, 1.0, 0.7) for i, n in enumerate(top)]
        y0, y1 = -1.1, 7.9
        tr, s = self._fit(x1 - x0, y1 - y0, margin=0.04)
        tr = QTransform().translate(-x0, -y0) * tr
        light = self.light_for("primary") if self.zone_lights else self.all_light
        case = tr.mapRect(QRectF(x0 + 0.1, y0 + 0.1, x1 - x0 - 0.2, 7.0 - y0 - 0.2))

        any_c = light.color(t, 0.5)
        self._floor(p, QPointF(case.center().x(), case.bottom()), case.width() * 0.6, case.height() * 0.18, any_c)
        self._shadow(p, QRectF(case.x(), case.bottom() - case.height() * 0.1, case.width(), case.height() * 0.25))
        cg = QLinearGradient(case.topLeft(), case.bottomLeft())
        cg.setColorAt(0, QColor("#3A3E46")); cg.setColorAt(0.06, QColor("#262930")); cg.setColorAt(1, QColor("#16181C"))
        p.setPen(QPen(QColor("#4A4F58"), 1.4)); p.setBrush(cg)
        p.drawRoundedRect(case, 0.35 * s, 0.35 * s)
        # media strip (decorative): three round buttons and a roller, top right
        for i in range(0 if top else 3):
            c = tr.map(QPointF(x1 - 4.6 + i * 0.9, y0 + 0.55))
            p.setPen(QPen(QColor("#4A4F58"), 1)); p.setBrush(QColor("#1E2025")); p.drawEllipse(c, 0.22 * s, 0.22 * s)
        roller = tr.mapRect(QRectF(x1 - 1.9, y0 + 0.3, 1.2, 0.5))
        rg = QLinearGradient(roller.topLeft(), roller.bottomLeft())
        rg.setColorAt(0, QColor("#5A606B")); rg.setColorAt(1, QColor("#202227"))
        p.setPen(Qt.NoPen); p.setBrush(rg); p.drawRoundedRect(roller, 0.2 * s, 0.2 * s)

        cx = (x0 + x1) / 2
        f = QFont(self.font()); f.setPixelSize(max(6, int(0.3 * s))); f.setBold(True)
        p.setFont(f)
        for kname, kx, ky, kw, kh in keys:
            rect = tr.mapRect(QRectF(kx + 0.06, ky + 0.06, kw - 0.12, kh - 0.12))
            path = QPainterPath()
            if kname == "ISO_ENTER":
                pts = [(13.5, 2.5), (15, 2.5), (15, 4.5), (13.75, 4.5), (13.75, 3.5), (13.5, 3.5)]
                inset = [(x + (0.06 if x in (13.5, 13.75) else -0.06), y + (0.06 if y == 2.5 else -0.06 if y == 4.5 else 0))
                         for x, y in pts]
                path.moveTo(tr.map(QPointF(*inset[0])))
                for q in inset[1:]:
                    path.lineTo(tr.map(QPointF(*q)))
                path.closeSubpath()
                rect = path.boundingRect()
            else:
                path.addRoundedRect(rect, 0.12 * s, 0.12 * s)
            ev_name = "KEY_ENTER" if kname == "ISO_ENTER" else kname
            pos = abs((kx + kw / 2) - cx) / max(1.0, (x1 - x0) / 2)       # for ripple
            c = self.key_colors.get(ev_name) or light.color(t, pos)
            # backlight bleeding around the cap
            if c.alpha():
                glow = QColor(c); glow.setAlphaF(c.alphaF() * 0.55)
                p.setPen(QPen(glow, max(1.5, 0.09 * s))); p.setBrush(Qt.NoBrush); p.drawPath(path)
            sel = ev_name in self.selection or ev_name in (self.selected, self._hover)
            kg = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            kg.setColorAt(0, QColor("#33363D" if not sel else "#3C4A5C")); kg.setColorAt(1, QColor("#1B1D21"))
            if ev_name in self.selection:         # white: the accent could be the key's own colour
                p.setPen(QPen(QColor("#FFFFFF"), 2))
            elif ev_name == self.selected:
                p.setPen(QPen(QColor(ACCENT), 2))
            else:
                p.setPen(QPen(QColor("#0B0C0E"), 1))
            p.setBrush(kg); p.drawPath(path)
            lg = legend(kname, legends)
            if lg and rect.width() > 10:
                lc = QColor(c) if c.alpha() else QColor(MUTED)
                if c.alpha():
                    lc.setAlphaF(max(0.35, c.alphaF()))
                    lc = lc.lighter(130)
                p.setPen(lc)
                fw = p.fontMetrics().horizontalAdvance(lg)
                if fw > rect.width() - 4:
                    small = QFont(f); small.setPixelSize(max(5, int(f.pixelSize() * (rect.width() - 4) / fw)))
                    p.setFont(small)
                p.drawText(rect.adjusted(2, 1, -2, -1), Qt.AlignCenter, lg)
                p.setFont(f)
            if ev_name in self.marked:
                d = QPointF(rect.right() - 0.18 * s, rect.top() + 0.18 * s)
                p.setPen(Qt.NoPen); p.setBrush(QColor(ACCENT)); p.drawEllipse(d, 0.09 * s, 0.09 * s)
            self.hits.append((ev_name, path))
            self.anchors[ev_name] = rect.center()

    # ------------------------------------------------------------------ headset
    def _headset(self, p, t):
        tr, s = self._fit(200, 180, margin=0.06)
        c = self.light_for("primary").color(t)
        bb = tr.mapRect(QRectF(10, 10, 180, 165))
        self._floor(p, QPointF(bb.center().x(), bb.bottom() - 4), bb.width() * 0.45, bb.height() * 0.08, c)
        # headband: outer steel, inner padding
        band = QPainterPath(); band.moveTo(38, 100); band.cubicTo(30, 20, 170, 20, 162, 100)
        p.setPen(QPen(QColor("#5A606B"), 5 * s, Qt.SolidLine, Qt.RoundCap)); p.setBrush(Qt.NoBrush)
        p.drawPath(tr.map(band))
        pad = QPainterPath(); pad.moveTo(52, 70); pad.cubicTo(55, 36, 145, 36, 148, 70)
        p.setPen(QPen(QColor("#2A2D33"), 11 * s, Qt.SolidLine, Qt.RoundCap)); p.drawPath(tr.map(pad))
        p.setPen(QPen(QColor(255, 255, 255, 25), 2 * s, Qt.SolidLine, Qt.RoundCap)); p.drawPath(tr.map(pad))
        # boom mic on the left cup
        mic = QPainterPath(); mic.moveTo(22, 140); mic.cubicTo(8, 176, 40, 178, 66, 172)
        p.setPen(QPen(QColor("#3A3E46"), 3 * s, Qt.SolidLine, Qt.RoundCap)); p.setBrush(Qt.NoBrush)
        p.drawPath(tr.map(mic))
        p.setPen(Qt.NoPen); p.setBrush(QColor("#2A2D33")); p.drawEllipse(tr.map(QPointF(68, 171.5)), 3.5 * s, 3.5 * s)
        for x in (38, 162):
            # yoke and slider
            p.setPen(QPen(QColor("#3A3E46"), 3 * s)); p.drawLine(tr.map(QPointF(x, 96)), tr.map(QPointF(x, 110)))
            cup = tr.mapRect(QRectF(x - 24, 104, 48, 64))
            cg = QLinearGradient(cup.topLeft(), cup.bottomRight())
            cg.setColorAt(0, QColor("#3A3E46")); cg.setColorAt(1, QColor("#16181C"))
            p.setPen(QPen(QColor("#4A4F58"), 1.4)); p.setBrush(cg); p.drawRoundedRect(cup, 20 * s, 20 * s)
            ring = cup.adjusted(6 * s, 6 * s, -6 * s, -6 * s)
            if c.alpha():
                for w, a in ((7, 0.15), (3.5, 0.4), (1.6, 1.0)):
                    rc = QColor(c); rc.setAlphaF(c.alphaF() * a)
                    p.setPen(QPen(rc, w * s / 2)); p.setBrush(Qt.NoBrush); p.drawRoundedRect(ring, 15 * s, 15 * s)
            else:
                p.setPen(QPen(QColor("#2A2D33"), 2)); p.setBrush(Qt.NoBrush); p.drawRoundedRect(ring, 15 * s, 15 * s)
            grill = ring.adjusted(5 * s, 5 * s, -5 * s, -5 * s)
            p.setPen(Qt.NoPen); p.setBrush(QColor("#111215")); p.drawRoundedRect(grill, 10 * s, 10 * s)
