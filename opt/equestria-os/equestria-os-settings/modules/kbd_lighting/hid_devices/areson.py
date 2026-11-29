"""Mice on Areson chips (ZET GAMING Edge Air Pro / Elit, Redragon M914 NIX). Protocol from OpenRGB (GPL-2.0),
AresonController: a 17-byte feature report
    08 07 00 00 A0 07 <mode> R G B <speed> <brightness> <0x55 - sum of mode..brightness> 00 00 00 4A"""

from ..hid import HidIO
from .base import Look, Match, TableDevice

VID = 0x25A7
MODES = {"static": 0x02, "breathe": 0x01, "rainbow_cycle": 0x03, "rainbow_wave": 0x00}
SPEED_HIGH = (0xFF, 0xE6, 0xD2, 0xBE, 0xAA, 0x96, 0x82, 0x6E, 0x46, 0x28)    # speed 1..10, breathing/spectrum
SPEED_LOW = (0x2D, 0x28, 0x23, 0x1E, 0x19, 0x13, 0x0F, 0x0A, 0x05, 0x03)     # speed 1..10, rainbow wave
OUR_SPEED = (1, 5, 10)


def _model(pid: int, name: str) -> Match:
    return Match(VID, pid, name, interface=1, usage_page=0xFF02, usage=0x02)


class AresonMouse(TableDevice):
    family = "Areson"
    kind = "mouse"
    MODELS = (
        _model(0xFA3F, "ZET GAMING Edge Air Pro (Wireless)"),
        _model(0xFA40, "ZET GAMING Edge Air Pro"),
        _model(0xFA48, "ZET GAMING Edge Air Elit (Wireless)"),
        _model(0xFA49, "ZET GAMING Edge Air Elit"),
        _model(0xFA7C, "Redragon M914 NIX (Wireless)"),
        _model(0xFA7B, "Redragon M914 NIX"),
    )

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        mode = MODES[look.effect]
        index = OUR_SPEED[look.speed] - 1
        speed = 0 if look.effect == "static" else (SPEED_LOW if mode == 0x00 else SPEED_HIGH)[index]
        r, g, b = look.rgb
        buf = bytearray(17)
        buf[0:6] = bytes([0x08, 0x07, 0x00, 0x00, 0xA0, 0x07])
        buf[6:12] = bytes([mode, r, g, b, speed, 0xFF])
        buf[12] = (0x55 - sum(buf[6:12])) & 0xFF
        buf[16] = 0x4A
        io.set_feature(bytes(buf))
