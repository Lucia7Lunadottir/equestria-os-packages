"""Logitech G mice. Protocols from OpenRGB (GPL-2.0): LogitechGLightsyncController (older wired models with a fixed
lighting feature) and LogitechProtocolCommon (HID++ 2.0 with the lighting features 0x8070 / 0x8071, which most
Logitech G mice have, wired or through a Lightspeed receiver).

HID++ long messages are 20-byte output reports: 11 <device> <feature index> <function|sw id> <16 data bytes>,
every request is answered with the same header. Feature indexes differ per device and are asked from the root
feature (index 0, function 0: "which index has feature page X?").
"""

import re

from .. import hid
from ..hid import HidIO
from .base import LightingDevice, Look, Match, TableDevice, pad

VID = 0x046D
LONG = 0x11
SPEEDS = (0xC8, 0x32, 0x0A)              # slow, normal, fast (×100 ms on the wire)
BRIGHTNESS = 0x64


def _long(device: int, feature: int, function: int, data: bytes | bytearray | list[int] = b"") -> bytes:
    return bytes([LONG, device, feature, function]) + pad(data, 16)


class LogitechLightsync(TableDevice):
    """G203 Prodigy, G303, G403 HERO, G Pro (HERO): HID++ long messages to the fixed feature index 0x0E."""

    family = "Logitech"
    kind = "mouse"
    MODES = {"static": 0x01, "rainbow_cycle": 0x02, "breathe": 0x03}
    MODELS = (
        Match(VID, 0xC084, "Logitech G203 Prodigy", interface=1, usage_page=0xFF00, params={"fn": 0x3A, "zones": 1}),
        Match(VID, 0xC080, "Logitech G303 Daedalus Apex", interface=1, usage_page=0xFF00,
              params={"fn": 0x3A, "zones": 2}),
        Match(VID, 0xC08F, "Logitech G403 HERO", interface=1, usage_page=0xFF00, params={"fn": 0x3A, "zones": 2}),
        Match(VID, 0xC085, "Logitech G Pro Gaming Mouse", interface=1, usage_page=0xFF00,
              params={"fn": 0x3C, "zones": 1}),
        Match(VID, 0xC08C, "Logitech G Pro HERO Gaming Mouse", interface=1, usage_page=0xFF00,
              params={"fn": 0x3C, "zones": 1}),
    )

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.write(pad([0x10, 0xFF, 0x0E, 0x8A, 0x00, 0x00], 7))          # the mouse's own effects, not direct
        io.read(20, timeout=0.05)
        speed = SPEEDS[look.speed] * 100
        for zone in range(self.params["zones"]):
            buf = bytearray(20)
            buf[0:9] = bytes([LONG, 0xFF, 0x0E, self.params["fn"], zone, self.MODES[look.effect], *look.rgb])
            if look.effect == "static":
                buf[9] = 0x02
            elif look.effect == "rainbow_cycle":
                buf[11], buf[12], buf[13] = speed >> 8, speed & 0xFF, BRIGHTNESS
            else:
                buf[9], buf[10], buf[12] = speed >> 8, speed & 0xFF, BRIGHTNESS
            io.write(bytes(buf))
            io.read(20, timeout=0.05)


class LogitechG203Lightsync(TableDevice):
    """G203 Lightsync (LogitechG203LController): 11 FF 0E 10 00 <mode> R G B … at the fixed feature 0x0E;
    modes 1 static, 2 cycle, 3 wave, 4 breathing; brightness 1..100."""

    family = "Logitech"
    kind = "mouse"
    MODES = {"static": 0x01, "rainbow_cycle": 0x02, "rainbow_wave": 0x03, "breathe": 0x04}
    MODELS = (Match(VID, 0xC092, "Logitech G203 Lightsync", interface=1, usage_page=0xFF00, usage=0x02),
              Match(VID, 0xC09D, "Logitech G203 Lightsync", interface=1, usage_page=0xFF00, usage=0x02))

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        speed = SPEEDS[look.speed] * 100
        buf = bytearray(20)
        buf[0:9] = bytes([LONG, 0xFF, 0x0E, 0x10, 0x00, self.MODES[look.effect], *look.rgb])
        if look.effect == "static":
            buf[9] = 0x02
        elif look.effect == "rainbow_cycle":
            buf[11], buf[12], buf[13] = speed >> 8, speed & 0xFF, BRIGHTNESS
        elif look.effect == "breathe":
            buf[9], buf[10], buf[12] = speed >> 8, speed & 0xFF, BRIGHTNESS
        else:
            buf[12], buf[13], buf[14] = SPEEDS[look.speed], 0x01, BRIGHTNESS
        io.write(bytes(buf))
        io.read(20, timeout=0.05)


class LogitechG600(TableDevice):
    """G600: one 8-byte feature report F1 R G B <mode 0 static, 1 breathing, 2 cycle> <speed 0x0F slow … 0x01 fast>."""

    family = "Logitech"
    kind = "mouse"
    MODES = {"static": 0x00, "breathe": 0x01, "rainbow_cycle": 0x02}
    MODELS = (Match(VID, 0xC24A, "Logitech G600 Gaming Mouse", interface=1, usage_page=0xFF80),)

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.set_feature(bytes([0xF1, *look.rgb, self.MODES[look.effect], (0x0F, 0x03, 0x01)[look.speed], 0x00, 0x00]))


# ── HID++ 2.0, any Logitech G device with the lighting feature ───────────────

