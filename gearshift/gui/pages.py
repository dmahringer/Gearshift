"""Home, device (Lighting / Assignments / Sensitivity / Audio) and Profiles pages."""
from __future__ import annotations

import copy
import json
import re

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSlider,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from .theme import ACCENT, LINE, MUTED, PANEL_2, TEXT
from .art import DeviceArt
from ..config import bank_key, key_base
from ..paths import BUNDLED, WINDOWS
from ..hidpp.features import DpiCaps
from .widgets import (BatteryBadge, ColorField, DpiTrack, KeyCapture, KeyList, ModifierBar, Swatch, icon, pretty_key,
                      record_button)


def label(text, obj=None):
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    return l


def vbox(*widgets, margins=(0, 0, 0, 0), spacing=10):
    w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(*margins); l.setSpacing(spacing)
    for x in widgets:
        if x == "stretch":
            l.addStretch(1)
        elif isinstance(x, int):
            l.addSpacing(x)
        else:
            l.addWidget(x)
    return w


def hbox(*widgets, spacing=8):
    w = QWidget(); l = QHBoxLayout(w); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(spacing)
    for x in widgets:
        if x == "stretch":
            l.addStretch(1)
        else:
            l.addWidget(x)
    return w


# ====================================================================== home


class DeviceCard(QWidget):
    clicked = Signal(str)

    def __init__(self, dev: dict, lighting: dict):
        super().__init__()
        self.uid = dev["uid"]
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(480 if dev.get("kind") in ("keyboard", "numpad") else 280, 380)
        l = QVBoxLayout(self); l.setContentsMargins(10, 10, 10, 10)
        self.art = DeviceArt(dev.get("kind", "mouse"))
        self.art.set_device(dev)
        self.art.set_lighting(lighting)
        name = label(dev["name"].upper(), "h1"); name.setAlignment(Qt.AlignCenter)
        name.setStyleSheet("font-size:16px;")
        name.setWordWrap(True)
        self.batt = BatteryBadge(); self.batt.set_info(dev.get("battery"))
        l.addWidget(self.art, 1)
        l.addWidget(name)
        l.addWidget(hbox("stretch", self.batt, "stretch"))
        if dev.get("asleep"):
            off = label("SWITCHED OFF", "h2"); off.setAlignment(Qt.AlignCenter)
            l.addWidget(off)
        self._hover = False

    def enterEvent(self, _):
        self._hover = True; self.update()

    def leaveEvent(self, _):
        self._hover = False; self.update()

    def paintEvent(self, _):
        if self._hover:
            p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(LINE), 1)); p.setBrush(QColor(255, 255, 255, 8))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)

    def mouseReleaseEvent(self, _):
        self.clicked.emit(self.uid)


class HomePage(QWidget):
    open_device = Signal(str)

    def __init__(self, store):
        super().__init__()
        self.store = store
        l = QVBoxLayout(self); l.setContentsMargins(40, 30, 40, 30)
        self.row = QHBoxLayout(); self.row.setSpacing(16)
        holder = QWidget(); holder.setLayout(self.row)
        scroll = QScrollArea(); scroll.setWidget(holder); scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.empty = label("No Logitech devices found.\n\nPlug in a device or switch it on. If it's connected and "
                           "still missing, check that the udev rule is installed (see README).", "muted")
        self.empty.setAlignment(Qt.AlignCenter)
        l.addWidget(self.empty, 1)
        l.addWidget(scroll, 1)
        self.scroll = scroll
        store.status_changed.connect(self.rebuild)
        store.config_changed.connect(self.rebuild)
        store.offline_changed.connect(self._offline)
        self._sig = None
        self.rebuild()

    def rebuild(self):
        devs = self.store.status.get("devices", [])
        sig = [(d["uid"], d["name"], str(d.get("battery")), d.get("asleep"),
                json.dumps(self._lighting(d["uid"]), sort_keys=True)) for d in devs]
        if sig == self._sig:
            return
        self._sig = sig
        while self.row.count():
            it = self.row.takeAt(0)
            w = it.widget()
            if w:
                w.setParent(None)
                w.deleteLater()
        self.row.addStretch(1)
        for d in devs:
            c = DeviceCard(d, self._lighting(d["uid"]))
            c.clicked.connect(self.open_device)
            self.row.addWidget(c)
        self.row.addStretch(1)
        self.empty.setVisible(not devs)
        self.scroll.setVisible(bool(devs))

    def _offline(self, off):
        self.empty.setText("Waiting for the Gearshift service…" if off else
                           "No Logitech devices found.\n\nPlug in a device or switch it on. A wireless "
                           "keyboard or mouse that's asleep shows up as soon as you press a key or move it.")

    def _lighting(self, uid):
        prof = self.store.config["profiles"].get(self.store.profile, {})
        base = self.store.config["profiles"].get(self.store.config.get("default_profile"), {})
        s = prof.get("devices", {}).get(uid) or base.get("devices", {}).get(uid) or {}
        return s.get("lighting", {})


# ====================================================================== device page


class DevicePage(QWidget):
    back = Signal()

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.uid = None
        l = QHBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(0)
        rail = QWidget(); rail.setObjectName("rail"); rail.setFixedWidth(64)
        rl = QVBoxLayout(rail); rl.setContentsMargins(0, 8, 0, 8); rl.setSpacing(2)
        back = QPushButton(); back.setObjectName("railbtn"); back.setIcon(icon("back")); back.setIconSize(QSize(24, 24))
        back.setToolTip("Back to devices"); back.clicked.connect(self.back)
        rl.addWidget(back); rl.addSpacing(14)
        self.group = QButtonGroup(self)
        self.stack = QStackedWidget()
        self.views = {
            "light": LightingView(store), "assign": AssignView(store), "dpi": SensitivityView(store),
            "audio": AudioView(store),
        }
        self.buttons = {}
        for key, tip in (("light", "Lighting"), ("assign", "Assignments"), ("dpi", "Sensitivity"),
                         ("audio", "Audio")):
            b = QPushButton(); b.setObjectName("railbtn"); b.setCheckable(True)
            b.setIcon(icon(key)); b.setIconSize(QSize(26, 26)); b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self.show_view(k))
            self.group.addButton(b); rl.addWidget(b)
            self.buttons[key] = b
            self.stack.addWidget(self.views[key])
        rl.addStretch(1)
        reset = QPushButton(); reset.setObjectName("railbtn"); reset.setIcon(icon("reset"))
        reset.setIconSize(QSize(24, 24)); reset.setToolTip("Reset this device")
        reset.clicked.connect(self.reset_device)
        rl.addWidget(reset)
        l.addWidget(rail); l.addWidget(self.stack, 1)

    def reset_device(self):
        if not self.uid:
            return
        dev = self.store.device(self.uid) or {}
        profile = self.store.profile
        if QMessageBox.question(
                self, "Reset device?",
                f"Reset {dev.get('name', 'this device')} in the profile \u201c{profile}\u201d?\n\n"
                "Its DPI, report rate, lighting, audio and button assignments in this profile go back to "
                "the defaults, and the list of buttons you pressed is cleared.") != QMessageBox.Yes:
            return
        self.store.discard_pending()     # an unsaved edit must not bring the old settings back
        self.store.config["profiles"].get(profile, {}).get("devices", {}).pop(self.uid, None)
        self.store.call("reset_device", uid=self.uid, profile=profile)
        self.store.reload_config()
        self.store.refresh_status()
        self.open(self.uid)

    def open(self, uid):
        self.uid = uid
        dev = self.store.device(uid) or {}
        headset = dev.get("kind") == "headset"
        avail = {"light": bool(dev.get("zones") or dev.get("perkey")), "dpi": bool(dev.get("dpi")), "audio": bool(dev.get("audio")),
                 # a headset has nothing to assign unless it has G-keys
                 "assign": not headset or bool(dev.get("gkeys"))}
        for k, b in self.buttons.items():
            b.setVisible(avail[k])
        for v in self.views.values():
            v.load(uid)
        order = {"mouse": ("dpi", "assign", "light", "audio"),
                 "headset": ("audio", "light", "assign", "dpi")}.get(dev.get("kind"), ("light", "assign", "dpi", "audio"))
        first = next((k for k in order if avail[k]), None)
        if first:
            self.show_view(first)
        else:                         # nothing we can change on this device
            self.stack.setCurrentWidget(self.views["audio"])

    def show_view(self, key):
        self.buttons[key].setChecked(True)
        self.stack.setCurrentWidget(self.views[key])


class SidePanel(QWidget):
    def __init__(self, title):
        super().__init__()
        self.setObjectName("panel"); self.setFixedWidth(370)
        self.lay = QVBoxLayout(self); self.lay.setContentsMargins(22, 22, 22, 22); self.lay.setSpacing(12)
        self.lay.addWidget(label(title, "h1"))


# ---------------------------------------------------------------------- lighting

EFFECT_LABELS = {"onboard": "Device default (its own lighting)", "fixed": "Fixed", "breathing": "Breathing", "cycle": "Color cycle",
                 "pulse": "Pulse", "ripple": "Ripple", "off": "Off"}
