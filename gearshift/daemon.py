"""gearshiftd - background service.

  * keeps track of Logitech devices (hotplug, receivers) and SteelSeries base stations
  * applies the profile of the focused app (Hyprland)
  * runs button assignments, G-Shift, G-keys and macros
  * serves the GUI over a unix socket (JSON lines)
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import signal
import socket
import struct
import sys
import threading
import time

from . import appwatch
from .config import Config, bank_key, key_base
from .hidpp import features as F
from .hidpp.device import FeatureMissing, HidppError
from .hidpp.manager import DeviceManager, GDevice
from .hidpp.transport import enumerate_hidraw
from .paths import BUNDLED, LINUX_TOOLS, LOG_PATH, MACOS, SOCKET_PATH, WINDOWS
from .steelseries import VID as STEELSERIES_VID, NovaProWireless, SteelSeriesManager

log = logging.getLogger("gearshiftd")

HW_ERRORS = (HidppError, FeatureMissing, TimeoutError, OSError)
SS_ERRORS = (TimeoutError, OSError)


def _hex_color(s: str) -> tuple[int, int, int]:
    s = (s or "#FFFFFF").lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


EFFECTS_BY_NAME = {v: k for k, v in F.EFFECT_NAMES.items()}


class Daemon:
    def __init__(self, remap: bool = True):
        self.cfg = Config()
        self.mgr = DeviceManager(on_link=self._on_link)
        self.link_queue: "queue.Queue[tuple[str, int, bool]]" = queue.Queue()
        self.press_seq = 0
        self.last_press: dict = {}
        self.seen_buttons: dict[str, list[str]] = self._load_seen()
        self.spy = None
        self.spy_until = 0.0
        self.record_until = 0.0              # recording stops if the GUI stops asking
        self.watcher = None
        self.errors: list[str] = []
        self.host_mode: set[str] = set()     # devices we switched to host mode
        self.sw_light: set[str] = set()      # devices whose lighting we took over
        self.hw_spy: set[str] = set()        # devices with the 0x8110 button spy running
        self.audio_orig: dict[str, dict] = {}  # headset values from before we changed them
        self.asleep: set[str] = set()        # headsets that are switched off (dongle still there)
        self.lock = threading.RLock()
        self.stopping = False
        self.profile = self.cfg.data["default_profile"]
        self.window = ("", "")
        self.dpi_index: dict[str, int] = {}
        self.dpi_shift_on: dict[str, bool] = {}
        self.battery: dict[str, dict] = {}
        self.charge_start: dict[str, tuple] = {}  # uid -> (monotonic time, % at plug-in or None)
        self.unplugged: dict[str, tuple] = {}     # uid -> (monotonic time, % estimated then)
        self.settle_mv: dict[str, list] = {}      # uid -> [(time, mV)] since unplugging
        self.gkey_state: dict[str, int] = {}
        self.mbank: dict[str, int] = {}                    # active M-key bank per keyboard (1 = M1)
        self.gkey_held: dict[tuple[str, int], str] = {}    # G-key bit -> name it was pressed under
        self.hooked_transports: set[int] = set()
        self.remapper = None
        if remap:
            try:
                if WINDOWS:
                    from .winput import WindowsRemapper as Remapper
                else:
                    from .remap import Remapper
                self.remapper = Remapper(self.cfg.macro, self._special)
                self.remapper.on_press = self._on_press
            except Exception as ex:  # no /dev/uinput access etc.
                log.error("button remapping disabled: %s", ex)
        try:
            if WINDOWS:
                from .winput import WindowsButtonSpy as ButtonSpy
            else:
                from .remap import ButtonSpy
            self.spy = ButtonSpy(self._on_press)
        except Exception as ex:
            log.warning("press-to-select disabled: %s", ex)
        self._hidraw_snapshot: tuple = ()
        try:
            from .updates import UpdateWatch
            self.updates = UpdateWatch()
        except Exception:
            self.updates = None
        from .softeq import SoftEq
        which = shutil.which if LINUX_TOOLS else (lambda _tool: None)      # the PipeWire tools
        self.softeq = SoftEq(which=which)
        from .chatmix import ChatMix
        self.chatmix = ChatMix(which=which)
        from .mixer import Mixer
        self.mixer = Mixer(which=which)
        self._mixer_retry = 0.0
        self.ss = SteelSeriesManager()           # SteelSeries base stations (own protocol)
        self.ss.on_event = self._on_ss_event
        self.ss_chatmix: set[str] = set()        # base stations whose dial we switched to ChatMix
        self._mix_pending: dict[str, tuple] = {}
        self._mix_lock = threading.Lock()

    # ------------------------------------------------------------ applying
    def apply_profile(self, profile: str | None = None, only: GDevice | None = None) -> None:
        with self.lock:
            if self.stopping:
                return
            if profile:
                if profile != self.profile:
                    log.info("profile -> %s", profile)
                self.profile = profile
                self.dpi_index.clear()
            devs = [only] if only else list(self.mgr.devices.values()) + list(self.ss.devices.values())
            for g in devs:
                s = self.cfg.device_settings(self.profile, g.uid)
                if isinstance(g, NovaProWireless):
                    self._apply_steelseries(g, s)
                else:
                    self._apply_device(g, s)

    def _apply_device(self, g: GDevice, s: dict) -> None:
        def attempt(what, fn):
            try:
                fn()
            except HW_ERRORS as ex:
                log.warning("%s: %s failed: %s", g.name, what, ex)

        lighting_on = bool(g.zones or g.perkey) and bool(self._active_lighting(s.get("lighting", {})))
        need_host = bool(g.dpi_caps) or lighting_on
        if g.hid.has(F.F_ONBOARD_PROFILES):
            if need_host and g.uid not in self.host_mode:
                attempt("host mode", lambda: F.set_onboard_mode(g.hid, F.HOST_MODE))
                self.host_mode.add(g.uid)
                # the buttons that reach evdev can differ in host mode: check again
                attempt("button check", g.refresh_spy)
                if self._migrate_spy(g):
                    s = self.cfg.device_settings(self.profile, g.uid)
            elif not need_host:
                # keyboards etc. keep running their own profile (and backlight)
                def back_to_onboard():
                    if F.get_onboard_mode(g.hid) != F.ONBOARD_MODE:
                        F.set_onboard_mode(g.hid, F.ONBOARD_MODE)
                attempt("onboard mode", back_to_onboard)
                self.host_mode.discard(g.uid)
        if g.dpi_caps and s.get("dpi_levels"):
            idx = self.dpi_index.setdefault(g.uid, min(s.get("dpi_index", 0), len(s["dpi_levels"]) - 1))
            attempt("dpi", lambda: F.set_dpi(g.hid, g.dpi_caps.clamp(s["dpi_levels"][idx])))
        if g.report_rates and s.get("report_rate") in g.report_rates:
            attempt("report rate", lambda: F.set_report_rate(g.hid, s["report_rate"]))
        self._apply_lighting(g, s.get("lighting", {}))
        self._apply_audio(g, s)
        # buttons
        assigns, shifted = s.get("assignments", {}), s.get("assignments_shift", {})
        if self.remapper:
            self.remapper.configure(g.uid, g.evdev_paths, assigns, shifted)
        # G-keys: with remapping available we take them over (unassigned ones act as
        # F1..Fn like G Hub does); without it the keyboard keeps its own behaviour.
        if g.gkeys and (not MACOS or self.remapper):
            own = self._own_gkeys(g, assigns, shifted)
            attempt("g-keys", lambda: F.gkeys_software_control(g.hid, own))
            if g.mkeys and own:
                # the firmware no longer lights the bank LEDs once we own the G-keys
                attempt("m-key leds", lambda: F.set_mkey_leds(g.hid, 1 << (self.mbank.get(g.uid, 1) - 1)))
        if self.remapper:
            for name in list(assigns) + list(shifted):
                if name.startswith("CID_"):
                    attempt("divert", lambda n=name: F.divert_key(g.hid, int(n[4:], 16), True))
        self._hook_notifications(g)
        self._update_hw_spy(g)

    def _own_gkeys(self, g: GDevice, assigns: dict, shifted: dict) -> bool:
        """Keyboards: G-keys are ours whenever remapping works (unassigned ones send F1..Fn,
        like G Hub). Headsets: their G-keys do something themselves (a G733 has two), so
        they are only taken over while one of them is assigned."""
        if self.remapper is None:
            return False
        if g.kind != "headset":
            return True
        gkey = re.compile(r"^(M\d+/)?G\d+$")
        return any(gkey.match(k) and a.get("type", "default") != "default"
                   for k, a in list(assigns.items()) + list(shifted.items()))

    # ------------------------------------------------------------ button spy (0x8110)
    def _wants_hw_spy(self, g: GDevice) -> bool:
        """Run the spy only while it is needed: a button that evdev never sees has an
        assignment, or the Assignments page is waiting for a press."""
        if not g.spy_only or not self.remapper:
            return False
        if time.time() < self.spy_until:
            return True
        s = self.cfg.device_settings(self.profile, g.uid)
        table = list(s.get("assignments", {}).items()) + list(s.get("assignments_shift", {}).items())
        return any(k in g.spy_only and a.get("type", "default") != "default" for k, a in table)

    def _update_hw_spy(self, g: GDevice) -> None:
        want = self._wants_hw_spy(g)
        if want == (g.uid in self.hw_spy):
            return
        try:
            F.spy_enable(g.hid, want)
        except HW_ERRORS as ex:
            log.warning("%s: button spy %s failed: %s", g.name, "start" if want else "stop", ex)
            return
        if want:
            self._hook_notifications(g)
            self.hw_spy.add(g.uid)
        else:
            self.hw_spy.discard(g.uid)
            self._release_spy_buttons(g.uid)

    def _release_spy_buttons(self, uid: str) -> None:
        """Let go of anything still held, so a stopped spy never leaves a key down."""
        old = self.gkey_state.pop(uid + ":spy", 0)
        for bit in range(16):
            if old & (1 << bit) and self.remapper:
                g = self.mgr.devices.get(uid)
                self.remapper.dispatch(uid, g.spy_name(bit + 1) if g else f"{F.SPY_PREFIX}{bit + 1}", 0)

    def _forget_spy(self, uid: str) -> None:
        """Device gone: the spy dies with the link, and starts again when it is back."""
        self.hw_spy.discard(uid)
        self._release_spy_buttons(uid)

    def _on_spy(self, g: GDevice, mask: int) -> None:
        old = self.gkey_state.get(g.uid + ":spy", 0)
        self.gkey_state[g.uid + ":spy"] = mask
        for bit in range(16):
            if not (mask ^ old) & (1 << bit):
                continue
            name, down = g.spy_name(bit + 1), 1 if mask & (1 << bit) else 0
            if name not in g.spy_only:
                continue          # evdev delivers this one: handled there, never twice
            if down:
                self._on_press(g.uid, name)
            self.remapper.dispatch(g.uid, name, down)

    @staticmethod
    def _active_lighting(lighting: dict) -> dict:
        """The zone specs we have to drive; "keys" only colours over them."""
        return {k: v for k, v in (lighting or {}).items()
                if k != "keys" and v and v.get("effect", "fixed") != "onboard"}

    def _apply_lighting(self, g: GDevice, lighting: dict) -> None:
        painted = (lighting or {}).get("keys") or {}
        lighting = self._active_lighting(lighting)
        if not lighting:
            if g.uid in self.sw_light:            # hand the LEDs back to the device
                try:
                    F.lighting_sw_control(g.hid, False)
                except HW_ERRORS as ex:
                    log.warning("%s: releasing lighting failed: %s", g.name, ex)
                self.sw_light.discard(g.uid)
            return
        if g.hid.has(F.F_RGB_EFFECTS):
            try:
                F.lighting_sw_control(g.hid, True)
                self.sw_light.add(g.uid)
            except HW_ERRORS as ex:
                log.warning("%s: taking lighting control failed: %s", g.name, ex)
        primary = next((z.index for z in g.zones if z.location == "primary"), 0)
        base = key_base(lighting, primary) if g.perkey else None
        for z in g.zones:
            spec = lighting.get(str(z.index)) or lighting.get("all")
            if not spec:
                continue
            eff = EFFECTS_BY_NAME.get(spec.get("effect", "fixed"), F.EFFECT_STATIC)
            color = _hex_color(spec.get("color"))
            if eff == F.EFFECT_OFF and base and painted and z.index == primary:
                eff, color = F.EFFECT_STATIC, (0, 0, 0)      # key colours only show on a static zone
            try:
                F.set_zone_effect(g.hid, z, eff, color,
                                  int(spec.get("period", 3000)), int(spec.get("brightness", 100)))
            except HW_ERRORS as ex:
                log.warning("%s: lighting zone %d failed: %s", g.name, z.index, ex)
        if base:        # after the zones, so that a zone effect can't cover the keys
            fill = _hex_color(base.get("color")) if base["effect"] == "fixed" else (0, 0, 0)
            own_logo = any(z.location == "logo" and str(z.index) in lighting for z in g.zones)
            names = F.perkey_names(g.perkey)
            colors = {i: _hex_color(painted[names[i]]) if names.get(i) in painted else fill
                      for i in g.perkey if not (own_logo and i == F.PERKEY_LOGO)}
            try:
                F.perkey_paint(g.hid, colors)
            except HW_ERRORS as ex:
                log.warning("%s: per-key lighting failed: %s", g.name, ex)

    # ------------------------------------------------------------ headsets
    AUDIO = ("sidetone", "eq", "auto_off")

    def _audio_ops(self, g: GDevice) -> dict:
        """name -> (read, write) for what this headset has."""
        ops = {}
        if g.sidetone:
            ops["sidetone"] = (lambda: F.get_sidetone(g.hid), lambda v: F.set_sidetone(g.hid, v))
        if g.eq:
            ops["eq"] = (lambda: F.get_eq(g.hid, g.eq), lambda v: F.set_eq(g.hid, g.eq, v))
        if g.auto_off:
            ops["auto_off"] = (lambda: F.get_auto_off(g.hid), lambda v: F.set_auto_off(g.hid, v))
        return ops

    def _soft_eq_target(self, g: GDevice) -> str | None:
        """The headset's PipeWire output, when its EQ has to run on the PC (no working
        equalizer in the headset itself)."""
        if g.kind != "headset" or g.eq or not self.softeq.available:
            return None
        return self.softeq.sink_for(g.hidraw.vid, g.hidraw.pid)

    def _apply_audio(self, g: GDevice, s: dict) -> None:
        """Sidetone, equalizer and power-off timer. Unset (None) means the headset keeps its
        own value: the first time we change one we remember the old value, and put it back
        when a profile without it comes up and when the service stops."""
        target = self._soft_eq_target(g)
        if target or g.uid in self.softeq.running:
            try:
                self.softeq.apply(g.uid, g.name, target, s.get("eq"))
            except Exception as ex:      # PipeWire tools missing or misbehaving
                log.warning("%s: software equalizer failed: %s", g.name, ex)
        if g.uid in self.asleep:
            return
        orig = self.audio_orig.setdefault(g.uid, {})
        for name, (read, write) in self._audio_ops(g).items():
            want = s.get(name)
            try:
                if want is None:
                    if name in orig:
                        write(orig.pop(name))
                    continue
                if name not in orig:
                    orig[name] = read()
                write(want)
            except HW_ERRORS as ex:
                log.warning("%s: %s failed: %s", g.name, name, ex)

    def _restore_audio(self, g: GDevice) -> None:
        orig = self.audio_orig.pop(g.uid, {})
        ops = self._audio_ops(g)
        for name, value in orig.items():
            if name in ops:
                ops[name][1](value)

    def _on_adc(self, g: GDevice, params: bytes) -> None:
        """0x1F20 event (reader thread): switched on or off, or the battery changed."""
        self._headset_power(g, F.adc_battery(params))

    def _headset_power(self, g: GDevice, b) -> None:
        """b: the headset's battery, None while it is switched off. Applying the profile
        runs on its own thread, because this can be called from the reader thread."""
        if b is None:
            if g.uid not in self.asleep:
                log.info("%s: switched off", g.name)
            self.asleep.add(g.uid)
            self.battery.pop(g.uid, None)
            return
        self._set_battery(g, b)
        if g.uid in self.asleep:
            self.asleep.discard(g.uid)
            log.info("%s: switched on", g.name)
            # a headset forgets sidetone/EQ when it powers off: set them again
            self.audio_orig.pop(g.uid, None)

            def wake():
                if g.incomplete:
                    self._finish_probe(g)
                self.apply_profile(only=g)
            threading.Thread(target=wake, daemon=True).start()

    # ------------------------------------------------------------ SteelSeries headsets
    SS_SETTINGS = ("sidetone", "eq", "anc", "transparency", "auto_off")

    def _apply_steelseries(self, d: NovaProWireless, s: dict) -> None:
        """Same rules as HID++ headsets: unset (None) leaves the headset's own value, the
        first change remembers the old value, and it goes back when no longer wanted."""
        self._apply_chatmix(d, bool(s.get("chatmix")))
        if not d.online:
            return               # set when the headset is switched on (battery event)
        orig = self.audio_orig.setdefault(d.uid, {})
        for name, (read, write) in d.ops().items():
            want = s.get(name)
            try:
                if want is None:
                    if name in orig:
                        write(orig.pop(name))
                    continue
                if name not in orig:
                    orig[name] = read()
                write(want)
            except SS_ERRORS as ex:
                log.warning("%s: %s failed: %s", d.name, name, ex)

    def _apply_chatmix(self, d: NovaProWireless, on: bool) -> None:
        """On: the dial reports its position and Gearshift mixes Game and Chat outputs.
        With the mixer on, those are the mixer's Game and Chat channels; without it, two
        outputs of their own. Without PipeWire it stays off, so the dial never ends up
        doing nothing."""
        try:
            if on and self.mixer.running:
                self.chatmix.stop(d.uid)
                if d.uid not in self.ss_chatmix:
                    d.set_chatmix(True)
                    self.ss_chatmix.add(d.uid)
                self.mixer.set_dial(self.cfg.data.get("mixer"), *self._dial(d))
                return
            if on:
                if self.mixer.dial is not None:
                    self.mixer.set_dial(self.cfg.data.get("mixer"), None)
                if d.uid in self.chatmix.running:
                    return
                from .softeq import find_sink
                target = find_sink(self.chatmix.dump(), 0x1038, d.info.pid) if self.chatmix.available else None
                if not target:
                    log.warning("%s: ChatMix needs PipeWire (pw-loopback) and the headset's audio "
                                "output; leaving the dial alone", d.name)
                    return
                if d.uid not in self.ss_chatmix:
                    d.set_chatmix(True)
                    self.ss_chatmix.add(d.uid)
                self.chatmix.start(d.uid, d.name, target, self._dial(d))
            else:
                self._stop_chatmix(d)
        except SS_ERRORS as ex:
            log.warning("%s: ChatMix failed: %s", d.name, ex)

    @staticmethod
    def _dial(d: NovaProWireless) -> tuple[int, int]:
        if d.mix is None:
            try:
                d.mix = d.get_mix()
            except SS_ERRORS:
                return (100, 100)
        return d.mix

    def _stop_chatmix(self, d: NovaProWireless) -> None:
        self.chatmix.stop(d.uid)
        if self.mixer.dial is not None and d.uid in self.ss_chatmix:
            self.mixer.set_dial(self.cfg.data.get("mixer"), None)
        if d.uid in self.ss_chatmix:
            self.ss_chatmix.discard(d.uid)
            if not d.t.closed:
                d.set_chatmix(False)      # the dial is a volume knob again

    def _on_ss_event(self, d: NovaProWireless, kind: str, value) -> None:
        """Pushed by the base station (reader thread: no waiting on the device here)."""
        if kind == "battery":
            self._ss_power(d, value)
        elif kind == "chatmix" and (d.uid in self.chatmix.running or d.uid in self.ss_chatmix):
            # the dial sends many events while it turns: only the latest one matters
            with self._mix_lock:
                busy = bool(self._mix_pending)
                self._mix_pending[d.uid] = value
            if not busy:
                threading.Thread(target=self._mix_worker, daemon=True).start()

    def _mix_worker(self) -> None:
        while True:
            with self._mix_lock:
                if not self._mix_pending:
                    return
                uid, (game, chat) = next(iter(self._mix_pending.items()))
            try:
                if self.mixer.dial is not None:
                    self.mixer.set_dial(self.cfg.data.get("mixer"), game, chat)
                else:
                    self.chatmix.set_mix(uid, game, chat)
            except Exception as ex:
                log.warning("ChatMix volume failed: %s", ex)
            with self._mix_lock:
                if self._mix_pending.get(uid) == (game, chat):
                    del self._mix_pending[uid]

    def _ss_power(self, d: NovaProWireless, b, wake: bool = True) -> None:
        """b: the headset's battery, None while the headset is off (the base stays)."""
        if b is None:
            if d.uid not in self.asleep:
                log.info("%s: headset switched off", d.name)
            self.asleep.add(d.uid)
            self.battery.pop(d.uid, None)
            return
        self.battery[d.uid] = {"percent": b.percent, "charging": b.charging, "full": b.full,
                               "spare": b.spare}
        if d.uid in self.asleep:
            self.asleep.discard(d.uid)
            log.info("%s: headset switched on", d.name)
            if wake:
                threading.Thread(target=lambda: self.apply_profile(only=d), daemon=True).start()

    def _restore_steelseries(self, d: NovaProWireless) -> None:
        orig = self.audio_orig.pop(d.uid, {})
        ops = d.ops()
        for name, value in orig.items():
            if name in ops:
                try:
                    ops[name][1](value)
                except SS_ERRORS:
                    pass
        try:
            self._stop_chatmix(d)
        except SS_ERRORS:
            pass

    # ------------------------------------------------------------ mixer
    def apply_mixer(self) -> None:
        """Start, change or stop the mixer to match the settings, then hand the ChatMix
        dial to it (or back to ChatMix's own outputs)."""
        cfg = self.cfg.data.get("mixer") or {}
        with self.lock:
            if cfg.get("enabled"):
                for uid in list(self.chatmix.running):   # its outputs make way for the mixer's
                    self.chatmix.stop(uid)
            try:
                self.mixer.apply(cfg)
            except Exception as ex:          # PipeWire tools missing or misbehaving
                log.warning("mixer failed: %s", ex)
            for d in list(self.ss.devices.values()):
                self._apply_chatmix(d, bool(self.cfg.device_settings(self.profile, d.uid).get("chatmix")))

    def _mixer_tick(self) -> None:
        """Every 2 s: send newly started apps to their channel; bring the mixer back if
        PipeWire restarted under it."""
        cfg = self.cfg.data.get("mixer") or {}
        if not cfg.get("enabled") or not self.mixer.available:
            return
        if self.mixer.running:
            self.mixer.route(cfg.get("apps") or {})
        elif time.monotonic() > self._mixer_retry:
            self._mixer_retry = time.monotonic() + 10
            log.info("mixer isn't running: starting it again")
            self.apply_mixer()

    # ------------------------------------------------------------ HID++ events
    def _hook_notifications(self, g: GDevice) -> None:
        key = id(g.hid.t)
        if key in self.hooked_transports:
            return
        self.hooked_transports.add(key)
        t = g.hid.t
        t.add_listener(lambda pkt: self._on_hidpp(pkt, t))

    def _on_hidpp(self, pkt: bytes, transport=None) -> None:
        """transport: the node the packet came from. Wired devices and headsets all use
        index 0xFF, so the index alone can't tell a headset's event from a mouse's."""
        if pkt[3] & 0x0F:  # has a software id -> an answer, not a notification
            return
        for g in list(self.mgr.devices.values()):
            if g.hid.index != pkt[1] or (transport is not None and g.hid.t is not transport):
                continue
            fid = next((f for f, i in g.features.items() if i == pkt[2] and i), None)
            if fid == F.F_ADC_MEASUREMENT and pkt[3] >> 4 == 0:
                self._on_adc(g, pkt[4:7])
                continue
            if fid in F.BATTERY_READERS and pkt[3] >> 4 == 0:
                # plugged in, unplugged, full or a new level: the device says so right away
                self._set_battery(g, F.BATTERY_READERS[fid][1](pkt[4:]))
                continue
            if not self.remapper:
                continue
            if fid == F.F_GKEY:
                mask = int.from_bytes(pkt[4:8], "little")
                old = self.gkey_state.get(g.uid, 0)
                for bit in range(32):
                    if (mask ^ old) & (1 << bit):
                        down = 1 if mask & (1 << bit) else 0
                        if down:
                            name = bank_key(self.mbank.get(g.uid, 1), f"G{bit + 1}")
                            self.gkey_held[(g.uid, bit)] = name
                            self._on_press(g.uid, f"G{bit + 1}")
                        else:   # release under the name it was pressed with, even if M changed
                            name = self.gkey_held.pop((g.uid, bit), f"G{bit + 1}")
                        if not self.remapper.dispatch(g.uid, name, down) and bit < 12:
                            from .evdev_lite import ecodes as ec
                            self.remapper.out.key(ec.KEY_F1 + bit if bit < 10 else ec.KEY_F11 + bit - 10, down)
                self.gkey_state[g.uid] = mask
            elif fid == F.F_MKEYS and pkt[3] >> 4 == 0:
                mask = F.key_bitmap(pkt[4:6])
                old = self.gkey_state.get(g.uid + ":m", 0)
                self.gkey_state[g.uid + ":m"] = mask
                new = mask & ~old
                if new:
                    self.set_bank(g, (new & -new).bit_length())
            elif fid == F.F_MR_KEY and pkt[3] >> 4 == 0:
                down = 1 if F.key_bitmap(pkt[4:6]) else 0
                if down != self.gkey_state.get(g.uid + ":mr", 0):
                    self.gkey_state[g.uid + ":mr"] = down
                    if down:
                        self._on_press(g.uid, "MR")
                    self.remapper.dispatch(g.uid, "MR", down)
            elif fid == F.F_MOUSE_BUTTON_SPY and pkt[3] >> 4 == 0:
                if g.uid in self.hw_spy:
                    self._on_spy(g, F.spy_pressed(pkt[4:6]))
            elif fid == F.F_REPROG_KEYS_V4 and pkt[3] >> 4 == 0:
                now = {struct.unpack(">H", pkt[i:i + 2])[0] for i in (4, 6, 8, 10)} - {0}
                prev = self.gkey_state.get(g.uid + ":cid", set())
                for cid in now - prev:
                    self.remapper.dispatch(g.uid, f"CID_{cid:04X}", 1)
                for cid in prev - now:
                    self.remapper.dispatch(g.uid, f"CID_{cid:04X}", 0)
                self.gkey_state[g.uid + ":cid"] = now

    def set_bank(self, g: GDevice, bank: int) -> None:
        """M1..Mn pressed: switch the set of G-key assignments and light its LED."""
        if not 1 <= bank <= max(g.mkeys, 1):
            return
        self.mbank[g.uid] = bank
        log.info("%s: M%d", g.name, bank)
        try:
            F.set_mkey_leds(g.hid, 1 << (bank - 1))
        except HW_ERRORS as ex:
            log.warning("%s: m-key leds failed: %s", g.name, ex)

    # ------------------------------------------------------------ hotplug
    def _on_link(self, path: str, slot: int, connected: bool) -> None:
        self.link_queue.put((path, slot, connected))   # never probe on the reader thread

    def link_worker(self) -> None:
        while True:
            path, slot, connected = self.link_queue.get()
            self.handle_link(path, slot, connected)

    def handle_link(self, path: str, slot: int, connected: bool) -> None:
            try:
                with self.lock:
                    if self.stopping:
                        return
                    existing = self.mgr.device_at(path, slot)
                    if connected and not existing:
                        g = self.mgr.probe_slot(path, slot)
                        if g:
                            log.info("connected: %s (%s)", g.name, g.uid)
                            self._migrate(g)
                            self.apply_profile(only=g)
                    elif not connected and existing:
                        log.info("disconnected: %s", existing.name)
                        self._forget_spy(existing.uid)
                        self.softeq.stop(existing.uid)
                        if self.remapper:
                            self.remapper.forget(existing.uid)
                        self.mgr.remove(existing.uid)
            except Exception:
                log.exception("link change")

    def _migrate(self, g: GDevice) -> None:
        if g.legacy_uids and self.cfg.migrate_uid(g.uid, g.legacy_uids):
            log.info("%s: moved settings from %s to %s", g.name, "/".join(g.legacy_uids), g.uid)
        for old in g.legacy_uids:
            if old in self.seen_buttons and g.uid not in self.seen_buttons:
                self.seen_buttons[g.uid] = self.seen_buttons.pop(old)
        self._migrate_spy(g)

    def _migrate_spy(self, g: GDevice) -> bool:
        """Buttons once read through the spy (SPY_<n>) that now arrive through evdev: move
        their assignments to the evdev name, so the list shows G7 once, not G7 and Button 7.
        (Gearshift 0.6.0 before its release ran the spy on G502s that didn't need it.)"""
        if not g.spy_mapping:
            return False
        from .remap import name_of
        renames = {}
        for i, hid in enumerate(g.spy_mapping, 1):
            old = f"{F.SPY_PREFIX}{i}"
            hid = hid or i
            if old not in g.spy_only and 1 <= hid <= 16:
                renames[old] = name_of(0x110 + hid - 1)
        changed = self.cfg.rename_buttons(g.uid, renames)
        if changed:
            log.info("%s: moved button assignments %s", g.name, renames)
        seen = self.seen_buttons.get(g.uid, [])
        if any(n in renames for n in seen):
            self.seen_buttons[g.uid] = [n for n in seen if n not in renames]
            self._save_seen()
        return changed

    def restore_devices(self) -> None:
        """On exit: give lighting and onboard profiles back so devices behave as without us."""
        for g in list(self.mgr.devices.values()):
            try:
                if g.uid in self.sw_light:
                    F.lighting_sw_control(g.hid, False)
                if g.uid in self.audio_orig:
                    self._restore_audio(g)
                self.softeq.stop(g.uid)
                if g.uid in self.hw_spy:
                    F.spy_enable(g.hid, False)
                    self.hw_spy.discard(g.uid)
                if g.uid in self.host_mode:
                    F.set_onboard_mode(g.hid, F.ONBOARD_MODE)
                if g.gkeys and (not MACOS or self.remapper):
                    if g.mkeys:
                        F.set_mkey_leds(g.hid, 0x01)    # M1 lit, the bank the firmware uses
                    F.gkeys_software_control(g.hid, False)
            except HW_ERRORS:
                pass
        for d in list(self.ss.devices.values()):
            self._restore_steelseries(d)
        try:
            self.mixer.stop()
        except Exception:
            pass

    # ------------------------------------------------------------ press-to-select
    @property
    def SEEN_PATH(self) -> str:
        return os.path.join(os.path.dirname(self.cfg.path), "buttons.json")

    def _load_seen(self) -> dict:
        try:
            with open(self.SEEN_PATH) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _on_press(self, uid: str, name: str) -> None:
        self.press_seq += 1
        self.last_press = {"seq": self.press_seq, "uid": uid, "name": name, "t": time.time()}
        seen = self.seen_buttons.setdefault(uid, [])
        if name not in seen:
            seen.append(name)
            self._save_seen()

    def _save_seen(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.SEEN_PATH), exist_ok=True)
            with open(self.SEEN_PATH, "w") as f:
                json.dump(self.seen_buttons, f)
        except OSError:
            pass

    def reset_device(self, uid: str, profile: str) -> None:
        """Back to defaults in one profile, and forget which buttons were pressed."""
        with self.lock:
            self.cfg.reset_device(uid, profile)
            if self.seen_buttons.pop(uid, None) is not None:
                self._save_seen()
            self.apply_profile(self.cfg.profile_for(*self.window))

    def poll_button(self) -> dict:
        """GUI asks this while the Assignments page is open; keeps the spy alive."""
        self.spy_until = time.time() + 2.0
        if self.spy:
            hooked = set(self.remapper.hooks) if self.remapper else set()
            for g in list(self.mgr.devices.values()):
                if g.uid not in hooked and g.evdev_paths:
                    self.spy.watch(g.uid, g.evdev_paths)
        for g in list(self.mgr.devices.values()):
            if g.spy_only:
                self._update_hw_spy(g)
        return self.last_press

    def record_start(self) -> dict:
        """Record from every keyboard Gearshift can grab (its own devices).
        Says why not when it can't, so the GUI can tell the user."""
        if not self.remapper:
            return {"ok": False, "reason": "button remapping is off (--no-remap)"}
        devs = list(self.mgr.devices.values())
        kbds = {g.uid: g.evdev_paths for g in devs if g.kind in ("keyboard", "numpad") and g.evdev_paths}
        if WINDOWS:
            kbds = {"any": ["any keyboard"]}      # hooks see them all, no Logitech one needed
        if not kbds:
            boards = [g.name for g in devs if g.kind in ("keyboard", "numpad")]
            reason = (f"no input device found for {', '.join(boards)}" if boards
                      else "no Logitech keyboard is connected")
            log.info("key recording: %s", reason)
            return {"ok": False, "reason": reason}
        self.record_until = time.time() + 3.0
        ok = self.remapper.record_start(kbds)
        if not ok:
            reason = "; ".join(self.remapper.record_errors) or "the keyboard couldn't be grabbed"
            log.warning("key recording: %s", reason)
            return {"ok": False, "reason": reason}
        log.info("key recording from %s", ", ".join(p for ps in kbds.values() for p in ps))
        return {"ok": True}

    def _expire_spy(self) -> None:
        if self.remapper and self.remapper.recording is not None and time.time() > self.record_until:
            log.info("key recording stopped: the window went away")
            self.remapper.record_stop()
        if self.spy and self.spy.devs and time.time() > self.spy_until:
            self.spy.unwatch_all()
        if self.hw_spy and time.time() > self.spy_until:
            with self.lock:
                for g in list(self.mgr.devices.values()):
                    if g.uid in self.hw_spy:
                        self._update_hw_spy(g)

    # ------------------------------------------------------------ special actions
    def _special(self, uid: str, action: str, pressed: bool) -> None:
        g = self.mgr.devices.get(uid)
        if action == "profile_cycle":
            if pressed:
                names = self.cfg.profile_names()
                nxt = names[(names.index(self.profile) + 1) % len(names)] if self.profile in names else names[0]
                self.cfg.data["locked_profile"] = nxt
                self.apply_profile(nxt)
            return
        if not g or not g.dpi_caps:        # pressed on a keyboard: it means the mouse
            g = next((d for d in self.mgr.devices.values() if d.dpi_caps), None)
            if not g:
                return
            uid = g.uid
        s = self.cfg.device_settings(self.profile, uid)
        levels = s.get("dpi_levels") or [800]
        idx = self.dpi_index.get(uid, 0)
        if action == "dpi_shift":
            dpi = s.get("dpi_shift", 400) if pressed else levels[min(idx, len(levels) - 1)]
        elif not pressed:
            return
        else:
            if action == "dpi_up":
                idx = min(idx + 1, len(levels) - 1)
            elif action == "dpi_down":
                idx = max(idx - 1, 0)
            elif action == "dpi_cycle":
                idx = (idx + 1) % len(levels)
            self.dpi_index[uid] = idx
            dpi = levels[idx]
        try:
            F.set_dpi(g.hid, g.dpi_caps.clamp(dpi))
        except HW_ERRORS as ex:
            log.warning("dpi change failed: %s", ex)

    # ------------------------------------------------------------ loops
    def on_window(self, cls: str, title: str) -> None:
        self.window = (cls, title)
        prof = self.cfg.profile_for(cls, title)
        if prof != self.profile:
            self.apply_profile(prof)

    def rescan(self, force=False) -> None:
        with self.lock:
            if self.stopping:
                return
            if WINDOWS:
                from .hidpp.windows import snapshot
                snap = snapshot()
            elif MACOS:
                snap = tuple(i.path for i in enumerate_hidraw() + enumerate_hidraw(STEELSERIES_VID))
            else:
                snap = tuple(sorted(os.listdir("/sys/class/hidraw"))) if os.path.isdir("/sys/class/hidraw") else ()
            if not force and snap == self._hidraw_snapshot:
                return
            self._hidraw_snapshot = snap
            before = set(self.mgr.devices)
            self.mgr.scan(probe_slots=force)
            for uid in before - set(self.mgr.devices):
                self._forget_spy(uid)
                self.softeq.stop(uid)
                if self.remapper:
                    self.remapper.forget(uid)
            for uid in set(self.mgr.devices) - before:
                g = self.mgr.devices[uid]
                log.info("device: %s (%s) features=%d", g.name, g.uid, len(g.features))
                self._migrate(g)
                self.apply_profile(only=g)
            if force:
                for g in list(self.mgr.devices.values()):
                    if g.incomplete and g.uid not in (set(self.mgr.devices) - before):
                        self._finish_probe(g)
            self._rescan_steelseries()

    def _rescan_steelseries(self) -> None:
        new, gone = self.ss.scan()
        for d in gone:
            self.chatmix.stop(d.uid)
            self.ss_chatmix.discard(d.uid)
            self.battery.pop(d.uid, None)
            self.asleep.discard(d.uid)
            self.audio_orig.pop(d.uid, None)
        for d in new:
            log.info("device: %s (%s)%s", d.name, d.uid, "" if d.online else ", headset off")
            self._ss_power(d, d.battery, wake=False)
            self.apply_profile(only=d)

    def _finish_probe(self, g: GDevice) -> None:
        """Ask a half-probed device again; apply the profile if it now offers more."""
        with self.lock:
            if g.uid in self.asleep or g.uid not in self.mgr.devices:
                return
            if self.mgr.probe_features(g):
                log.info("%s: probe completed%s", g.name, " (still incomplete)" if g.incomplete else "")
                self.apply_profile(only=g)

    def _poll_battery(self, only_voltage: bool = False) -> None:
        if not only_voltage:
            for d in list(self.ss.devices.values()):
                try:
                    self._ss_power(d, d.refresh())
                except SS_ERRORS:
                    continue
        for g in list(self.mgr.devices.values()):
            if only_voltage and F.F_BATTERY_VOLTAGE not in g.features:
                continue
            try:
                b = F.battery(g.hid)
            except HidppError:
                if F.F_ADC_MEASUREMENT in g.features:   # headsets refuse it while off
                    self._headset_power(g, None)
                continue
            except HW_ERRORS:
                continue
            if F.F_ADC_MEASUREMENT in g.features:  # headset: also tells whether it's on
                self._headset_power(g, b)
            elif b:
                self._set_battery(g, b)

    # Mice that only tell their voltage (0x1001, e.g. G502 LIGHTSPEED): on the cable the
    # charger holds the voltage at ~4.2 V within a minute, whatever the charge, and for some
    # minutes after unplugging it reads too high and sinks back. So while charging, the
    # level is the one from before plugging in plus CHARGE_RATE per minute, and after
    # unplugging that estimate holds until the voltage has stopped sinking: over the last
    # SETTLE_WINDOW seconds it fell by no more than SETTLE_MV (ordinary use takes well under
    # 1 mV a minute). SETTLE_MAX is a safety net for a reading that never calms down.
    CHARGE_RATE = 0.8           # % per minute: empty to full in a bit over two hours
    SETTLE_WINDOW = 120
    SETTLE_MV = 3
    SETTLE_MAX = 1800

    def _settled(self, uid: str, now: float, mv: int, since: float) -> bool:
        """Has the voltage stopped sinking since the cable came out? Each check is the mean
        of the last three readings, so one noisy reading neither settles nor holds it."""
        hist = self.settle_mv.setdefault(uid, [])
        hist.append((now, mv))
        while hist and hist[0][0] < now - self.SETTLE_WINDOW - 60:
            hist.pop(0)
        if now - since >= self.SETTLE_MAX:
            return True
        if now - since < self.SETTLE_WINDOW:
            return False
        old = [v for t, v in hist if t <= now - self.SETTLE_WINDOW][-3:]
        new = [v for t, v in hist][-3:]
        if not old:
            return False
        return sum(old) / len(old) - sum(new) / len(new) <= self.SETTLE_MV

    def _set_battery(self, g: GDevice, b) -> None:
        """Store a battery reading, from a poll or from the device's own event."""
        old = self.battery.get(g.uid)
        now = time.monotonic()
        pct = b.percent
        if b.from_voltage and b.charging:
            self.unplugged.pop(g.uid, None)
            if g.uid not in self.charge_start:
                known = old and not old["charging"] and old["percent"] is not None
                self.charge_start[g.uid] = (now, old["percent"] if known else None)
            t0, start = self.charge_start[g.uid]
            pct = None if start is None else min(99, int(start + (now - t0) / 60 * self.CHARGE_RATE))
        elif b.from_voltage:
            if g.uid in self.charge_start:              # just unplugged, or just full
                self.settle_mv.pop(g.uid, None)
                t0, start = self.charge_start.pop(g.uid)
                est = 100 if (b.full or (old and old["full"])) else (old or {}).get("percent")
                self.unplugged[g.uid] = (now, est)
            if b.full:
                self.unplugged[g.uid] = (now, 100)
            elif g.uid in self.unplugged:
                since, est = self.unplugged[g.uid]
                if b.mv is None or self._settled(g.uid, now, b.mv, since):
                    del self.unplugged[g.uid]           # settled: the voltage is right again
                    self.settle_mv.pop(g.uid, None)
                    log.info("%s: battery voltage settled after %d s", g.name, now - since)
                elif est is not None:
                    pct = min(pct, est)
            elif old and not old["charging"] and not old["full"] and old["percent"] is not None:
                pct = min(pct, old["percent"])          # noise: on battery it only goes down
        new = {"percent": pct, "charging": b.charging, "full": b.full}
        if b.from_voltage and new != old:      # one line per change: enough to tune the numbers
            log.info("%s: battery %s %% at %s mV%s", g.name, pct, b.mv,
                     " (full)" if b.full else " (charging)" if b.charging else "")
        self.battery[g.uid] = new

    def restart_if_updated(self) -> None:
        """New code on disk (install.sh, makepkg, distro update): hand the devices back and
        start again, so the service never keeps running the old version."""
        if self.updates and self.updates.check():
            log.info("Gearshift was updated on disk: restarting the service")
            self.restore_devices()
            if self.remapper:
                self.remapper.close()
            from .updates import restart_self
            restart_self()

    def housekeeping(self) -> None:
        n = 0
        while True:
            try:
                if n % 10 == 5:
                    self.restart_if_updated()
                self._expire_spy()
                if n % 3 == 0:
                    # receivers announce link changes themselves; the 30 s slot scan is a safety net
                    self.rescan(force=(n % 30 == 0))
                if n % 2 == 0:
                    self._mixer_tick()
                if n % 36 == 0:
                    self._poll_battery()
                elif n % 6 == 0:            # these may not say when the cable goes in
                    self._poll_battery(only_voltage=True)
            except Exception as ex:
                self.report_error("housekeeping", ex)
            n += 1
            time.sleep(1)

    # ------------------------------------------------------------ IPC
    def status(self) -> dict:
        devs = []
        for g in self.mgr.devices.values():
            d = g.caps_dict()
            d["battery"] = self.battery.get(g.uid)
            d["dpi_index"] = self.dpi_index.get(g.uid, 0)
            d["seen_buttons"] = self.seen_buttons.get(g.uid, [])
            if g.mkeys:
                d["mbank"] = self.mbank.get(g.uid, 1)
            if g.uid in self.asleep:
                d["asleep"] = True
            target = self._soft_eq_target(g)
            if target:
                from .softeq import BANDS, DB
                d["audio"] = dict(d.get("audio") or {"sidetone": False, "auto_off": False})
                d["audio"]["eq"] = {"bands": BANDS, "min": -DB, "max": DB, "software": True}
            devs.append(d)
        for ssd in list(self.ss.devices.values()):
            d = ssd.caps_dict()
            if not LINUX_TOOLS:
                d["audio"]["chatmix"] = False
            d["battery"] = self.battery.get(ssd.uid)
            d["dpi_index"] = 0
            d["seen_buttons"] = []
            if ssd.uid in self.asleep:
                d["asleep"] = True
            devs.append(d)
        return {"profile": self.profile, "locked": self.cfg.data.get("locked_profile"),
                "app_detection": self.watcher.backend.name if self.watcher and self.watcher.backend else None,
                "errors": (self.errors + self.mgr.scan_errors)[-5:],
                "window": {"class": self.window[0], "title": self.window[1]},
                "devices": devs, "remap": self.remapper is not None}

    def handle(self, req: dict) -> dict:
        if self.stopping:
            return {"error": "Gearshift is shutting down"}
        cmd, a = req.get("cmd"), req.get("args", {})
        if cmd == "status":
            return self.status()
        if cmd == "get_config":
            return self.cfg.data
        if cmd == "set_config":
            old_mixer = self.cfg.data.get("mixer")
            self.cfg.replace(a["config"])
            if self.cfg.data.get("mixer") != old_mixer:
                self.apply_mixer()
            self.apply_profile(self.cfg.profile_for(*self.window))
            return {"ok": True}
        if cmd == "list_windows":
            w = self.watcher.windows() if self.watcher else appwatch.list_windows()
            return {"windows": w, "backend": self.watcher.backend.name if self.watcher and self.watcher.backend else None}
        if cmd == "set_lock":
            self.cfg.data["locked_profile"] = a.get("profile")
            self.cfg.save()
            self.apply_profile(self.cfg.profile_for(*self.window))
            return {"ok": True}
        if cmd == "preview_dpi":
            g = self.mgr.devices[a["uid"]]
            F.set_dpi(g.hid, g.dpi_caps.clamp(int(a["dpi"])))
            return {"ok": True}
        if cmd == "preview_lighting":
            self._apply_lighting(self.mgr.devices[a["uid"]], a["lighting"])
            return {"ok": True}
        if cmd == "reset_device":
            self.reset_device(a["uid"], a.get("profile") or self.profile)
            return {"ok": True}
        if cmd == "record_start":
            return self.record_start()
        if cmd == "record_poll":
            self.record_until = time.time() + 3.0
            events = self.remapper.record_take() if self.remapper else []
            return {"events": events, "recording": bool(self.remapper and self.remapper.recording is not None)}
        if cmd == "record_stop":
            if self.remapper:
                self.remapper.record_stop()
            return {"ok": True}
        if cmd == "poll_button":
            return self.poll_button()
        if cmd == "mixer_status":
            return self.mixer.status(self.cfg.data.get("mixer") or {})
        if cmd == "rescan":
            self.rescan(force=True)
            return {"ok": True}
        return {"error": f"unknown command {cmd}"}

    def bind(self) -> socket.socket:
        directory = os.path.dirname(SOCKET_PATH)
        if WINDOWS:
            from .ipc import windows_listen
            srv, self._token, self._socket_lock = windows_listen(SOCKET_PATH)
            return srv
        if MACOS:
            import fcntl
            import stat

            os.makedirs(directory, mode=0o700, exist_ok=True)
            info = os.lstat(directory)
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PermissionError(f"Expected a private runtime directory at {directory}")
            self._socket_lock = open(os.path.join(directory, "service.lock"), "a")
            try:
                fcntl.flock(self._socket_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as ex:
                self._socket_lock.close()
                raise RuntimeError("The Gearshift service is already running") from ex
        else:
            os.makedirs(directory, exist_ok=True)
        try:
            os.unlink(SOCKET_PATH)
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(SOCKET_PATH)
        os.chmod(SOCKET_PATH, 0o600)
        srv.listen(8)
        return srv

    def accept_loop(self, srv: socket.socket) -> None:
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                if self.stopping:
                    return
                raise
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def serve(self) -> None:
        self.accept_loop(self.bind())

    def report_error(self, what: str, ex: BaseException) -> None:
        log.exception("%s failed", what)
        import traceback
        tb = traceback.extract_tb(ex.__traceback__)
        where = f"{os.path.basename(tb[-1].filename)}:{tb[-1].lineno}" if tb else ""
        self.errors.append(f"{what}: {type(ex).__name__}: {ex} ({where})")
        self.errors = self.errors[-5:]

    def _client(self, conn: socket.socket) -> None:
        with conn, conn.makefile("rwb") as f:
            if WINDOWS:
                from .ipc import token_ok
                if not token_ok(conn, f, self._token):
                    return
            for line in f:
                try:
                    resp = self.handle(json.loads(line))
                except Exception as ex:
                    log.exception("ipc")
                    resp = {"error": str(ex)}
                f.write(json.dumps(resp).encode() + b"\n")
                f.flush()


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(prog="gearshiftd")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--no-remap", action="store_true", help="don't touch buttons (no evdev/uinput)")
    ap.add_argument("--probe", action="store_true", help="list devices and what they support, then exit")
    ap.add_argument("--app-detection", choices=["macos"] if MACOS else ["windows"] if WINDOWS else ["hyprland", "kwin", "games"],
                    help="force how the app in front is detected (default: automatic)")
    if BUNDLED:
        ap.add_argument("--managed", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if sys.stderr is None:                  # Windows: started without a console or a log file
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        sys.stdout = sys.stderr = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.probe:
        for h in enumerate_hidraw():
            print(f"{h.path}  {h.vid:04x}:{h.pid:04x}  iface={h.interface}  hidpp={h.supports_hidpp}  {h.name}")
        mgr = DeviceManager()
        for g in mgr.scan():
            print(json.dumps(g.caps_dict(), indent=2))
            if not BUNDLED:
                print("  evdev:", g.evdev_paths)
            if g.spy_mapping:   # 0x8110: which HID button each physical button sends (0 = none)
                print("  button spy mapping:", g.spy_mapping, " not in evdev:", g.spy_only or "-")
        ss = SteelSeriesManager()
        for i in ss.candidates():
            print(f"{i.path}  {i.vid:04x}:{i.pid:04x}  iface={i.interface}  SteelSeries  {i.name}")
        ss.scan()
        for d in ss.devices.values():
            print(json.dumps(d.caps_dict(), indent=2))
            b = d.battery
            print("  headset:", "on" if d.online else "off",
                  f"battery {b.percent} % (spare {b.spare} %){' charging' if b.charging else ''}" if b else "")
        if not mgr.devices and not ss.devices:
            print("No supported devices answered." if BUNDLED else
                  "No HID++ devices answered. Check the udev rule / permissions (ls -l /dev/hidraw*).")
        sys.stdout.flush()
        os._exit(0)
    d = Daemon(remap=not (args.no_remap or MACOS))
    shutdown = threading.Event()

    def bye(*_):
        shutdown.set()
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    if BUNDLED:
        d.updates = None
        if args.managed:
            def wait_for_parent():
                # The GUI owns the writing end. EOF also arrives after a crash.
                os.read(0, 1)
                shutdown.set()

            threading.Thread(target=wait_for_parent, daemon=True, name="parent").start()

    # answer the GUI first, so a hardware problem can never make the service unreachable
    srv = d.bind()
    threading.Thread(target=d.accept_loop, args=(srv,), daemon=True, name="ipc").start()
    log.info("gearshiftd listening on %s", SOCKET_PATH)

    def guarded(what, fn):
        try:
            fn()
        except Exception as ex:
            d.report_error(what, ex)

    guarded("mixer", d.apply_mixer)          # first, so ChatMix finds it running
    guarded("device scan", lambda: d.rescan(force=True))
    guarded("battery", d._poll_battery)
    d.watcher = appwatch.AppWatcher(d.on_window, force=args.app_detection)
    if not MACOS:
        guarded("app detection", d.watcher.start)
    threading.Thread(target=d.housekeeping, daemon=True).start()
    threading.Thread(target=d.link_worker, daemon=True).start()
    log.info("gearshiftd ready, %d device(s)", len(d.mgr.devices))
    if MACOS:
        guarded("app detection", lambda: d.watcher.run_macos(shutdown))
    while not shutdown.wait(1 if WINDOWS else None):
        pass                                # Windows only looks at Ctrl+C between waits
    with d.lock:
        d.stopping = True
        d.restore_devices()
        if d.remapper:
            d.remapper.close()
        srv.close()
        if MACOS:
            os.unlink(SOCKET_PATH)
            d._socket_lock.close()
        elif WINDOWS:
            from .ipc import windows_unlisten
            windows_unlisten(SOCKET_PATH, d._socket_lock)


if __name__ == "__main__":
    main()
