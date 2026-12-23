"""Windows keyboard scan codes (set 1) <-> the evdev key names Gearshift uses everywhere."""
from __future__ import annotations

from ._codes import CODES

EXT = 0x100       # an E0-prefixed ("extended") scan code

_SCAN = {n: c for n, c in CODES.items() if n.startswith("KEY_") and 1 <= c <= 83}   # same numbers
_SCAN.update({
    "KEY_102ND": 0x56, "KEY_F11": 0x57, "KEY_F12": 0x58, "KEY_KPEQUAL": 0x59,
    **{f"KEY_F{13 + i}": 0x64 + i for i in range(11)}, "KEY_F24": 0x76,
    "KEY_KATAKANAHIRAGANA": 0x70, "KEY_RO": 0x73, "KEY_HENKAN": 0x79, "KEY_MUHENKAN": 0x7B,
    "KEY_YEN": 0x7D, "KEY_KPCOMMA": 0x7E,
    "KEY_NUMLOCK": EXT | 0x45,
    "KEY_KPENTER": EXT | 0x1C, "KEY_RIGHTCTRL": EXT | 0x1D, "KEY_KPSLASH": EXT | 0x35,
    "KEY_SYSRQ": EXT | 0x37, "KEY_RIGHTALT": EXT | 0x38, "KEY_HOME": EXT | 0x47, "KEY_UP": EXT | 0x48,
    "KEY_PAGEUP": EXT | 0x49, "KEY_LEFT": EXT | 0x4B, "KEY_RIGHT": EXT | 0x4D, "KEY_END": EXT | 0x4F,
    "KEY_DOWN": EXT | 0x50, "KEY_PAGEDOWN": EXT | 0x51, "KEY_INSERT": EXT | 0x52, "KEY_DELETE": EXT | 0x53,
    "KEY_LEFTMETA": EXT | 0x5B, "KEY_RIGHTMETA": EXT | 0x5C, "KEY_COMPOSE": EXT | 0x5D,
})
SCAN_OF = {CODES[n]: s for n, s in _SCAN.items()}
CODE_OF_SCAN = {s: c for c, s in SCAN_OF.items()}

# Keys that go by their virtual key code: media keys have no scan code programs agree on,
# and Pause is a sequence of its own.
VK_OF = {CODES[n]: vk for n, vk in {
    "KEY_PAUSE": 0x13, "KEY_SLEEP": 0x5F, "KEY_BACK": 0xA6, "KEY_FORWARD": 0xA7, "KEY_REFRESH": 0xA8,
    "KEY_SEARCH": 0xAA, "KEY_BOOKMARKS": 0xAB, "KEY_HOMEPAGE": 0xAC, "KEY_MUTE": 0xAD,
    "KEY_VOLUMEDOWN": 0xAE, "KEY_VOLUMEUP": 0xAF, "KEY_NEXTSONG": 0xB0, "KEY_PREVIOUSSONG": 0xB1,
    "KEY_STOPCD": 0xB2, "KEY_PLAYPAUSE": 0xB3, "KEY_MAIL": 0xB4, "KEY_CALC": 0xB7,
}.items()}
CODE_OF_VK = {vk: c for c, vk in VK_OF.items()}
CODE_OF_VK[0x90] = CODES["KEY_NUMLOCK"]      # hooks report it with and without the E0 prefix


def code_from(vk: int, scan: int, extended: bool) -> int | None:
    """evdev code of a key event, whatever the keyboard layout."""
    if vk in CODE_OF_VK:
        return CODE_OF_VK[vk]
    return CODE_OF_SCAN.get((scan & 0xFF) | (EXT if extended else 0))
