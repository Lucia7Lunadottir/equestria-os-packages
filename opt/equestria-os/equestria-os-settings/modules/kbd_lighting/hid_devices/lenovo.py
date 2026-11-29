"""Lenovo Legion M300 mouse. Protocol from OpenRGB (GPL-2.0), LenovoM300Controller: one 65-byte output report
(report id 0) 00 25 00 01 01 0C <mode> …, the last byte the sum of the bytes before the data end."""

from ..hid import HidIO
from .base import Look, Match, TableDevice

SIZE = 0x41


class LenovoLegionM300(TableDevice):
    family = "Lenovo Legion"
    kind = "mouse"
    MODELS = (Match(0x17EF, 0x60E4, "Lenovo Legion M300", usage_page=0xFF01, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe", "rainbow_cycle")

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        buf = bytearray(SIZE)
        buf[0x01], buf[0x03], buf[0x04], buf[0x05] = 0x25, 0x01, 0x01, 0x0C
        r, g, b = look.rgb
        if look.effect == "rainbow_cycle":
            buf[0x06], buf[0x07], buf[0x09] = 0x01, 0x64, 0x0A
            end = 0x0A
        elif look.effect == "breathe":
            buf[0x06], buf[0x07], buf[0x09], buf[0x0A] = 0x02, 0x64, 0x02, 0x03
            buf[0x0C:0x12] = bytes([r, g, b, r, g, b])
            end = 0x12
        else:
            buf[0x06], buf[0x07] = 0x03, 0x64
            buf[0x09:0x0C] = bytes([r, g, b])
            end = 0x0C
        buf[0x40] = sum(buf[:end]) & 0xFF
        io.write(bytes(buf))