SWATCHES = ["#FFFFFF", "#FF2A2A", "#FF8A00", "#FFD400", "#3DFF6E", "#00B4FF", "#3D5AFE", "#B14DFF", "#FF3DAE"]


NUMPAD = [f"KEY_KP{i}" for i in range(10)] + ["KEY_NUMLOCK", "KEY_KPSLASH", "KEY_KPASTERISK", "KEY_KPMINUS",
                                              "KEY_KPPLUS", "KEY_KPENTER", "KEY_KPDOT"]
KEY_GROUPS = [
    ("WASD", ["KEY_W", "KEY_A", "KEY_S", "KEY_D"]),
    ("ARROWS", ["KEY_UP", "KEY_LEFT", "KEY_DOWN", "KEY_RIGHT"]),
    ("LETTERS", [f"KEY_{chr(c)}" for c in range(ord("A"), ord("Z") + 1)]),
    ("NUMBERS", [f"KEY_{i}" for i in range(10)]),
    ("F-KEYS", [f"KEY_F{i}" for i in range(1, 13)]),
    ("NUMPAD", NUMPAD),
    ("G-KEYS", [f"G{i}" for i in range(1, 6)]),
]


class LightingView(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.uid = None
        self.zone_key = "all"
        self._loading = False
        l = QHBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(0)
        p = SidePanel("LIGHTING")
        self.zones = QComboBox(); self.effect = QComboBox()
        self.base_box = vbox(label("ZONE", "h2"), self.zones, label("EFFECT", "h2"), self.effect, spacing=12)
        p.lay.addWidget(self.base_box)
        self.keys_label = label("", "muted"); self.keys_label.setWordWrap(True)
        self.keys_box = vbox(label("SELECTED KEYS", "h2"), self.keys_label, spacing=8)
        p.lay.addWidget(self.keys_box)
        self.color_box = vbox(label("COLOR", "h2"), spacing=8)
        self.field = ColorField(); self.color_box.layout().addWidget(self.field)
        self.hex = QLineEdit(); self.hex.setMaxLength(7); self.hex.setFixedWidth(110)
        sw = QWidget(); swl = QHBoxLayout(sw); swl.setContentsMargins(0, 0, 0, 0); swl.setSpacing(4)
        for c in SWATCHES:
            s = Swatch(c); s.clicked.connect(self._swatch); swl.addWidget(s)
        swl.addStretch(1)
        self.color_box.layout().addWidget(hbox(label("HEX", "muted"), self.hex, "stretch"))
        self.color_box.layout().addWidget(sw)
        p.lay.addWidget(self.color_box)
        self.speed = QSlider(Qt.Horizontal); self.speed.setRange(1000, 20000); self.speed.setInvertedAppearance(True)
        self.bright = QSlider(Qt.Horizontal); self.bright.setRange(1, 100)
        self.speed_box = vbox(label("SPEED", "h2"), self.speed, spacing=6)
        self.bright_box = vbox(label("BRIGHTNESS", "h2"), self.bright, spacing=6)
        p.lay.addWidget(self.speed_box); p.lay.addWidget(self.bright_box)
        self.unpaint = QPushButton("REMOVE KEY COLOR"); self.unpaint.clicked.connect(self._unpaint)
        done = QPushButton("DONE"); done.clicked.connect(lambda: self.art.select_keys(()))
        self.keys_actions = hbox(self.unpaint, done, "stretch")
        p.lay.addWidget(self.keys_actions)
        p.lay.addStretch(1)
        self.art = DeviceArt()
        self.art.selection_changed.connect(self._show)
        self.group_btns = []
        for name, keys in [("ALL", None)] + KEY_GROUPS:
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, k=keys: self.art.select_keys(self.art.selectable if k is None else k))
            self.group_btns.append((b, keys))
        self.hint = label("", "muted"); self.hint.setAlignment(Qt.AlignCenter); self.hint.setWordWrap(True)
        self.keys_bar = vbox(hbox("stretch", *(b for b, _ in self.group_btns), "stretch", spacing=4), self.hint,
                             margins=(20, 20, 20, 0))
        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(0)
        rl.addWidget(self.keys_bar); rl.addWidget(self.art, 1)
        l.addWidget(p); l.addWidget(right, 1)
        self.zones.currentIndexChanged.connect(self._zone)
        self.effect.currentIndexChanged.connect(self._changed)
        self.field.picked.connect(self._picked)
        self.hex.editingFinished.connect(self._hex)
        self.speed.valueChanged.connect(self._changed)
        self.bright.valueChanged.connect(self._changed)

    def load(self, uid):
        self.uid = uid
        dev = self.store.device(uid) or {}
        self.art.set_device(dev)
        self._loading = True
        self.zones.clear()
        self.zones.addItem("All zones", "all")
        for z in dev.get("zones", []):
            self.zones.addItem(z["location"].title(), str(z["index"]))
        effects = []
        for z in dev.get("zones", []):
            for e in z["effects"]:
                if e in EFFECT_LABELS and e not in effects:
                    effects.append(e)
        self.effect.clear()
        self.effect.addItem(EFFECT_LABELS["onboard"], "onboard")
        for e in ["fixed", "breathing", "cycle", "pulse", "ripple", "off"]:
            if e in effects or (not effects and e in ("fixed", "off")):
                self.effect.addItem(EFFECT_LABELS[e], e)
        self._loading = False
        light = self.store.settings(uid)["lighting"]
        own = [k for k in light if k not in ("all", "keys")]
        self.zone_key = "all" if "all" in light or not own else own[0]
        self.zones.blockSignals(True)
        self.zones.setCurrentIndex(max(0, self.zones.findData(self.zone_key)))
        self.zones.blockSignals(False)
        perkey = dev.get("perkey") or []
        self.keys_bar.setVisible(bool(perkey))
        for b, keys in self.group_btns:
            b.setVisible(keys is None or any(k in perkey for k in keys))
        self.art.set_selectable(perkey)          # drops the old selection, which calls _show()

    def _spec(self, create=False):
        light = self.store.settings(self.uid)["lighting"]
        if self.zone_key not in light:
            if not create:
                return light.get("all") or {"effect": "onboard", "color": ACCENT, "period": 3000, "brightness": 100}
            light[self.zone_key] = copy.deepcopy(light.get("all") or {"effect": "onboard", "color": ACCENT,
                                                                      "period": 3000, "brightness": 100})
        return light[self.zone_key]

    def _show(self):
        if not self.uid:
            return
        s = self._spec()
        keys = self._selected()
        color = next((c for k in keys if (c := self._painted().get(k))), s.get("color", ACCENT))
        self._loading = True
        i = self.effect.findData(s.get("effect", "fixed")); self.effect.setCurrentIndex(max(0, i))
        self.field.set_color(QColor(color))
        self.hex.setText(color.upper())
        self.speed.setValue(int(s.get("period", 3000)))
        self.bright.setValue(int(s.get("brightness", 100)))
        self._loading = False
        self._visibility()
        self._glow()

    def _glow(self):
        self.art.set_lighting(self.store.settings(self.uid)["lighting"])

    def _selected(self) -> list[str]:
        """Selected keys, in the order the device lists them."""
        return [k for k in (self.store.device(self.uid) or {}).get("perkey", []) if k in self.art.selection]

    def _primary(self) -> int:
        zones = (self.store.device(self.uid) or {}).get("zones", [])
        return next((z["index"] for z in zones if z["location"] == "primary"), 0)

    def _painted(self) -> dict:
        """Key colours that show right now."""
        light = self.store.settings(self.uid)["lighting"]
        return (light.get("keys") or {}) if key_base(light, self._primary()) else {}

    def _visibility(self):
        e = self.effect.currentData()
        keys = self._selected()
        self.base_box.setVisible(not keys)
        self.keys_box.setVisible(bool(keys)); self.keys_actions.setVisible(bool(keys))
        names = [pretty_key(k) for k in keys]
        self.keys_label.setText(", ".join(names) if len(names) <= 8 else f"{len(names)} keys")
        self.unpaint.setEnabled(any(k in self._painted() for k in keys))
        light = self.store.settings(self.uid)["lighting"]
        if keys:
            self.hint.setText("Pick a color for these keys")
        elif light.get("keys") and not self._painted():
            self.hint.setText("Your key colors are kept, but they only show with the effect Fixed or Off")
        else:
            self.hint.setText("Click keys to give them their own color. Ctrl+click or drag to select several.")
        if keys:
            self.color_box.setVisible(True); self.speed_box.setVisible(False); self.bright_box.setVisible(False)
            return
        self.color_box.setVisible(e in ("fixed", "breathing", "pulse", "ripple"))
        self.speed_box.setVisible(e in ("breathing", "cycle", "ripple"))
        self.bright_box.setVisible(e in ("breathing", "cycle"))

    def _zone(self):
        if self._loading:
            return
        self.zone_key = self.zones.currentData() or "all"
        self._show()

    def _swatch(self, c):
        self.field.set_color(c); self._picked(c)

    def _picked(self, c: QColor):
        self.hex.setText(c.name().upper()); self._changed()

    def _hex(self):
        if not self.hex.isModified():            # only left the field: nothing was typed
            return
        c = QColor(self.hex.text())
        if c.isValid():
            self.field.set_color(c); self._changed()

    def _changed(self):
        if self._loading or not self.uid:
            return
        if self.art.selection:
            self._paint()
            return
        s = self._spec(create=True)
        s.update(effect=self.effect.currentData() or "fixed", color=self.hex.text().upper() or ACCENT,
                 period=self.speed.value(), brightness=self.bright.value())
        light = self.store.settings(self.uid)["lighting"]
        if self.zone_key == "all":   # 'all' overrides per-zone settings
            for k in [k for k in light if k not in ("all", "keys")]:
                del light[k]
        if s["effect"] == "onboard":   # nothing to control: forget it so the device keeps its own
            light.pop(self.zone_key, None)
        self._apply()

    def _paint(self):
        """Give the selected keys the picked colour. That needs a still base: an animation turns
        into its fixed colour; a base without one of its own (device default, cycle) goes dark."""
        light = self.store.settings(self.uid)["lighting"]
        if not key_base(light, self._primary()):
            zone = str(self._primary())
            spec = light.get(zone) or light.get("all") or {}
            still = "fixed" if spec.get("effect") in ("breathing", "pulse", "ripple") else "off"
            light[zone if zone in light else "all"] = {"color": ACCENT, "period": 3000, "brightness": 100,
                                                       **spec, "effect": still}
            self._loading = True
            self.effect.setCurrentIndex(max(0, self.effect.findData(self._spec()["effect"])))
            self._loading = False
        light.setdefault("keys", {}).update(dict.fromkeys(self._selected(), self.hex.text().upper()))
        self._apply()

    def _unpaint(self):
        light = self.store.settings(self.uid)["lighting"]
        for k in self._selected():
            light.get("keys", {}).pop(k, None)
        if not light.get("keys"):
            light.pop("keys", None)
        self._show()
        self._apply()

    def _apply(self):
        self._visibility()
        self._glow()
        self.store.call("preview_lighting", uid=self.uid, lighting=self.store.settings(self.uid)["lighting"])
        self.store.commit()


