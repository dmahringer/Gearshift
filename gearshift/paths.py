"""Per-user file locations for the app and device service."""
import os
import sys

MACOS = sys.platform == "darwin"
WINDOWS = sys.platform == "win32"
BUNDLED = MACOS or WINDOWS       # one app that starts its own service, instead of a systemd user service
if MACOS:
    CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/Library/Application Support")),
                              "Gearshift")
    LOG_PATH = os.path.expanduser("~/Library/Logs/Gearshift/gearshiftd.log")
    RUNTIME_DIR = f"/tmp/gearshift-{os.getuid()}"
elif WINDOWS:
    CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser(r"~\AppData\Roaming")), "Gearshift")
    RUNTIME_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser(r"~\AppData\Local")), "Gearshift")
    LOG_PATH = os.path.join(RUNTIME_DIR, "gearshiftd.log")
else:
    LOG_PATH = None                # the journal
    CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "gearshift")
    RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")

LINUX_TOOLS = not BUNDLED        # PipeWire, for the mixer, software EQ and ChatMix

# Windows: a small file with the service's port and access token (see ipc.py)
SOCKET_PATH = os.path.join(RUNTIME_DIR, "service.json" if WINDOWS else "gearshift.sock")
