"""Patriot Viper V550 mouse. Protocol from OpenRGB (GPL-2.0), PatriotViperMouseController: 64-byte feature
reports, report id 0x01; an init packet, then one packet per LED (7) 01 13 <led> FF R G B …, the last byte a
check value of the XOR of the others."""

from ..hid import HidIO
from .base import Look, Match, TableDevice

INIT = bytes([0x01, 0x00, 0x12, 0x12, 0x00, 0x00, 0x00, 0x00, 0x70, 0x00, 0x00, 0x00, 0xFF, 0xFF, 0xFF, 0xFF,
              0xFF, 0xFF, 0xFF, 0xFF, 0x50, 0xDE, 0x8D, 0x77, 0x09, 0xDF, 0x8D, 0x77, 0x00, 0x00, 0x00, 0x00,
              0x00, 0x00, 0x00, 0x00, 0x30, 0x58, 0x7C, 0x77, 0x78, 0x81, 0x43, 0x00, 0x30, 0x58, 0x7C, 0x77,
              0x8C, 0x5D, 0x9B, 0x77, 0x00, 0x00, 0x3D, 0x00, 0x98, 0xF5, 0x19, 0x08, 0x00, 0x00, 0x00, 0xEE])
LEDS = 7


def check_byte(buf: bytes) -> int:
    x = 0
    for value in buf[:63]:
        x ^= value
    return (x + 1) % 256 if x % 2 == 0 else (x - 1) % 256


class PatriotViperV550(TableDevice):
    family = "Patriot Viper"
    kind = "mouse"
    MODELS = (Match(0x0C45, 0x7E18, "Patriot Viper V550", interface=2, usage_page=0xFF18, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.set_feature(INIT)
        for led in range(LEDS):
            buf = bytearray(64)
            buf[0:7] = bytes([0x01, 0x13, led, 0xFF, *look.rgb])
            buf[63] = check_byte(buf)
            io.set_feature(bytes(buf))