# ---------------------------------------------------------------------- assignments

COMMANDS = [
    ("Copy", ["KEY_LEFTCTRL", "KEY_C"]), ("Paste", ["KEY_LEFTCTRL", "KEY_V"]), ("Cut", ["KEY_LEFTCTRL", "KEY_X"]),
    ("Undo", ["KEY_LEFTCTRL", "KEY_Z"]), ("Redo", ["KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_Z"]),
    ("Select all", ["KEY_LEFTCTRL", "KEY_A"]), ("Save", ["KEY_LEFTCTRL", "KEY_S"]),
    ("Find", ["KEY_LEFTCTRL", "KEY_F"]), ("New tab", ["KEY_LEFTCTRL", "KEY_T"]),
    ("Close tab", ["KEY_LEFTCTRL", "KEY_W"]), ("Reopen tab", ["KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_T"]),
    ("Next tab", ["KEY_LEFTCTRL", "KEY_TAB"]), ("Browser back", ["KEY_BACK"]), ("Browser forward", ["KEY_FORWARD"]),
    ("Escape", ["KEY_ESC"]), ("Enter", ["KEY_ENTER"]), ("Delete", ["KEY_DELETE"]),
    ("Screenshot (Print)", ["KEY_SYSRQ"]), ("Push-to-talk (F13)", ["KEY_F13"]),
]
SYSTEM = [
    ("Left click", {"type": "mouse", "button": "BTN_LEFT"}),
    ("Right click", {"type": "mouse", "button": "BTN_RIGHT"}),
    ("Middle click", {"type": "mouse", "button": "BTN_MIDDLE"}),
    ("Back", {"type": "mouse", "button": "BTN_SIDE"}),
    ("Forward", {"type": "mouse", "button": "BTN_EXTRA"}),
    ("DPI up", {"type": "dpi_up"}), ("DPI down", {"type": "dpi_down"}),
    ("DPI cycle", {"type": "dpi_cycle"}), ("DPI shift (sniper)", {"type": "dpi_shift"}),
    ("G-Shift", {"type": "gshift"}), ("Cycle profile", {"type": "profile_cycle"}),
    ("Play / Pause", {"type": "media", "key": "KEY_PLAYPAUSE"}),
    ("Next track", {"type": "media", "key": "KEY_NEXTSONG"}),
    ("Previous track", {"type": "media", "key": "KEY_PREVIOUSSONG"}),
    ("Volume up", {"type": "media", "key": "KEY_VOLUMEUP"}),
    ("Volume down", {"type": "media", "key": "KEY_VOLUMEDOWN"}),
    ("Mute", {"type": "media", "key": "KEY_MUTE"}),
    ("Disable", {"type": "disabled"}),
]
BUTTON_LABELS = {"BTN_LEFT": "Left click", "BTN_RIGHT": "Right click", "BTN_MIDDLE": "Wheel click",
                 "BTN_SIDE": "Back", "BTN_EXTRA": "Forward", "MR": "MR"}
MOUSE_BASE = ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE"]
SIDE_BUTTONS = ["BTN_SIDE", "BTN_EXTRA"]
# Mice whose extra buttons we know: (part of the device name, [(evdev name, label), ...]).
# Input nodes declare 16 buttons whatever the mouse has, so these can't come from evdev.
MODEL_BUTTONS = [
    # G502 LIGHTSPEED / HERO in host mode: HID buttons 6-11 (checked on hardware)
    ("G502", [("BTN_SIDE", "G4 · Back"), ("BTN_EXTRA", "G5 · Forward"), ("BTN_FORWARD", "G6 · Sniper"),
              ("BTN_BACK", "G7"), ("BTN_TASK", "G8"), ("BTN_0x118", "G9"),
              ("BTN_0x119", "G10 · Wheel left"), ("BTN_0x11a", "G11 · Wheel right")]),
]


def model_buttons(dev: dict) -> list[tuple[str, str]]:
    name = (dev.get("name") or "").upper()
    return next((btns for key, btns in MODEL_BUTTONS if key in name), [])


def button_label(dev: dict, name: str) -> str:
    return dict(model_buttons(dev)).get(name) or BUTTON_LABELS.get(name) or pretty_key(name)
POINTER_KEYS = {"BTN_LEFT", "BTN_RIGHT"}   # used to click the UI itself: never auto-selected


def _code(name: str) -> int:
    try:
        from ..remap import code_of
        return code_of(name)
    except Exception:
        return 0xFFFF


def button_list(dev: dict, assigned: set[str]) -> list[str]:
    """Only buttons that really exist: left, right and wheel click on a mouse, back and
    forward if the mouse says it has them, G-keys on a keyboard, plus anything that has been pressed (seen) or already has an assignment."""
    caps = [n for n in dev.get("button_names", []) if isinstance(n, str)]
    seen = [n for n in dev.get("seen_buttons", []) if isinstance(n, str)]
    gkeys = [f"G{i + 1}" for i in range(dev.get("gkeys", 0) or 0)]
    names: list[str] = []
    if dev.get("kind") not in ("keyboard", "numpad", "headset"):
        side = dev.get("side_buttons", SIDE_BUTTONS)
        names += [n for n in MOUSE_BASE + SIDE_BUTTONS
                  if (n in caps or not caps) and (n in MOUSE_BASE or n in side)]
        names += [n for n, _ in model_buttons(dev) if n not in names]
    names += gkeys
    if gkeys and dev.get("mr_key"):
        names.append("MR")
    # buttons only the mouse's button spy reports (G502 G7/G8, sniper ...): always listed
    names += [n for n in dev.get("spy_buttons", []) if isinstance(n, str) and n not in names]
    extra = [n for n in dict.fromkeys(seen + sorted(assigned))
             if n not in names and (n.startswith(("BTN_", "KEY_", "CID_", "SPY_")) or n in gkeys)]
    names += sorted(extra, key=lambda n: (not n.startswith("BTN_"), _code(n)))
    return names


def describe(action: dict | None, macros: dict) -> str:
    if not action or action.get("type", "default") == "default":
        return "Default"
    t = action["type"]
    if t == "key":
        for name, keys in COMMANDS:
            if keys == action.get("keys"):
                return name
        return " + ".join(pretty_key(k) for k in action.get("keys", []))
    if t == "macro":
        return f"Macro: {action.get('macro')}"
    if t == "command":
        return f"Run: {action.get('cmd', '')[:24]}"
    for name, a in SYSTEM:
        if a == action:
            return name
    return t


class ButtonRow(QPushButton):
    def __init__(self, name, label=None):
        super().__init__()
        self.name = name
        self.label = label
        self.setObjectName("flat"); self.setCheckable(True)
        self.setMinimumWidth(250)

    def set_text(self, assigned):
        btn = self.label or BUTTON_LABELS.get(self.name) or pretty_key(self.name)
        self.setText(f"{btn}\n{assigned}")


