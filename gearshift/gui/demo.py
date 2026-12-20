"""Fake daemon for `gearshift --demo` and screenshots."""
import copy

from ..config import DEFAULT_CONFIG
from ..hidpp.features import PERKEY_NAMES

MOUSE = {
    "uid": "c547:01", "name": "G502 X PLUS", "kind": "mouse", "wireless": True,
    "features": [], "dpi": {"values": [], "min": 100, "max": 25600, "step": 50},
    "report_rates": [125, 250, 500, 1000],
    "zones": [{"index": 0, "location": "primary", "effects": ["off", "fixed", "cycle", "breathing"]},
              {"index": 1, "location": "logo", "effects": ["off", "fixed", "cycle", "breathing"]}],
    "battery": {"percent": 78, "charging": False, "full": False}, "dpi_index": 1, "gkeys": 0,
    "button_names": ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA", "BTN_FORWARD", "BTN_BACK",
                     "BTN_TASK", "BTN_0", "BTN_0x118", "BTN_0x119"],
    "seen_buttons": ["BTN_FORWARD", "BTN_BACK"],
}
KEYBOARD = {
    "uid": "c33e:ff", "name": "G915 TKL", "kind": "keyboard", "wireless": False, "features": [], "dpi": None,
    "report_rates": [], "zones": [{"index": 0, "location": "primary", "effects": ["off", "fixed", "breathing"]},
                                  {"index": 1, "location": "logo", "effects": ["off", "fixed", "breathing"]}],
    "battery": {"percent": 41, "charging": True, "full": False}, "dpi_index": 0, "gkeys": 5, "mkeys": 3, "mr_key": True,
    "mbank": 1, "button_names": [],
    "perkey": [n for n in dict.fromkeys(PERKEY_NAMES.values()) if "_KP" not in n and n != "KEY_NUMLOCK"],
}
HEADSET = {
    "uid": "sn-0ab57330", "name": "G733", "kind": "headset", "wireless": True, "features": [], "dpi": None,
    "report_rates": [], "zones": [{"index": 0, "location": "primary", "effects": ["off", "fixed", "cycle", "breathing"]},
                                  {"index": 1, "location": "logo", "effects": ["off", "fixed", "cycle", "breathing"]}],
    "battery": {"percent": 63, "charging": False, "full": False},
    "dpi_index": 0, "gkeys": 0, "button_names": [],
    "audio": {"sidetone": True, "auto_off": True,
              "eq": {"bands": [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000], "min": -12, "max": 12,
                     "software": True}},
}

ARCTIS = {
    "uid": "ss-12e0", "name": "Arctis Nova Pro Wireless", "kind": "headset", "vendor": "steelseries",
    "wireless": True, "features": [], "dpi": None, "report_rates": [], "zones": [],
    "battery": {"percent": 75, "charging": False, "full": False, "spare": 100},
    "dpi_index": 0, "gkeys": 0, "button_names": [], "chatmix": {"game": 100, "chat": 64},
    "audio": {"sidetone": True, "sidetone_steps": 4, "auto_off": True,
              "auto_off_choices": [0, 1, 5, 10, 15, 30, 60], "anc": True, "chatmix": True,
              "eq": {"bands": [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000], "min": -10, "max": 10}},
}


