"""Mixer: Game, Chat, Media and Aux outputs and a Mic input, like a hardware mixer on the PC.

Works with any headset (or speakers): everything happens in PipeWire. Each channel is a
filter-chain in a child `pipewire -c` process of its own:

    app streams -> "Game" / "Chat" / "Media" / "Aux" (virtual outputs)
                -> [virtual surround] -> EQ -> volume -> the channel's output device
    microphone  -> EQ -> volume -> "Mic" (virtual input that apps record from)

Every channel can play into its own device (Chat to the headset, Game to speakers...);
by default they all use the mixer's output. While the mixer is on, Game is the default
output and Mic the default input, so anything you haven't sorted lands in Game. Moving an
app to another channel is remembered by the app's name: the next time it plays, Gearshift
sends it to the same channel (PipeWire's `target.object` metadata, which WirePlumber
follows, the same thing pavucontrol does).

The equalizer is parametric: 10 bands, each a biquad of any type (peaking, shelves, low
and high pass, notch). Gearshift works out the filter coefficients itself and sets them
on PipeWire's raw biquads, so every change - type included - is live, without a gap in
the sound. Volume, mute, the master volume and the ChatMix balance (slider or the Arctis
Nova Pro's dial) are live too.

Spatial audio (Game, Media) turns an output into a 7.1 one that games can play surround
into, and mixes it down for headphones with a simple model of the head: each speaker reaches
the far ear a little later and only with its low end, rear ones lose some treble. It uses
only PipeWire's built-in filters, so it works without HRTF files. Switching it, or a
channel's device, restarts only that channel.

The Mic can run RNNoise (noise suppression, a LADSPA plugin if installed) and a noise gate
built from basic filters. Streamer mode adds one more filter-chain: every channel at a volume
of its own into "Stream (Gearshift)", a source for OBS, linked in with pw-link.

When the mixer stops (switched off, the service exiting), the previous default output and
input come back and apps fall back to them.
"""
from __future__ import annotations

import cmath
import copy
import json
import logging
import math
import os
import shutil
import subprocess
import tempfile
import time

from .softeq import default_sink, node_id

log = logging.getLogger(__name__)

OUTPUTS = ("game", "chat", "media", "aux")
CHANNELS = OUTPUTS + ("mic",)
LABELS = {"game": "Game", "chat": "Chat", "media": "Media", "aux": "Aux", "mic": "Mic"}
TOOLS = ("pipewire", "pw-dump", "pw-cli", "pw-metadata")
PREFIX = "gearshift_mix_"
RATE = 48000
# apps whose process name says nothing (Wine/Proton, interpreters): go by their app name
GENERIC_BINARIES = {"wine", "wine64", "wine-preloader", "wine64-preloader", "wineserver", "python", "python3",
                    "java", "electron", "node", "pw-play", "pw-cat", "paplay", "aplay", "ffplay", "mpv"}

# ---------------------------------------------------------------- equalizer

