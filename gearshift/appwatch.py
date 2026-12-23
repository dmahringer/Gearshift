"""Which app is in front? Feeds per-app profiles.

Backends, tried in this order:
  hyprland   Hyprland IPC socket (focused window class/title)
  kwin       KDE Plasma 5/6: a tiny KWin script reports every focus change over D-Bus
  games      everything else (GNOME, Gamescope / Steam Game Mode, Sway, X11 ...):
             the most recently started running game (Steam/Proton game or Wine .exe)
macOS and Windows have one backend each (Windows: winapps.py).
The class names line up across backends: Proton games are steam_app_<id> everywhere.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time

from .paths import BUNDLED, MACOS, WINDOWS

log = logging.getLogger(__name__)


# ====================================================================== Hyprland
def _hypr_dir() -> str | None:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    candidates = []
    if sig:
        candidates += [os.path.join(runtime, "hypr", sig), os.path.join("/tmp/hypr", sig)]
    for base in (os.path.join(runtime, "hypr"), "/tmp/hypr"):
        if os.path.isdir(base):
            inst = sorted((os.path.join(base, d) for d in os.listdir(base)),
                          key=lambda p: os.path.getmtime(p), reverse=True)
            candidates += inst
    for c in candidates:
        if os.path.exists(os.path.join(c, ".socket2.sock")):
            return c
    return None


def hypr_request(cmd: str) -> str:
    d = _hypr_dir()
    if not d:
        raise RuntimeError("Hyprland is not running")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect(os.path.join(d, ".socket.sock"))
        s.sendall(cmd.encode())
        chunks = []
        while True:
            b = s.recv(65536)
            if not b:
                break
            chunks.append(b)
    return b"".join(chunks).decode("utf-8", "replace")


class HyprlandBackend:
    name = "hyprland"

    @staticmethod
    def available() -> bool:
        return _hypr_dir() is not None

    def windows(self) -> list[dict]:
        try:
            clients = json.loads(hypr_request("j/clients"))
        except Exception:
            return []
        return [{"class": c.get("class") or c.get("initialClass") or "", "title": c.get("title", "")}
                for c in clients]

    def run(self, emit) -> None:
        d = _hypr_dir()
        try:
            c = json.loads(hypr_request("j/activewindow"))
            emit(c.get("class", ""), c.get("title", ""))
        except Exception:
            pass
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.connect(os.path.join(d, ".socket2.sock"))
            buf = b""
            while True:
                data = s.recv(4096)
                if not data:
                    return
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    ev, _, payload = line.decode("utf-8", "replace").partition(">>")
                    if ev == "activewindow":
                        cls, _, title = payload.partition(",")
                        emit(cls, title)


# ====================================================================== KDE Plasma (KWin)
BUS_NAME = "io.github.gearshift.Watcher"
KWIN_SCRIPT = """
function report(w) {
    callDBus("%(bus)s", "/", "%(bus)s", "Focus",
             w ? String(w.resourceClass || "") : "", w ? String(w.caption || "") : "");
}
if (workspace.windowActivated) {            // Plasma 6
    workspace.windowActivated.connect(report);
    report(workspace.activeWindow);
} else {                                    // Plasma 5
    workspace.clientActivated.connect(report);
    report(workspace.activeClient);
}
""" % {"bus": BUS_NAME}


class KWinBackend:
    name = "kwin"

    @staticmethod
    def available() -> bool:
        try:
            from jeepney.bus_messages import message_bus
            from jeepney.io.blocking import open_dbus_connection
        except ImportError:
            return False
        try:
            with open_dbus_connection(bus="SESSION") as c:
                return bool(c.send_and_get_reply(message_bus.NameHasOwner("org.kde.KWin"), timeout=2).body[0])
        except Exception:
            return False

    def windows(self) -> list[dict]:
        return []    # KWin has no simple "list windows" call; recent focus history is used instead

    def run(self, emit) -> None:
        from jeepney import DBusAddress, HeaderFields, MessageType, new_method_call, new_method_return
        from jeepney.bus_messages import message_bus
        from jeepney.io.blocking import open_dbus_connection

        conn = open_dbus_connection(bus="SESSION")
        conn.send_and_get_reply(message_bus.RequestName(BUS_NAME, 4))   # 4 = do not queue
        path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "gearshift-kwin.js")
        with open(path, "w") as f:
            f.write(KWIN_SCRIPT)
        scripting = DBusAddress("/Scripting", bus_name="org.kde.KWin", interface="org.kde.kwin.Scripting")
        try:
            conn.send_and_get_reply(new_method_call(scripting, "unloadScript", "s", ("gearshift",)))
        except Exception:
            pass
        conn.send_and_get_reply(new_method_call(scripting, "loadScript", "ss", (path, "gearshift")))
        conn.send(new_method_call(scripting, "start"))   # don't wait: Focus calls may arrive first
        log.info("KWin focus script loaded")
        while True:
            msg = conn.receive()
            h = msg.header
            if h.message_type == MessageType.method_call and h.fields.get(HeaderFields.member) == "Focus":
                cls, title = (list(msg.body) + ["", ""])[:2]
                try:
                    conn.send(new_method_return(msg))
                except Exception:
                    pass
                emit(cls, title)


# ====================================================================== running games (fallback)
def _read(path: str) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


def _start_time(base: str) -> float:
    """Process start (clock ticks since boot), field 22 of /proc/<pid>/stat."""
    stat = _read(base + "/stat").decode("utf-8", "replace")
    try:
        return float(stat.rsplit(")", 1)[1].split()[19])
    except (IndexError, ValueError):
        return 0.0


def running_games() -> list[dict]:
    """Steam/Proton games (SteamAppId in their environment) and Wine .exe programs,
    newest first. Only the user's own processes are readable, which is all we need."""
    me = os.getuid()
    found: dict[str, tuple[float, str]] = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        base = f"/proc/{pid}"
        try:
            st = os.stat(base)
        except OSError:
            continue
        if st.st_uid != me:
            continue
        env = _read(base + "/environ")
        cmd = _read(base + "/cmdline").split(b"\0")[0].decode("utf-8", "replace")
        exe = os.path.basename(cmd.replace("\\", "/"))
        cls = None
        if b"SteamAppId=" in env or b"SteamGameId=" in env:
            ids = dict(kv.split(b"=", 1) for kv in env.split(b"\0") if kv.startswith((b"SteamAppId=", b"SteamGameId=")))
            appid = ids.get(b"SteamAppId", b"0").decode()
            if appid in ("", "0"):                       # non-Steam game launched through Steam
                appid = ids.get(b"SteamGameId", b"0").decode()
            if appid.isdigit() and appid != "0":
                cls = f"steam_app_{appid}"
        elif exe.lower().endswith(".exe") and exe.lower() not in _WINE_HELPERS:
            cls = exe.lower()                            # Lutris / Heroic / Bottles game
        if cls:
            t = _start_time(base)
            if cls not in found or t > found[cls][0]:
                found[cls] = (t, exe)
    return [{"class": c, "title": exe} for c, (t, exe) in sorted(found.items(), key=lambda kv: -kv[1][0])]


