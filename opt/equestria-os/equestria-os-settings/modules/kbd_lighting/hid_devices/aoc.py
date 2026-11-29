"""AOC GM500 mouse. Protocol from OpenRGB (GPL-2.0), AOCMouseController: one 60-byte feature report, report id 0x20,
with the mode, speed, brightness, direction and two colours (the rest are fixed bytes copied from OpenRGB)."""

from ..hid import HidIO
from .base import Look, Match, TableDevice

MODES = {"static": 0x00, "breathe": 0x01, "flash": 0x02}
SPEEDS = (0x03, 0x02, 0x01)          # slow, medium, fast
FIXED = {0x07: 0x01, 0x08: 0x02, 0x09: 0xFF, 0x0D: 0x01, 0x0E: 0x03, 0x0F: 0xFF, 0x10: 0x7F, 0x13: 0x01,
         0x14: 0x04, 0x17: 0xFF, 0x19: 0x01, 0x1A: 0x05, 0x1C: 0xFF, 0x1F: 0x01, 0x20: 0x06, 0x21: 0xFF,
         0x23: 0xFF, 0x25: 0x01, 0x26: 0x07, 0x27: 0xFF, 0x28: 0xFF, 0x2C: 0x0A, 0x2D: 0x0A, 0x30: 0x14,
         0x31: 0x08, 0x3A: 0x32, 0x3B: 0x32}


class AocMouse(TableDevice):
    family = "AOC"
    kind = "mouse"
    MODELS = (Match(0x3938, 0x1179, "AOC GM500", interface=1, usage_page=0xFF19, usage=0xFF19),)

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect in ("breathe", "flash")

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        buf = bytearray(60)
        buf[0:7] = bytes([0x20, 0x03, 0x01, MODES[look.effect], SPEEDS[look.speed], 0x03, 0x00])
        for offset, value in FIXED.items():
            buf[offset] = value
        buf[0x33:0x36] = bytes(look.rgb)
        buf[0x36:0x39] = bytes(look.rgb)
        io.set_feature(bytes(buf))
