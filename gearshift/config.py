"""Profiles, per-app rules, macros. Stored as JSON in ~/.config/gearshift/config.json.

Schema (all keys optional except where noted):

{
  "default_profile": "Desktop",
  "locked_profile": null,                 # if set, ignore app switching (G Hub 'persistent profile')
  "profiles": {
    "Desktop": {
      "apps": [],                          # fnmatch patterns on window class, or "title:<regex>"
      "devices": {
        "<uid>": {
          "dpi_levels": [800, 1600, 3200], "dpi_index": 1, "dpi_shift": 400,
          "report_rate": 1000,
          "lighting": {"all": {"effect": "fixed", "color": "#00B4FF", "period": 3000, "brightness": 100},
                       # per zone: "<zone index>": {...same...}; single keys, over a fixed or off base:
                       "keys": {"KEY_W": "#FF2A2A"}},
          "assignments":       {"BTN_SIDE": {"type": "key", "keys": ["KEY_LEFTCTRL", "KEY_C"]}},
          "assignments_shift": {"BTN_SIDE": {"type": "media", "key": "KEY_PLAYPAUSE"}},
          "sidetone": 30, "eq": [4, 2, 0, 0, -2], "auto_off": 30          # headsets
        }
      }
    }
  },
  "macros": {
    "Reload spam": {"mode": "while_held", "steps": [{"tap": "KEY_R"}, {"delay": 40}]}
  },
  "mixer": {"enabled": true, "output": null, "chatmix": 0, "presets": {},
            "channels": {"chat": {"volume": 80, "preset": "Voice clarity", "eq": [...]},
                         "game": {"spatial": true}},
            "apps": {"discord": "chat", "firefox": "media"}}
}
"""
from __future__ import annotations

import copy
import fnmatch
import json
import os
import re
import tempfile
import threading

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "gearshift")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_DEVICE = {
    "dpi_levels": [800, 1600, 3200],
    "dpi_index": 1,
    "dpi_shift": 400,
    "report_rate": 1000,
    "lighting": {},          # empty = leave the device's own lighting alone
    "assignments": {},
    "assignments_shift": {},
    # headsets; None = leave the headset's own value alone
    "sidetone": None,        # 0..100
    "eq": None,              # dB per band, as many values as the headset has bands
    "auto_off": None,        # minutes, 0 = never
    "anc": None,             # "off" | "transparency" | "on" (noise cancelling)
    "transparency": None,    # 1..10, how much of the room you hear in transparency mode
    "chatmix": None,         # True: the ChatMix dial balances Game and Chat outputs
}

DEFAULT_CONFIG = {
    "default_profile": "Desktop",
    "locked_profile": None,
    "profiles": {"Desktop": {"apps": [], "devices": {}}},
    "macros": {},
    # the mixer (Game, Chat, Media, Aux, Mic) is the same in every profile
    "mixer": {
        "enabled": False,
        "output": None,      # node.name of the output device for every channel; None = the default
        # "master", "game", "chat", "media", "aux", "mic" -> {"volume": 0..100, "mute": bool,
        #   "eq": [10 bands {type, freq, gain, q, on}] | None, "preset": name | None,
        #   "device": node.name | None (= the mixer's output / the default input),
        #   "spatial": {"on", "mode", "immersion", "distance", "front", "side", "rear"} (Game, Media),
        #   "stream_volume": 0..100, "stream_mute": bool (streamer mode),
        #   "processing": {"suppress": bool, "gate": bool, "threshold": dBFS} (Mic)}
        "channels": {},
        "chatmix": 0,        # -100 only Game .. 0 both .. 100 only Chat
        "apps": {},          # app -> output channel it is sent to
        "presets": {},       # name -> {"kind": "output" | "mic", "bands": [...]}: the user's own
        "streamer": False,   # a second mix of every channel: "Stream (Gearshift)", for OBS
    },
}

ACTION_TYPES = [
    "default",     # button does what it normally does
    "disabled",
    "key",         # {"keys": [...]} pressed together
    "mouse",       # {"button": "BTN_LEFT"}
    "media",       # {"key": "KEY_PLAYPAUSE"}
    "macro",       # {"macro": "<name>"}
    "command",     # {"cmd": "shell command"}
    "dpi_up", "dpi_down", "dpi_cycle", "dpi_shift",
    "gshift",      # hold to use assignments_shift
    "profile_cycle",
]


def bank_key(bank: int, key: str) -> str:
    """Assignment name of a G-key in an M-key bank: M1 keeps the plain name ("G1") so
    older profiles keep working; M2 and up are stored as "M2/G1"."""
    return key if bank <= 1 else f"M{bank}/{key}"


