"""HID++ 2.0 feature wrappers used by Gearshift.

Feature ids and parameter layouts follow the public HID++ 2.0 docs and
what Solaar / libratbag implement. Anything a device does not support
raises FeatureMissing, so callers can probe safely.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .device import FeatureMissing, HidppDevice, HidppError

F_ROOT = 0x0000
F_FEATURE_SET = 0x0001
F_FW_INFO = 0x0003
F_NAME = 0x0005
F_BATTERY_STATUS = 0x1000
F_BATTERY_VOLTAGE = 0x1001
F_UNIFIED_BATTERY = 0x1004
F_ADC_MEASUREMENT = 0x1F20      # headsets: battery voltage, active/inactive, auto power-off
F_REPROG_KEYS = (0x1B04, 0x1B03, 0x1B02, 0x1B01, 0x1B00)   # newest first
F_REPROG_KEYS_V4 = 0x1B04
F_ADJUSTABLE_DPI = 0x2201
F_EXT_ADJUSTABLE_DPI = 0x2202   # 2023 and later mice (PRO X 2 ...)
F_REPORT_RATE = 0x8060
F_EXT_REPORT_RATE = 0x8061
F_COLOR_LED_EFFECTS = 0x8070
F_RGB_EFFECTS = 0x8071
F_PER_KEY_LIGHTING_V2 = 0x8081
F_ONBOARD_PROFILES = 0x8100

DEVICE_TYPES = {
    0: "keyboard", 1: "remote", 2: "numpad", 3: "mouse", 4: "touchpad",
    5: "trackball", 6: "presenter", 7: "receiver", 8: "headset", 9: "webcam",
    10: "wheel", 11: "joystick", 12: "gamepad", 13: "dock", 14: "speaker",
    15: "microphone",
}


# ---------------------------------------------------------------- identity
def device_name(dev: HidppDevice) -> str:
    length = dev.call(F_NAME, 0)[0]
    name = b""
    while len(name) < length:
        name += dev.call(F_NAME, 1, len(name))[: length - len(name)]
    return name.decode("utf-8", "replace").strip("\0 ")


def device_kind(dev: HidppDevice) -> str:
    try:
        return DEVICE_TYPES.get(dev.call(F_NAME, 2)[0], "device")
    except (HidppError, FeatureMissing):
        return "device"


# ---------------------------------------------------------------- battery
@dataclass
class Battery:
    percent: int | None
    charging: bool
    full: bool = False
    from_voltage: bool = False      # percent is worked out from the cell voltage
    mv: int | None = None           # that voltage


# Li-ion discharge curve (mV, %) as Logitech G mice report it; between two points the
# percentage is interpolated, so it moves in 1 % steps instead of jumping by ten.
_VOLTAGE_CURVE = [(4186, 100), (4067, 90), (3989, 80), (3922, 70), (3859, 60), (3811, 50),
                  (3778, 40), (3751, 30), (3717, 20), (3671, 10), (3646, 5), (3579, 2), (3500, 0)]


def _voltage_to_percent(mv: int) -> int:
    if mv >= _VOLTAGE_CURVE[0][0]:
        return 100
    for (v_hi, p_hi), (v_lo, p_lo) in zip(_VOLTAGE_CURVE, _VOLTAGE_CURVE[1:]):
        if mv >= v_lo:
            return round(p_lo + (p_hi - p_lo) * (mv - v_lo) / (v_hi - v_lo))
    return 0


def unified_battery(r: bytes) -> Battery:
    """0x1004 fn 1 answer or event: [state of charge %, level flags, charging status, ...].
    Charging status 1 = charging, 2 = charging slowly, 3 = full."""
    return Battery(r[0], r[2] in (1, 2), r[2] == 3)


def battery_status(r: bytes) -> Battery:
    """0x1000 fn 0 answer or event: [level %, next level %, status]. Status 1 = charging,
    2 = almost full, 3 = full."""
    return Battery(r[0] or None, r[2] in (1, 2), r[2] == 3)


def battery_voltage(r: bytes) -> Battery:
    """0x1001 fn 0 answer or event: [voltage mV (BE16), flags]. Flag bit 7 = on external
    power; then bits 0-2 are the charge state: 0 charging, 1 full, 2 stopped, 7 error."""
    mv, flags = struct.unpack(">H", r[:2])[0], r[2]
    power = bool(flags & 0x80)
    full = power and (flags & 0x07) == 1
    return Battery(100 if full else _voltage_to_percent(mv), power and not full, full, True, mv)


BATTERY_READERS = {F_UNIFIED_BATTERY: (1, unified_battery), F_BATTERY_STATUS: (0, battery_status),
                   F_BATTERY_VOLTAGE: (0, battery_voltage)}


def battery(dev: HidppDevice) -> Battery | None:
    for fid, (fn, parse) in BATTERY_READERS.items():
        if dev.has(fid):
            return parse(dev.call(fid, fn))
    if dev.has(F_ADC_MEASUREMENT):
        return adc_battery(dev.call(F_ADC_MEASUREMENT, 0))
    return None


def adc_battery(r: bytes) -> Battery | None:
    """0x1F20 answer or notification: [voltage mV (BE16), flags]. Flag bit 0 = the headset
    is on and linked, bit 1 = charging. A headset that is off (its dongle still answers)
    reports no flags: no battery to show then."""
    mv, flags = struct.unpack(">H", r[:2])[0], r[2]
    if not flags & 0x01:
        return None
    return Battery(_voltage_to_percent(mv), bool(flags & 0x02), from_voltage=True, mv=mv)


def adc_active(r: bytes) -> bool:
    return bool(r[2] & 0x01)


# ---------------------------------------------------------------- onboard profiles
ONBOARD_MODE = 1
HOST_MODE = 2


def unit_id(dev: HidppDevice) -> str | None:
    """Device serial (0x0003 getDeviceInfo bytes 1-4). Same over receiver, cable and Bluetooth."""
    if not dev.has(F_FW_INFO):
        return None
    uid = dev.call(F_FW_INFO, 0)[1:5]
    return uid.hex() if any(uid) and uid != b"\xff\xff\xff\xff" else None


def model_ids(dev: HidppDevice) -> tuple[list[str], int]:
    """The model's product ids, one per way to connect it, and which colour variant it is."""
    if not dev.has(F_FW_INFO):
        return [], 0
    r = dev.call(F_FW_INFO, 0)
    ids = [r[i:i + 2].hex() for i in (7, 9, 11)]
    return [i for i in ids if i not in ("0000", "ffff")], r[13]


