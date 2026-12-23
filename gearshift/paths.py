"""Per-user file locations for the app and device service."""
import os
import sys

MACOS = sys.platform == "darwin"
if MACOS:
    CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/Library/Application Support")),
                              "Gearshift")
    LOG_PATH = os.path.expanduser("~/Library/Logs/Gearshift/gearshiftd.log")
    RUNTIME_DIR = f"/tmp/gearshift-{os.getuid()}"
else:
    CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "gearshift")
    RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")

SOCKET_PATH = os.path.join(RUNTIME_DIR, "gearshift.sock")
