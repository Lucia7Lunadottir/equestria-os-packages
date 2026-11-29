"""Lexip Np93 ALPHA mouse. Protocol from OpenRGB (GPL-2.0), LexipMouseController: a 64-byte output report
00 24 01 R G B 00 64 80 … (direct colour only)."""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad


class LexipNp93(TableDevice):
    family = "Lexip"
    kind = "mouse"
    MODELS = (Match(0x04D8, 0xFD0A, "Np93 ALPHA - Gaming Mouse", interface=0, usage_page=0x0001, usage=0x02),)

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.write(pad([0x00, 0x24, 0x01, *look.rgb, 0x00, 0x64, 0x80], 64))