class AssignView(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.uid = None
        self.button = None
        self.shift = False
        l = QHBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(0)
        p = SidePanel("ASSIGNMENTS")
        tabs = QWidget(); tl = QHBoxLayout(tabs); tl.setContentsMargins(0, 0, 0, 0); tl.setSpacing(12)
        self.tabgroup = QButtonGroup(self)
        self.pages = QStackedWidget()
        for i, name in enumerate(("COMMANDS", "KEYS", "ACTIONS", "MACROS", "SYSTEM")):
            b = QPushButton(name); b.setObjectName("tab"); b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=i: self.pages.setCurrentIndex(k))
            self.tabgroup.addButton(b, i); tl.addWidget(b)
        tl.addStretch(1)
        self.tabgroup.button(0).setChecked(True)
        p.lay.addWidget(tabs)
        # commands
        self.cmd_list = QListWidget()
        for name, keys in COMMANDS:
            it = QListWidgetItem(name); it.setData(Qt.UserRole, {"type": "key", "keys": keys}); self.cmd_list.addItem(it)
        self.cmd_list.itemClicked.connect(lambda it: self.assign(it.data(Qt.UserRole)))
        self.pages.addWidget(self.cmd_list)
        # keys
        # recorded keys wait for ASSIGN, so a wrong press never changes the button
        self.cap = KeyCapture(); self.cap.captured.connect(self._key_captured)
        self.cap.use_service(store.call)
        self.cap.stop_after_combo = True         # one combination per ASSIGN
        self.cap_rec = record_button(self.cap)
        self.cap_assign = QPushButton("ASSIGN"); self.cap_assign.setObjectName("primary")
        self.cap_assign.setEnabled(False); self.cap_assign.clicked.connect(self._assign_captured)
        cap_clear = QPushButton("CLEAR"); cap_clear.clicked.connect(self._clear_captured)
        self.cap_mods = ModifierBar(self.cap)
        self.key_list = KeyList()
        self.key_list.picked.connect(self.cap.set_key)
        self.key_list.activated.connect(self._assign_captured)
        self.cap.recording_changed.connect(lambda on: on and self.key_list.clear_choice())
        self.pages.addWidget(vbox(label("Press ● RECORD and a key or combination, or pick a key from the list, then "
                                        "ASSIGN. Switch on modifiers to add them, also for shortcuts the desktop "
                                        "would catch (Super+L). Keys are named as on a US keyboard.", "muted"),
                                  hbox(self.cap_rec, self.cap), self.cap_mods,
                                  hbox(cap_clear, "stretch", self.cap_assign), self.key_list))
        self.pages.widget(1).findChild(QLabel).setWordWrap(True)
        # actions (run a command / app)
        self.cmd_edit = QLineEdit(); self.cmd_edit.setPlaceholderText("e.g. obs, spotify, hyprctl dispatch ...")
        run = QPushButton("ASSIGN COMMAND"); run.setObjectName("primary")
        run.clicked.connect(lambda: self.cmd_edit.text().strip() and
                            self.assign({"type": "command", "cmd": self.cmd_edit.text().strip()}))
        self.pages.addWidget(vbox(label("Launch an app or run a shell command when pressed.", "muted"),
                                  self.cmd_edit, run, "stretch"))
        # macros
        self.macro_list = QListWidget()
        self.macro_list.itemClicked.connect(lambda it: self.assign({"type": "macro", "macro": it.text()}))
        self.macro_list.itemDoubleClicked.connect(lambda it: self.edit_macro())
        new = QPushButton("+  CREATE NEW MACRO"); new.clicked.connect(self.new_macro)
        edit = QPushButton("EDIT"); edit.clicked.connect(self.edit_macro)
        self.pages.addWidget(vbox(new, self.macro_list, edit))
        # system
        self.sys_list = QListWidget()
        for name, a in SYSTEM:
            it = QListWidgetItem(name); it.setData(Qt.UserRole, a); self.sys_list.addItem(it)
        self.sys_list.itemClicked.connect(lambda it: self.assign(it.data(Qt.UserRole)))
        self.pages.addWidget(self.sys_list)
        p.lay.addWidget(self.pages, 1)
        reset = QPushButton("RESTORE DEFAULT"); reset.clicked.connect(lambda: self.assign({"type": "default"}))
        p.lay.addWidget(reset)

        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(30, 20, 30, 20)
        self.mode = QButtonGroup(self)
        bd = QPushButton("DEFAULT"); bs = QPushButton("G-SHIFT")
        for i, b in enumerate((bd, bs)):
            b.setCheckable(True); self.mode.addButton(b, i)
        bd.setChecked(True)
        self.mode.idClicked.connect(self._mode)
        # M1..M3 on keyboards with M-keys: each bank has its own G-key assignments
        self.mbank = 1
        self.bankgroup = QButtonGroup(self)
        self.bank_btns = []
        for i in range(1, 4):
            b = QPushButton(f"M{i}"); b.setCheckable(True); b.setToolTip(f"G-key assignments for M{i}")
            self.bankgroup.addButton(b, i); self.bank_btns.append(b)
        self.bankgroup.idClicked.connect(self._bank)
        self.warn = label("", "muted"); self.warn.setWordWrap(True)
        self.hint = label("", "muted"); self.hint.setAlignment(Qt.AlignCenter)
        gap = QWidget(); gap.setFixedWidth(24)
        rl.addWidget(hbox("stretch", bd, bs, gap, *self.bank_btns, "stretch", spacing=0))
        rl.addWidget(self.hint)
        rl.addWidget(self.warn)
        body = QHBoxLayout()
        self.art = DeviceArt(interactive=True)
        self.art.clicked.connect(self._art_clicked)
        self.rows_box = QVBoxLayout(); self.rows_box.setSpacing(2)
        rows = QWidget(); rows.setLayout(self.rows_box)
        rs = QScrollArea(); rs.setWidget(rows); rs.setWidgetResizable(True); rs.setFixedWidth(280)
        body.addWidget(self.art, 1); body.addWidget(rs)
        self.rows_scroll = rs
        rl.addLayout(body, 1)
        l.addWidget(p); l.addWidget(right, 1)
        self.rowgroup = QButtonGroup(self)
        store.config_changed.connect(self._refresh_macros)
        # press-a-button-to-select: poll the daemon while this page is visible
        from PySide6.QtCore import QTimer
        self._poll = QTimer(self, interval=150)
        self._poll.timeout.connect(self._poll_press)
        self._seq = None
        self.names = []

    def showEvent(self, ev):
        super().showEvent(ev)
        self._seq = None
        self._poll.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self._poll.stop()

    def _poll_press(self):
        if not self.uid:
            return
        r = self.store.call("poll_button")
        if not isinstance(r, dict) or "seq" not in r:
            return
        if self._seq is None:                # first poll: ignore presses from before
            self._seq = r["seq"]
            return
        if r["seq"] == self._seq:
            return
        self._seq = r["seq"]
        name = r.get("name")
        if r.get("uid") != self.uid or not name or name in POINTER_KEYS:
            return
        from PySide6.QtWidgets import QApplication
        if name.startswith("KEY_") and isinstance(QApplication.focusWidget(), QLineEdit):
            return                           # typing into a text field, not picking a key
        if name not in self.names:
            self.load(self.uid, keep=name)
        self.select(name)

    def load(self, uid, keep=None):
        self.uid = uid
        dev = self.store.device(uid) or {}
        self.art.set_device(dev)
        self.art.set_lighting(self.store.settings(uid).get("lighting", {}) if uid else {})
        self.rows_scroll.setFixedWidth(210 if dev.get("kind") in ("keyboard", "numpad") else 280)
        while self.rows_box.count():
            it = self.rows_box.takeAt(0)
            w = it.widget()
            if w:
                w.setParent(None)
                w.deleteLater()
        for b in self.rowgroup.buttons():
            self.rowgroup.removeButton(b)
        s = self.store.settings(uid) if uid else {}
        assigned = set(s.get("assignments", {})) | set(s.get("assignments_shift", {}))
        if keep:
            dev = dict(dev, seen_buttons=list(dev.get("seen_buttons", [])) + [keep])
        names = button_list(dev, assigned)
        self.names = names
        self.art.set_buttons(names)
        nbanks = min(dev.get("mkeys", 0) or 0, len(self.bank_btns)) if dev.get("gkeys") else 0
        if self.uid != getattr(self, "_bank_uid", None):     # a new device: start on its active bank
            self._bank_uid = self.uid
            self.mbank = dev.get("mbank", 1) if nbanks else 1
        self.mbank = min(self.mbank, max(nbanks, 1))
        for i, b in enumerate(self.bank_btns, 1):
            b.setVisible(nbanks > 1 and i <= nbanks)
            b.setChecked(i == self.mbank)
        kb = dev.get("kind") in ("keyboard", "numpad")
        self.hint.setText("Press a G-key or any key on the keyboard to select it" if kb else
                          "Press a button on your mouse to select it — new buttons are added automatically")
        for n in names:
            r = ButtonRow(n, button_label(dev, n)); r.clicked.connect(lambda _=False, n=n: self.select(n))
            self.rowgroup.addButton(r); self.rows_box.addWidget(r)
        self.rows_box.addStretch(1)
        self.warn.setText("" if self.store.status.get("remap", True) else
                          "Button remapping is not available here." if BUNDLED else
                          "Button remapping is off: the daemon has no access to /dev/uinput (see README).")
        self._refresh_rows()
        self._refresh_macros()
        if keep:
            self.select(keep)
        elif names:
            self.select(names[min(3, len(names) - 1)])

    def _table(self):
        s = self.store.settings(self.uid)
        return s["assignments_shift" if self.shift else "assignments"]

    def _mode(self, i):
        self.shift = i == 1
        self._refresh_rows()

    def _bank(self, i):
        self.mbank = i
        self._refresh_rows()

    def _key(self, name):
        """Where a row's assignment is stored: G-keys per M-bank ("M2/G1"), the rest as is."""
        return bank_key(self.mbank, name) if name and re.fullmatch(r"G\d+", name) else name

    def _refresh_rows(self):
        if not self.uid:
            return
        t = self._table()
        macros = self.store.config.get("macros", {})
        for r in self.rowgroup.buttons():
            r.set_text(describe(t.get(self._key(r.name)), macros))
        self.art.marked = {r.name: describe(t[self._key(r.name)], macros) for r in self.rowgroup.buttons()
                           if t.get(self._key(r.name), {}).get("type", "default") != "default"}
        self.art.update()

    def _key_captured(self, keys):
        self.cap_assign.setEnabled(bool(keys))

    def _assign_captured(self):
        keys = self.cap.keys()
        if keys:
            self.assign({"type": "key", "keys": keys})
        self._clear_captured()

    def _clear_captured(self):
        self.cap_mods.clear()
        self.cap.reset()
        self.key_list.clear_choice()
        self.cap_assign.setEnabled(False)

    def _refresh_macros(self):
        # keep the selection: refreshing after every edit used to drop it, so EDIT did nothing
        names = list(self.store.config.get("macros", {}))
        if names == [self.macro_list.item(i).text() for i in range(self.macro_list.count())]:
            # nothing to change: rebuilding on every save (a click assigns the macro and saves)
            # destroyed the item between the two clicks of a double-click, so it never opened
            return
        cur = self.macro_list.currentItem()
        keep = cur.text() if cur else None
        self.macro_list.clear()
        for name in names:
            self.macro_list.addItem(name)
            if name == keep:
                self.macro_list.setCurrentRow(self.macro_list.count() - 1)

    def select(self, name):
        self.button = name
        for r in self.rowgroup.buttons():
            r.setChecked(r.name == name)
        self.art.selected = name; self.art.update()

    def _art_clicked(self, name):
        if name in POINTER_KEYS and name == self.button:
            return
        if name not in self.names:
            self.load(self.uid, keep=name)
        self.select(name)

    def assign(self, action):
        if not self.uid or not self.button:
            return
        t = self._table()
        if action.get("type") == "default":
            t.pop(self._key(self.button), None)
        else:
            if self.button == "BTN_LEFT" and action.get("type") not in ("mouse",) and not self.shift:
                if QMessageBox.question(self, "Remap left click?",
                                        "You're about to change your left mouse button. Continue?") != QMessageBox.Yes:
                    return
            t[self._key(self.button)] = copy.deepcopy(action)
        self._refresh_rows()
        self.store.commit()

    def new_macro(self):
        dlg = MacroEditor(self, "", {"mode": "once", "steps": []})
        if dlg.exec() and dlg.name:
            self.store.config.setdefault("macros", {})[dlg.name] = dlg.macro
            self.store.commit()
            self.assign({"type": "macro", "macro": dlg.name})
            self._select_macro(dlg.name)

    def edit_macro(self):
        macros = self.store.config.get("macros", {})
        it = self.macro_list.currentItem()
        old = it.text() if it else None
        if old not in macros and self.uid and self.button:     # else: the selected button's macro
            a = self._table().get(self._key(self.button)) or {}
            old = a.get("macro") if a.get("type") == "macro" else None
        if old not in macros:
            QMessageBox.information(self, "Edit macro", "Pick a macro in the list first.")
            return
        dlg = MacroEditor(self, old, copy.deepcopy(macros[old]))
        if dlg.exec():
            if dlg.deleted:
                macros.pop(old, None)
            elif dlg.name:
                macros.pop(old, None); macros[dlg.name] = dlg.macro
                if dlg.name != old:
                    self._rename_macro(old, dlg.name)
            self.store.commit()
            self._select_macro(None if dlg.deleted else dlg.name)

    def _rename_macro(self, old, new):
        """Buttons that ran the macro keep running it under its new name, in every profile."""
        for prof in self.store.config.get("profiles", {}).values():
            for dev in prof.get("devices", {}).values():
                for layer in ("assignments", "assignments_shift"):
                    for a in (dev.get(layer) or {}).values():
                        if a.get("type") == "macro" and a.get("macro") == old:
                            a["macro"] = new
        self._refresh_rows()

    def _select_macro(self, name):
        for i in range(self.macro_list.count()):
            if self.macro_list.item(i).text() == name:
                self.macro_list.setCurrentRow(i)
                return


