"""Mice on Instant Microelectronics chips (Advanced GTA 250, Anko KM43243952 / KM43277483, AntEsports GM600).
Protocol from OpenRGB (GPL-2.0), InstantMouseController: 8-byte feature reports, report id 0x07.
    07 13 FF <mode<<4 | speed> <direction<<4 | 0x0B> <0x0F - brightness> <mode & 0xF0> 00     set the mode
    07 14 <n<<4 | G> <R<<4 | B> …   (n = 0, 2 … 10)                                           set the colour
Colours are 4 bits per channel, inverted (0xF - value/16)."""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad, speed_between

VID = 0x30FA
ANT_GM600 = 0x1040
DIRECT, SPECTRUM, WAVE, BREATHING, ANT_BREATHING = 0x0A, 0x06, 0x07, 0x08, 0x09
BRIGHTNESS_MAX = 0x07
SPEED_MAX = 0x05


def _model(pid: int, name: str) -> Match:
    return Match(VID, pid, name, interface=1, usage_page=0xFF01, usage=0x01)


class InstantMouse(TableDevice):
    family = "Instant Microelectronics"
    kind = "mouse"
    MODELS = (
        _model(0x1030, "Advanced GTA 250 USB Gaming Mouse"),
        _model(0x1440, "Anko KM43243952 USB Gaming Mouse"),
        _model(0x1540, "Anko KM43277483 USB Gaming Mouse"),
        _model(ANT_GM600, "AntEsports GM600 USB Gaming Mouse"),
    )

    def _modes(self) -> dict[str, int]:
        breathing = ANT_BREATHING if self.match.product == ANT_GM600 else BREATHING
        return {"static": DIRECT, "breathe": breathing, "rainbow_cycle": SPECTRUM, "rainbow_wave": WAVE}

    def effects(self) -> tuple[str, ...]:
        return tuple(self._modes())

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        mode = self._modes()[look.effect]
        speed = 0 if mode == DIRECT else speed_between(0, SPEED_MAX, look.speed)
        io.set_feature(bytes([0x07, 0x13, 0xFF, ((mode << 4) | speed) & 0xFF, 0x0B,
                              0x0F - BRIGHTNESS_MAX, mode & 0xF0, 0x00]))
        if look.effect in ("static", "breathe"):
            r, g, b = (0x0F - c // 16 for c in look.rgb)
            for n in range(0, 0x0B, 2):
                io.set_feature(pad([0x07, 0x14, (n << 4) | g, (r << 4) | b], 8))
