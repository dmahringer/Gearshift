"""A simulated HID++ 2.0 gaming mouse, speaking raw packets."""
import struct

from gearshift.hidpp.transport import REPORT_LONG

FEATURES = [0x0000, 0x0001, 0x0005, 0x1004, 0x2201, 0x8060, 0x8070, 0x8100, 0x1B04]


class FakeMouse:
    def __init__(self, index=0xFF, name="G502 X PLUS", dj=False):
        self.index = index
        self.dj = dj   # behave like a logitech-dj child node: 0xFF is rewritten to the slot
        self.name = name.encode()
        self.dpi = 1600
        self.rate_ms = 1
        self.mode = 1
        self.effects_set = []
        self.sent = []
        self._listeners = []
        self.closed = False
        self.features = list(FEATURES)
        self.gkey_sw = None
        self.sw_light = None
        self.perkey_fills = []
        self.frames = 0
        self.spy_on = False
        self.spy_map = []

    def add_listener(self, fn):
        self._listeners.append(fn)

    def handle(self, pkt: bytes) -> bytes:
        dev, fidx, fnsw = pkt[1], pkt[2], pkt[3]
        fn, p = fnsw >> 4, pkt[4:]
        FEATURES = self.features
        fid = FEATURES[fidx] if fidx < len(FEATURES) else None
        out = bytearray(16)

        def err(code):
            return bytes([REPORT_LONG, dev, 0xFF, fidx, fnsw, code]) + bytes(14)

        if dev != self.index:
            return bytes([0x10, dev, 0x8F, fidx, fnsw, 0x08, 0])
        if fid == 0x0000 and fn == 0:
            want = struct.unpack(">H", p[:2])[0]
            out[0] = FEATURES.index(want) if want in FEATURES else 0
        elif fid == 0x0000 and fn == 1:
            out[0:3] = bytes([4, 2, p[2]])
        elif fid == 0x0001 and fn == 0:
            out[0] = len(FEATURES) - 1
        elif fid == 0x0001 and fn == 1:
            out[0:2] = struct.pack(">H", FEATURES[p[0]])
        elif fid == 0x0005 and fn == 0:
            out[0] = len(self.name)
        elif fid == 0x0005 and fn == 1:
            chunk = self.name[p[0]:p[0] + 16]
            out[0:len(chunk)] = chunk
        elif fid == 0x0005 and fn == 2:
            out[0] = getattr(self, "kind", 3)
        elif fid == 0x1004 and fn == 1:
            out[0:3] = bytes([76, 4, 0])
        elif fid == 0x2201 and fn == 1:
            out[0] = 0
            out[1:7] = struct.pack(">HHH", 100, 0xE000 | 50, 25600)
        elif fid == 0x2201 and fn == 2:
            out[0:5] = bytes([0]) + struct.pack(">HH", self.dpi, 1600)
        elif fid == 0x2201 and fn == 3:
            self.dpi = struct.unpack(">H", p[1:3])[0]
            if self.mode != 2:
                return err(8)
        elif fid == 0x8060 and fn == 0:
            out[0] = 0b10001011  # 1,2,4,8 ms
        elif fid == 0x8060 and fn == 1:
            out[0] = self.rate_ms
        elif fid == 0x8060 and fn == 2:
            self.rate_ms = p[0]
        elif fid == 0x8070 and fn == 0:
            out[0] = 2
        elif fid == 0x8070 and fn == 1:
            out[0:4] = bytes([p[0], 0, 1 if p[0] == 0 else 2, 4])
        elif fid == 0x8070 and fn == 2:
            eff = [0x0000, 0x0001, 0x0003, 0x000A][p[1]]
            out[0:4] = bytes([p[0], p[1]]) + struct.pack(">H", eff)
        elif fid == 0x8070 and fn == 3:
            self.effects_set.append(bytes(p[:13]))
        elif fid == 0x8100 and fn == 1:
            self.mode = p[0]
        elif fid == 0x8100 and fn == 0:
            out[5] = getattr(self, "button_count", 0)
        elif fid == 0x8100 and fn == 2:
            out[0] = self.mode
        elif fid == 0x0003 and fn == 0:
            out[0] = 3
            out[1:5] = getattr(self, "serial", b"\x00\x00\x00\x00")
        elif fid == 0x8071 and fn == 0:
            if p[0] == 0xFF:
                out[2] = 2                                   # two clusters
            elif p[1] == 0xFF:
                out[2:5] = bytes([0, 1 if p[0] == 0 else 2, 3])   # location, 3 effects
            else:
                out[0:4] = bytes([p[0], p[1]]) + struct.pack(">H", [0x0000, 0x0001, 0x000A][p[1]])
        elif fid == 0x8071 and fn == 5:
            self.sw_light = p[1]
        elif fid == 0x8071 and fn == 1:
            self.effects_set.append(bytes(p[:13]))
        elif fid == 0x8081 and fn == 0:
            if p[1] == 0:
                out[2:5] = bytes([0b11111110, 0xFF, 0b00000111])   # keys 1..18
        elif fid == 0x8081 and fn == 6:
            self.perkey_fills.append((bytes(p[0:3]), [k for k in p[3:16] if k]))
        elif fid == 0x8081 and fn == 7:
            self.frames += 1
        elif fid == 0x8010 and fn == 0:
            out[0] = 5
        elif fid == 0x8010 and fn == 2:
            self.gkey_sw = p[0]
        elif fid == 0x8020 and fn == 0:
            out[0] = 3
        elif fid == 0x8020 and fn == 1:
            self.mkey_leds = p[0]
        elif fid == 0x8030 and fn == 0:
            self.mr_led = p[0]
        elif fid in (0x1B00, 0x1B04) and fn == 0:
            out[0] = len(getattr(self, "cids", []))
        elif fid in (0x1B00, 0x1B04) and fn == 1:
            out[0:2] = struct.pack(">H", self.cids[p[0]])
        elif fid == 0x8110 and fn == 0:
            out[0] = len(self.spy_map)
        elif fid == 0x8110 and fn in (1, 2):
            self.spy_on = fn == 1
        elif fid == 0x8110 and fn == 3:
            out[0:len(self.spy_map)] = bytes(self.spy_map)
        else:
            return err(7)
        return bytes([REPORT_LONG, dev, fidx, fnsw]) + bytes(out)

    # transport API
    def request(self, data, match, timeout=1.0):
        self.sent.append(data)
        if self.dj and data[1] == 0xFF:
            data = data[:1] + bytes([self.index]) + data[2:]
        resp = self.handle(data)
        return resp if match(resp) else None


