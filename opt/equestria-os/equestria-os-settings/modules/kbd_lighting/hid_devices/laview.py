"""Glorious Model I (Laview Technology chip). Protocol from OpenRGB (GPL-2.0), LaviewTechnologyController:
one 64-byte feature report, report id 0xA1: A1 0C 00 00 00 <profile 1> … [16] mode, [17..] colours,
[56] brightness, [58] speed."""

from ..hid import HidIO
from .base import Look, Match, TableDevice

MODES = {"static": 0x01, "flash": 0x02, "breathe": 0x04, "rainbow_cycle": 0x06, "rainbow_wave": 0x10}
SPEEDS = (1, 50, 64)        # OpenRGB clamps both brightness and speed to 64
RAINBOW = bytes([0xFF, 0x00, 0x00, 0xFF, 0xA5, 0x00, 0xFF, 0xFF, 0x00, 0x00, 0xFF, 0x00, 0x00, 0x7F, 0xFF,
                 0x00, 0x00, 0xFF, 0x8B, 0x00, 0xFF])


class LaviewMouse(TableDevice):
    family = "Laview Technology (Glorious)"
    kind = "mouse"
    MODELS = (Match(0x22D4, 0x1503, "Glorious Model I", interface=1, usage_page=0xFF01, usage=0x02),)

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        buf = bytearray(64)
        buf[0], buf[1], buf[5] = 0xA1, 0x0C, 0x01
        buf[16] = MODES[look.effect]
        if look.effect in ("static", "breathe"):
            buf[17:20] = bytes(look.rgb)
        else:
            buf[17:17 + len(RAINBOW)] = RAINBOW
        buf[56] = 64
        buf[58] = SPEEDS[look.speed]
        io.set_feature(bytes(buf))
