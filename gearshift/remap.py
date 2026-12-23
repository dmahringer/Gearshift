"""Button assignments, G-Shift and macros.

Mouse/keyboard buttons: the device's evdev nodes are grabbed (exclusive) and
re-emitted through a uinput clone, with assigned buttons swapped for their
action. This works on Wayland because it sits below the compositor.
Grabbing only happens while the active profile actually remaps something
on that device, so an unused device is left completely untouched.
"""
from __future__ import annotations

import logging
import select
import shlex
import subprocess
import threading
import time

from .evdev_lite import InputDevice, UInput, ecodes as e

log = logging.getLogger(__name__)

# Windows opens a console window for every command unless told not to
NO_CONSOLE = {"creationflags": subprocess.CREATE_NO_WINDOW} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}

ALL_KEYS = [c for c in e.keys if isinstance(c, int) and c < e.BTN_MISC]
ALL_BUTTONS = list(range(e.BTN_MOUSE, e.BTN_TASK + 1))


def name_of(code: int) -> str | None:
    """evdev name for a code. Aliased codes come back as a list (older python-evdev)
    or a tuple (newer); prefer the BTN_/KEY_ name that isn't a generic alias."""
    n = e.BTN.get(code) or e.KEY.get(code)
    if isinstance(n, (list, tuple)):
        generic = {"BTN_MOUSE", "BTN_MISC", "BTN_JOYSTICK", "BTN_GAMEPAD", "BTN_DIGI", "BTN_WHEEL"}
        n = next((x for x in n if x not in generic), n[0])
    if n is None and 0 < code < 0x300:
        # codes without a Linux name (e.g. mouse buttons 9-16): still usable
        n = f"{'BTN' if code >= e.BTN_MISC else 'KEY'}_0x{code:03x}"
    return n


def code_of(name: str) -> int:
    if "_0x" in name:
        return int(name.split("_0x", 1)[1], 16)
    v = e.ecodes.get(name)
    if v is None:
        raise ValueError(f"unknown key {name}")
    return v


def button_names_for(paths: list[str]) -> list[str]:
    """Remappable buttons the device actually has (BTN_* and KEY_* it can emit)."""
    names: list[str] = []
    for p in paths:
        try:
            d = InputDevice(p)
        except OSError:
            continue
        for code in d.capabilities().get(e.EV_KEY, []):
            n = name_of(code)
            if n and n not in names:
                names.append(n)
        d.close()
    return names


class Output:
    """Virtual devices used to emit synthesized input."""

    def __init__(self):
        self.kbd = UInput({e.EV_KEY: ALL_KEYS}, name="Gearshift virtual keyboard")
        self.ptr = UInput({e.EV_KEY: ALL_BUTTONS, e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_HWHEEL]},
                          name="Gearshift virtual pointer")
        self._lock = threading.Lock()

    def key(self, code: int, value: int) -> None:
        dev = self.ptr if e.BTN_MOUSE <= code <= e.BTN_TASK else self.kbd
        with self._lock:
            dev.write(e.EV_KEY, code, value)
            dev.syn()


class MacroRunner:
    def __init__(self, out: Output, get_macro):
        self.out = out
        self.get_macro = get_macro
        self._running: dict[str, threading.Event] = {}

    def _play(self, steps: list[dict], stop: threading.Event | None) -> None:
        held: set[int] = set()
        try:
            for st in steps:
                if stop is not None and stop.is_set():
                    break
                if "delay" in st:
                    (stop.wait if stop else time.sleep)(max(0, st["delay"]) / 1000)
                elif "down" in st:
                    c = code_of(st["down"]); self.out.key(c, 1); held.add(c)
                elif "up" in st:
                    c = code_of(st["up"]); self.out.key(c, 0); held.discard(c)
                elif "tap" in st:
                    c = code_of(st["tap"]); self.out.key(c, 1); self.out.key(c, 0)
                elif "cmd" in st:
                    subprocess.Popen(st["cmd"], shell=True, start_new_session=True, **NO_CONSOLE)
        finally:
            for c in held:  # never leave a key stuck down
                self.out.key(c, 0)

    def handle(self, name: str, pressed: bool) -> None:
        m = self.get_macro(name)
        if not m:
            return
        mode = m.get("mode", "once")
        steps = m.get("steps", [])
        if mode == "once":
            if pressed:
                threading.Thread(target=self._play, args=(steps, None), daemon=True).start()
            return
        running = self._running.get(name)
        if mode == "while_held":
            if pressed and not running:
                self._start_loop(name, steps)
            elif not pressed and running:
                running.set()
        elif mode == "toggle" and pressed:
            if running:
                running.set()
            else:
                self._start_loop(name, steps)

    def _start_loop(self, name, steps):
        stop = threading.Event()
        self._running[name] = stop

        def loop():
            while not stop.is_set():
                self._play(steps, stop)
                if not steps:
                    break
            self._running.pop(name, None)
        threading.Thread(target=loop, daemon=True).start()

    def stop_all(self):
        for ev in list(self._running.values()):
            ev.set()