_WINE_HELPERS = {"wineserver.exe", "services.exe", "winedevice.exe", "plugplay.exe", "explorer.exe",
                 "svchost.exe", "rpcss.exe", "tabtip.exe", "conhost.exe", "start.exe", "winedbg.exe",
                 "steam.exe", "steamwebhelper.exe", "rundll32.exe", "wineboot.exe", "iexplore.exe"}


class GamesBackend:
    name = "games"

    @staticmethod
    def available() -> bool:
        return True

    def windows(self) -> list[dict]:
        return running_games()

    def run(self, emit, upgrade_to=(HyprlandBackend, KWinBackend)) -> None:
        n = 0
        while True:
            games = running_games()
            if games:
                emit(games[0]["class"], games[0]["title"])
            else:
                emit("", "")
            time.sleep(2)
            n += 1
            # the service can start before the desktop is up: switch once it is
            if upgrade_to and n % 5 == 0 and any(b.available() for b in upgrade_to):
                return


# ====================================================================== macOS
class MacOSBackend:
    name = "macos"

    def __init__(self):
        self._windows = []

    @staticmethod
    def _describe(app) -> dict:
        return {"class": str(app.bundleIdentifier() or ""), "title": str(app.localizedName() or "")}

    @classmethod
    def _running_apps(cls, workspace) -> list[dict]:
        from AppKit import NSApplicationActivationPolicyRegular

        return [cls._describe(app) for app in workspace.runningApplications()
                if app.activationPolicy() == NSApplicationActivationPolicyRegular and app.bundleIdentifier()]

    def windows(self) -> list[dict]:
        return self._windows

    def run(self, emit, shutdown: threading.Event) -> None:
        from AppKit import NSWorkspace
        from Foundation import NSDate, NSDefaultRunLoopMode, NSRunLoop
        from objc import autorelease_pool

        workspace = NSWorkspace.sharedWorkspace()
        run_loop = NSRunLoop.mainRunLoop()
        # AppKit delivers activation updates through the process's main run loop.
        # Polling the property from a Python worker leaves it at the initial app.
        while not shutdown.is_set():
            with autorelease_pool():
                app = workspace.frontmostApplication()
                info = self._describe(app) if app else {"class": "", "title": ""}
                self._windows = self._running_apps(workspace)
            emit(info["class"], info["title"])
            with autorelease_pool():
                if not run_loop.runMode_beforeDate_(NSDefaultRunLoopMode, NSDate.dateWithTimeIntervalSinceNow_(0.25)):
                    shutdown.wait(0.25)


