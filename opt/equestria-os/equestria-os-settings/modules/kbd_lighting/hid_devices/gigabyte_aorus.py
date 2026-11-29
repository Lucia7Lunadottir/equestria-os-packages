"""Gigabyte Aorus M2 mouse (Holtek chip). Protocol from OpenRGB (GPL-2.0), GigabyteAorusMouseController:
8-byte feature report  CC <mode> <brightness 0..0x64> R G B <speed 0x16 slow … 0 fast> 00."""

from ..hid import HidIO
from .base import Look, Match, TableDevice, speed_between

MODES = {"static": 0x01, "breathe": 0x02, "rainbow_cycle": 0x03, "flash": 0x04}


class GigabyteAorusMouse(TableDevice):
    family = "Gigabyte Aorus"
    kind = "mouse"
    MODELS = (Match(0x1044, 0x7A40, "Gigabyte Aorus M2", interface=3, usage_page=0xFF01, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        r, g, b = look.rgb
        io.set_feature(bytes([0xCC, MODES[look.effect], 0x64, r, g, b, speed_between(0x16, 0x00, look.speed), 0x00]))
