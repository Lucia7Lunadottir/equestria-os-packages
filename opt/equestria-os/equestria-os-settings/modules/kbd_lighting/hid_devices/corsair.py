"""Corsair mice on the first peripheral protocol (Glaive, Harpoon, Ironclaw, M65, Nightsword, Scimitar, Sabre).
Protocol from OpenRGB (GPL-2.0), CorsairPeripheralController: 65-byte output reports, report id 0
    07 05 02 00 01          software lighting control (mouse)
    07 22 <n> 00 (i R G B)…  colours of n LEDs (OpenRGB drives 15)
Direct colours only.
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad

VID = 0x1B1C
LEDS = 15


def _model(pid: int, name: str) -> Match:
    return Match(VID, pid, name, interface=1, usage_page=0xFFC2)


class CorsairPeripheralMouse(TableDevice):
    family = "Corsair"
    kind = "mouse"
    MODELS = (
        _model(0x1B34, "Corsair Glaive RGB"), _model(0x1B74, "Corsair Glaive RGB PRO"),
        _model(0x1B3C, "Corsair Harpoon RGB"), _model(0x1B75, "Corsair Harpoon RGB PRO"),
        _model(0x1B5D, "Corsair Ironclaw RGB"), _model(0x1B12, "Corsair M65"), _model(0x1B2E, "Corsair M65 PRO"),
        _model(0x1B5A, "Corsair M65 RGB Elite"), _model(0x1B5C, "Corsair Nightsword"),
        _model(0x1B1E, "Corsair Scimitar RGB"), _model(0x1B3E, "Corsair Scimitar PRO RGB"),
        _model(0x1B8B, "Corsair Scimitar Elite RGB"), _model(0x1B2F, "Corsair Sabre RGB"),
        _model(0x1B32, "Corsair Sabre RGB Optical"),
    )

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.write(pad([0x00, 0x07, 0x05, 0x02, 0x00, 0x01], 65))
        colours = b"".join(bytes([i, *look.rgb]) for i in range(LEDS))
        io.write(pad(bytes([0x00, 0x07, 0x22, LEDS, 0x00]) + colours, 65))