class FakeG502(FakeMouse):
    """G502 LIGHTSPEED with the mouse button spy (0x8110). In host mode its firmware maps
    buttons 6-9 (G7, G8, sniper, G9) to nothing, so evdev never sees them."""

    HOST_MAP = [1, 2, 3, 4, 5, 0, 0, 0, 0, 0, 0]

    def __init__(self, index=1, host_map=None):
        super().__init__(index=index, name="G502 LIGHTSPEED Wireless Gaming Mouse")
        self.features = FEATURES + [0x0003, 0x8110]
        self.serial = b"\x50\x2a\x00\x01"
        self.host_map = list(self.HOST_MAP if host_map is None else host_map)
        self.spy_map = [0] * len(self.host_map)    # all zeros until host mode

    def handle(self, pkt):
        r = super().handle(pkt)
        self.spy_map = self.host_map if self.mode == 2 else [0] * len(self.host_map)
        return r

    def spy_event(self, held: int) -> bytes:
        """The notification the mouse sends while spying: bitmap of held buttons."""
        idx = self.features.index(0x8110)
        return bytes([0x11, self.index, idx, 0x00]) + held.to_bytes(2, "big") + bytes(14)


class FakeVoltageMouse(FakeMouse):
    """G502 LIGHTSPEED style: battery only as a voltage (0x1001), with a charge flag byte."""

    def __init__(self, index=1):
        super().__init__(index=index, name="G502 LIGHTSPEED Wireless Gaming Mouse")
        self.features = [0x0000, 0x0001, 0x0005, 0x1001, 0x2201, 0x8060, 0x8070]
        self.mv, self.flags = 3800, 0x00

    def handle(self, pkt):
        fidx, fnsw = pkt[2], pkt[3]
        fid = self.features[fidx] if fidx < len(self.features) else None
        if fid == 0x1001 and fnsw >> 4 == 0:
            out = self.mv.to_bytes(2, "big") + bytes([self.flags]) + bytes(13)
            return bytes([REPORT_LONG, pkt[1], fidx, fnsw]) + out
        return super().handle(pkt)

    def voltage_event(self) -> bytes:
        """What the mouse sends by itself when it is plugged in, unplugged or the level moves."""
        idx = self.features.index(0x1001)
        return bytes([0x11, self.index, idx, 0x00]) + self.mv.to_bytes(2, "big") + bytes([self.flags]) + bytes(13)