class DeviceHook:
    """Grabs one physical device's evdev nodes and forwards through a clone."""

    def __init__(self, uid: str, paths: list[str], remapper: "Remapper"):
        self.uid = uid
        self.r = remapper
        self.record_target = False      # while the GUI records keys, they go to it, not the desktop
        self.devs = []
        for p in paths:
            try:
                self.devs.append(InputDevice(p))
            except OSError as ex:
                log.warning("cannot open %s: %s", p, ex)
        self.clone = UInput.from_device(*self.devs, name=f"Gearshift {uid}") if self.devs else None
        for d in self.devs:
            d.grab()
        self._stop = False
        self.thread = threading.Thread(target=self._loop, daemon=True, name=f"hook:{uid}")
        self.thread.start()

    def _loop(self):
        fds = {d.fd: d for d in self.devs}
        clone_fd = self.clone.fd if self.clone else None
        while not self._stop and fds:
            try:
                r, _, _ = select.select(list(fds) + ([clone_fd] if clone_fd is not None else []), [], [], 0.5)
            except (OSError, ValueError):
                break
            for fd in r:
                if fd == clone_fd:
                    self._forward_leds()
                    continue
                try:
                    for ev in fds[fd].read():
                        self._event(ev)
                except OSError:  # unplugged
                    fds.pop(fd, None)

    def _forward_leds(self):
        """Caps/Num lock LEDs are set on the virtual keyboard; pass them to the real one."""
        try:
            evs = self.clone.read()
        except OSError:
            return
        for ev in evs:
            if ev.type == e.EV_LED:
                for d in self.devs:
                    try:
                        d.write(e.EV_LED, ev.code, ev.value); d.write(e.EV_SYN, 0, 0)
                    except OSError:
                        pass

    def _event(self, ev):
        if self.record_target and ev.type == e.EV_KEY and self.r.recording is not None:
            name = name_of(ev.code)
            # Only keys. A receiver's input nodes can include a mouse paired to it (or the
            # keyboard's own pointer interface): swallowing BTN_LEFT took the click away
            # from the STOP button, so recording a macro could not be stopped.
            if name and name.startswith("KEY_"):
                if ev.value in (0, 1):
                    self.r.recording.append({"name": name, "down": ev.value == 1,
                                             "t": ev.sec + ev.usec / 1e6})
                return          # swallowed: Alt+F4 & co. never reach the compositor
        if ev.type == e.EV_KEY:
            name = name_of(ev.code)
            if name and ev.value == 1 and self.r.on_press:
                self.r.on_press(self.uid, name)
            if name and self.r.dispatch(self.uid, name, ev.value):
                return
        self.clone.write_event(ev)  # passthrough (incl. SYN)

    def close(self):
        self._stop = True
        for d in self.devs:
            try:
                d.ungrab(); d.close()
            except OSError:
                pass
        if self.clone:
            self.clone.close()


