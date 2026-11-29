"""Cougar Revenger ST mouse (3 zones). Protocol from OpenRGB (GPL-2.0), CougarRevengerSTController:
9-byte feature reports, report id 0: 00 C4 0F 00 <address> <byte> <value> 00 00.
Direct mode: per zone set the mode (address 0x77/0x55/0xE6), then R, G, B at 0x79/0x57/0xE8 (+1, +2) and the
brightness at 0x78/0x56/0xE7. Only the direct colour is offered here."""

from ..hid import HidIO
from .base import Look, Match, TableDevice

MODE_ADDR = (0x77, 0x55, 0xE6)
MODE_BYTE = (0x01, 0x00, 0x00)
RGB_ADDR = (0x79, 0x57, 0xE8)
BRIGHTNESS_ADDR = (0x78, 0x56, 0xE7)
DIRECT = 0x01


class CougarRevengerST(TableDevice):
    family = "Cougar"
    kind = "mouse"
    MODELS = (Match(0x12CF, 0x0412, "Cougar Revenger ST", interface=0, usage_page=0x0001, usage=0x02),)

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    @staticmethod
    def _set(io: HidIO, address: int, byte: int, value: int) -> None:
        io.set_feature(bytes([0x00, 0xC4, 0x0F, 0x00, address, byte, value, 0x00, 0x00]))

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        for zone in range(3):
            self._set(io, MODE_ADDR[zone], MODE_BYTE[zone], DIRECT)
        for zone in range(3):
            for channel, value in enumerate(look.rgb):
                self._set(io, RGB_ADDR[zone] + channel, MODE_BYTE[zone], value)
            self._set(io, BRIGHTNESS_ADDR[zone], MODE_BYTE[zone], 0xFF)
