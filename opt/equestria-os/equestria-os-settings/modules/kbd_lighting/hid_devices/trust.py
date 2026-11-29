"""Trust GXT 114 and GXT 180 mice. Protocols from OpenRGB (GPL-2.0), TrustGXT114Controller / TrustGXT180Controller.

GXT 180: 64-byte feature report 03 06 BB AA 2A 00 0A 00 R G B <mode> 00 <brightness 0..5> <speed 0x0A slow … 0 fast>
GXT 114: 154-byte feature report, id 0x04, mode at 93, speed-or-brightness at 96, colour at 103, fixed bytes."""

from ..hid import HidIO
from .base import Look, Match, TableDevice, speed_between

VID = 0x145F


class TrustGxt180(TableDevice):
    family = "Trust"
    kind = "mouse"
    MODES = {"static": 0x01, "breathe": 0x02, "rainbow_cycle": 0x03}
    MODELS = (Match(VID, 0x0248, "Trust GXT 180", interface=1, usage_page=0xFFA0, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        buf = bytearray(64)
        buf[0:7] = bytes([0x03, 0x06, 0xBB, 0xAA, 0x2A, 0x00, 0x0A])
        buf[8:11] = bytes(look.rgb)
        buf[11] = self.MODES[look.effect]
        buf[13] = 0x05
        buf[14] = speed_between(0x0A, 0x00, look.speed)
        io.set_feature(bytes(buf))


class TrustGxt114(TableDevice):
    family = "Trust"
    kind = "mouse"
    MODES = {"static": 0x28, "breathe": 0x22, "flash": 0x42}
    FF_AT = (101, 108, 109, 113, 114, 115, 117, 118, 119, 124, 127, 128, 131, 134, 135, 138, 139, 141, 142, 143, 144)
    FIXED = {8: 0x4C, 71: 0x11, 72: 0xB0, 74: 0x89, 75: 0x0E, 76: 0x9D, 77: 0xA7, 78: 0xB7,
             148: 0x58, 149: 0x30, 150: 0x31, 151: 0x30, 152: 0x31, 153: 0x30}
    MODELS = (Match(VID, 0x026D, "Trust GXT 114", interface=1, usage_page=0xFF00, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        buf = bytearray(154)
        buf[0] = 0x04
        buf[93] = self.MODES[look.effect]
        buf[96] = 0xA2 if look.effect == "static" else speed_between(0x12, 0x62, look.speed)
        buf[103:106] = bytes(look.rgb)
        for i in range(79, 90):
            buf[i] = 0x80
        for i in self.FF_AT:
            buf[i] = 0xFF
        for i, value in self.FIXED.items():
            buf[i] = value
        io.set_feature(bytes(buf))
