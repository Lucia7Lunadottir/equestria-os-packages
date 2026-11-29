"""Redragon mice (M711, M715, M716, M908, M602, M808, M801, M810, M987, M921, M711-FPS-1).
Protocol from OpenRGB (GPL-2.0), RedragonMouseController.

Feature reports of 16 bytes, report id 0x02:
    02 F3 <addr lo> <addr hi> <size> 00 00 00 <data…>    write to the mouse's settings memory
    02 F1 02 04                                          apply
Addresses: 0x002C active profile, 0x0449 R G B 01 <speed> <mode>.
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad

VID = 0x04D9
PAGE = 0xFFA0
REPORT_ID = 0x02
SIZE = 16
MODES = {"static": 0x02, "rainbow_wave": 0x00, "breathe": 0x04, "rainbow_cycle": 0x08, "flash": 0x10}


def _model(pid: int, name: str) -> Match:
    return Match(VID, pid, name, interface=2, usage_page=PAGE)


class RedragonMouse(TableDevice):
    family = "Redragon"
    kind = "mouse"

    MODELS = (
        _model(0xFC30, "Redragon M711 Cobra"),
        _model(0xFC39, "Redragon M715 Dagger"),
        _model(0xFC3A, "Redragon M716 Inquisitor"),
        _model(0xFC4D, "Redragon M908 Impact"),
        _model(0xFC38, "Redragon M602 Griffin"),
        _model(0xFC5F, "Redragon M808 Storm"),
        _model(0xFC58, "Redragon M801 Sniper"),
        _model(0xFA7E, "Redragon M810 Taipan"),
        _model(0xFC69, "Redragon M987 Reaping"),
        _model(0xFC40, "Redragon M921 Azzinoth"),
        _model(0xFC62, "Redragon M711-FPS-1 Cobra FPS"),
    )

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    @staticmethod
    def _write(io: HidIO, address: int, data: bytes) -> None:
        head = bytes([REPORT_ID, 0xF3, address & 0xFF, address >> 8, len(data), 0, 0, 0])
        io.set_feature(pad(head + data, SIZE))

    @staticmethod
    def _apply(io: HidIO) -> None:
        io.set_feature(pad([REPORT_ID, 0xF1, 0x02, 0x04], SIZE))

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        self._write(io, 0x002C, bytes([0x00]))            # profile 0, as OpenRGB does on start
        self._apply(io)
        r, g, b = look.rgb
        self._write(io, 0x0449, bytes([r, g, b, 0x01, 0x00, MODES[look.effect]]))
        self._apply(io)