class MacroEditor(QDialog):
    MODES = [("once", "No repeat"), ("while_held", "Repeat while holding"), ("toggle", "Toggle")]

    def __init__(self, parent, name, macro):
        super().__init__(parent)
        self.setWindowTitle("Macro"); self.resize(460, 560)
        self.macro, self.name, self.deleted = macro, name, False
        l = QVBoxLayout(self); l.setSpacing(10)
        self.name_edit = QLineEdit(name); self.name_edit.setPlaceholderText("Macro name")
        self.mode = QComboBox()
        for k, v in self.MODES:
            self.mode.addItem(v, k)
        self.mode.setCurrentIndex(max(0, self.mode.findData(macro.get("mode", "once"))))
        self.steps = QListWidget()
        self.rec = KeyRecorder(); self.rec.step.connect(self._add)
        store = getattr(parent, "store", None)
        if store is not None:
            self.rec.use_service(store.call)
        self.delay = QSpinBox(); self.delay.setRange(0, 10000); self.delay.setValue(50); self.delay.setSuffix(" ms")
        add_delay = QPushButton("+ DELAY"); add_delay.clicked.connect(lambda: self._add({"delay": self.delay.value()}))
        self.auto_delay = QCheckBox("Record delays"); self.auto_delay.setChecked(True)
        self.rec.record_delays = True
        self.auto_delay.toggled.connect(lambda v: setattr(self.rec, "record_delays", v))
        rm = QPushButton("REMOVE STEP"); rm.clicked.connect(lambda: self.steps.takeItem(self.steps.currentRow()))
        clear = QPushButton("CLEAR"); clear.clicked.connect(self.steps.clear)
        save = QPushButton("SAVE"); save.setObjectName("primary"); save.clicked.connect(self._save)
        delete = QPushButton("DELETE MACRO"); delete.clicked.connect(self._delete); delete.setVisible(bool(name))
        l.addWidget(label("MACRO", "h1"))
        l.addWidget(self.name_edit)
        l.addWidget(label("REPEAT", "h2")); l.addWidget(self.mode)
        self.rec_mods = ModifierBar(self.rec)
        self.rec_btn = record_button(self.rec)
        l.addWidget(label("RECORD", "h2")); l.addWidget(hbox(self.rec_btn, self.rec)); l.addWidget(self.rec_mods)
        l.addWidget(self.auto_delay)
        l.addWidget(label("STEPS", "h2")); l.addWidget(self.steps, 1)
        l.addWidget(hbox(self.delay, add_delay, rm, clear))
        l.addWidget(hbox(delete, "stretch", save))
        for st in macro.get("steps", []):
            self._add(st)

    def _add(self, st):
        if "delay" in st:
            txt = f"⏱  {st['delay']} ms"
        else:
            k = next(iter(st)); txt = {"down": "↓ ", "up": "↑ ", "tap": "⇅ ", "cmd": "▶ "}[k] + pretty_key(st[k])
        it = QListWidgetItem(txt); it.setData(Qt.UserRole, st); self.steps.addItem(it)
        self.steps.scrollToBottom()

    def _save(self):
        self.name = self.name_edit.text().strip()
        if not self.name:
            return
        self.macro = {"mode": self.mode.currentData(),
                      "steps": [self.steps.item(i).data(Qt.UserRole) for i in range(self.steps.count())]}
        self.accept()

    def _delete(self):
        self.deleted = True; self.accept()