BAND_TYPES = ("peaking", "lowshelf", "highshelf", "lowpass", "highpass", "notch")
BANDS = [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
DB = 12
FREQ_MIN, FREQ_MAX = 20, 20000
Q_MIN, Q_MAX = 0.1, 10.0


def flat_bands() -> list[dict]:
    return [{"type": "lowshelf" if i == 0 else "highshelf" if i == len(BANDS) - 1 else "peaking",
             "freq": float(hz), "gain": 0.0, "q": 0.7 if i in (0, len(BANDS) - 1) else 1.41, "on": True}
            for i, hz in enumerate(BANDS)]


def bands(eq) -> list[dict]:
    """Always 10 complete bands. Also takes plain gains per band (the first mixer)."""
    out = flat_bands()
    for i, b in enumerate((eq or [])[:len(BANDS)]):
        if isinstance(b, (int, float)):
            b = {"gain": b}
        o = out[i]
        o["type"] = b.get("type") if b.get("type") in BAND_TYPES else o["type"]
        o["freq"] = float(max(FREQ_MIN, min(FREQ_MAX, b.get("freq", o["freq"]))))
        o["gain"] = float(max(-DB, min(DB, b.get("gain", o["gain"]))))
        o["q"] = float(max(Q_MIN, min(Q_MAX, b.get("q", o["q"]))))
        o["on"] = bool(b.get("on", True))
    return out


def biquad(b: dict, rate: int = RATE) -> tuple:
    """RBJ cookbook coefficients (b0, b1, b2, a1, a2), normalised to a0 = 1."""
    if not b.get("on", True):
        return (1.0, 0.0, 0.0, 0.0, 0.0)
    t, f, g, q = b["type"], min(b["freq"], rate * 0.45), b["gain"], max(b["q"], 0.01)
    if t in ("peaking", "lowshelf", "highshelf") and abs(g) < 1e-6:
        return (1.0, 0.0, 0.0, 0.0, 0.0)
    a = 10 ** (g / 40)
    w = 2 * math.pi * f / rate
    cw, alpha = math.cos(w), math.sin(w) / (2 * q)
    if t == "peaking":
        c = (1 + alpha * a, -2 * cw, 1 - alpha * a, 1 + alpha / a, -2 * cw, 1 - alpha / a)
    elif t == "lowshelf":
        s = 2 * math.sqrt(a) * alpha
        c = (a * ((a + 1) - (a - 1) * cw + s), 2 * a * ((a - 1) - (a + 1) * cw), a * ((a + 1) - (a - 1) * cw - s),
             (a + 1) + (a - 1) * cw + s, -2 * ((a - 1) + (a + 1) * cw), (a + 1) + (a - 1) * cw - s)
    elif t == "highshelf":
        s = 2 * math.sqrt(a) * alpha
        c = (a * ((a + 1) + (a - 1) * cw + s), -2 * a * ((a - 1) + (a + 1) * cw), a * ((a + 1) + (a - 1) * cw - s),
             (a + 1) - (a - 1) * cw + s, 2 * ((a - 1) - (a + 1) * cw), (a + 1) - (a - 1) * cw - s)
    elif t == "lowpass":
        c = ((1 - cw) / 2, 1 - cw, (1 - cw) / 2, 1 + alpha, -2 * cw, 1 - alpha)
    elif t == "highpass":
        c = ((1 + cw) / 2, -(1 + cw), (1 + cw) / 2, 1 + alpha, -2 * cw, 1 - alpha)
    else:  # notch
        c = (1.0, -2 * cw, 1.0, 1 + alpha, -2 * cw, 1 - alpha)
    a0 = c[3]
    return tuple(round(x / a0, 9) for x in (c[0], c[1], c[2], c[4], c[5]))


def response(eq, freqs, rate: int = RATE) -> list[float]:
    """The whole EQ's gain in dB at each frequency (for drawing the curve)."""
    coeffs = [biquad(b, rate) for b in bands(eq)]
    out = []
    for f in freqs:
        z = cmath.exp(-1j * 2 * math.pi * f / rate)
        h = 1.0
        for b0, b1, b2, a1, a2 in coeffs:
            h *= (b0 + b1 * z + b2 * z * z) / (1 + a1 * z + a2 * z * z)
        out.append(20 * math.log10(max(abs(h), 1e-9)))
    return out


def _raw(name: str, c) -> str:
    """A raw biquad. Its starting coefficients have to go in its config (PipeWire 1.0
    starts it silent otherwise); after that the b0..a2 controls change them live."""
    b0, b1, b2, a1, a2 = c
    return (f'{{ type = builtin name = {name} label = bq_raw config = {{ coefficients = [ '
            f'{{ rate = {RATE} b0 = {b0} b1 = {b1} b2 = {b2} a0 = 1.0 a1 = {a1} a2 = {a2} }} ] }} }}')


def _raw_params(name: str, c) -> list[str]:
    b0, b1, b2, a1, a2 = c
    return [f'"{name}:b0" {b0}', f'"{name}:b1" {b1}', f'"{name}:b2" {b2}', f'"{name}:a0" 1.0',
            f'"{name}:a1" {a1}', f'"{name}:a2" {a2}']


def _preset(changes: dict) -> list[dict]:
    out = flat_bands()
    for i, ch in changes.items():
        out[i].update({k: float(v) if k != "type" else v for k, v in ch.items()})
    return out


# presets of our own: band index -> changes over flat
PRESETS = {
    "output": {
        "Flat": _preset({}),
        "Bass boost": _preset({0: {"gain": 6}, 1: {"gain": 5}, 2: {"gain": 3}, 3: {"gain": 1}}),
        "Footsteps": _preset({0: {"gain": -4}, 1: {"gain": -3}, 2: {"gain": -2}, 6: {"gain": 3},
                              7: {"gain": 5}, 8: {"gain": 3}}),
        "Voice clarity": _preset({0: {"type": "highpass", "freq": 80, "q": 0.7}, 1: {"gain": -2},
                                  6: {"gain": 3}, 7: {"gain": 3}, 9: {"gain": -2}}),
        "Cinema": _preset({0: {"gain": 4}, 1: {"gain": 3}, 4: {"gain": -2}, 8: {"gain": 2}, 9: {"gain": 3}}),
        "Bright": _preset({7: {"gain": 2}, 8: {"gain": 4}, 9: {"gain": 5}}),
    },
    "mic": {
        "Flat": _preset({}),
        "Clear voice": _preset({0: {"type": "highpass", "freq": 90, "q": 0.7}, 3: {"gain": -2},
                                6: {"gain": 3}, 7: {"gain": 4}}),
        "Warm broadcast": _preset({0: {"type": "highpass", "freq": 70, "q": 0.7}, 2: {"gain": 3},
                                   3: {"gain": 2}, 5: {"gain": -2}, 7: {"gain": 2}}),
        "Cut rumble": _preset({0: {"type": "highpass", "freq": 120, "q": 0.7}}),
    },
}


def preset_kind(channel: str) -> str:
    return "mic" if channel == "mic" else "output"


def all_presets(cfg: dict, channel: str) -> dict:
    """Built-in presets, then the user's own, for this kind of channel."""
    kind = preset_kind(channel)
    out = dict(PRESETS[kind])
    for name, p in (cfg.get("presets") or {}).items():
        if p.get("kind", "output") == kind:
            out[name] = bands(p.get("bands"))
    return out


# ---------------------------------------------------------------- spatial audio

SPATIAL_CHANNELS = ("game", "media")
SPEAKERS = ("FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR")
HEAD = 0.0875          # m, radius
SOUND = 343.0          # m/s
SPATIAL_DEFAULT = {"on": False, "mode": "headphone", "immersion": 30, "distance": 20,
                   "front": 30, "side": 90, "rear": 150}
ANGLE_RANGE = {"front": (10, 60), "side": (60, 120), "rear": (120, 170)}
# early reflections: (ms, from the other ear?, sign); later and wider the farther away
REFLECTIONS = ((7.3, False, 1), (13.1, True, -1), (19.7, False, -1), (23.9, True, 1), (31.1, False, 1),
               (37.7, True, -1))


def spatial_settings(c: dict | None) -> dict:
    """A channel's spatial settings, complete. Older configs stored just True/False."""
    v = (c or {}).get("spatial")
    v = {"on": True} if v is True else dict(v) if isinstance(v, dict) else {}
    out = dict(SPATIAL_DEFAULT)
    out.update({k: v[k] for k in SPATIAL_DEFAULT if k in v})
    out["on"] = bool(out["on"])
    out["mode"] = out["mode"] if out["mode"] in ("headphone", "speaker") else "headphone"
    for k in ("immersion", "distance"):
        out[k] = int(max(0, min(100, out[k])))
    for k, (lo, hi) in ANGLE_RANGE.items():
        out[k] = int(max(lo, min(hi, out[k])))
    return out


def azimuth(speaker: str, sp: dict) -> float:
    """Degrees, 0 in front, positive to the left."""
    side = {"FL": 1, "SL": 1, "RL": 1, "FR": -1, "SR": -1, "RR": -1}.get(speaker, 0)
    key = {"F": "front", "S": "side", "R": "rear"}.get(speaker[0])
    return side * sp[key] if side else 0.0


def _first_order(alpha: float, freq: float, rate: int = RATE) -> tuple:
    """(b0, b1, a1) of (alpha*s + w) / (s + w): 1 at low frequencies, alpha at high ones,
    turning at freq (bilinear, prewarped)."""
    w = 2 * math.pi * freq
    k = w / math.tan(w / (2 * rate))
    n = k + w
    return ((alpha * k + w) / n, (w - alpha * k) / n, (w - k) / n)


def _cascade(*stages) -> tuple:
    """Biquad (b0, b1, b2, a1, a2) of up to two first-order stages in a row."""
    (b0, b1, a1), (c0, c1, d1) = (list(stages) + [(1.0, 0.0, 0.0)])[:2]
    return tuple(round(v, 9) for v in (b0 * c0, b0 * c1 + b1 * c0, b1 * c1, a1 + d1, a1 * d1))


SHADOW_HZ = 700.0      # above this the head blocks the far ear (bs2b-like crossfeed corner)
REAR_HZ = 3000.0       # the pinna dulls sounds from behind above this


def crossfeed(sp: dict, az: float) -> float:
    """How much of a speaker the far ear hears at low frequencies: more with Immersion,
    less the more the speaker is to the side."""
    base = 0.5 + 0.35 * sp["immersion"] / 100
    return base * (1 - 0.45 * abs(math.sin(math.radians(az))))


def ear_path(speaker: str, ear: str, sp: dict | None = None) -> tuple[float, tuple, float]:
    """(delay s, biquad, gain) from a virtual speaker to an ear.
    Headphones: the near ear hears the speaker as it is; the far ear hears it later (Woodworth
    ITD) and only below ~700 Hz, like real speakers in a room heard by a real head. Rear
    speakers lose some treble on both ears. Speakers: plain panning, the room does the rest.
    The ear's timbre filter (comp) keeps a stereo mix as bright as without spatial audio."""
    sp = sp or spatial_settings({"spatial": True})
    flat = (1.0, 0.0, 0.0)
    if speaker in ("LFE", "FC") and sp["mode"] == "headphone":
        # heard the same on both ears: undo the timbre filter, then -3 dB (LFE quieter)
        lift = 1 + comp_amount(sp)
        c = _first_order(1 / lift, SHADOW_HZ)
        g = (0.5 if speaker == "LFE" else 0.71) * lift
        return 0.0, _cascade(c), round(g, 4)
    if speaker == "LFE":
        return 0.0, _cascade(flat), 0.35
    az = azimuth(speaker, sp)
    behind = abs(az) > 90
    rear = _first_order(10 ** (-4 / 20), REAR_HZ) if behind else flat
    if sp["mode"] == "speaker":
        if speaker == "FC":
            return 0.0, _cascade(flat), 0.5
        pan = math.sin(math.radians(az)) * (1 if ear == "L" else -1)
        return 0.0, _cascade(rear), round(math.sqrt((1 + pan) / 2) * 0.7, 4)
    theta = math.radians(az if ear == "L" else -az)        # > 0: on this ear's side
    if theta >= 0:
        return 0.0, _cascade(rear), 1.0
    t = abs(theta) if abs(theta) <= math.pi / 2 else math.pi - abs(theta)
    delay = HEAD / SOUND * (t + math.sin(t))
    shadow = _first_order(0.12, SHADOW_HZ)
    return round(delay, 6), _cascade(shadow, rear), round(crossfeed(sp, az), 4)


def comp_amount(sp: dict) -> float:
    """Half the front pair's crossfeed: the timbre filter takes back that much bass, halfway
    between what a centred sound and a hard-panned one would need."""
    return crossfeed(sp, sp["front"]) / 2 if sp["mode"] == "headphone" else 0.0


def timbre(sp: dict) -> tuple:
    """Per-ear filter after the mix: (s + w) / (s + w(1+c)), the inverse of the bass that the
    crossfeed adds, so music keeps its balance instead of sounding muffled."""
    c = comp_amount(sp)
    b0, b1, a1 = _first_order(1 + c, SHADOW_HZ * (1 + c))
    return _cascade((b0 / (1 + c), b1 / (1 + c), a1))


def _at(c: tuple, f: float, rate: int = RATE) -> complex:
    b0, b1, b2, a1, a2 = c
    z = cmath.exp(-2j * math.pi * f / rate)
    return (b0 + b1 * z + b2 * z * z) / (1 + a1 * z + a2 * z * z)


def presence(sp: dict) -> tuple:
    """Per-ear peak that fills the dip a centred sound gets where the far ear's delayed copy
    arrives out of phase (around 1 kHz for speakers at 30 degrees)."""
    if sp["mode"] != "headphone":
        return biquad({"type": "peaking", "freq": 1000.0, "gain": 0.0, "q": 0.8, "on": True})
    tc = timbre(sp)

    def centre(f):
        y = 0
        for spk in ("FL", "FR"):
            d, c, g = ear_path(spk, "L", sp)
            y += g * _at(c, f) * cmath.exp(-2j * math.pi * f * d)
        return abs(y * _at(tc, f))
    grid = [300 * 10 ** (i / 40) for i in range(41)]
    f0 = min(grid, key=centre)
    ref = sum(centre(f) for f in (6000, 8000, 10000)) / 3
    db = max(0.0, min(6.0, 20 * math.log10(ref / centre(f0))))
    return biquad({"type": "peaking", "freq": round(f0, 1), "gain": round(db * 0.8, 2), "q": 0.8, "on": True})


DAMP = biquad({"type": "highshelf", "freq": 4000.0, "gain": -5.0, "q": 0.7, "on": True})


def reflection_level(sp: dict) -> float:
    """All early reflections together, in dB below the direct sound. Performance is nearly
    dry; full Immersion and Far stay a room, not an echo."""
    return -30.0 + 14.0 * sp["immersion"] / 100 + 6.0 * sp["distance"] / 100


def spatial_controls(sp: dict) -> dict:
    """Every live control of the spatial part: name -> value (biquads: their 5 coefficients)."""
    dist = sp["distance"] / 100
    out = {}
    for k, spk in enumerate(SPEAKERS):
        for ear in "LR":
            delay, coeffs, g = ear_path(spk, ear, sp)
            out[f"d{spk}{ear}:Delay (s)"] = delay
            out[f"s{spk}{ear}"] = coeffs
            out[f"mix{ear}:Gain {k + 1}"] = g
    weights = [1 / (1 + 0.3 * k) for k in range(len(REFLECTIONS))]
    total = 10 ** (reflection_level(sp) / 20) / math.sqrt(sum(w * w for w in weights))
    for ear in "LR":
        out[f"room{ear}:Gain 1"] = round(0.9 * (1 - 0.15 * dist), 4)
        out[f"tc{ear}"] = timbre(sp)
        out[f"tp{ear}"] = presence(sp)
        for k, (ms, _cross, sign) in enumerate(REFLECTIONS):
            out[f"t{ear}{k}:Delay (s)"] = round(ms / 1000 * (0.6 + 0.8 * dist), 6)
            out[f"room{ear}:Gain {k + 2}"] = round(sign * total * weights[k], 5)
    return out


# ---------------------------------------------------------------- mic processing

RNNOISE = "librnnoise_ladspa.so"       # noise-suppression-for-voice (Arch, Fedora, Debian...)
LADSPA_DIRS = ("~/.ladspa", "~/.local/lib/ladspa", "/usr/lib/ladspa", "/usr/lib64/ladspa",
               "/usr/local/lib/ladspa", "/usr/local/lib64/ladspa", "/usr/lib/x86_64-linux-gnu/ladspa",
               "/usr/lib/aarch64-linux-gnu/ladspa")
MIC_DEFAULT = {"suppress": False, "gate": False, "threshold": -45, "listen": False, "listen_volume": 50}
GATE_RANGE = (-80, -10)                # dBFS where the gate is fully open; closed 10 dB below


def find_rnnoise(env=None) -> str | None:
    """Where the RNNoise LADSPA plugin is installed, if it is."""
    env = os.environ if env is None else env
    dirs = [d for d in env.get("LADSPA_PATH", "").split(":") if d] + list(LADSPA_DIRS)
    for d in dirs:
        path = os.path.join(os.path.expanduser(d), RNNOISE)
        if os.path.isfile(path):
            return path
    return None


def mic_settings(c: dict | None) -> dict:
    """The Mic channel's processing settings, complete."""
    v = (c or {}).get("processing")
    out = dict(MIC_DEFAULT)
    out.update({k: v[k] for k in MIC_DEFAULT if isinstance(v, dict) and k in v})
    out["suppress"], out["gate"] = bool(out["suppress"]), bool(out["gate"])
    out["threshold"] = int(max(GATE_RANGE[0], min(GATE_RANGE[1], out["threshold"])))
    out["listen"] = bool(out["listen"])
    out["listen_volume"] = int(max(0, min(100, out["listen_volume"])))
    return out


def gate_controls(fx: dict) -> dict:
    """The gate is built from PipeWire's basic filters (its own noisegate never opens in the
    1.6 releases): level = lowpass(x^2), gain = clamp(log10(level) + add, 0, 1), smoothed.
    log10(level) is the level in dB / 10, so the gain rises from 0 to 1 over the 10 dB below
    the threshold. Off: a gain of 1, except for digital silence (which stays silent)."""
    if not fx.get("gate"):
        return {"glin:Mult": 0.0001, "glin:Add": 1.0}
    return {"glin:Mult": 1.0, "glin:Add": round(1 - fx["threshold"] / 10, 4)}


def _mic_chain(fx: dict) -> tuple[list, list, str, str]:
    """(nodes, links, first input, last output) of noise suppression and the noise gate."""
    ctl = gate_controls(fx)
    nodes, links = [], []
    first = "gx:In"
    if fx.get("suppress"):
        nodes.append(f'{{ type = ladspa name = rn plugin = "{fx["suppress"]}" label = noise_suppressor_mono '
                     'control = { "VAD Threshold (%)" = 0.0 "VAD Grace Period (ms)" = 200.0 '
                     '"Retroactive VAD Grace (ms)" = 0.0 } }')
        links.append('{ output = "rn:0" input = "gx:In" }')
        first = "rn:0"
    nodes += [
        "{ type = builtin name = gx label = copy }",
        "{ type = builtin name = gsq label = mult }",
        '{ type = builtin name = gpow label = bq_lowpass control = { "Freq" = 12.0 "Q" = 0.5 } }',
        '{ type = builtin name = glog label = log control = { "Base" = 10.0 "M1" = 1.0 "M2" = 1.0 } }',
        f'{{ type = builtin name = glin label = linear control = {{ "Mult" = {ctl["glin:Mult"]} '
        f'"Add" = {ctl["glin:Add"]} }} }}',
        '{ type = builtin name = gcl label = clamp control = { "Min" = 0.0 "Max" = 1.0 } }',
        '{ type = builtin name = gsm label = bq_lowpass control = { "Freq" = 25.0 "Q" = 0.5 } }',
        '{ type = builtin name = gla label = delay config = { "max-delay" = 0.02 } control = { "Delay (s)" = 0.005 } }',
        "{ type = builtin name = gmul label = mult }",
    ]
    links += ['{ output = "gx:Out" input = "gsq:In 1" }', '{ output = "gx:Out" input = "gsq:In 2" }',
              '{ output = "gsq:Out" input = "gpow:In" }', '{ output = "gpow:Out" input = "glog:In" }',
              '{ output = "glog:Out" input = "glin:In" }', '{ output = "glin:Out" input = "gcl:In" }',
              '{ output = "gcl:Out" input = "gsm:In" }', '{ output = "gsm:Out" input = "gmul:In 2" }',
              '{ output = "gx:Out" input = "gla:In" }', '{ output = "gla:Out" input = "gmul:In 1" }']
    return nodes, links, first, "gmul:Out"


def is_mic(fx) -> bool:
    return isinstance(fx, dict) and fx.get("kind") == "mic"


def is_spatial(fx) -> bool:
    return bool(fx) and not is_mic(fx)


# ---------------------------------------------------------------- listening to your mic

MONITOR = "monitor"


def monitor_config(target: str | None, vol: float) -> str:
    """Software sidetone: the Mic after its processing, back into your headphones, so you
    hear what others hear (the headset's own sidetone is analog and never sees it)."""
    target_prop = f'target.object = "{target}"' if target else ""
    return f"""# written by gearshiftd: listening to the Mic
context.properties = {{ log.level = 2 }}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "Mic monitor (Gearshift)"
            media.name = "Mic monitor (Gearshift)"
            audio.channels = 1
            audio.position = [ MONO ]
            filter.graph = {{
                nodes = [
                    {{ type = builtin name = mon label = mixer control = {{ "Gain 1" = {vol} }} }}
                ]
                inputs = [ "mon:In 1" ]
                outputs = [ "mon:Out" ]
            }}
            capture.props = {{
                node.name = "{node_name(MONITOR)}.input"
                target.object = "{node_name("mic")}"
                node.latency = "256/48000"
                audio.rate = {RATE}
            }}
            playback.props = {{
                node.name = "{node_name(MONITOR)}"
                node.passive = true
                node.latency = "256/48000"
                audio.rate = {RATE}
                {target_prop}
            }}
        }}
    }}
]
"""


# ---------------------------------------------------------------- streamer mode

STREAM = "stream"
STREAM_PAN = {"FL": "L", "SL": "L", "RL": "L", "FR": "R", "SR": "R", "RR": "R", "FC": "LR", "MONO": "LR"}


def stream_config(gains: list[float], master: float) -> str:
    """The stream mix: every channel (before your EQ, mic after its processing) at its own
    stream volume, into "Stream (Gearshift)", a source for OBS and friends."""
    nodes, inputs = [], []
    for side in "LR":
        g = " ".join(f'"Gain {k + 1}" = {round(x * master, 6)}' for k, x in enumerate(gains))
        nodes.append(f"{{ type = builtin name = s{side} label = mixer control = {{ {g} }} }}")
    for k in range(len(CHANNELS)):
        inputs += [f'"sL:In {k + 1}"', f'"sR:In {k + 1}"']
    aux = " ".join(f"AUX{i}" for i in range(2 * len(CHANNELS)))
    pad = " " * 20
    return f"""# written by gearshiftd: the mixer's stream mix
context.properties = {{ log.level = 2 }}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "Stream (Gearshift)"
            media.name = "Stream (Gearshift)"
            filter.graph = {{
                nodes = [
{chr(10).join(pad + n for n in nodes)}
                ]
                inputs = [ {" ".join(inputs)} ]
                outputs = [ "sL:Out" "sR:Out" ]
            }}
            capture.props = {{
                node.name = "{node_name(STREAM)}.input"
                node.autoconnect = false
                stream.dont-remix = true
                audio.rate = {RATE}
                audio.channels = {2 * len(CHANNELS)}
                audio.position = [ {aux} ]
            }}
            playback.props = {{
                node.name = "{node_name(STREAM)}"
                node.description = "Stream (Gearshift)"
                media.class = Audio/Source
                audio.rate = {RATE}
                audio.channels = 2
                audio.position = [ FL FR ]
            }}
        }}
    }}
]
"""


def stream_params(gains: list[float], master: float) -> list[str]:
    pairs = [f'"s{side}:Gain {k + 1}" {round(x * master, 6)}' for side in "LR" for k, x in enumerate(gains)]
    return ["{ params = [ " + " ".join(pairs) + " ] }"]


def stream_links(dump: list) -> list[tuple[int, int]]:
    """(output port, input port) pairs that feed the stream mix: each output channel's sink
    monitor, and the Mic's output, into its pair of AUX inputs."""
    nodes = {_props(o).get("node.name"): o["id"] for o in _nodes(dump)}
    sink = nodes.get(node_name(STREAM) + ".input")
    if sink is None:
        return []
    ports: dict[int, list] = {}
    for o in dump:
        if o.get("type", "").endswith(":Port"):
            p = o.get("info", {}).get("props", {})
            ports.setdefault(p.get("node.id"), []).append(
                (o["id"], o.get("info", {}).get("direction") or p.get("port.direction"), p.get("audio.channel"),
                 str(p.get("port.monitor", "false")).lower() in ("true", "1")))
    ins = {ch: pid for pid, d, ch, _m in ports.get(sink, []) if d in ("input", "in")}
    out = []
    for k, ch in enumerate(CHANNELS):
        nid = nodes.get(node_name(ch))
        if nid is None:
            continue
        for pid, d, pos, monitor in ports.get(nid, []):
            if d not in ("output", "out") or monitor != (ch != "mic"):
                continue
            for side in STREAM_PAN.get(pos, ""):
                dest = ins.get(f"AUX{2 * k + (side == 'R')}")
                if dest is not None:
                    out.append((pid, dest))
    return out


# ---------------------------------------------------------------- pipewire config

def node_name(channel: str) -> str:
    return PREFIX + channel


def ours(name) -> bool:
    return str(name or "").startswith(PREFIX)


def usable(name) -> bool:
    """A device the mixer may play into or record from: not one of Gearshift's own
    in-between outputs (the software EQ is fine: it plays into the headset)."""
    name = str(name or "")
    return bool(name) and (not name.startswith("gearshift_") or name.startswith("gearshift_eq_"))


def gain(volume, mute=False, factor: float = 1.0) -> float:
    """Slider position (0..100) to a linear gain. Cubic, like pactl's percent, so half way
    sounds like half as loud."""
    if mute:
        return 0.0
    v = max(0, min(100, int(volume if volume is not None else 100))) / 100
    return round(v ** 3 * factor, 5)


def channel_settings(cfg: dict, channel: str) -> dict:
    c = dict((cfg.get("channels") or {}).get(channel) or {})
    c.setdefault("volume", 100)
    c.setdefault("mute", False)
    c.setdefault("eq", None)
    c.setdefault("preset", None)
    c.setdefault("device", None)
    c["spatial"] = spatial_settings(c)
    c.setdefault("stream_volume", 100)
    c.setdefault("stream_mute", False)
    if channel == "mic":
        c["processing"] = mic_settings(c)
    return c


def chatmix_split(pos) -> tuple[int, int]:
    """ChatMix slider (-100 all game .. 0 both full .. 100 all chat) -> (game %, chat %)."""
    pos = max(-100, min(100, int(pos or 0)))
    return 100 - max(0, pos), 100 - max(0, -pos)


def chatmix_pos(game: int, chat: int) -> int:
    """The other way round, for the dial's (game %, chat %)."""
    return 100 - game if game < 100 else -(100 - chat)


def _eq_names(spatial: bool) -> list[tuple[str, int]]:
    if spatial:
        return [(f"eq{e}{i}", i) for e in "LR" for i in range(len(BANDS))]
    return [(f"eq{i}", i) for i in range(len(BANDS))]


def _controls(node: str, ctl: dict, names) -> str:
    return " ".join(f'"{n}" = {ctl[f"{node}:{n}"]}' for n in names)


def graph(eq, vol: float, sp: dict | None) -> str:
    """The filter.graph of a channel, its controls as they should start. sp: spatial
    settings, the Mic's processing (is_mic), or None for plain stereo."""
    coeffs = [biquad(b) for b in bands(eq)]
    nodes, links = [], []
    last = len(BANDS) - 1
    if not is_spatial(sp):
        inputs = '"eq0:In"'
        if is_mic(sp):
            nodes, links, first, out = _mic_chain(sp)
            links.append(f'{{ output = "{out}" input = "eq0:In" }}')
            inputs = f'"{first}"'
        nodes += [_raw(f"eq{i}", c) for i, c in enumerate(coeffs)]
        nodes.append(f'{{ type = builtin name = vol label = mixer control = {{ "Gain 1" = {vol} }} }}')
        links += [f'{{ output = "eq{i}:Out" input = "eq{i + 1}:In" }}' for i in range(last)]
        links.append(f'{{ output = "eq{last}:Out" input = "vol:In 1" }}')
        outputs = '"vol:Out"'
    else:
        ctl = spatial_controls(sp)
        # each speaker -> both ears (delay, head shadow) -> mixL / mixR
        for k, spk in enumerate(SPEAKERS):
            nodes.append(f"{{ type = builtin name = c{spk} label = copy }}")
            for ear in "LR":
                nodes.append(f'{{ type = builtin name = d{spk}{ear} label = delay config = {{ "max-delay" = 0.002 }} '
                             f'control = {{ {_controls(f"d{spk}{ear}", ctl, ["Delay (s)"])} }} }}')
                nodes.append(_raw(f"s{spk}{ear}", ctl[f"s{spk}{ear}"]))
                links += [f'{{ output = "c{spk}:Out" input = "d{spk}{ear}:In" }}',
                          f'{{ output = "d{spk}{ear}:Out" input = "s{spk}{ear}:In" }}',
                          f'{{ output = "s{spk}{ear}:Out" input = "mix{ear}:In {k + 1}" }}']
        for ear in "LR":
            gains = _controls(f"mix{ear}", ctl, [f"Gain {k + 1}" for k in range(len(SPEAKERS))])
            nodes.append(f"{{ type = builtin name = mix{ear} label = mixer control = {{ {gains} }} }}")
            nodes.append(f"{{ type = builtin name = m{ear} label = copy }}")
            links.append(f'{{ output = "mix{ear}:Out" input = "m{ear}:In" }}')
        # the room: early reflections of both ears, duller, added to the direct sound
        for ear in "LR":
            other = "R" if ear == "L" else "L"
            room = _controls(f"room{ear}", ctl, [f"Gain {k + 1}" for k in range(len(REFLECTIONS) + 1)])
            nodes.append(f"{{ type = builtin name = room{ear} label = mixer control = {{ {room} }} }}")
            links.append(f'{{ output = "m{ear}:Out" input = "room{ear}:In 1" }}')
            for k, (_ms, cross, _sign) in enumerate(REFLECTIONS):
                nodes.append(f'{{ type = builtin name = t{ear}{k} label = delay config = {{ "max-delay" = 0.06 }} '
                             f'control = {{ {_controls(f"t{ear}{k}", ctl, ["Delay (s)"])} }} }}')
                nodes.append(_raw(f"h{ear}{k}", DAMP))
                links += [f'{{ output = "m{other if cross else ear}:Out" input = "t{ear}{k}:In" }}',
                          f'{{ output = "t{ear}{k}:Out" input = "h{ear}{k}:In" }}',
                          f'{{ output = "h{ear}{k}:Out" input = "room{ear}:In {k + 2}" }}']
            nodes += [_raw(f"tc{ear}", ctl[f"tc{ear}"]), _raw(f"tp{ear}", ctl[f"tp{ear}"])]
            nodes += [_raw(f"eq{ear}{i}", c) for i, c in enumerate(coeffs)]
            nodes.append(f'{{ type = builtin name = vol{ear} label = mixer control = {{ "Gain 1" = {vol} }} }}')
            links += [f'{{ output = "room{ear}:Out" input = "tc{ear}:In" }}',
                      f'{{ output = "tc{ear}:Out" input = "tp{ear}:In" }}',
                      f'{{ output = "tp{ear}:Out" input = "eq{ear}0:In" }}']
            links += [f'{{ output = "eq{ear}{i}:Out" input = "eq{ear}{i + 1}:In" }}' for i in range(last)]
            links.append(f'{{ output = "eq{ear}{last}:Out" input = "vol{ear}:In 1" }}')
        inputs = " ".join(f'"c{spk}:In"' for spk in SPEAKERS)
        outputs = '"volL:Out" "volR:Out"'
    pad = " " * 20
    return ("filter.graph = {\n                nodes = [\n" + "\n".join(pad + n for n in nodes) +
            "\n                ]\n                links = [\n" + "\n".join(pad + x for x in links) +
            f"\n                ]\n                inputs = [ {inputs} ]\n                outputs = [ {outputs} ]"
            "\n            }")


def config(channel: str, target: str | None, eq, vol: float, sp: dict | None = None) -> str:
    """A complete `pipewire -c` file for one channel (sp: spatial settings, the Mic's
    processing, or None)."""
    spatial = is_spatial(sp)
    name = node_name(channel)
    desc = LABELS[channel] + (" (Gearshift, 7.1)" if spatial else " (Gearshift)")
    target_prop = f'target.object = "{target}"' if target else ""
    if channel == "mic":
        streams_ = f"""            audio.channels = 1
            audio.position = [ MONO ]
            capture.props = {{
                node.name = "{name}.input"
                node.passive = true
                audio.rate = {RATE}
                {target_prop}
            }}
            playback.props = {{
                node.name = "{name}"
                node.description = "Mic (Gearshift)"
                media.class = Audio/Source
                audio.rate = {RATE}
            }}"""
    else:
        cap = ("audio.channels = 8\n                audio.position = [ FL FR FC LFE RL RR SL SR ]" if spatial
               else "audio.channels = 2\n                audio.position = [ FL FR ]")
        streams_ = f"""            audio.channels = 2
            audio.position = [ FL FR ]
            capture.props = {{
                node.name = "{name}"
                node.description = "{desc}"
                media.class = Audio/Sink
                audio.rate = {RATE}
                {cap}
            }}
            playback.props = {{
                node.name = "{name}.output"
                node.passive = true
                stream.dont-remix = true
                audio.rate = {RATE}
                audio.channels = 2
                audio.position = [ FL FR ]
                {target_prop}
            }}"""
    return f"""# written by gearshiftd: the mixer's {LABELS[channel]} channel
context.properties = {{ log.level = 2 }}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "{desc}"
            media.name = "{desc}"
            {graph(eq, vol, sp)}
{streams_}
        }}
    }}
]
"""


def props_params(eq, vol: float, sp: dict | None = None, chunk: int = 24, only_volume: bool = False) -> list[str]:
    """pw-cli set-param Props values for every control of one channel. In parts: pw-cli
    builds the value in a 1 KiB buffer and quietly sends nothing if it doesn't fit."""
    pairs = []
    if not only_volume:
        coeffs = [biquad(b) for b in bands(eq)]
        for name, i in _eq_names(is_spatial(sp)):
            pairs += _raw_params(name, coeffs[i])
        if is_spatial(sp):
            for name, v in spatial_controls(sp).items():
                pairs += _raw_params(name, v) if isinstance(v, tuple) else [f'"{name}" {v}']
        if is_mic(sp):
            pairs += [f'"{name}" {v}' for name, v in gate_controls(sp).items()]
    pairs += [f'"{v}:Gain 1" {vol}' for v in (("volL", "volR") if is_spatial(sp) else ("vol",))]
    return ["{ params = [ " + " ".join(pairs[i:i + chunk]) + " ] }" for i in range(0, len(pairs), chunk)]


# ---------------------------------------------------------------- reading pw-dump

def _props(o: dict) -> dict:
    return o.get("info", {}).get("props", {}) or {}


def _nodes(dump: list):
    return (o for o in dump if o.get("type", "").endswith(":Node"))


def default_source(dump: list) -> str | None:
    for o in dump:
        if o.get("type", "").endswith(":Metadata") and o.get("props", {}).get("metadata.name") == "default":
            for m in o.get("metadata") or []:
                if m.get("key") == "default.audio.source":
                    v = m.get("value")
                    return (v or {}).get("name") if isinstance(v, dict) else None
    return None


def devices(dump: list, media_class: str) -> list[dict]:
    """Outputs (Audio/Sink) or inputs (Audio/Source) the mixer can use: not its own."""
    out = []
    for o in _nodes(dump):
        p = _props(o)
        if p.get("media.class") == media_class and usable(p.get("node.name")):
            if media_class == "Audio/Source" and str(p.get("node.name", "")).endswith(".monitor"):
                continue
            out.append({"name": p.get("node.name"),
                        "description": p.get("node.description") or p.get("node.nick") or p.get("node.name")})
    return out


def app_key(p: dict) -> str:
    """What a stream is remembered by: its program, or its app name for Wine and the like."""
    binary = str(p.get("application.process.binary") or "").strip()
    name = str(p.get("application.name") or "").strip()
    if binary and binary.lower() not in GENERIC_BINARIES and not binary.lower().endswith(".exe"):
        return binary.lower()
    return (name or binary or str(p.get("node.name") or "unknown")).lower()


def app_label(p: dict) -> str:
    return str(p.get("application.name") or p.get("application.process.binary") or p.get("node.name") or "?")


def streams(dump: list) -> list[dict]:
    """Apps playing sound, and which channel each one plays into (None: not the mixer)."""
    channel_of = {}
    for o in _nodes(dump):
        n = _props(o).get("node.name")
        if ours(n) and n[len(PREFIX):] in OUTPUTS:
            channel_of[o["id"]] = n[len(PREFIX):]
    names = {o["id"]: _props(o).get("node.description") or _props(o).get("node.name") for o in _nodes(dump)}
    linked: dict[int, int] = {}
    for o in dump:
        if o.get("type", "").endswith(":Link"):
            i = o.get("info", {})
            linked.setdefault(i.get("output-node-id"), i.get("input-node-id"))
    out = []
    for o in _nodes(dump):
        p = _props(o)
        if p.get("media.class") != "Stream/Output/Audio" or str(p.get("node.name", "")).startswith("gearshift_"):
            continue
        dest = linked.get(o["id"])
        out.append({"id": o["id"], "serial": p.get("object.serial", o["id"]), "app": app_key(p),
                    "label": app_label(p), "media": p.get("media.name") or "",
                    "icon": p.get("application.icon-name") or "",
                    "channel": channel_of.get(dest), "device": None if dest in channel_of else names.get(dest)})
    return out


# ---------------------------------------------------------------- the mixer


class Mixer:
    def __init__(self, run=subprocess.run, popen=subprocess.Popen, which=shutil.which, rnnoise=find_rnnoise):
        self.run, self.popen = run, popen
        self.available = all(which(t) for t in TOOLS)
        self.can_link = bool(which("pw-link"))
        self._find_rnnoise = rnnoise
        self.rnnoise = rnnoise()
        self.procs: dict[str, dict] = {}     # channel -> {proc, path, target, spatial}
        self.applied: dict[str, tuple] = {}  # channel -> (eq, gain) last set
        self.nodes: dict[str, int] = {}      # channel -> PipeWire node id
        self.prev_sink = None                # default output/input before the mixer took them
        self.prev_source = None
        self.dial: tuple[int, int] | None = None     # ChatMix (game, chat) while a dial drives it
        self.routed: dict[int, str | None] = {}      # stream id -> channel we decided for it
        self._dump: tuple[float, list] = (0.0, [])

    @property
    def running(self) -> bool:
        return bool(self.procs) and all(p["proc"].poll() is None for p in self.procs.values())

    def target(self, channel: str):
        p = self.procs.get(channel)
        return p["target"] if p else None

    # ------------------------------------------------------------ pipewire
    def dump(self, max_age: float = 0.0) -> list:
        t, d = self._dump
        if max_age and time.monotonic() - t < max_age:
            return d
        try:
            r = self.run(["pw-dump"], capture_output=True, text=True, timeout=5)
            d = json.loads(r.stdout or "[]")
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log.debug("pw-dump: %s", e)
            d = []
        self._dump = (time.monotonic(), d)
        return d

    def _set_default(self, key: str, name: str) -> None:
        self.run(["pw-metadata", "-n", "default", "0", key, json.dumps({"name": name}), "Spa:String:JSON"],
                 capture_output=True, timeout=5)

    def _move(self, stream: dict, channel: str | None) -> None:
        """Send a stream to a channel (None: let it go back to the default output)."""
        if channel is None:
            self.run(["pw-metadata", "-d", str(stream["id"]), "target.object"], capture_output=True, timeout=5)
            self.run(["pw-metadata", "-d", str(stream["id"]), "target.node"], capture_output=True, timeout=5)
            return
        serial = self._serial(channel)
        if serial is None:
            return
        # pipewire-pulse (pavucontrol) does the same: the target's serial, as an Id
        self.run(["pw-metadata", str(stream["id"]), "target.object", str(serial), "Spa:Id"],
                 capture_output=True, timeout=5)

    def _serial(self, channel: str):
        for o in _nodes(self._dump[1]):
            if _props(o).get("node.name") == node_name(channel):
                return _props(o).get("object.serial", o["id"])
        return None

    # ------------------------------------------------------------ control
    def wanted(self, cfg: dict) -> dict:
        """channel -> (eq bands, gain, spatial settings or None) from the settings, master,
        ChatMix and the dial."""
        master = channel_settings(cfg, "master")
        mfactor = gain(master["volume"], master["mute"])
        game, chat = self.dial if self.dial else chatmix_split(cfg.get("chatmix", 0))
        out = {}
        for ch in CHANNELS:
            c = channel_settings(cfg, ch)
            factor = 1.0 if ch == "mic" else mfactor
            if ch == "game":
                factor *= gain(game)
            elif ch == "chat":
                factor *= gain(chat)
            sp = spatial_settings(c) if ch in SPATIAL_CHANNELS else None
            fx = sp if sp and sp["on"] else None
            if ch == "mic":
                pr = c["processing"]
                fx = {"kind": "mic", "suppress": self.rnnoise if pr["suppress"] else None,
                      "gate": pr["gate"], "threshold": pr["threshold"]}
            out[ch] = (bands(c["eq"]), gain(c["volume"], c["mute"], factor), fx)
        return out

    @staticmethod
    def _shape(ch: str, fx):
        """What needs a restart to change: surround on/off, noise suppression on/off."""
        return fx["suppress"] if ch == "mic" else fx is not None

    def stream_wanted(self, cfg: dict):
        """(gain per channel, master gain) of the stream mix, or None in normal mode."""
        if not (cfg.get("streamer") and self.can_link):
            return None
        master = channel_settings(cfg, "master")
        gains = []
        for ch in CHANNELS:
            c = channel_settings(cfg, ch)
            gains.append(gain(c["stream_volume"], c["stream_mute"]))
        return gains, gain(master["stream_volume"], master["stream_mute"])

    def device_for(self, cfg: dict, ch: str, dump: list):
        c = channel_settings(cfg, ch)
        if c["device"]:
            return c["device"]
        if ch != "mic" and cfg.get("output"):
            return cfg["output"]
        return self._fallback(dump, "Audio/Source" if ch == "mic" else "Audio/Sink")

    def apply(self, cfg: dict) -> None:
        """Bring the mixer in line with its settings: start, stop, change live."""
        cfg = cfg or {}
        if not cfg.get("enabled") or not self.available:
            self.stop()
            return
        dump = self.dump()
        if not self.procs:
            self.rnnoise = self._find_rnnoise()
            cur = default_sink(dump)
            self.prev_sink = cur if usable(cur) else None
            cur = default_source(dump)
            self.prev_source = cur if usable(cur) else None
        want = self.wanted(cfg)
        started = []
        for ch in CHANNELS:
            target = self.device_for(cfg, ch, dump)
            shape = self._shape(ch, want[ch][2])
            cur = self.procs.get(ch)
            if cur and cur["proc"].poll() is None and cur["target"] == target and cur["spatial"] == shape:
                continue
            self._start(ch, target, shape, want[ch], dump)
            started.append(ch)
        mon = self.monitor_wanted(cfg, dump)
        cur = self.procs.get(MONITOR)
        if mon is None:
            self._kill(MONITOR)
        elif not cur or cur["proc"].poll() is not None or cur["target"] != mon[0]:
            self._start_monitor(mon)
            started.append(MONITOR)
        stream = self.stream_wanted(cfg)
        if stream is None:
            self._kill(STREAM)
        elif STREAM not in self.procs or self.procs[STREAM]["proc"].poll() is not None:
            self._start_stream(stream)
            started.append(STREAM)
        if started:
            dump = self._wait_for([node_name(ch) for ch in started])
            self._find_nodes(dump)
            if not ours(default_sink(dump)):
                self._set_default("default.configured.audio.sink", node_name("game"))
            if not ours(default_source(dump)):
                self._set_default("default.configured.audio.source", node_name("mic"))
        self._update(want)
        self._update_stream(stream)
        self._update_monitor(mon)
        self.route(cfg.get("apps") or {})

    def monitor_wanted(self, cfg: dict, dump: list):
        """(output device, gain) to hear your own Mic on, or None. It plays where Chat plays:
        that's the headset you talk into."""
        pr = channel_settings(cfg, "mic")["processing"]
        if not pr["listen"]:
            return None
        return self.device_for(cfg, "chat", dump), gain(pr["listen_volume"])

    def _start_monitor(self, want) -> None:
        self._kill(MONITOR)
        fd, path = tempfile.mkstemp(prefix="gearshift-mixer-monitor-", suffix=".conf",
                                    dir=os.environ.get("XDG_RUNTIME_DIR") or None)
        with os.fdopen(fd, "w") as f:
            f.write(monitor_config(*want))
        proc = self.popen(["pipewire", "-c", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs[MONITOR] = {"proc": proc, "path": path, "target": want[0], "spatial": False}
        self.applied[MONITOR] = want
        log.info("mixer: listening to the Mic on %s", want[0])

    def _update_monitor(self, want) -> None:
        if want is None or MONITOR not in self.procs or self.applied.get(MONITOR) == want:
            return
        nid = node_id(self.dump(), node_name(MONITOR))
        if nid is None:
            return
        r = self.run(["pw-cli", "set-param", str(nid), "Props", f'{{ params = [ "mon:Gain 1" {want[1]} ] }}'],
                     capture_output=True, timeout=5)
        if not r.returncode:
            self.applied[MONITOR] = want

    def _fallback(self, dump: list, media_class: str) -> str | None:
        """The device to use when none is picked: the default one from before the mixer."""
        sink = media_class == "Audio/Sink"
        prev = self.prev_sink if sink else self.prev_source
        names = {d["name"] for d in devices(dump, media_class)}
        if prev in names:
            return prev
        cur = default_sink(dump) if sink else default_source(dump)
        if cur in names:
            return cur
        return next(iter(sorted(names)), None)

    def _start(self, ch: str, target, spatial: bool, want: tuple, dump: list) -> None:
        restart = ch in self.procs
        if restart:
            # apps in this channel lose it for a moment: send them back afterwards
            for s in streams(dump):
                if s["channel"] == ch:
                    self.routed.pop(s["id"], None)
            self._kill(ch)
        fd, path = tempfile.mkstemp(prefix=f"gearshift-mixer-{ch}-", suffix=".conf",
                                    dir=os.environ.get("XDG_RUNTIME_DIR") or None)
        with os.fdopen(fd, "w") as f:
            f.write(config(ch, target, *want))
        proc = self.popen(["pipewire", "-c", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs[ch] = {"proc": proc, "path": path, "target": target, "spatial": spatial}
        self.applied[ch] = want
        self.nodes.pop(ch, None)
        log.info("mixer: %s %s (%s%s)", LABELS[ch], "restarted" if restart else "started", target,
                 "" if not spatial else ", noise suppression" if ch == "mic" else ", virtual surround")

    def _start_stream(self, want) -> None:
        self._kill(STREAM)
        fd, path = tempfile.mkstemp(prefix="gearshift-mixer-stream-", suffix=".conf",
                                    dir=os.environ.get("XDG_RUNTIME_DIR") or None)
        with os.fdopen(fd, "w") as f:
            f.write(stream_config(*want))
        proc = self.popen(["pipewire", "-c", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs[STREAM] = {"proc": proc, "path": path, "target": None, "spatial": False}
        self.applied[STREAM] = want
        log.info("mixer: stream mix started")

    def _update_stream(self, want) -> None:
        if want is None or STREAM not in self.procs or self.applied.get(STREAM) == want:
            return
        nid = node_id(self.dump(), node_name(STREAM))
        if nid is None:
            return
        r = self.run(["pw-cli", "set-param", str(nid), "Props", stream_params(*want)[0]],
                     capture_output=True, timeout=5)
        if not r.returncode:
            self.applied[STREAM] = want

    def link_stream(self, dump: list) -> None:
        """Keep every channel linked into the stream mix (links go when a channel restarts)."""
        if STREAM not in self.procs:
            return
        have = set()
        for o in dump:
            if o.get("type", "").endswith(":Link"):
                i = o.get("info", {})
                have.add((i.get("output-port-id"), i.get("input-port-id")))
        for out, inp in stream_links(dump):
            if (out, inp) not in have:
                self.run(["pw-link", str(out), str(inp)], capture_output=True, timeout=5)

    def _wait_for(self, names, timeout: float = 3.0) -> list:
        end = time.monotonic() + timeout
        while True:
            dump = self.dump()
            if all(node_id(dump, n) is not None for n in names) or time.monotonic() > end:
                return dump
            time.sleep(0.1)

    def _find_nodes(self, dump) -> None:
        for ch in CHANNELS:
            nid = node_id(dump, node_name(ch))
            if nid is not None:
                self.nodes[ch] = nid

    def _update(self, want: dict) -> None:
        for ch, w in want.items():
            if ch not in self.procs or self.applied.get(ch) == w:
                continue
            if ch not in self.nodes:
                self._find_nodes(self.dump())
            nid = self.nodes.get(ch)
            if nid is None:
                continue
            old = self.applied.get(ch)
            # only the volume changed: send just that
            parts = props_params(*w, only_volume=bool(old and old[0] == w[0] and old[2] == w[2]))
            r = None
            for part in parts:
                r = self.run(["pw-cli", "set-param", str(nid), "Props", part], capture_output=True, timeout=5)
                if r.returncode:
                    break
            if r is not None and r.returncode:
                log.warning("mixer: changing %s failed: %s", ch, (r.stderr or "").strip())
                self.nodes.pop(ch, None)
                continue
            self.applied[ch] = w

    def set_dial(self, cfg: dict, game: int | None, chat: int | None = None) -> None:
        """The ChatMix dial moved (game None: no dial any more)."""
        self.dial = None if game is None else (game, chat)
        if self.procs:
            self._update(self.wanted(cfg or {}))

    def route(self, apps: dict, dump: list | None = None) -> None:
        """Send apps to the channel remembered for them. A stream is only moved when it
        first shows up or its app's channel changes, so a move made elsewhere (pavucontrol)
        isn't fought over."""
        if not self.procs:
            return
        dump = dump if dump is not None else self.dump()
        self.link_stream(dump)
        live = streams(dump)
        ids = {s["id"] for s in live}
        self.routed = {i: ch for i, ch in self.routed.items() if i in ids}
        for s in live:
            want = apps.get(s["app"])
            want = want if want in OUTPUTS else None
            before = self.routed.get(s["id"], "new")
            if before == want:
                continue
            if want is None:
                if before != "new":                 # forgotten: back to the default (Game)
                    self._move(s, None)
            elif s["channel"] != want:
                self._move(s, want)
            self.routed[s["id"]] = want

    def status(self, cfg: dict) -> dict:
        dump = self.dump(max_age=0.5)
        on = bool(self.procs)
        return {"available": self.available, "running": self.running,
                "devices": {ch: self.target(ch) for ch in CHANNELS} if on else {},
                "outputs": devices(dump, "Audio/Sink"), "inputs": devices(dump, "Audio/Source"),
                "streams": streams(dump) if on else [],
                "dial": {"game": self.dial[0], "chat": self.dial[1]} if self.dial else None,
                "suppressor": bool(self.rnnoise), "streamer": STREAM in self.procs,
                "can_stream": self.can_link}

    # ------------------------------------------------------------ stop
    def _kill(self, ch: str) -> None:
        cur = self.procs.pop(ch, None)
        self.nodes.pop(ch, None)
        self.applied.pop(ch, None)
        if not cur:
            return
        proc = cur["proc"]
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        try:
            os.unlink(cur["path"])
        except OSError:
            pass

    def stop(self) -> None:
        if not self.procs:
            return
        try:
            dump = self.dump()
            for s in streams(dump):
                if s["id"] in self.routed and s["channel"]:     # not if moved elsewhere since
                    self._move(s, None)
            if ours(default_sink(dump)) and self.prev_sink:
                self._set_default("default.configured.audio.sink", self.prev_sink)
            if ours(default_source(dump)) and self.prev_source:
                self._set_default("default.configured.audio.source", self.prev_source)
        except (OSError, subprocess.SubprocessError):
            pass
        for ch in list(self.procs):
            self._kill(ch)
        self.prev_sink = self.prev_source = None
        self.routed = {}
        log.info("mixer stopped")


def save_preset(cfg: dict, name: str, channel: str, eq) -> None:
    cfg.setdefault("presets", {})[name] = {"kind": preset_kind(channel), "bands": copy.deepcopy(bands(eq))}
