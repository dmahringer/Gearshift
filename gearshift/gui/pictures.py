"""Real pictures of the user's devices, with the places of their keys, buttons and lights.

The pictures are Logitech's G HUB artwork and stay Logitech's copyright: none are shipped with
Gearshift. For a device that is connected, its picture is downloaded once from the OpenLogi
project's asset server and kept in ~/.cache/gearshift/pictures. Nothing but the request for that
model's files is sent. Until it is there, or when the model is unknown, the computer is offline
or pictures are switched off, art.py draws the device itself.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QPointF, QRectF, QSettings, QSizeF, Qt, Signal
from PySide6.QtGui import QImage, QPainterPath, QPixmap

from ..hidpp.features import PERKEY_NAMES
from ..paths import RUNTIME_DIR, WINDOWS

log = logging.getLogger(__name__)

BASE_URL = "https://assets.openlogi.org/"
CACHE_DIR = (os.path.join(RUNTIME_DIR, "pictures") if WINDOWS else
             os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "gearshift", "pictures"))
MAX_FILE = 16 << 20
MAX_WIDTH = 1600                     # the originals are up to 3850 px wide
INDEX_AGE = 7 * 86400                # look for newly added models at most once a week
RETRY = 300                          # seconds until the next try when the download failed

CONSUMER_KEYS = {181: "KEY_NEXTSONG", 182: "KEY_PREVIOUSSONG", 205: "KEY_PLAYPAUSE", 226: "KEY_MUTE"}
BUTTONS = ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA"]
# G6 and up are numbered like the HID buttons on a G502 (checked on hardware), not on every mouse
G502_BUTTONS = BUTTONS + ["BTN_FORWARD", "BTN_BACK", "BTN_TASK", "BTN_0x118", "BTN_0x119", "BTN_0x11a"]


@dataclass
class View:
    """One side of the device. Places are in `size` units, whatever the image's resolution."""
    pixmap: QPixmap
    size: QSizeF
    keys: dict[str, QPainterPath] = field(default_factory=dict)      # evdev name -> key area
    buttons: dict[int, QPointF] = field(default_factory=dict)        # G number -> marker
    lights: list[tuple[str, QPainterPath]] = field(default_factory=list)   # zone location, area


# ---------------------------------------------------------------------- reading metadata.json
def _area(rendering: dict) -> QPainterPath | None:
    path = QPainterPath()
    if rendering.get("type") == "rect":
        x, y, w, h = (float(rendering["rect"][k]) for k in ("x", "y", "width", "height"))
        path.addRoundedRect(QRectF(x, y, w, h), min(w, h) * 0.1, min(w, h) * 0.1)
    elif rendering.get("type") == "circle":
        cx, cy, r = (float(rendering["circle"][k]) for k in ("cx", "cy", "r"))
        path.addEllipse(QPointF(cx, cy), r, r)
    return None if path.isEmpty() else path


def _key_name(zone: str, ident: int) -> str | None:
    if zone == "PERKEY_KEYBOARD":                    # USB HID usage
        return PERKEY_NAMES.get(ident - 0xE0 + 104 if ident >= 0xE0 else ident - 3)
    if zone == "PERKEY_CONSUMER":
        return CONSUMER_KEYS.get(ident)
    if zone == "PERKEY_INDICATOR" and ident == 1:
        return "KEY_KBDILLUMTOGGLE"
    return f"G{ident}" if zone == "PERKEY_GKEY" else None


def parse_view(image: dict, pixmap: QPixmap) -> View:
    origin = image.get("origin") or {}
    v = View(pixmap, QSizeF(float(origin.get("width") or pixmap.width()),
                            float(origin.get("height") or pixmap.height())))
    for zone in image.get("zones", []):
        zid = zone.get("id", "")
        for comp in zone.get("components", []):
            areas = [a for a in map(_area, comp.get("renderings", [])) if a]
            if not areas:
                continue
            key = _key_name(zid, int(comp["id"])) if zid.startswith("PERKEY_") and "id" in comp else None
            if key:
                v.keys[key] = areas[0]
            else:
                v.lights += [("logo" if zid.endswith("BRANDING") else "primary", a) for a in areas]
    for a in image.get("assignments", []):
        m = re.search(r"_g(\d+)_", a.get("slotId", ""))
        if m and a.get("marker"):
            v.buttons[int(m[1])] = QPointF(float(a["marker"]["x"]), float(a["marker"]["y"]))
    return v


def button_name(number: int, dev: dict) -> str | None:
    """Gearshift's name for the button a picture calls G<number>."""
    if f"SPY_{number}" in (dev.get("spy_buttons") or []):
        return f"SPY_{number}"
    names = G502_BUTTONS if "G502" in (dev.get("name") or "").upper() else BUTTONS
    return names[number - 1] if 0 < number <= len(names) else None


# ---------------------------------------------------------------------- downloading
def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "device-pictures/1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError(f"{url}: too big")
    return data


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def find_model(index: dict, ids: list[str], name: str) -> tuple[str, dict] | None:
    """The index entry for a device's product ids. Regional twins (G913/G915) share theirs and
    are told apart by the entry's own name only."""
    hits = [(k, e) for k, e in index.get("devices", {}).items()
            if any(i[-4:].lower() in ids for i in e.get("modelIds", []))]
    hits.sort(key=lambda h: h[0].replace("_", " ").upper() not in name.upper())
    return hits[0] if hits else None