class KeyRecorder(KeyCapture):
    """Records key down/up events with timing into macro steps."""
    step = Signal(dict)

    def __init__(self):
        super().__init__()
        self.idle_text = "Press ● RECORD to start"
        self.setPlaceholderText(self.idle_text)
        self.record_delays = True
        self._t = None          # (clock, time) of the last event
        self._keys_down: set[str] = set()
        self._mods_down: list[str] = []

    def _delay(self, t: float | None):
        import time
        # service events carry the kernel's timestamp, Qt ones get the monotonic clock;
        # never subtract one from the other
        now = ("evdev", t) if t is not None else ("qt", time.monotonic())
        if self._t is not None and self.record_delays and self._t[0] == now[0]:
            self.step.emit({"delay": max(0, round((now[1] - self._t[1]) * 1000))})
        self._t = now

    def _down(self, n, t):
        self._delay(t)
        if n not in self.sticky:
            # switched-on modifiers go down before the first key and up after the last
            if not self._keys_down:
                self._mods_down = [m for m in self.sticky]
                for m in self._mods_down:
                    self.step.emit({"down": m})
            self._keys_down.add(n)
        self.step.emit({"down": n}); self.setText(f"recording… {pretty_key(n)}")

    def _up(self, n, t):
        self._delay(t); self.step.emit({"up": n})
        self._keys_down.discard(n)
        if not self._keys_down and self._mods_down:
            for m in reversed(self._mods_down):
                self.step.emit({"up": m})
            self._mods_down = []

    def set_sticky(self, mods):
        self.sticky = list(mods)        # nothing to show: the steps list is the display

    def stop(self):
        was = self.armed
        super().stop()
        if was:
            self._t = None; self._keys_down = set(); self._mods_down = []; self.setText("")


# ---------------------------------------------------------------------- sensitivity