# ====================================================================== watcher
class AppWatcher(threading.Thread):
    """Calls on_change(window_class, title) whenever the app in front changes."""

    def __init__(self, on_change, force: str | None = None):
        super().__init__(daemon=True, name="appwatch")
        self.on_change = on_change
        self.current = ("", "")
        self.force = force
        self.backend = None
        self.recent: list[dict] = []          # focus history, for the "add game" picker

    def _emit(self, cls: str, title: str) -> None:
        if cls:
            self.recent = [w for w in self.recent if w["class"] != cls][:24]
            self.recent.insert(0, {"class": cls, "title": title})
        if (cls, title) != self.current:
            self.current = (cls, title)
            self.on_change(cls, title)

    def pick_backend(self):
        if WINDOWS:
            from .winapps import WindowsBackend
            return WindowsBackend()
        order = [HyprlandBackend, KWinBackend, GamesBackend]
        if self.force:
            order = [b for b in order if b.name == self.force] + [GamesBackend]
        for b in order:
            if b.available():
                return b()
        return GamesBackend()

    def windows(self) -> list[dict]:
        seen, out = set(), []
        live = self.backend.windows() if self.backend else []
        for w in live + self.recent + ([] if BUNDLED else running_games()):
            if w["class"] and w["class"] not in seen:
                seen.add(w["class"])
                out.append(w)
        return out

    def run_macos(self, shutdown: threading.Event) -> None:
        self.backend = MacOSBackend()
        log.info("app detection: %s", self.backend.name)
        self.backend.run(self._emit, shutdown)

    def run(self) -> None:
        while True:
            self.backend = self.pick_backend()
            log.info("app detection: %s", self.backend.name)
            try:
                if isinstance(self.backend, GamesBackend) and self.force == "games":
                    self.backend.run(self._emit, upgrade_to=())
                else:
                    self.backend.run(self._emit)
            except Exception as e:
                log.debug("%s backend stopped: %s", self.backend.name, e)
            time.sleep(2)


# kept for older callers
def list_windows() -> list[dict]:
    if WINDOWS:
        from .winapps import WindowsBackend
        return WindowsBackend().windows()
    if MACOS:
        from AppKit import NSWorkspace
        from objc import autorelease_pool

        with autorelease_pool():
            return MacOSBackend._running_apps(NSWorkspace.sharedWorkspace())
    return HyprlandBackend().windows() if HyprlandBackend.available() else running_games()