FEATURE_8070, FEATURE_8071 = 0x8070, 0x8071
FX_ON, FX_SPECTRUM, FX_BREATHING = 0x0001, 0x0003, 0x000A
EFFECT_FX = {"static": FX_ON, "rainbow_cycle": FX_SPECTRUM, "breathe": FX_BREATHING}
GAMING_NAME = re.compile(r"\bG\s?\d{3}\b|\bPRO\b|Lightspeed|Gaming", re.IGNORECASE)
# Receivers (ids from OpenRGB): the device behind them is device 1, not 0xFF.
MOUSE_RECEIVER = 0xC539                                  # G Lightspeed receiver
RECEIVER_IDS = {MOUSE_RECEIVER, 0xC541, 0xC545, 0xC547}  # + the G915 / G915 TKL keyboard receivers


class HidppError(OSError):
    pass


class _Hidpp:
    """Request/answer over one node."""

    def __init__(self, io: HidIO, device: int):
        self.io = io
        self.device = device

    def call(self, feature: int, function: int, data: bytes | bytearray | list[int] = b"") -> bytes:
        self.io.drain()
        self.io.write(_long(self.device, feature, function | 0x01, data))
        for _ in range(8):
            answer = self.io.read(20, timeout=0.2)
            if answer is None:
                break
            if len(answer) >= 4 and answer[1] == self.device and answer[2] == 0xFF:
                raise HidppError(f"HID++ error {answer[-1] if len(answer) > 5 else '?'}")
            if len(answer) >= 4 and answer[1] == self.device and answer[2] == feature:
                return bytes(answer[4:]) + bytes(max(0, 16 - len(answer[4:])))
        raise HidppError("no answer")

    def feature_index(self, page: int) -> int:
        return self.call(0x00, 0x00, [page >> 8, page & 0xFF])[0]


def _lighting_feature(link: _Hidpp) -> tuple[int, int]:
    for page in (FEATURE_8070, FEATURE_8071):
        index = link.feature_index(page)
        if index:
            return page, index
    raise HidppError("no lighting feature")


def _zones(link: _Hidpp, page: int, index: int) -> dict[int, list[int]]:
    """zone -> its effect kinds (position = effect index), as OpenRGB's getRGBconfig reads them."""
    zones: dict[int, list[int]] = {}
    if page == FEATURE_8070:
        for zone in range(link.call(index, 0x00)[0]):
            info = link.call(index, 0x10, [zone])
            kinds = []
            for fx in range(info[3]):
                answer = link.call(index, 0x20, [zone, fx])
                kinds.append(answer[2] << 8 | answer[3])
            zones[info[0]] = kinds
    else:
        count = link.call(index, 0x00, [0xFF, 0xFF])
        for zone in range(count[1] << 8 | count[2]):
            info = link.call(index, 0x00, [zone, 0xFF])
            kinds = []
            for fx in range(info[4]):
                answer = link.call(index, 0x00, [zone, fx])
                kinds.append(answer[2] << 8 | answer[3])
            zones[info[0]] = kinds
    return zones


class LogitechHidpp(LightingDevice):
    """Any other Logitech G mouse (or keyboard) whose firmware has HID++ 2.0 feature 0x8070 or 0x8071."""

    family = "Logitech HID++"
    kind = "mouse"

    def __init__(self, info: hid.HidInfo, kind: str):
        super().__init__(info, info.name or "Logitech G")
        self.kind = kind
        self.device_index = 0x01 if info.product in RECEIVER_IDS else 0xFF

    @classmethod
    def find(cls, info: hid.HidInfo) -> "LogitechHidpp | None":
        if info.vendor != VID or not (info.has_collection(0xFF00, 0x02) or info.has_collection(0xFF43)):
            return None
        if any(m.fits(info) for c in (LogitechLightsync, LogitechG203Lightsync, LogitechG600) for m in c.MODELS):
            return None
        from .lamparray import guess_kind
        kind = guess_kind(info) or ("mouse" if info.product == MOUSE_RECEIVER else None)
        if kind is None:
            return None
        device = cls(info, kind)
        try:                                   # with access: ask the device whether it has the lighting feature
            with hid.open_node(info.dev_path) as io:
                _lighting_feature(_Hidpp(io, device.device_index))
            return device
        except HidppError:
            return None
        except OSError:                        # no access yet: only names that look like Logitech G gear
            return device if GAMING_NAME.search(info.name) else None

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe", "rainbow_cycle")

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        link = _Hidpp(io, self.device_index)
        page, index = _lighting_feature(link)
        zones = _zones(link, page, index)
        if page == FEATURE_8070:
            link.call(index, 0x80, [0x00, 0x00])           # firmware effects, not software control
        else:
            link.call(index, 0x50, [0x01, 0x03, 0x05])     # 8071: lighting under host control
        speed = SPEEDS[look.speed] * 100
        wanted = EFFECT_FX[look.effect]
        for zone, kinds in zones.items():
            fx = kinds.index(wanted) if wanted in kinds else (kinds.index(FX_ON) if FX_ON in kinds else 0)
            kind = kinds[fx] if kinds else FX_ON
            data = bytearray(16)
            data[0], data[1] = zone, fx
            data[2:5] = bytes(look.rgb)
            if kind == FX_SPECTRUM:
                data[7], data[8], data[9] = speed >> 8, speed & 0xFF, BRIGHTNESS
            elif kind == FX_BREATHING:
                data[5], data[6], data[8] = speed >> 8, speed & 0xFF, BRIGHTNESS
            data[12] = 0x00 if page == FEATURE_8070 else 0x01
            link.call(index, 0x30 if page == FEATURE_8070 else 0x10, data)