class FakeProX2(FakeMouse):
    """PRO X 2 over its cable: extended DPI (0x2202) and report rate (0x8061). Answers are
    the ones a real mouse gave; it refuses a new report rate outside host mode."""

    DPI_LIST = bytes.fromhex("0064e00100c8e00201f4e00503e8e00a07d0e0141388e0322710e0644e20e07d7d00e0c8abe0")

    def __init__(self):
        super().__init__(name="PRO X 2")
        self.features = [0x0000, 0x0001, 0x0003, 0x0005, 0x1004, 0x2202, 0x8061, 0x8100]
        self.serial = b"\x0a\x1b\x2c\x3d"
        self.dpi = self.dpi_y = 800
        self.lod, self.rate = 2, 3

    def handle(self, pkt):
        fidx, fnsw = pkt[2], pkt[3]
        fn, p = fnsw >> 4, pkt[4:]
        fid = self.features[fidx] if fidx < len(self.features) else None
        out = bytearray(16)
        if fid == 0x2202 and fn == 1:
            out[0:3] = bytes([0, 5, 0x0F])
        elif fid == 0x2202 and fn == 2:
            page = self.DPI_LIST[p[2] * 13:(p[2] + 1) * 13]
            out[0:3 + len(page)] = bytes(p[0:3]) + page
        elif fid == 0x2202 and fn == 5:
            out[0:10] = struct.pack(">BHHHHB", 0, self.dpi, 800, self.dpi_y, 800, self.lod)
        elif fid == 0x2202 and fn == 6:
            _, self.dpi, self.dpi_y, self.lod = struct.unpack(">BHHB", p[:6])
        elif fid == 0x8061 and fn == 1:
            out[1] = 0x0F
        elif fid == 0x8061 and fn == 2:
            out[0] = self.rate
        elif fid == 0x8061 and fn == 3:
            if self.mode != 2:
                return bytes([REPORT_LONG, pkt[1], 0xFF, fidx, fnsw, 2]) + bytes(14)
            self.rate = p[0]
        else:
            return super().handle(pkt)
        return bytes([REPORT_LONG, pkt[1], fidx, fnsw]) + bytes(out)


class FakeKeyboard(FakeMouse):
    def __init__(self, index=1):
        super().__init__(index=index, name="G915 WIRELESS RGB MECHANICAL GAMING KEYBOARD")
        self.features = [0x0000, 0x0001, 0x0003, 0x0005, 0x1004, 0x8010, 0x8071, 0x8081, 0x8100,
                         0x8020, 0x8030]
        self.mkey_leds = None
        self.mr_led = None
        self.kind = 0   # keyboard
        self.serial = b"\x12\x34\xab\xcd"


class FakeReceiver:
    """Lightspeed receiver: HID++ 1.0 itself, forwards slot traffic to paired devices."""

    def __init__(self, devices):
        self.devices = devices          # slot -> fake device
        self.awake = {s: False for s in devices}
        self.writes = []
        self._listeners = []
        self.closed = False

    def add_listener(self, fn):
        self._listeners.append(fn)

    def write(self, data):
        self.writes.append(bytes(data))

    def notify(self, pkt):
        for fn in self._listeners:
            fn(pkt)

    def request(self, data, match, timeout=1.0):
        slot = data[1]
        if slot == 0xFF:                                     # receiver rejects 2.0 ping
            resp = bytes([0x10, 0xFF, 0x8F, data[2], data[3], 0x01, 0])
        elif slot in self.devices and self.awake[slot]:
            resp = self.devices[slot].handle(data)
        else:                                                # unknown/asleep device
            resp = bytes([0x10, slot, 0x8F, data[2], data[3], 0x08, 0])
        return resp if match(resp) else None


class FakeChild:
    """A receiver-paired device's own hidraw node (hid-logitech-dj)."""

    def __init__(self, device, slot=1):
        self.device, self.slot, self.awake = device, slot, False
        self._listeners = []
        self.closed = False

    def add_listener(self, fn):
        self._listeners.append(fn)

    def notify(self, pkt):
        for fn in self._listeners:
            fn(pkt)

    def write(self, data):
        pass

    def request(self, data, match, timeout=1.0):
        data = data[:1] + bytes([self.slot]) + data[2:]
        if not self.awake:   # receiver answers for the sleeping device
            resp = bytes([0x10, self.slot, 0x8F, data[2], data[3], 0x09, 0])
        else:
            resp = self.device.handle(data)
        return resp if match(resp) else None


