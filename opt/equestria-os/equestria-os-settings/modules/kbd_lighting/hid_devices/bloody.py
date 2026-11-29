"""A4Tech Bloody mice (W60 Pro, W70 Max, W90 Max, W90 Pro). Protocol from OpenRGB (GPL-2.0), BloodyMouseController.

Feature reports of 64 bytes, report id 0x07:
    07 03 06 01 00 00 00 00 …            take control (then the same with byte 3 = 0, byte 8 = 1)
    07 03 06 02 00 00 00 00 RGB×15       colours, LED n at byte 8 + 3·n
Only direct colours (no built-in effects in this protocol), nothing is kept in the mouse.
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad

A4TECH = 0x09DA
LEDS = 15
SIZE = 64


class BloodyMouse(TableDevice):
    family = "A4Tech Bloody"
    kind = "mouse"

    MODELS = (
        Match(A4TECH, 0x37EA, "Bloody W60 Pro", interface=2, usage_page=0xFF33, usage=0x0529),
        Match(A4TECH, 0x79EF, "Bloody W70 Max", interface=2, usage_page=0xFF33, usage=0x0518),
        Match(A4TECH, 0x3666, "Bloody W90 Max", interface=2, usage_page=0xFF33, usage=0x053D),
        Match(A4TECH, 0x39B6, "Bloody W90 Pro", interface=2, usage_page=0xFF33, usage=0x054D),
    )

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        init = bytearray(pad([0x07, 0x03, 0x06, 0x01], SIZE))
        io.set_feature(bytes(init))
        init[3], init[8] = 0x00, 0x01
        io.set_feature(bytes(init))
        io.set_feature(pad(bytes([0x07, 0x03, 0x06, 0x02, 0, 0, 0, 0]) + bytes(look.rgb) * LEDS, SIZE))