def key_base(lighting: dict, primary: int) -> dict | None:
    """The spec under the per-key colours: the primary zone's, if it is fixed or off. The
    firmware shows an animation instead of key colours, and "device default" is its own."""
    spec = lighting.get(str(primary)) or lighting.get("all") or {}
    return spec if spec.get("effect") in ("fixed", "off") else None


class Config:
    def __init__(self, path: str = CONFIG_PATH):
        self.path = path
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self) -> dict:
        try:
            with open(self.path) as f:
                data = json.load(f)
        except FileNotFoundError:
            return copy.deepcopy(DEFAULT_CONFIG)
        except json.JSONDecodeError:
            os.replace(self.path, self.path + ".broken")
            return copy.deepcopy(DEFAULT_CONFIG)
        for k, v in DEFAULT_CONFIG.items():
            data.setdefault(k, copy.deepcopy(v))
        # 0.1/0.2 wrote this default lighting into every device it saw; treat it as "not set"
        old_default = {"all": {"effect": "fixed", "color": "#00B4FF", "period": 3000, "brightness": 100}}
        for prof in data["profiles"].values():
            for dev in prof.get("devices", {}).values():
                if dev.get("lighting") == old_default:
                    dev["lighting"] = {}
        if data["default_profile"] not in data["profiles"]:
            data["profiles"][data["default_profile"]] = {"apps": [], "devices": {}}
        return data

    def save(self) -> None:
        with self.lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".config-")
            with os.fdopen(fd, "w") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.path)

    def replace(self, data: dict) -> None:
        with self.lock:
            for k, v in DEFAULT_CONFIG.items():
                data.setdefault(k, copy.deepcopy(v))
            self.data = data
            self.save()

    def migrate_uid(self, new: str, olds: list[str]) -> bool:
        """Move settings stored under an older device id to the current one."""
        changed = False
        with self.lock:
            for prof in self.data["profiles"].values():
                devs = prof.setdefault("devices", {})
                if new in devs:
                    continue
                for old in olds:
                    if old in devs:
                        devs[new] = devs.pop(old)
                        changed = True
                        break
            if changed:
                self.save()
        return changed

    def rename_buttons(self, uid: str, renames: dict[str, str]) -> bool:
        """Move a device's assignments from old button names to new ones, in every profile and
        both layers. If the new name already has an assignment, that one wins."""
        changed = False
        with self.lock:
            for prof in self.data["profiles"].values():
                dev = prof.get("devices", {}).get(uid)
                if not dev:
                    continue
                for layer in ("assignments", "assignments_shift"):
                    table = dev.get(layer) or {}
                    for old, new in renames.items():
                        if old in table:
                            action = table.pop(old)
                            changed = True
                            if new not in table or table[new].get("type", "default") == "default":
                                table[new] = action
            if changed:
                self.save()
        return changed

    def reset_device(self, uid: str, profile: str) -> bool:
        """Forget everything set for a device in one profile: it goes back to defaults."""
        with self.lock:
            devs = self.data["profiles"].get(profile, {}).get("devices", {})
            if uid not in devs:
                return False
            del devs[uid]
            self.save()
            return True

    # -- lookups ----------------------------------------------------------
    def device_settings(self, profile: str, uid: str) -> dict:
        """Settings of a device in a profile, falling back to the default profile, then defaults."""
        with self.lock:
            prof = self.data["profiles"].get(profile, {})
            base = self.data["profiles"].get(self.data["default_profile"], {})
            s = prof.get("devices", {}).get(uid) or base.get("devices", {}).get(uid) or {}
            out = copy.deepcopy(DEFAULT_DEVICE)
            out.update(copy.deepcopy(s))
            return out

    def profile_for(self, wclass: str, title: str) -> str:
        with self.lock:
            if self.data.get("locked_profile") in self.data["profiles"]:
                return self.data["locked_profile"]
            wclass_l = (wclass or "").lower()
            for name, prof in self.data["profiles"].items():
                for pat in prof.get("apps", []):
                    if pat.startswith("title:"):
                        try:
                            if re.search(pat[6:], title or "", re.I):
                                return name
                        except re.error:
                            continue
                    elif fnmatch.fnmatchcase(wclass_l, pat.lower()):
                        return name
            return self.data["default_profile"]

    def macro(self, name: str) -> dict | None:
        return self.data.get("macros", {}).get(name)

    def profile_names(self) -> list[str]:
        return list(self.data["profiles"])