class FakeHeadset(FakeMouse):
    """A wireless headset on its own USB dongle (G533/G733/G935 style): long reports only,
    battery over 0x1F20, sidetone 0x8300, a 5-band equalizer 0x8310, two light zones."""

    BANDS = [80, 240, 750, 2200, 6600]

    def __init__(self):
        super().__init__(index=0xFF, name="G733 Gaming Headset")
        self.features = [0x0000, 0x0001, 0x0003, 0x0005, 0x1F20, 0x8070, 0x8300, 0x8310]
        self.kind = 8
        self.serial = b"\x0a\xb5\x73\x30"
        self.on = True
        self.mv, self.charging = 3990, False
        self.sidetone, self.eq, self.auto_off = 40, [0, 0, 0, 0, 0], 10
        self.short_writes = 0

    def handle(self, pkt):
        if pkt[0] == 0x10:                     # not in its report descriptor
            self.short_writes += 1
            raise OSError(32, "Broken pipe")
        fidx, fnsw = pkt[2], pkt[3]
        fn, p = fnsw >> 4, pkt[4:]
        fid = self.features[fidx] if fidx < len(self.features) else None
        out = bytearray(16)
        if fid == 0x0000 and fn == 0:
            want = int.from_bytes(p[:2], "big")
            if want in self.features:
                out[0], out[2] = self.features.index(want), 2 if want == 0x1F20 else 0
        elif fid == 0x1F20 and fn == 0:
            if not self.on:
                return bytes([0x11, 0xFF, 0xFF, fidx, fnsw, 0x05]) + bytes(14)
            out[0:3] = self.mv.to_bytes(2, "big") + bytes([0x01 | (0x02 if self.charging else 0)])
        elif fid == 0x1F20 and fn == 1:
            out[0] = self.auto_off
        elif fid == 0x1F20 and fn == 2:
            self.auto_off = p[0]
        elif fid == 0x8300 and fn == 0:
            out[0] = self.sidetone
        elif fid == 0x8300 and fn == 1:
            self.sidetone = p[0]
        elif fid == 0x8310 and fn == 0:
            out[0:5] = bytes([len(self.BANDS), 12, 0, 0, 0])
        elif fid == 0x8310 and fn == 1:
            out[0] = p[0]
            for i, f in enumerate(self.BANDS[p[0]:p[0] + 7]):
                out[1 + 2 * i:3 + 2 * i] = f.to_bytes(2, "big")
        elif fid == 0x8310 and fn == 2:
            out[0:len(self.eq)] = bytes(g & 0xFF for g in self.eq)
        elif fid == 0x8310 and fn == 3:
            assert p[0] == 0x02
            self.eq = [int.from_bytes(p[1 + i:2 + i], "big", signed=True) for i in range(len(self.BANDS))]
        else:
            return super().handle(pkt)
        return bytes([0x11, 0xFF, fidx, fnsw]) + bytes(out)

    def adc_event(self) -> bytes:
        """What the headset sends when it is switched on or off."""
        idx = self.features.index(0x1F20)
        flags = (0x01 | (0x02 if self.charging else 0)) if self.on else 0
        return bytes([0x11, 0xFF, idx, 0x00]) + self.mv.to_bytes(2, "big") + bytes([flags]) + bytes(13)


class Replay:
    """Answers requests from a recorded GEARSHIFT_TRACE log (">>" request, "<<" answer).
    An unrecorded request times out, like a device that doesn't answer it."""

    def __init__(self, path):
        self.answers, self.sent, self._listeners, self.closed = {}, [], [], False
        self.long_only = True
        self.mute = lambda pkt: False  # requests that get no answer (a headset still switching on)
        req = None
        with open(path) as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3 or parts[0] not in (">>", "<<"):
                    continue
                data = bytes.fromhex("".join(parts[2:]))
                if parts[0] == ">>":
                    req = data
                elif req is not None:
                    self.answers[req] = data
                    req = None

    def add_listener(self, fn):
        self._listeners.append(fn)

    def write(self, data):
        pass

    def request(self, data, match, timeout=1.0):
        self.sent.append(bytes(data))
        resp = None if self.mute(data) else self.answers.get(bytes(data))
        if resp is None and not self.mute(data) and data[2] == 0 and data[3] >> 4 == 0:
            resp = bytes(data[:4]) + bytes(16)       # root: a feature the trace never asked for
        return resp if resp is not None and match(resp) else None
