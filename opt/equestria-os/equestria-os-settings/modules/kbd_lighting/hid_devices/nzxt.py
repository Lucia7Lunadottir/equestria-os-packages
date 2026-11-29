"""NZXT Lift mouse. Protocol from OpenRGB (GPL-2.0), NZXTMouseController: a 64-byte output report
43 AE 00 10 02 3F … with six colours from byte 24 (only direct colours)."""

from ..hid import HidIO
from .base import Look, Match, TableDevice


class NzxtLift(TableDevice):
    family = "NZXT"
    kind = "mouse"
    MODELS = (Match(0x1E71, 0x2100, "NZXT Lift", interface=0, usage_page=0xFFCA, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        buf = bytearray(64)
        buf[0:6] = bytes([0x43, 0xAE, 0x00, 0x10, 0x02, 0x3F])
        buf[24] = 0x06
        for offset in (25, 29, 33, 37, 41, 45):
            buf[offset:offset + 3] = bytes(look.rgb)
        io.write(bytes(buf))