class Pictures(QObject):
    changed = Signal()               # a picture arrived, or pictures were switched on or off

    def __init__(self, cache: str = CACHE_DIR, get=http_get, enabled: bool = True):
        super().__init__()
        self.cache, self._get, self._enabled = cache, get, enabled
        self._views: dict[str, dict[str, View]] = {}
        self._next: dict[str, float] = {}      # when to look for a missing picture again
        self._fetched: set[str] = set()
        self._lock = threading.Lock()          # one download at a time: they share the index

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, on: bool) -> None:
        self._enabled = on
        self.changed.emit()

    def views(self, dev: dict) -> dict[str, View]:
        """{"front": View, "side": View}, or {} (for now): then draw the device instead."""
        model = dev.get("model") or {}
        ids = [i.lower() for i in model.get("ids", []) if re.fullmatch(r"[0-9a-fA-F]{4}", i)]
        if not self._enabled or not ids:
            return {}
        key = f"{'-'.join(ids)}_{int(model.get('ext') or 0)}"
        if key not in self._views and time.monotonic() >= self._next.get(key, 0):
            self._next[key] = float("inf")
            views = self._load(os.path.join(self.cache, key))
            if views:
                self._views[key] = views
            elif key not in self._fetched:
                threading.Thread(target=self._fetch, daemon=True, name="device-picture",
                                 args=(key, ids, int(model.get("ext") or 0), dev.get("name") or "")).start()
        return self._views.get(key, {})

    @staticmethod
    def _load(folder: str) -> dict[str, View]:
        try:
            with open(os.path.join(folder, "metadata.json")) as f:
                images = {i.get("key"): i for i in json.load(f).get("images", [])}
            out = {}
            for name, key in (("front", "device_image"), ("side", "device_side")):
                pm = QPixmap(os.path.join(folder, name + ".png"))
                if not pm.isNull():
                    out[name] = parse_view(images.get(key, {}), pm)
            return out if "front" in out else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as ex:
            log.warning("device picture in %s is unusable: %s", folder, ex)
            return {}

    # ------------------------------------------------------------ worker thread
    def _fetch(self, key: str, ids: list[str], ext: int, name: str) -> None:
        try:
            with self._lock:
                self._download(os.path.join(self.cache, key), ids, ext, name)
        except (OSError, http.client.HTTPException) as ex:      # offline, for example
            log.warning("picture for %s not downloaded: %s", name, ex)
            self._next[key] = time.monotonic() + RETRY
        except (LookupError, ValueError, TypeError, AttributeError) as ex:
            log.warning("no picture for %s: %s", name, ex)
        else:
            self._fetched.add(key)
            self._next[key] = 0
            self.changed.emit()

    def _index(self, ids: list[str], name: str) -> tuple[str, dict]:
        path = os.path.join(self.cache, "index.json")
        try:
            age = time.time() - os.stat(path).st_mtime
            with open(path) as f:
                hit = find_model(json.load(f), ids, name)
        except (OSError, ValueError):
            age, hit = INDEX_AGE, None
        if not hit and age >= INDEX_AGE:
            data = self._get(BASE_URL + "index.json")
            hit = find_model(json.loads(data), ids, name)
            _write(path, data)
        if not hit:
            raise LookupError("model not in the index")
        return hit

    def _download(self, folder: str, ids: list[str], ext: int, name: str) -> None:
        model, entry = self._index(ids, name)
        base = entry["asset_path"]
        if not re.fullmatch(r"v\d+/devices/[\w.-]+/", base):
            raise ValueError(f"unexpected path {base!r}")
        sums = {f["name"]: f["sha256"] for f in entry["files"]}

        def get(src: str) -> bytes:
            if src not in sums or not re.fullmatch(r"[\w./-]+", src) or ".." in src:
                raise ValueError(f"unexpected file {src!r}")
            data = self._get(BASE_URL + base + src)
            if hashlib.sha256(data).hexdigest() != sums[src]:
                raise ValueError(f"{src}: wrong checksum")
            return data

        devices = {d["modelId"]: {r["key"]: r["src"] for r in d.get("resources", [])}
                   for d in json.loads(get("manifest.json")).get("devices", [])}
        # each colour of a model has its own picture
        files = devices.get(f"{model}_ext{ext}") or devices.get(model) or next(iter(devices.values()), {})
        if "device_image" not in files:
            raise LookupError("model has no picture")
        for out, res in (("front", "device_image"), ("side", "device_side")):
            if res in files:
                img = QImage.fromData(get(files[res]))
                if img.isNull() and out == "front" and "front.png" in sums:     # Qt without WebP
                    img = QImage.fromData(get("front.png"))
                if img.isNull():
                    raise ValueError(f"{files[res]}: can't read this image format")
                if img.width() > MAX_WIDTH:
                    img = img.scaledToWidth(MAX_WIDTH, Qt.SmoothTransformation)
                os.makedirs(folder, exist_ok=True)
                if not img.save(os.path.join(folder, out + ".png")):
                    raise OSError(f"can't write to {folder}")
        # last: a folder with metadata.json is complete
        _write(os.path.join(folder, "metadata.json"), get(files["image_metadata"]) if "image_metadata" in files else b"{}")


_library: Pictures | None = None


def library() -> Pictures:
    global _library
    if _library is None:
        on = QSettings("gearshift", "gearshift").value("device_pictures", False, type=bool)   # opt-in, see app.set_pictures
        _library = Pictures(enabled=on)
    return _library
