"""Tecknet M008 mouse. Protocol from OpenRGB (GPL-2.0), TecknetController: a 16-byte feature report
02 04 <255-R> <255-G> <255-B> <brightness 0..3> <speed: 0 static, 06/03/01 breathing slow/normal/fast>."""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad

BREATHING_SPEEDS = (0x06, 0x03, 0x01)


class TecknetM008(TableDevice):
    family = "Tecknet"
    kind = "mouse"
    MODELS = (Match(0x04D9, 0xFC05, "Tecknet M008", usage_page=0xFFA0, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe")

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        r, g, b = (255 - c for c in look.rgb)
        speed = BREATHING_SPEEDS[look.speed] if look.effect == "breathe" else 0x00
        io.set_feature(pad([0x02, 0x04, r, g, b, 0x03, speed], 16))
