"""Cooler Master mice (MM530, MM711, MM712, MM720, MM730). Protocols from OpenRGB (GPL-2.0): CMMMController,
CMMM711Controller, CMMM712Controller. All use 65-byte output reports (report id 0) and read an answer to each.

MM530/MM720/MM730:  41 80 init · 51 28 00 00 <mode> apply · 51 <2C|2B> 00 00 <mode> <speed> … colour · 50 55 save
MM711:              41 80 init · 51 2B 00 00 <mode> <speed> 20 FF FF <bright> R G B · 51 28 … apply · 50 55 save
MM712:              44 81 02 init · 4C 81 04 <mode> FF <bright> <speed> R G B FF · 4C 81 08 <mode> select
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad

VID = 0x2516
MODES = {"static": 0, "breathe": 1, "rainbow_cycle": 2}


def _exchange(io: HidIO, payload: bytes | list[int]) -> None:
    io.write(pad(payload, 65))
    io.read(timeout=0.25)


class CoolerMasterMM(TableDevice):
    family = "Cooler Master"
    kind = "mouse"
    firmware_save = True
    SPEEDS = (0x3C, 0x31, 0x26)
    MODELS = (
        Match(VID, 0x0065, "Cooler Master MM530", interface=1, usage_page=0xFF00, usage=0x01, params={"cmd": 0x2C}),
        Match(VID, 0x0141, "Cooler Master MM720", interface=1, usage_page=0xFF00, usage=0x01, params={"cmd": 0x2B}),
        Match(VID, 0x0165, "Cooler Master MM730", interface=1, usage_page=0xFF00, usage=0x01, params={"cmd": 0x2B}),
    )

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        mode = MODES[look.effect]
        _exchange(io, [0x00, 0x41, 0x80])
        _exchange(io, [0x00, 0x51, 0x28, 0x00, 0x00, mode])
        buf = bytearray(65)
        buf[0:5] = bytes([0x00, 0x51, self.params["cmd"], 0x00, 0x00])
        buf[5], buf[6] = mode, self.SPEEDS[look.speed]
        buf[7] = 0x00 if look.effect in ("static", "rainbow_cycle") else 0x20
        buf[8], buf[9], buf[10] = 0xFF, 0xFF, 0xFF
        buf[11:14] = bytes(look.rgb)
        for i in range(17, 65):
            buf[i] = 0xFF
        _exchange(io, buf)
        if save:
            _exchange(io, [0x00, 0x50, 0x55])


class CoolerMasterMM711(TableDevice):
    family = "Cooler Master"
    kind = "mouse"
    firmware_save = True
    SPEEDS = (0x5F, 0x38, 0x20)
    MODELS = (Match(VID, 0x0101, "Cooler Master MM711", interface=1, usage_page=0xFF00, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        mode = MODES[look.effect]
        _exchange(io, [0x00, 0x41, 0x80])
        _exchange(io, [0x00, 0x51, 0x2B, 0x00, 0x00, mode, self.SPEEDS[look.speed], 0x20, 0xFF, 0xFF, 0xFF,
                       *look.rgb])
        _exchange(io, [0x00, 0x51, 0x28, 0x00, 0x00, mode])
        if save:
            _exchange(io, [0x00, 0x50, 0x55])


class CoolerMasterMM712(TableDevice):
    family = "Cooler Master"
    kind = "mouse"
    SPEEDS = (0x0, 0x2, 0x4)
    MODELS = (Match(VID, 0x0169, "Cooler Master MM712", interface=3, usage_page=0xFF0A, usage=0x02),)

    def effects(self) -> tuple[str, ...]:
        return tuple(MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        mode = MODES[look.effect]
        io.write(pad([0x00, 0x5A, 0x81, 0x01], 65))           # leave direct mode
        _exchange(io, [0x00, 0x44, 0x81, 0x02])
        _exchange(io, [0x00, 0x4C, 0x81, 0x04, mode, 0xFF, 0xFF, self.SPEEDS[look.speed], *look.rgb, 0xFF])
        _exchange(io, [0x00, 0x4C, 0x81, 0x08, mode])