class SensitivityView(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.uid = None
        l = QVBoxLayout(self); l.setContentsMargins(50, 30, 50, 30); l.setSpacing(16)
        l.addWidget(label("SENSITIVITY (DPI)", "h1"))
        self.big = label("1,600", "big"); self.big.setAlignment(Qt.AlignCenter)
        cap = label("DEFAULT DPI", "h2"); cap.setAlignment(Qt.AlignCenter)
        self.track = DpiTrack()
        add = QPushButton("+  ADD LEVEL"); add.clicked.connect(self.add_level)
        rem = QPushButton("REMOVE LEVEL"); rem.clicked.connect(self.remove_level)
        hint = label("Drag a marker to change it · click a marker to make it the default level", "muted")
        self.shift = QSpinBox(); self.shift.setRange(50, 25600); self.shift.setSingleStep(50); self.shift.setSuffix(" DPI")
        self.rate = QComboBox()
        l.addWidget(self.big); l.addWidget(cap); l.addSpacing(10)
        l.addWidget(self.track)
        l.addWidget(hbox(add, rem, "stretch", hint))
        grid = QGridLayout(); grid.setHorizontalSpacing(30); grid.setVerticalSpacing(8)
        grid.addWidget(label("DPI SHIFT", "h2"), 0, 0); grid.addWidget(label("REPORT RATE", "h2"), 0, 1)
        grid.addWidget(self.shift, 1, 0); grid.addWidget(self.rate, 1, 1)
        grid.addWidget(label("Speed while a button set to 'DPI shift' is held", "muted"), 2, 0)
        grid.addWidget(label("How often the mouse reports to the computer", "muted"), 2, 1)
        gw = QWidget(); gw.setLayout(grid); gw.setMaximumWidth(700)
        l.addSpacing(16); l.addWidget(gw); l.addStretch(1)
        self.track.changed.connect(self._levels)
        self.track.dragging.connect(lambda dpi: (self.big.setText(f"{dpi:,}"),
                                                 self.store.call("preview_dpi", uid=self.uid, dpi=dpi)))
        self.shift.valueChanged.connect(self._shift)
        self.rate.currentIndexChanged.connect(self._rate)
        self._loading = False

    def load(self, uid):
        self.uid = uid
        dev = self.store.device(uid) or {}
        d = dev.get("dpi") or {}
        if d.get("values"):
            self.track.set_range(min(d["values"]), max(d["values"]), 50)
        elif d:
            self.track.set_range(d["min"], d["max"], d["step"] or 50, DpiCaps(**d).clamp)
        s = self.store.settings(uid)
        self._loading = True
        self.shift.setRange(min(50, self.track.lo), max(25600, self.track.hi))
        self.track.set_levels(s["dpi_levels"], min(s["dpi_index"], len(s["dpi_levels"]) - 1), s["dpi_shift"])
        self.shift.setValue(s["dpi_shift"])
        self.rate.clear()
        for hz in dev.get("report_rates", []):
            self.rate.addItem(f"{hz} Hz  ({1000 / hz:g} ms)", hz)
        self.rate.setEnabled(bool(dev.get("report_rates")))
        self.rate.setCurrentIndex(max(0, self.rate.findData(s["report_rate"])))
        self._loading = False
        self.big.setText(f"{s['dpi_levels'][self.track.default]:,}")

    def _levels(self, levels, default):
        s = self.store.settings(self.uid)
        s["dpi_levels"], s["dpi_index"] = levels, default
        self.big.setText(f"{levels[default]:,}")
        self.store.commit()

    def add_level(self):
        lv = self.track.levels
        if len(lv) >= 5:
            return
        new = min(self.track.hi, (lv[-1] if lv else 400) + 800)
        lv.append(new); self.track.update(); self._levels(sorted(lv), self.track.default)

    def remove_level(self):
        lv = self.track.levels
        if len(lv) <= 1:
            return
        lv.pop(); self.track.default = min(self.track.default, len(lv) - 1)
        self.track.update(); self._levels(lv, self.track.default)

    def _shift(self, v):
        if self._loading:
            return
        self.store.settings(self.uid)["dpi_shift"] = v
        self.track.shift = v; self.track.update()
        self.store.commit()

    def _rate(self):
        if self._loading or self.rate.currentData() is None:
            return
        self.store.settings(self.uid)["report_rate"] = self.rate.currentData()
        self.store.commit()


# ---------------------------------------------------------------------- audio (headsets)

# Equalizer presets as a curve over frequency, so they fit any number of bands.
EQ_PRESETS = {
    "Flat": lambda hz: 0,
    "Bass boost": lambda hz: 6 if hz < 150 else 4 if hz < 400 else 1 if hz < 1000 else 0,
    "Footsteps (FPS)": lambda hz: -4 if hz < 200 else -1 if hz < 800 else 4 if hz < 6000 else 2,
    "Voice": lambda hz: -3 if hz < 200 else 0 if hz < 800 else 3 if hz < 4000 else 0,
}
AUTO_OFF = [(None, "Headset default"), (0, "Never"), (1, "1 minute"), (5, "5 minutes"), (10, "10 minutes"),
            (15, "15 minutes"), (30, "30 minutes"), (60, "1 hour")]
AUTO_OFF_DEFAULT = [None, 0, 5, 10, 15, 30, 60]     # what HID++ headsets offer
SIDETONE_STEP_NAMES = {4: ["Off", "Low", "Medium", "High"]}
ANC = [(None, "Headset default"), ("off", "Off"), ("transparency", "Transparency"),
       ("on", "Noise cancelling")]


def hz_label(hz: int) -> str:
    return f"{hz / 1000:g}k" if hz >= 1000 else str(hz)


class AudioView(QWidget):
    """Sidetone, equalizer and power-off timer. Each starts unset ("headset default"):
    then Gearshift never touches it."""

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.uid = None
        self.eq_info = None
        self._loading = False
        l = QVBoxLayout(self); l.setContentsMargins(50, 30, 50, 30); l.setSpacing(12)
        l.addWidget(label("AUDIO", "h1"))
        self.asleep = label("The headset is switched off. Changes are made when you switch it on.", "muted")
        l.addWidget(self.asleep)

        self.side_box = QWidget(); sl = QVBoxLayout(self.side_box); sl.setContentsMargins(0, 10, 0, 0)
        self.side_on = QCheckBox("Set sidetone"); self.side_on.toggled.connect(self._sidetone)
        self.side = QSlider(Qt.Horizontal); self.side.setRange(0, 100); self.side.setFixedWidth(360)
        self.side_val = label("", "muted"); self.side_val.setMinimumWidth(40)
        self.side.valueChanged.connect(self._sidetone)
        # headsets with a few fixed steps (Arctis Nova Pro: off/low/medium/high) get a list
        self.side_steps = QComboBox(); self.side_steps.currentIndexChanged.connect(self._sidetone)
        sl.addWidget(label("SIDETONE", "h2"))
        sl.addWidget(hbox(self.side_on, self.side_steps, "stretch"))
        self.side_row = hbox(self.side, self.side_val, "stretch")
        sl.addWidget(self.side_row)
        sl.addWidget(label("How much of your own voice you hear in the headset", "muted"))
        l.addWidget(self.side_box)

        self.anc_box = QWidget(); al = QVBoxLayout(self.anc_box); al.setContentsMargins(0, 16, 0, 0)
        self.anc = QComboBox()
        for value, text in ANC:
            self.anc.addItem(text, value)
        self.anc.currentIndexChanged.connect(self._anc)
        self.transp = QSlider(Qt.Horizontal); self.transp.setRange(1, 10); self.transp.setFixedWidth(240)
        self.transp_val = label("", "muted"); self.transp_val.setMinimumWidth(40)
        self.transp.valueChanged.connect(self._transparency)
        self.transp_row = hbox(label("Transparency level", "muted"), self.transp, self.transp_val, "stretch")
        al.addWidget(label("NOISE CANCELLING", "h2"))
        al.addWidget(hbox(self.anc, "stretch"))
        al.addWidget(self.transp_row)
        al.addWidget(label("Noise cancelling blocks out the room; transparency lets it in", "muted"))
        l.addWidget(self.anc_box)

        self.mix_box = QWidget(); ml = QVBoxLayout(self.mix_box); ml.setContentsMargins(0, 16, 0, 0)
        self.mix_on = QCheckBox("Use the ChatMix dial"); self.mix_on.toggled.connect(self._chatmix)
        self.mix_now = label("", "muted")
        self.mix_note = label(
            "Gearshift adds two outputs, Game and Chat, that play into the headset, and the dial balances them.\n"
            "Game becomes your default output; pick Chat as the output in Discord or TeamSpeak.\n"
            "With the Mixer on, the dial balances its Game and Chat channels instead.\n"
            "Needs PipeWire. When this is off, the dial is a volume knob.", "muted")
        ml.addWidget(label("CHATMIX", "h2"))
        ml.addWidget(hbox(self.mix_on, self.mix_now, "stretch"))
        ml.addWidget(self.mix_note)
        l.addWidget(self.mix_box)

        self.eq_box = QWidget(); el = QVBoxLayout(self.eq_box); el.setContentsMargins(0, 16, 0, 0)
        self.eq_on = QCheckBox("Set equalizer"); self.eq_on.toggled.connect(self._eq_toggled)
        self.preset = QComboBox(); self.preset.addItem("Preset…", None)
        for name in EQ_PRESETS:
            self.preset.addItem(name, name)
        self.preset.activated.connect(self._preset)
        el.addWidget(label("EQUALIZER", "h2"))
        el.addWidget(hbox(self.eq_on, self.preset, "stretch"))
        self.soft_note = label("", "muted"); self.soft_note.setWordWrap(True); self.soft_note.setMaximumWidth(620)
        el.addWidget(self.soft_note)
        self.bands_row = QHBoxLayout(); self.bands_row.setSpacing(18)
        bw = QWidget(); bw.setLayout(self.bands_row)
        el.addWidget(hbox(bw, "stretch"))
        self.sliders: list[tuple[QSlider, QLabel]] = []
        l.addWidget(self.eq_box)

        self.off_box = QWidget(); ol = QVBoxLayout(self.off_box); ol.setContentsMargins(0, 16, 0, 0)
        self.auto_off = QComboBox()
        for minutes, text in AUTO_OFF:
            self.auto_off.addItem(text, minutes)
        self.auto_off.currentIndexChanged.connect(self._auto_off)
        ol.addWidget(label("AUTO POWER-OFF", "h2"))
        ol.addWidget(hbox(self.auto_off, "stretch"))
        ol.addWidget(label("Switch the headset off after this long without sound", "muted"))
        l.addWidget(self.off_box)
        self.none = label("Gearshift can't change any audio settings on this device.", "muted")
        l.addWidget(self.none)
        l.addStretch(1)

    def load(self, uid):
        self.uid = uid
        dev = self.store.device(uid) or {}
        audio = dev.get("audio") or {}
        s = self.store.settings(uid)
        self._loading = True
        self.asleep.setVisible(bool(dev.get("asleep")))
        self.side_box.setVisible(bool(audio.get("sidetone")))
        self.side_on.setChecked(s.get("sidetone") is not None)
        self.side.setValue(s["sidetone"] if s.get("sidetone") is not None else 0)
        self.side.setEnabled(s.get("sidetone") is not None)
        self.side_val.setText(f"{self.side.value()}%")
        steps = audio.get("sidetone_steps")
        self.side_steps.clear()
        for i, name in enumerate(SIDETONE_STEP_NAMES.get(steps) or
                                 [f"{round(i * 100 / (steps - 1))}%" for i in range(steps or 0)]):
            self.side_steps.addItem(name, round(i * 100 / (steps - 1)))
        if steps:
            cur = s.get("sidetone") or 0
            self.side_steps.setCurrentIndex(min(range(steps), key=lambda i: abs(self.side_steps.itemData(i) - cur)))
        self.side_steps.setVisible(bool(steps))
        self.side_steps.setEnabled(s.get("sidetone") is not None)
        self.side_row.setVisible(not steps)
        self.steps = steps
        self.anc_box.setVisible(bool(audio.get("anc")))
        self.anc.setCurrentIndex(max(0, self.anc.findData(s.get("anc"))))
        self.transp.setValue(s.get("transparency") or 5)
        self.transp_val.setText(str(self.transp.value()))
        self.transp_row.setVisible(s.get("anc") == "transparency")
        self.mix_box.setVisible(bool(audio.get("chatmix")))
        self.mix_on.setChecked(bool(s.get("chatmix")))
        mix = dev.get("chatmix")
        self.mix_now.setText(f"Game {mix['game']}%  \u00b7  Chat {mix['chat']}%" if mix and s.get("chatmix") else "")
        self.eq_info = audio.get("eq")
        self.eq_box.setVisible(bool(self.eq_info))
        soft = bool(self.eq_info and self.eq_info.get("software"))
        self.soft_note.setVisible(soft)
        self.soft_note.setText(
            f"This headset's own equalizer doesn't change the sound, so this one runs on the PC "
            f"(PipeWire). Sound played to the output \u201c{dev.get('name', 'headset')} (Gearshift EQ)\u201d "
            "goes through it; if the headset is your default output, Gearshift switches to it for you.")
        self._build_bands()
        self.eq_on.setChecked(s.get("eq") is not None)
        self._show_gains(s.get("eq"))
        self.off_box.setVisible(bool(audio.get("auto_off")))
        choices = [None] + list(audio.get("auto_off_choices") or AUTO_OFF_DEFAULT[1:])
        self.auto_off.clear()
        for minutes, text in AUTO_OFF:
            if minutes in choices:
                self.auto_off.addItem(text, minutes)
        self.auto_off.setCurrentIndex(max(0, self.auto_off.findData(s.get("auto_off"))))
        if s.get("auto_off") is not None and self.auto_off.findData(s["auto_off"]) < 0:
            self.auto_off.addItem(f"{s['auto_off']} minutes", s["auto_off"])
            self.auto_off.setCurrentIndex(self.auto_off.count() - 1)
        self.none.setVisible(not audio)
        self._loading = False

    # ------------------------------------------------------------------ equalizer
    def _build_bands(self):
        while self.bands_row.count():
            w = self.bands_row.takeAt(0).widget()
            if w:
                w.setParent(None); w.deleteLater()
        self.sliders = []
        if not self.eq_info:
            return
        lo, hi = self.eq_info["min"], self.eq_info["max"]
        for hz in self.eq_info["bands"]:
            sl = QSlider(Qt.Vertical); sl.setRange(lo, hi); sl.setFixedHeight(160)
            sl.setTickPosition(QSlider.NoTicks)
            val = label("0 dB", "muted"); val.setAlignment(Qt.AlignCenter)
            sl.valueChanged.connect(lambda v, lab=val: (lab.setText(f"{v:+d} dB" if v else "0 dB"), self._gains()))
            name = label(hz_label(hz), "h2"); name.setAlignment(Qt.AlignCenter)
            col = vbox(val, sl, name, spacing=6)
            col.layout().setAlignment(sl, Qt.AlignHCenter)
            self.bands_row.addWidget(col)
            self.sliders.append((sl, val))

    def _show_gains(self, gains):
        on = gains is not None
        gains = list(gains or [])
        was, self._loading = self._loading, True
        for i, (sl, _) in enumerate(self.sliders):
            sl.setValue(gains[i] if i < len(gains) else 0)
            sl.setEnabled(on)
        self.preset.setEnabled(on)
        self._loading = was

    def _eq_toggled(self, on):
        if self._loading:
            return
        s = self.store.settings(self.uid)
        s["eq"] = [sl.value() for sl, _ in self.sliders] if on else None
        self._show_gains(s["eq"])
        self.store.commit()

    def _preset(self, _i):
        name = self.preset.currentData()
        if not name or not self.eq_info:
            return
        lo, hi = self.eq_info["min"], self.eq_info["max"]
        gains = [max(lo, min(hi, EQ_PRESETS[name](hz))) for hz in self.eq_info["bands"]]
        self._show_gains(gains)
        self.store.settings(self.uid)["eq"] = gains
        self.store.commit()

    def _gains(self):
        if self._loading:
            return
        self.store.settings(self.uid)["eq"] = [sl.value() for sl, _ in self.sliders]
        self.store.commit()

    # ------------------------------------------------------------------ sidetone, power-off
    def _sidetone(self, *_):
        self.side_val.setText(f"{self.side.value()}%")
        self.side.setEnabled(self.side_on.isChecked())
        self.side_steps.setEnabled(self.side_on.isChecked())
        if self._loading:
            return
        value = self.side_steps.currentData() if getattr(self, "steps", None) else self.side.value()
        self.store.settings(self.uid)["sidetone"] = value if self.side_on.isChecked() else None
        self.store.commit()

    def _anc(self, _i):
        mode = self.anc.currentData()
        self.transp_row.setVisible(mode == "transparency")
        if self._loading:
            return
        s = self.store.settings(self.uid)
        s["anc"] = mode
        s["transparency"] = self.transp.value() if mode == "transparency" else None
        self.store.commit()

    def _transparency(self, v):
        self.transp_val.setText(str(v))
        if self._loading or self.anc.currentData() != "transparency":
            return
        self.store.settings(self.uid)["transparency"] = v
        self.store.commit()

    def _chatmix(self, on):
        if self._loading:
            return
        self.store.settings(self.uid)["chatmix"] = True if on else None
        self.store.commit()

    def _auto_off(self, _i):
        if self._loading:
            return
        self.store.settings(self.uid)["auto_off"] = self.auto_off.currentData()
        self.store.commit()


# ====================================================================== profiles


class ProfilesPage(QWidget):
    back = Signal()

    def __init__(self, store):
        super().__init__()
        self.store = store
        l = QHBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(0)
        p = SidePanel("GAMES & APPLICATIONS")
        self.list = QListWidget(); self.list.currentItemChanged.connect(self._select)
        add = QPushButton("+  ADD GAME OR APPLICATION"); add.setObjectName("primary"); add.clicked.connect(self.add_app)
        p.lay.addWidget(add); p.lay.addWidget(self.list, 1)
        done = QPushButton("DONE"); done.clicked.connect(self.back); p.lay.addWidget(done)

        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(40, 30, 40, 30); rl.setSpacing(12)
        self.title = label("", "h1")
        self.active = label("", "muted")
        self.persist = QCheckBox("Persistent profile — always use this profile and ignore app switching")
        self.persist.toggled.connect(self._persist)
        self.edit_btn = QPushButton("EDIT THIS PROFILE"); self.edit_btn.setObjectName("primary")
        self.edit_btn.clicked.connect(self._edit)
        self.apps = QListWidget(); self.apps.setMaximumHeight(200)
        add_pat = QPushButton("+ ADD WINDOW MATCH"); add_pat.clicked.connect(self.add_pattern)
        rm_pat = QPushButton("REMOVE"); rm_pat.clicked.connect(self.remove_pattern)
        self.rename = QPushButton("RENAME"); self.rename.clicked.connect(self._rename)
        self.dup = QPushButton("DUPLICATE"); self.dup.clicked.connect(self._duplicate)
        self.delete = QPushButton("DELETE"); self.delete.clicked.connect(self._delete)
        self.apps_box = vbox(label("ACTIVATES WHEN THESE WINDOWS ARE FOCUSED", "h2"), self.apps,
                             hbox(add_pat, rm_pat, "stretch"),
                             label("Matches the program's .exe name, such as cs2.exe; wildcards like *chrome* work. "
                                   "Prefix with title: to match the window title with a regex." if WINDOWS else
                                   "Matches the window class on Hyprland and KDE, or the running game "
                                   "elsewhere (Game Mode, GNOME). Steam games are steam_app_<id>, wildcards like "
                                   "steam_app_* work. Prefix with title: to match the window title with a regex.", "muted"))
        self.apps_box.findChildren(QLabel)[-1].setWordWrap(True)
        rl.addWidget(self.title); rl.addWidget(self.active); rl.addWidget(self.edit_btn, 0, Qt.AlignLeft)
        rl.addSpacing(10); rl.addWidget(self.apps_box)
        rl.addWidget(self.persist)
        rl.addWidget(hbox(self.rename, self.dup, self.delete, "stretch")); rl.addStretch(1)
        l.addWidget(p); l.addWidget(right, 1)
        store.config_changed.connect(self.refresh)
        store.status_changed.connect(self._status)
        self.refresh()

    def refresh(self):
        cur = self.list.currentItem().text() if self.list.currentItem() else self.store.profile
        self.list.blockSignals(True)
        self.list.clear()
        default = self.store.config["default_profile"]
        for name in self.store.config["profiles"]:
            it = QListWidgetItem(("◆  " if name == default else "    ") + name)
            it.setData(Qt.UserRole, name)
            self.list.addItem(it)
        self.list.blockSignals(False)
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == cur.strip("◆ ").strip():
                self.list.setCurrentRow(i)
                break
        else:
            self.list.setCurrentRow(0)
        self._select()

    def _name(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _status(self):
        det = {"hyprland": "Hyprland", "kwin": "KDE Plasma", "games": "running games",
               "macos": "macOS", "windows": "Windows"}.get(
            self.store.status.get("app_detection"), "—")
        self.active.setText(f"Active now: {self.store.status.get('profile')}   ·   in front: "
                            f"{self.store.status.get('window', {}).get('class') or '—'}   ·   detecting via {det}")

    def _select(self, *_):
        name = self._name()
        if not name:
            return
        is_default = name == self.store.config["default_profile"]
        self.title.setText(name.upper() + ("   (DEFAULT)" if is_default else ""))
        self.apps_box.setVisible(not is_default)
        self.delete.setEnabled(not is_default)
        self.persist.blockSignals(True)
        self.persist.setChecked(self.store.config.get("locked_profile") == name)
        self.persist.blockSignals(False)
        self.apps.clear()
        for pat in self.store.config["profiles"][name].get("apps", []):
            self.apps.addItem(pat)
        self._status()

    def _edit(self):
        self.store.edit_profile = self._name()
        self.store.commit()
        self.back.emit()

    def _persist(self, on):
        self.store.config["locked_profile"] = self._name() if on else None
        self.store.commit()

    def add_app(self):
        dlg = WindowPicker(self, self.store)
        if dlg.exec() and dlg.pattern:
            name = dlg.display or dlg.pattern
            base = name; n = 2
            while name in self.store.config["profiles"]:
                name = f"{base} {n}"; n += 1
            default = self.store.config["profiles"][self.store.config["default_profile"]]
            self.store.config["profiles"][name] = {"apps": [dlg.pattern],
                                                  "devices": copy.deepcopy(default.get("devices", {}))}
            self.store.commit()
            for i in range(self.list.count()):
                if self.list.item(i).data(Qt.UserRole) == name:
                    self.list.setCurrentRow(i)

    def add_pattern(self):
        dlg = WindowPicker(self, self.store)
        if dlg.exec() and dlg.pattern:
            self.store.config["profiles"][self._name()].setdefault("apps", []).append(dlg.pattern)
            self.store.commit()

    def remove_pattern(self):
        it = self.apps.currentItem()
        if it:
            self.store.config["profiles"][self._name()]["apps"].remove(it.text())
            self.store.commit()

    def _rename(self):
        old = self._name()
        new, ok = QInputDialog.getText(self, "Rename profile", "Name:", text=old)
        new = new.strip()
        if ok and new and new not in self.store.config["profiles"]:
            profs = self.store.config["profiles"]
            self.store.config["profiles"] = {(new if k == old else k): v for k, v in profs.items()}
            for key in ("default_profile", "locked_profile"):
                if self.store.config.get(key) == old:
                    self.store.config[key] = new
            if self.store.edit_profile == old:
                self.store.edit_profile = new
            self.store.commit()

    def _duplicate(self):
        old = self._name()
        new = old + " copy"
        while new in self.store.config["profiles"]:
            new += "'"
        self.store.config["profiles"][new] = copy.deepcopy(self.store.config["profiles"][old])
        self.store.commit()

    def _delete(self):
        name = self._name()
        if QMessageBox.question(self, "Delete profile", f"Delete the profile “{name}”?") == QMessageBox.Yes:
            del self.store.config["profiles"][name]
            if self.store.config.get("locked_profile") == name:
                self.store.config["locked_profile"] = None
            if self.store.edit_profile == name:
                self.store.edit_profile = None
            self.store.commit()


class WindowPicker(QDialog):
    def __init__(self, parent, store):
        super().__init__(parent)
        self.setWindowTitle("Add game or application"); self.resize(440, 480)
        self.pattern = self.display = None
        l = QVBoxLayout(self)
        l.addWidget(label("ADD GAME OR APPLICATION", "h1"))
        l.addWidget(label("Start the game first, then pick it here. Programs are listed by their .exe name."
                          if WINDOWS else
                          "Start the game first, then pick it here. Steam/Proton games show up as "
                          "steam_app_<id>, Lutris/Heroic games by their .exe name.", "muted"))
        l.itemAt(1).widget().setWordWrap(True)
        self.list = QListWidget()
        res = store.call("list_windows") or {}
        for w in res.get("windows", []):
            it = QListWidgetItem(f"{w['class']}\n{w['title'][:60]}")
            it.setData(Qt.UserRole, w); self.list.addItem(it)
        self.list.itemDoubleClicked.connect(lambda _: self._ok())
        self.manual = QLineEdit(); self.manual.setPlaceholderText("…or type a window class / pattern")
        ok = QPushButton("ADD"); ok.setObjectName("primary"); ok.clicked.connect(self._ok)
        l.addWidget(self.list, 1); l.addWidget(self.manual); l.addWidget(ok)

    def _ok(self):
        if self.manual.text().strip():
            self.pattern = self.display = self.manual.text().strip()
        elif self.list.currentItem():
            w = self.list.currentItem().data(Qt.UserRole)
            self.pattern = w["class"]
            self.display = w["title"] if w["class"].startswith("steam_app_") and w["title"] else w["class"]
        self.accept()