class Remapper:
    def __init__(self, get_macro, on_special):
        """on_special(uid, action_type, pressed) handles dpi_* and profile_cycle."""
        self.out = self._output()
        self.macros = MacroRunner(self.out, get_macro)
        self.on_special = on_special
        self.on_press = None        # set by the daemon: on_press(uid, button_name)
        self.hooks: dict[str, DeviceHook] = {}
        self.recording: list | None = None              # key events captured for the GUI
        self._rec_hooks: set[str] = set()               # hooks that exist only for recording
        self.record_errors: list[str] = []
        self.maps: dict[str, tuple[dict, dict]] = {}
        self.shift: dict[str, bool] = {}
        self.active: dict[tuple[str, str], dict] = {}   # (uid, button) -> action used at press
        self._lock = threading.Lock()

    def _output(self):
        return Output()

    def configure(self, uid: str, evdev_paths: list[str], assignments: dict, shifted: dict) -> None:
        with self._lock:
            self.maps[uid] = (assignments or {}, shifted or {})
            # only buttons that come through evdev need the grab; G-keys (G1..) and
            # diverted keys (CID_..) arrive over HID++, so a keyboard whose only
            # assignments are G-keys is never grabbed
            needs_hook = any(a.get("type", "default") != "default" and k.startswith(("BTN_", "KEY_"))
                             for k, a in list((assignments or {}).items()) + list((shifted or {}).items()))
            hook = self.hooks.get(uid)
            if needs_hook:
                self._rec_hooks.discard(uid)     # a recording hook the profile now needs stays
            elif uid in self._rec_hooks:
                return                           # still recording: record_stop() removes it
            if needs_hook and not hook and evdev_paths:
                try:
                    self.hooks[uid] = DeviceHook(uid, evdev_paths, self)
                except OSError as ex:
                    log.error("cannot hook %s: %s (is your user allowed to read /dev/input?)", uid, ex)
            elif not needs_hook and hook:
                hook.close()
                del self.hooks[uid]

    # ------------------------------------------------------------ recording
    def record_start(self, devices: dict[str, list[str]]) -> bool:
        """Grab these keyboards and collect their key events instead of passing them on,
        so a recorded shortcut (Alt+F4, Super ...) doesn't also act on the desktop."""
        with self._lock:
            self.recording = []
            self.record_errors = []
            for uid, paths in devices.items():
                if uid not in self.hooks and paths:
                    try:
                        self.hooks[uid] = DeviceHook(uid, paths, self)
                        self._rec_hooks.add(uid)
                    except OSError as ex:
                        log.warning("cannot record from %s: %s", uid, ex)
                        self.record_errors.append(f"can't grab {' '.join(paths)}: {ex}")
                        continue
                if uid in self.hooks:
                    self.hooks[uid].record_target = True
            return any(h.record_target for h in self.hooks.values())

    def record_take(self) -> list[dict]:
        with self._lock:
            if self.recording is None:
                return []
            out, self.recording = self.recording, []
            return out

    def record_stop(self) -> None:
        with self._lock:
            self.recording = None
            for h in self.hooks.values():
                h.record_target = False
            for uid in self._rec_hooks:
                hook = self.hooks.pop(uid, None)
                if hook:
                    hook.close()
            self._rec_hooks.clear()

    def forget(self, uid: str) -> None:
        with self._lock:
            hook = self.hooks.pop(uid, None)
            if hook:
                hook.close()
            self.maps.pop(uid, None)

    def dispatch(self, uid: str, button: str, value: int) -> bool:
        """Returns True if the event was consumed."""
        if value == 2:  # autorepeat
            return (uid, button) in self.active
        pressed = value == 1
        if pressed:
            normal, shifted = self.maps.get(uid, ({}, {}))
            table = shifted if self.shift.get(uid) and button in shifted else normal
            action = table.get(button)
            if not action or action.get("type", "default") == "default":
                return False
            self.active[(uid, button)] = action
        else:
            action = self.active.pop((uid, button), None)
            if action is None:
                return False
        self._run(uid, action, pressed)
        return True

    def _run(self, uid: str, a: dict, pressed: bool) -> None:
        t = a.get("type")
        try:
            if t == "disabled":
                pass
            elif t == "key":
                codes = [code_of(k) for k in a.get("keys", [])]
                for c in (codes if pressed else reversed(codes)):
                    self.out.key(c, 1 if pressed else 0)
            elif t == "mouse":
                self.out.key(code_of(a["button"]), 1 if pressed else 0)
            elif t == "media":
                self.out.key(code_of(a["key"]), 1 if pressed else 0)
            elif t == "macro":
                self.macros.handle(a.get("macro", ""), pressed)
            elif t == "command":
                if pressed and a.get("cmd"):
                    subprocess.Popen(shlex.split(a["cmd"]) if a.get("argv") else a["cmd"],
                                     shell=not a.get("argv"), start_new_session=True, **NO_CONSOLE)
            elif t == "gshift":
                self.shift[uid] = pressed
            else:
                self.on_special(uid, t, pressed)
        except Exception:
            log.exception("action %s failed", a)

    def close(self):
        self.macros.stop_all()
        for uid in list(self.hooks):
            self.forget(uid)


class ButtonSpy:
    """Reports button presses on devices that are *not* grabbed, without taking them
    over (the press still does its normal thing). Used by 'press a button to select it'."""

    def __init__(self, on_press):
        self.on_press = on_press
        self.devs: dict[str, list] = {}
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()

    def watch(self, uid: str, paths: list[str]) -> None:
        with self._lock:
            if uid in self.devs:
                return
            opened = []
            for p in paths:
                try:
                    d = InputDevice(p)
                    if e.EV_KEY in d.capabilities():
                        opened.append(d)
                    else:
                        d.close()
                except OSError:
                    pass
            self.devs[uid] = opened
            if not self._thread or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._loop, daemon=True, name="buttonspy")
                self._thread.start()

    def unwatch_all(self) -> None:
        with self._lock:
            for ds in self.devs.values():
                for d in ds:
                    try:
                        d.close()
                    except OSError:
                        pass
            self.devs.clear()
            self._stop.set()

    def _loop(self):
        while not self._stop.is_set():
            with self._lock:
                fds = {d.fd: (uid, d) for uid, ds in self.devs.items() for d in ds}
            if not fds:
                self._stop.wait(0.2)
                continue
            try:
                r, _, _ = select.select(list(fds), [], [], 0.2)
            except (OSError, ValueError):
                continue
            for fd in r:
                uid, d = fds[fd]
                try:
                    for ev in d.read():
                        if ev.type == e.EV_KEY and ev.value == 1:
                            n = name_of(ev.code)
                            if n:
                                self.on_press(uid, n)
                except OSError:
                    pass
