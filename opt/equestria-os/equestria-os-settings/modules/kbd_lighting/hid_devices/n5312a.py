"""N5312A USB Optical Mouse. Protocol from OpenRGB (GPL-2.0), N5312AController: 8-byte feature reports, id 0x07.
    07 A0                                   init
    07 0B 01 R G B                          colour
    07 0A <mode> 01 01 01 <speed 1..10> <brightness 0x0A..0x64>   mode (0 breathing, 2 static)"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad, speed_between

MODES = {"static": 0x02, "breathe": 0x00}


class N5312AMouse(TableDevice):
    family = "N5312A"
    kind = "mouse"
    MODELS = (Match(0x4E53, 0x5406, "N5312A USB Optical Mouse", interface=1, usage_page=0xFF01, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        r, g, b = look.rgb
        io.set_feature(pad([0x07, 0xA0], 8))
        io.set_feature(pad([0x07, 0x0B, 0x01, r, g, b], 8))
        io.set_feature(bytes([0x07, 0x0A, MODES[look.effect], 0x01, 0x01, 0x01,
                              speed_between(0x01, 0x0A, look.speed), 0x64]))
