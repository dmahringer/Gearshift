"""HID++ 2.0 device: feature discovery and feature calls."""
from __future__ import annotations

import logging
import struct
import threading

from .transport import REPORT_LONG, REPORT_SHORT, HidrawTransport

log = logging.getLogger(__name__)

SW_ID = 0x0A           # our software id (nonzero = not a notification)
DIRECT = 0xFF          # device index for wired / Bluetooth devices


class HidppError(Exception):
    CODES = {
        1: "unknown", 2: "invalid argument", 3: "out of range", 4: "hardware error",
        5: "logitech internal", 6: "invalid feature index", 7: "invalid function",
        8: "busy", 9: "unsupported",
    }

    # HID++ 1.0 (receiver) error codes are numbered differently
    CODES_V1 = {
        1: "invalid sub-id", 2: "invalid address", 3: "invalid value", 4: "connection failed",
        5: "too many devices", 6: "already exists", 7: "busy",
        8: "unknown device - off, asleep or not paired", 9: "resource error",
        10: "request unavailable", 11: "invalid parameter", 12: "wrong PIN",
    }

    def __init__(self, code: int, feature: int | None = None, fn: int | None = None, v1: bool = False):
        self.code = code
        self.v1 = v1
        name = (self.CODES_V1 if v1 else self.CODES).get(code, "?")
        super().__init__(f"HID++{' 1.0' if v1 else ''} error {code} ({name}) feature=0x{(feature or 0):04X} fn={fn}")


class FeatureMissing(Exception):
    pass


class HidppDevice:
    """One logical HID++ 2.0 device (a mouse, keyboard, headset ...)."""

    def __init__(self, transport: HidrawTransport, index: int = DIRECT, *, long_reports: bool = False):
        self.t = transport
        self.index = index
        self.long_reports = long_reports
        self._features: dict[int, int] = {0x0000: 0}   # feature id -> feature index
        self._versions: dict[int, int] = {}
        self._lock = threading.Lock()
        self.protocol: tuple[int, int] | None = None

    # -- low level ---------------------------------------------------------
    def _send(self, feat_index: int, fn: int, params: bytes, long: bool, timeout: float) -> bytes:
        fnsw = ((fn & 0x0F) << 4) | SW_ID
        if not (long or self.long_reports or getattr(self.t, "long_only", False)) and len(params) <= 3:
            pkt = bytes([REPORT_SHORT, self.index, feat_index, fnsw]) + params.ljust(3, b"\0")
        else:
            pkt = bytes([REPORT_LONG, self.index, feat_index, fnsw]) + params[:16].ljust(16, b"\0")

        idx = self.index

        def match(p: bytes) -> bool:
            # On a direct node (0xFF) there is only one device. Logitech-dj child nodes
            # (one per receiver slot) rewrite our 0xFF to the slot number, so the answer
            # comes back as e.g. device 1: accept it.
            if idx != DIRECT and p[1] != idx:
                return False
            if p[2] == feat_index and p[3] == fnsw:
                return True
            # HID++ 2.0 error: [rid, dev, 0xFF, featIdx, fnsw, code]
            if p[2] == 0xFF and p[3] == feat_index and p[4] == fnsw:
                return True
            # HID++ 1.0 error: [rid, dev, 0x8F, subId, addr, code]
            if p[2] == 0x8F and p[3] == feat_index and p[4] == fnsw:
                return True
            return False

        resp = self.t.request(pkt, match, timeout)
        if resp is None:
            raise TimeoutError(f"no answer from device {idx} (feat idx {feat_index} fn {fn})")
        if resp[2] in (0xFF, 0x8F):
            raise HidppError(resp[5], fn=fn, v1=resp[2] == 0x8F)
        return resp[4:]

    def call_index(self, feat_index: int, fn: int, *params: int | bytes, long=False, timeout=1.0) -> bytes:
        raw = b"".join(p if isinstance(p, (bytes, bytearray)) else bytes([p & 0xFF]) for p in params)
        with self._lock:
            return self._send(feat_index, fn, raw, long or len(raw) > 3, timeout)

    # -- features ---------------------------------------------------------
    def ping(self, timeout: float = 0.6) -> tuple[int, int]:
        r = self.call_index(0, 1, 0, 0, 0x5A, timeout=timeout)
        self.protocol = (r[0], r[1])
        return self.protocol

    def feature_index(self, feature_id: int) -> int:
        if feature_id in self._features:
            idx = self._features[feature_id]
            if idx == 0 and feature_id != 0:
                raise FeatureMissing(f"0x{feature_id:04X}")
            return idx
        r = self.call_index(0, 0, struct.pack(">H", feature_id))
        idx = r[0]
        self._features[feature_id] = idx
        if idx:
            self._versions[feature_id] = r[2]
        if idx == 0 and feature_id != 0:
            raise FeatureMissing(f"0x{feature_id:04X}")
        return idx

    def has(self, feature_id: int) -> bool:
        try:
            self.feature_index(feature_id)
            return True
        except FeatureMissing:
            return False

    def version(self, feature_id: int) -> int:
        self.feature_index(feature_id)
        if feature_id not in self._versions:     # known from the feature table: ask root
            r = self.call_index(0, 0, struct.pack(">H", feature_id))
            self._versions[feature_id] = r[2]
        return self._versions[feature_id]

    def call(self, feature_id: int, fn: int, *params, long=False, timeout=1.0) -> bytes:
        idx = self.feature_index(feature_id)
        try:
            return self.call_index(idx, fn, *params, long=long, timeout=timeout)
        except HidppError as e:
            e.args = (f"{e.args[0]} [feature 0x{feature_id:04X}]",)
            raise

    def list_features(self) -> dict[int, int]:
        """Full feature table via IFeatureSet (0x0001): {feature_id: index}."""
        count = self.call(0x0001, 0)[0]
        out = {0x0000: 0}
        for i in range(1, count + 1):
            r = self.call(0x0001, 1, i)
            fid = struct.unpack(">H", r[:2])[0]
            out[fid] = i
            self._features[fid] = i
        return out
