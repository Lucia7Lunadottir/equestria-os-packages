"""ASUS ROG mice of the first Aura generation: Strix Evolve, Spatha (wired and wireless).
Protocol from OpenRGB (GPL-2.0), AsusAuraMouseGen1Controller: 9-byte feature reports, report id 0x0C,
    0C C4 0F 00 <key> <value>      set one setting (answered by a read of report 0x0C)
Strix Evolve: 0x19 mode, 0x1A brightness, 0x1C..0x1E colour.
Spatha: per zone n (0..2): 0x11+38n mode, 0x12+38n brightness, 0x13..0x15+38n colour.
The settings are the mouse's own, so they stay after power-off.
"""

import time

from ..hid import HidIO
from .base import Look, Match, TableDevice

VID = 0x0B05


def _set(io: HidIO, key: int, value: int) -> None:
    io.set_feature(bytes([0x0C, 0xC4, 0x0F, 0x00, key, value, 0x00, 0x00, 0x00]))
    try:
        io.get_feature(0x0C, 9)
    except OSError:
        pass
    time.sleep(0.015)


class AsusRogStrixEvolve(TableDevice):
    family = "ASUS Aura (gen 1)"
    kind = "mouse"
    firmware_save = True
    MODES = {"static": 0x01, "breathe": 0x02, "rainbow_cycle": 0x03, "reactive": 0x04}
    MODELS = (Match(VID, 0x185B, "ASUS ROG Strix Evolve", interface=1, usage_page=0x0008),)

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        _set(io, 0x19, self.MODES[look.effect])
        _set(io, 0x1A, 0xFF)
        for key, value in zip((0x1C, 0x1D, 0x1E), look.rgb):
            _set(io, key, value)


class AsusRogSpatha(TableDevice):
    family = "ASUS Aura (gen 1)"
    kind = "mouse"
    firmware_save = True
    MODES = {"static": 0x01, "breathe": 0x0A, "rainbow_cycle": 0x05, "reactive": 0x0C}
    MODELS = (Match(VID, 0x181C, "ASUS ROG Spatha Wired", interface=1, usage_page=0x0008),
              Match(VID, 0x1824, "ASUS ROG Spatha Wireless", interface=1, usage_page=0x0008))

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        for zone in range(3):
            base = zone * 38
            _set(io, 0x11 + base, self.MODES[look.effect])
            _set(io, 0x12 + base, 0xFF)                       # brightness 15 in both halves
            for offset, value in zip((0x13, 0x14, 0x15), look.rgb):
                _set(io, offset + base, value)
