"""Holtek A070 "USB Gaming Mouse". Protocol from OpenRGB (GPL-2.0), HoltekA070Controller: 8-byte feature reports
    07 0A 00 R G B 00 00     colour (not kept after power-off)
    07 0B 01 <mode> …        mode: 1 static, 2/3/4 breathing slow/medium/fast (kept)."""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad


class HoltekA070Mouse(TableDevice):
    family = "Holtek"
    kind = "mouse"
    MODELS = (Match(0x04D9, 0xA070, "Holtek USB Gaming Mouse", interface=1, usage_page=0xFF00, usage=0x02),)

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe")

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        r, g, b = look.rgb
        io.set_feature(pad([0x07, 0x0A, 0x00, r, g, b], 8))
        mode = 0x01 if look.effect == "static" else 0x02 + look.speed
        io.set_feature(pad([0x07, 0x0B, 0x01, mode], 8))