def get_onboard_mode(dev: HidppDevice) -> int | None:
    if not dev.has(F_ONBOARD_PROFILES):
        return None
    return dev.call(F_ONBOARD_PROFILES, 2)[0]


def set_onboard_mode(dev: HidppDevice, mode: int) -> None:
    """HOST_MODE lets the computer drive DPI / report rate / lighting live."""
    if dev.has(F_ONBOARD_PROFILES):
        dev.call(F_ONBOARD_PROFILES, 1, mode)


# ---------------------------------------------------------------- DPI
@dataclass
class DpiCaps:
    values: list[int] = field(default_factory=list)   # explicit list, or
    min: int = 0                                        # range min..max/step
    max: int = 0
    step: int = 0
    ranges: list[list[int]] = field(default_factory=list)   # [lo, hi, step] each, if the step varies

    def clamp(self, dpi: int) -> int:
        if self.values:
            return min(self.values, key=lambda v: abs(v - dpi))
        dpi = max(self.min, min(self.max, dpi))
        lo, hi, step = next((r for r in self.ranges if dpi <= r[1]), (self.min, self.max, self.step))
        if step:
            dpi = min(hi, lo + round((dpi - lo) / step) * step)
        return dpi


def _ext_dpi_words(dev: HidppDevice, sensor: int) -> list[int]:
    """The 0x2202 DPI list comes in pages of 13 bytes, so a word can span two of them."""
    data = b""
    for page in range(16):
        data += dev.call(F_EXT_ADJUSTABLE_DPI, 2, sensor, 0, page)[3:16]
        words = [w for (w,) in struct.iter_unpack(">H", data[: len(data) // 2 * 2])]
        if 0 in words:
            return words[: words.index(0)]
    return words


def dpi_caps(dev: HidppDevice, sensor: int = 0) -> DpiCaps | None:
    """List encoding: 2-byte BE words; a word 0xE000|step means 'range with this step'
    between the previous and next value. A 0 word terminates. None: no adjustable DPI."""
    if dev.has(F_ADJUSTABLE_DPI):
        r = dev.call(F_ADJUSTABLE_DPI, 1, sensor)
        words = [struct.unpack(">H", r[i:i + 2])[0] for i in range(1, 15, 2)]
        words = words[: words.index(0)] if 0 in words else words
    elif dev.has(F_EXT_ADJUSTABLE_DPI):
        words = _ext_dpi_words(dev, sensor)
    else:
        return None
    caps = DpiCaps()
    ranges = [[words[i - 1], words[i + 1], w & 0x1FFF] for i, w in enumerate(words) if w >> 13 == 0b111]
    if len(ranges) > 1:
        # one even step for the DPI scale; clamp() then picks what the sensor can do
        return DpiCaps(min=ranges[0][0], max=ranges[-1][1], step=50, ranges=ranges)
    if any(w >> 13 == 0b111 for w in words):
        for i, w in enumerate(words):
            if w >> 13 == 0b111:
                caps.min, caps.step, caps.max = words[i - 1], w & 0x1FFF, words[i + 1]
                break
    else:
        caps.values = words
    return caps


def get_dpi(dev: HidppDevice, sensor: int = 0) -> int:
    r = dev.call(F_ADJUSTABLE_DPI, 2, sensor) if dev.has(F_ADJUSTABLE_DPI) else \
        dev.call(F_EXT_ADJUSTABLE_DPI, 5, sensor)
    return struct.unpack(">H", r[1:3])[0]


def set_dpi(dev: HidppDevice, dpi: int, sensor: int = 0) -> None:
    if dev.has(F_ADJUSTABLE_DPI):
        dev.call(F_ADJUSTABLE_DPI, 3, sensor, struct.pack(">H", dpi))
        return
    # X, Y and lift-off distance are written together: same DPI both ways, lift-off unchanged
    has_y = dev.call(F_EXT_ADJUSTABLE_DPI, 1, sensor)[2] & 0x01
    lod = dev.call(F_EXT_ADJUSTABLE_DPI, 5, sensor)[9]
    dev.call(F_EXT_ADJUSTABLE_DPI, 6, sensor, struct.pack(">HHB", dpi, dpi if has_y else 0, lod), long=True)


# ---------------------------------------------------------------- report rate
# Extended (0x8061) index -> Hz
EXT_RATES = {0: 125, 1: 250, 2: 500, 3: 1000, 4: 2000, 5: 4000, 6: 8000}


def report_rates(dev: HidppDevice) -> list[int]:
    if dev.has(F_EXT_REPORT_RATE):
        mask = struct.unpack(">H", dev.call(F_EXT_REPORT_RATE, 1)[:2])[0]
        return [hz for i, hz in EXT_RATES.items() if mask & (1 << i)]
    if dev.has(F_REPORT_RATE):
        mask = dev.call(F_REPORT_RATE, 0)[0]
        return sorted({1000 // (i + 1) for i in range(8) if mask & (1 << i)})
    return []


def get_report_rate(dev: HidppDevice) -> int | None:
    if dev.has(F_EXT_REPORT_RATE):
        return EXT_RATES.get(dev.call(F_EXT_REPORT_RATE, 2)[0])
    if dev.has(F_REPORT_RATE):
        ms = dev.call(F_REPORT_RATE, 1)[0]
        return 1000 // ms if ms else None
    return None


def set_report_rate(dev: HidppDevice, hz: int) -> None:
    if dev.has(F_EXT_REPORT_RATE):
        idx = {v: k for k, v in EXT_RATES.items()}[hz]
        dev.call(F_EXT_REPORT_RATE, 3, idx)
    elif dev.has(F_REPORT_RATE):
        dev.call(F_REPORT_RATE, 2, max(1, 1000 // hz))


# ---------------------------------------------------------------- lighting
EFFECT_OFF = 0x0000
EFFECT_STATIC = 0x0001
EFFECT_PULSE = 0x0002
EFFECT_CYCLE = 0x0003
EFFECT_BREATHE = 0x000A
EFFECT_RIPPLE = 0x000B
EFFECT_NAMES = {EFFECT_OFF: "off", EFFECT_STATIC: "fixed", EFFECT_PULSE: "pulse",
                EFFECT_CYCLE: "cycle", EFFECT_BREATHE: "breathing", EFFECT_RIPPLE: "ripple"}
ZONE_LOCATIONS = {0: "zone", 1: "primary", 2: "logo", 3: "left side", 4: "right side",
                  5: "combined", 6: "primary 1", 7: "primary 2", 8: "primary 3",
                  9: "primary 4", 10: "primary 5", 11: "primary 6"}


@dataclass
class LightZone:
    index: int
    location: str
    effects: dict[int, int]   # effect id -> effect index on this zone
    feature: int              # F_COLOR_LED_EFFECTS or F_RGB_EFFECTS


def effect_params(effect: int, color: tuple[int, int, int], period_ms: int = 3000,
                  brightness: int = 100) -> bytes:
    r, g, b = color
    p = bytearray(10)
    if effect == EFFECT_STATIC:
        p[0:3] = bytes((r, g, b))
    elif effect == EFFECT_PULSE:
        p[0:3] = bytes((r, g, b)); p[3] = 0x80
    elif effect == EFFECT_CYCLE:
        p[5:7] = struct.pack(">H", period_ms); p[7] = brightness
    elif effect == EFFECT_BREATHE:
        p[0:3] = bytes((r, g, b)); p[3:5] = struct.pack(">H", period_ms); p[5] = 0; p[6] = brightness
    elif effect == EFFECT_RIPPLE:
        p[0:3] = bytes((r, g, b)); p[4:6] = struct.pack(">H", period_ms)
    return bytes(p)


def light_zones(dev: HidppDevice) -> list[LightZone]:
    zones: list[LightZone] = []
    if dev.has(F_COLOR_LED_EFFECTS):
        count = dev.call(F_COLOR_LED_EFFECTS, 0)[0]
        for z in range(count):
            info = dev.call(F_COLOR_LED_EFFECTS, 1, z)
            loc = struct.unpack(">H", info[1:3])[0]
            n = info[3]
            effects = {}
            for e in range(n):
                ei = dev.call(F_COLOR_LED_EFFECTS, 2, z, e)
                effects[struct.unpack(">H", ei[2:4])[0]] = e
            zones.append(LightZone(z, ZONE_LOCATIONS.get(loc, f"zone {z}"), effects, F_COLOR_LED_EFFECTS))
    elif dev.has(F_RGB_EFFECTS):
        info = dev.call(F_RGB_EFFECTS, 0, 0xFF, 0xFF, 0x00)
        count = info[2]
        for c in range(count):
            ci = dev.call(F_RGB_EFFECTS, 0, c, 0xFF, 0x00)
            loc = struct.unpack(">H", ci[2:4])[0]
            n = ci[4]
            effects = {}
            for e in range(n):
                ei = dev.call(F_RGB_EFFECTS, 0, c, e, 0x00)
                effects[struct.unpack(">H", ei[2:4])[0]] = e
            zones.append(LightZone(c, ZONE_LOCATIONS.get(loc, f"zone {c}"), effects, F_RGB_EFFECTS))
    return zones


def lighting_sw_control(dev: HidppDevice, on: bool) -> None:
    """RGB-effects devices (G915, G815, newer mice) ignore lighting commands until the
    host takes control, and go back to their own lighting when it lets go.
    Same request Solaar sends: function 5, [0x01 = set, 0x01 = host / 0x00 = device]."""
    if dev.has(F_RGB_EFFECTS):
        dev.call(F_RGB_EFFECTS, 5, 0x01, 0x01 if on else 0x00)


# ---------------------------------------------------------------- per-key lighting (0x8081)
def perkey_ids(dev: HidppDevice) -> list[int]:
    """Key ids present on the device: three pages of bitmaps from getInfo."""
    ids: list[int] = []
    for page in range(3):
        r = dev.call(F_PER_KEY_LIGHTING_V2, 0, 0x00, page, 0x00)
        bitmap = r[2:16]
        for byte_i, b in enumerate(bitmap):
            for bit in range(8):
                if b & (1 << bit):
                    ids.append(page * 112 + byte_i * 8 + bit)
    return [i for i in ids if 0 < i < 256]


def _perkey_names() -> dict[int, str]:
    """Key id -> evdev name. Up to 111 the id is the key's USB HID usage minus 3; the rest is
    the G915's, as in Solaar and OpenRGB. Ids we have no name for only get the base colour."""
    names = {i: f"KEY_{chr(64 + i)}" for i in range(1, 27)}                     # A-Z
    names.update({27 + i: f"KEY_{(i + 1) % 10}" for i in range(10)})            # 1-9, 0
    names.update({54 + i: f"KEY_F{i}" for i in range(1, 13)})
    names.update({85 + i: f"KEY_KP{i}" for i in range(1, 10)})
    names.update(enumerate(("KEY_ENTER", "KEY_ESC", "KEY_BACKSPACE", "KEY_TAB", "KEY_SPACE", "KEY_MINUS",
                            "KEY_EQUAL", "KEY_LEFTBRACE", "KEY_RIGHTBRACE",
                            "KEY_BACKSLASH", "KEY_BACKSLASH",                  # US backslash, ISO # by Enter
                            "KEY_SEMICOLON", "KEY_APOSTROPHE", "KEY_GRAVE", "KEY_COMMA", "KEY_DOT",
                            "KEY_SLASH", "KEY_CAPSLOCK"), 37))
    names.update(enumerate(("KEY_SYSRQ", "KEY_SCROLLLOCK", "KEY_PAUSE", "KEY_INSERT", "KEY_HOME", "KEY_PAGEUP",
                            "KEY_DELETE", "KEY_END", "KEY_PAGEDOWN", "KEY_RIGHT", "KEY_LEFT", "KEY_DOWN",
                            "KEY_UP", "KEY_NUMLOCK", "KEY_KPSLASH", "KEY_KPASTERISK", "KEY_KPMINUS",
                            "KEY_KPPLUS", "KEY_KPENTER"), 67))
    names.update({95: "KEY_KP0", 96: "KEY_KPDOT", 97: "KEY_102ND", 98: "KEY_COMPOSE"})
    names.update(enumerate(("KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_LEFTALT", "KEY_LEFTMETA", "KEY_RIGHTCTRL",
                            "KEY_RIGHTSHIFT", "KEY_RIGHTALT", "KEY_RIGHTMETA"), 104))
    names.update({153: "KEY_KBDILLUMTOGGLE", 155: "KEY_PLAYPAUSE", 156: "KEY_MUTE", 157: "KEY_NEXTSONG",
                  158: "KEY_PREVIOUSSONG"})
    names.update({179 + i: f"G{i}" for i in range(1, 6)})
    return names


PERKEY_NAMES = _perkey_names()
PERKEY_LOGO = 210
# PRO X TKL and PRO X RAPID number the keys above the number row differently
_PRO_TOP_KEYS = {150: "KEY_KBDILLUMTOGGLE", 152: "KEY_PLAYPAUSE", 153: "KEY_MUTE", 154: "KEY_NEXTSONG",
                 155: "KEY_PREVIOUSSONG"}


def perkey_names(ids: list[int]) -> dict[int, str]:
    """Names of the key ids one device has."""
    names = {**PERKEY_NAMES, **_PRO_TOP_KEYS} if {152, 154} <= set(ids) else PERKEY_NAMES
    return {i: names[i] for i in ids if i in names}


def perkey_paint(dev: HidppDevice, colors: dict[int, tuple[int, int, int]]) -> None:
    """Show {key id: colour} as one frame: 'set zones to single value' (13 keys of the same
    colour a packet), then frame end."""
    by_color: dict[tuple[int, int, int], list[int]] = {}
    for key, color in colors.items():
        by_color.setdefault(color, []).append(key)
    for color, keys in by_color.items():
        for i in range(0, len(keys), 13):
            dev.call(F_PER_KEY_LIGHTING_V2, 6, bytes(color) + bytes(keys[i:i + 13]), long=True)
    dev.call(F_PER_KEY_LIGHTING_V2, 7, 0x00, 0x00, 0x00)


def set_zone_effect(dev: HidppDevice, zone: LightZone, effect: int,
                    color=(255, 255, 255), period_ms=3000, brightness=100) -> None:
    if effect not in zone.effects:
        effect = EFFECT_STATIC if EFFECT_STATIC in zone.effects and effect != EFFECT_OFF else EFFECT_OFF
        if effect not in zone.effects:
            return
    params = effect_params(effect, color, period_ms, brightness)
    fn = 3 if zone.feature == F_COLOR_LED_EFFECTS else 1
    # trailing byte 0x01: apply now (the value Solaar sends; 0x00 is ignored by some devices)
    dev.call(zone.feature, fn, zone.index, zone.effects[effect], params, 0x01, long=True)


# ---------------------------------------------------------------- reprogrammable keys
@dataclass
class ReprogKey:
    cid: int
    task: int
    divertable: bool


def reprog_keys(dev: HidppDevice) -> list[ReprogKey]:
    if not dev.has(F_REPROG_KEYS_V4):
        return []
    count = dev.call(F_REPROG_KEYS_V4, 0)[0]
    keys = []
    for i in range(count):
        r = dev.call(F_REPROG_KEYS_V4, 1, i)
        cid, task = struct.unpack(">HH", r[:4])
        flags = r[4]
        keys.append(ReprogKey(cid, task, bool(flags & 0x20)))
    return keys


# control ids of the usual mouse buttons; back/forward have several, by what they send
CID_CLICKS = {0x50, 0x51}
CID_BACK = {0x53, 0x54, 0x55, 0xBD, 0xCE}
CID_FORWARD = {0x56, 0x57, 0x58, 0xCF}


def side_buttons(dev: HidppDevice) -> list[str]:
    """Which of the two thumb buttons a mouse has. Input nodes can't tell: they declare
    them for every mouse. Read only. Empty when the mouse has none or doesn't say."""
    fid = next((f for f in F_REPROG_KEYS if dev.has(f)), None)
    if fid:         # office mice: a list of their controls (the start is the same in all versions)
        count = dev.call(fid, 0)[0]
        cids = {struct.unpack(">H", dev.call(fid, 1, i)[:2])[0] for i in range(count)}
        names = [n for n, ids in (("BTN_SIDE", CID_BACK), ("BTN_EXTRA", CID_FORWARD)) if cids & ids]
        if names or cids & CID_CLICKS:      # without the main buttons the list isn't complete
            return names
    # gaming mice: only how many buttons there are, and the thumb buttons are number 4 and 5
    count = spy_button_count(dev)
    if not count and dev.has(F_ONBOARD_PROFILES):
        count = dev.call(F_ONBOARD_PROFILES, 0)[5]
    return ["BTN_SIDE", "BTN_EXTRA"] if count >= 5 else []


def divert_key(dev: HidppDevice, cid: int, on: bool) -> None:
    # flags: bit0 divert, bit1 'divert valid'
    dev.call(F_REPROG_KEYS_V4, 3, struct.pack(">H", cid), 0x03 if on else 0x02, 0, 0)


# ---------------------------------------------------------------- G-keys (keyboards)
F_GKEY = 0x8010
F_MKEYS = 0x8020


def gkey_count(dev: HidppDevice) -> int:
    return dev.call(F_GKEY, 0)[0] if dev.has(F_GKEY) else 0


def gkeys_software_control(dev: HidppDevice, on: bool = True) -> None:
    """While enabled, G1..Gn are reported as HID++ notifications instead of firmware macros."""
    if dev.has(F_GKEY):
        dev.call(F_GKEY, 2, 1 if on else 0)


F_MR_KEY = 0x8030


def mkey_count(dev: HidppDevice) -> int:
    """M1..Mn bank keys. Once G-keys are under software control the firmware stops
    switching banks itself: M-key and MR presses then arrive as HID++ events (a bitmap in
    params[0:2], little-endian, as for G-keys) and the host drives their LEDs."""
    return dev.call(F_MKEYS, 0)[0] if dev.has(F_MKEYS) else 0


def set_mkey_leds(dev: HidppDevice, mask: int) -> None:
    if dev.has(F_MKEYS):
        dev.call(F_MKEYS, 1, mask)


def set_mr_led(dev: HidppDevice, on: bool) -> None:
    if dev.has(F_MR_KEY):
        dev.call(F_MR_KEY, 0, 1 if on else 0)


def key_bitmap(params: bytes) -> int:
    """Pressed-keys bitmap of a G-key, M-key or MR event."""
    return int.from_bytes(params[:2], "little")


# ---------------------------------------------------------------- mouse button spy (0x8110)
# Some mice (G502 family) send their extra buttons (G7/G8, sniper ...) as normal HID mouse
# buttons only while an onboard profile runs. In host mode the firmware's button mapping can
# leave them disabled, so they never reach evdev. The spy reports every physical button as a
# HID++ notification instead: fn 0 event, params[0:2] = big-endian bitmap, bit 0 = button 1.
F_MOUSE_BUTTON_SPY = 0x8110
SPY_PREFIX = "SPY_"


def spy_button_count(dev: HidppDevice) -> int:
    return dev.call(F_MOUSE_BUTTON_SPY, 0)[0] if dev.has(F_MOUSE_BUTTON_SPY) else 0


def spy_mapping(dev: HidppDevice, count: int) -> list[int]:
    """HID button (1-16) each physical button sends; 0 = sends nothing. Read only."""
    return list(dev.call(F_MOUSE_BUTTON_SPY, 3)[:count])


def spy_enable(dev: HidppDevice, on: bool) -> None:
    """Start (fn 1) or stop (fn 2) button notifications. Volatile: the device forgets it on
    power-off; we stop it ourselves in Daemon.restore_devices()."""
    if dev.has(F_MOUSE_BUTTON_SPY):
        dev.call(F_MOUSE_BUTTON_SPY, 1 if on else 2)


def spy_pressed(params: bytes) -> int:
    """Bitmap of buttons held down, from a spy notification's parameters."""
    return struct.unpack(">H", params[:2])[0]


def spy_only_buttons(mapping: list[int], evdev_names: list[str]) -> list[str]:
    """Physical buttons that do not come through evdev, named SPY_<n> (n counted from 1).

    A mapping entry of 0 means "firmware default": physical button n sends HID button n.
    (Checked on a G502 LIGHTSPEED: its mapping reads 0 for sniper, G7-G9 and the wheel
    tilts, yet they arrive as HID buttons 6-11.) A button is missing from evdev only when
    the HID button it sends is one the device's input node does not have. Without any
    input node there is nothing to compare against, so nothing is reported."""
    if not evdev_names:
        return []
    from ..remap import name_of   # lazy: keeps this module free of evdev
    names = set(evdev_names)
    out = []
    for i, hid_button in enumerate(mapping, 1):
        hid_button = hid_button or i
        if not 1 <= hid_button <= 16 or name_of(0x110 + hid_button - 1) not in names:
            out.append(f"{SPY_PREFIX}{i}")
    return out


# ---------------------------------------------------------------- headsets
# Same calls Solaar and HeadsetControl make for G533/G535/G633/G733/G933/G935/PRO X
# Wireless. The newer "Centurion" headsets (PRO X 2 LIGHTSPEED, G522) wrap HID++ in their
# own frames and aren't covered here.
F_SIDETONE = 0x8300
F_EQUALIZER = 0x8310


def get_sidetone(dev: HidppDevice) -> int:
    """How much of the microphone you hear in the headset, 0..100."""
    return dev.call(F_SIDETONE, 0)[0]


def set_sidetone(dev: HidppDevice, level: int) -> None:
    dev.call(F_SIDETONE, 1, max(0, min(100, int(level))))


@dataclass
class EqInfo:
    bands: list[int]          # centre frequency of each band, Hz
    db_min: int
    db_max: int

    def clamp(self, gains) -> list[int]:
        g = [int(x) for x in (gains or [])][:len(self.bands)]
        g += [0] * (len(self.bands) - len(g))
        return [max(self.db_min, min(self.db_max, x)) for x in g]


def eq_info(dev: HidppDevice) -> EqInfo | None:
    """fn 0: [band count, dB range, ?, dB min, dB max] (0 = -range / +range);
    fn 1 (first band): [first, freq0 BE16, freq1 BE16, ...], seven bands an answer."""
    r = dev.call(F_EQUALIZER, 0)
    count, rng, db_min, db_max = r[0], r[1], r[3], r[4]
    if not count:
        return None
    db_min = struct.unpack("b", bytes([db_min]))[0] or -rng
    db_max = db_max or rng
    bands: list[int] = []
    for first in range(0, count, 7):
        f = dev.call(F_EQUALIZER, 1, first)
        for b in range(min(7, count - first)):
            bands.append(struct.unpack(">H", f[1 + 2 * b:3 + 2 * b])[0])
    return EqInfo(bands, db_min, db_max)


def get_eq(dev: HidppDevice, info: EqInfo) -> list[int]:
    r = dev.call(F_EQUALIZER, 2, 0x00)
    return [struct.unpack("b", r[i:i + 1])[0] for i in range(len(info.bands))]


def set_eq(dev: HidppDevice, info: EqInfo, gains) -> None:
    g = info.clamp(gains)
    dev.call(F_EQUALIZER, 3, bytes([0x02]) + struct.pack(f"{len(g)}b", *g), long=True)


def has_auto_off(dev: HidppDevice) -> bool:
    """Power-off timer on 0x1F20, from version 2 on (version 1 doesn't document it)."""
    return dev.has(F_ADC_MEASUREMENT) and dev.version(F_ADC_MEASUREMENT) >= 2


def get_auto_off(dev: HidppDevice) -> int:
    """Minutes without sound before the headset switches itself off, 0 = never."""
    return dev.call(F_ADC_MEASUREMENT, 1)[0]


def set_auto_off(dev: HidppDevice, minutes: int) -> None:
    dev.call(F_ADC_MEASUREMENT, 2, max(0, min(255, int(minutes))))