class DemoClient:
    def __init__(self):
        self.config = copy.deepcopy(DEFAULT_CONFIG)
        self.config["profiles"]["Counter-Strike 2"] = {"apps": ["steam_app_730", "cs2"], "devices": {
            "c547:01": {"dpi_levels": [400, 800, 1600], "dpi_index": 0, "dpi_shift": 200,
                        "lighting": {"all": {"effect": "fixed", "color": "#FF3D5A", "period": 3000,
                                             "brightness": 100}},
                        "assignments": {"BTN_SIDE": {"type": "key", "keys": ["KEY_V"]},
                                        "BTN_FORWARD": {"type": "dpi_shift"}}},
            "c33e:ff": {"lighting": {"all": {"effect": "fixed", "color": "#FF3D5A", "period": 3000,
                                             "brightness": 100},
                                     "keys": {k: "#FFFFFF" for k in ("KEY_W", "KEY_A", "KEY_S", "KEY_D")}}}}}
        self.config["profiles"]["Blender"] = {"apps": ["blender"], "devices": {}}
        self.config["macros"] = {"Quick build": {"mode": "once", "steps": [{"tap": "KEY_Q"}, {"delay": 30},
                                                                            {"tap": "KEY_E"}]}}
        from ..mixer import PRESETS
        voice = copy.deepcopy(PRESETS["output"]["Voice clarity"])
        self.config["mixer"].update({
            "enabled": True, "chatmix": 0,
            "channels": {"chat": {"volume": 80, "preset": "Voice clarity", "eq": voice},
                         "game": {"preset": "Footsteps", "eq": copy.deepcopy(PRESETS["output"]["Footsteps"]),
                                  "spatial": {"on": True, "mode": "headphone", "immersion": 30, "distance": 20}},
                         "aux": {"volume": 70, "mute": True},
                         "mic": {"preset": "Clear voice", "eq": copy.deepcopy(PRESETS["mic"]["Clear voice"]),
                                 "processing": {"suppress": True, "gate": True, "threshold": -48},
                                 "stream_volume": 90},
                         "media": {"volume": 55, "device": "alsa_output.pci-0000_0c_00.4.analog-stereo",
                                   "stream_mute": True}},
            "apps": {"discord": "chat", "firefox": "media", "spotify": "media", "obs": "aux"}})
        self.status = {"profile": "Desktop", "locked": None, "window": {"class": "kitty", "title": "zsh"},
                       "devices": [MOUSE, KEYBOARD, HEADSET, ARCTIS], "remap": True,
                       "app_detection": "kwin", "errors": []}

    press = {"seq": 0, "uid": None, "name": None}

    def fake_press(self, uid, name):
        self.press = {"seq": self.press["seq"] + 1, "uid": uid, "name": name}

    def call(self, cmd, **a):
        if cmd == "status":
            st = copy.deepcopy(self.status)
            st["locked"] = self.config.get("locked_profile")
            return st
        if cmd == "get_config":
            return copy.deepcopy(self.config)
        if cmd == "set_config":
            self.config = copy.deepcopy(a["config"])
            return {"ok": True}
        if cmd == "list_windows":
            return {"windows": [{"class": "kitty", "title": "zsh"},
                                {"class": "cs2", "title": "Counter-Strike 2"},
                                {"class": "firefox", "title": "Mozilla Firefox"}]}
        if cmd == "mixer_status":
            return self.mixer_status()
        if cmd == "poll_button":
            return self.press
        if cmd == "record_start":
            return {"ok": False, "reason": "demo mode, no real keyboards"}
        if cmd == "reset_device":
            self.config["profiles"].get(a.get("profile"), {}).get("devices", {}).pop(a["uid"], None)
            for d in self.status["devices"]:
                if d["uid"] == a["uid"]:
                    d["seen_buttons"] = []
            return {"ok": True}
        return {"ok": True}

    STREAMS = [("cs2", "Counter-Strike 2", ""), ("discord", "Discord", "Voice"),
               ("firefox", "Firefox", "YouTube"), ("spotify", "Spotify", "Spotify")]

    def mixer_status(self):
        m = self.config.get("mixer") or {}
        on = bool(m.get("enabled"))
        streams = [{"id": 100 + i, "app": app, "label": label, "media": media,
                    "channel": (m.get("apps") or {}).get(app, "game"), "device": None}
                   for i, (app, label, media) in enumerate(self.STREAMS)] if on else []
        if on:
            streams.append({"id": 120, "app": "steam", "label": "Steam", "media": "", "channel": None,
                            "device": "G733 Gaming Headset"})
        g733, speakers = "alsa_output.usb-Logitech_G733", "alsa_output.pci-0000_0c_00.4.analog-stereo"
        devs = {}
        if on:
            for ch in ("game", "chat", "media", "aux", "mic"):
                c = (m.get("channels") or {}).get(ch) or {}
                devs[ch] = c.get("device") or (m.get("output") if ch != "mic" else None) or \
                    ("alsa_input.usb-Logitech_G733" if ch == "mic" else g733)
        return {"available": True, "running": on, "devices": devs,
                "outputs": [{"name": g733, "description": "G733 Gaming Headset"},
                            {"name": "gearshift_eq_sn_0ab57330", "description": "G733 (Gearshift EQ)"},
                            {"name": speakers, "description": "Speakers"}],
                "inputs": [{"name": "alsa_input.usb-Logitech_G733", "description": "G733 Gaming Headset Mono"},
                           {"name": "alsa_input.pci-0000_0c_00.4.analog-stereo", "description": "Line In"}],
                "streams": streams, "dial": None, "suppressor": True, "can_stream": True,
                "streamer": bool(m.get("streamer")), "demo": True}
