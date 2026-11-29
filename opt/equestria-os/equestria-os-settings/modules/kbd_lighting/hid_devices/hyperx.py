"""HyperX Pulsefire mice (Surge, FPS Pro, Core, Raid, Haste, Dart). Protocols from OpenRGB (GPL-2.0),
HyperXPulsefire*Controller. Kingston-era ids (0951) and HP-era ids (03F0) both.

Surge, FPS Pro, Core, Raid: 264-byte feature reports, report id 0x07 (direct colours only).
Haste: two 65-byte feature reports (setup 04 F2, colour 81). Dart: 65-byte output reports D2 with its own
static / breathing / spectrum modes, DE FF keeps them in the mouse.
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice

KINGSTON, HP = 0x0951, 0x03F0


class HyperXPulsefireSurge(TableDevice):
    family = "HyperX"
    kind = "mouse"
    MODELS = (Match(KINGSTON, 0x16D3, "HyperX Pulsefire Surge", interface=1, usage_page=0xFF01),
              Match(HP, 0x0490, "HyperX Pulsefire Surge", interface=1, usage_page=0xFF01))

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        r, g, b = look.rgb
        buf = bytearray(264)
        buf[0x00], buf[0x01], buf[0x03] = 0x07, 0x14, 0xA0
        buf[0x08:0x28] = bytes([r]) * 32
        buf[0x28:0x48] = bytes([g]) * 32
        buf[0x48:0x68] = bytes([b]) * 32
        buf[0x6C:0x6F] = bytes([r, g, b])                       # the logo
        io.set_feature(bytes(buf))


class HyperXPulsefireFpsPro(TableDevice):
    family = "HyperX"
    kind = "mouse"
    LEDS = 1
    MODELS = (Match(KINGSTON, 0x16D7, "HyperX Pulsefire FPS Pro", interface=1, usage_page=0xFF01),
              Match(KINGSTON, 0x16DE, "HyperX Pulsefire Core", interface=1, usage_page=0xFF01),
              Match(HP, 0x0D8F, "HyperX Pulsefire Core", interface=1, usage_page=0xFF01))

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        buf = bytearray(264)
        buf[0:2] = bytes([0x07, 0x0A])
        buf[2:2 + 3 * self.LEDS] = bytes(look.rgb) * self.LEDS
        buf[2 + 3 * self.LEDS if self.LEDS > 1 else 8] = 0xA0
        io.set_feature(bytes(buf))


class HyperXPulsefireRaid(HyperXPulsefireFpsPro):
    LEDS = 2
    MODELS = (Match(KINGSTON, 0x16E4, "HyperX Pulsefire Raid", interface=1, usage_page=0xFF01, usage=0x01),)


class HyperXPulsefireHaste(TableDevice):
    family = "HyperX"
    kind = "mouse"
    MODELS = (Match(KINGSTON, 0x1727, "HyperX Pulsefire Haste", interface=3, usage_page=0xFF90),
              Match(HP, 0x0F8F, "HyperX Pulsefire Haste", interface=3, usage_page=0xFF90))

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        setup = bytearray(65)
        setup[1], setup[2], setup[8] = 0x04, 0xF2, 0x02
        io.set_feature(bytes(setup))
        colour = bytearray(65)
        colour[1], colour[8] = 0x81, 0x02
        colour[2:5] = bytes(look.rgb)
        io.set_feature(bytes(colour))


class HyperXPulsefireDart(TableDevice):
    family = "HyperX"
    kind = "mouse"
    firmware_save = True
    MODES = {"static": 0x00, "breathe": 0x20, "rainbow_cycle": 0x12}
    SPEEDS = (0x64, 0x32, 0x00)
    ALL_LEDS = 0x20
    MODELS = (Match(KINGSTON, 0x16E1, "HyperX Pulsefire Dart (Wireless)", interface=2, usage_page=0xFF00),
              Match(HP, 0x068E, "HyperX Pulsefire Dart (Wireless)", interface=2, usage_page=0xFF00),
              Match(KINGSTON, 0x16E2, "HyperX Pulsefire Dart (Wired)", interface=1, usage_page=0xFF13),
              Match(HP, 0x088E, "HyperX Pulsefire Dart (Wired)", interface=1, usage_page=0xFF13))

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        r, g, b = look.rgb
        buf = bytearray(65)
        speed = 0x00 if look.effect == "static" else self.SPEEDS[look.speed]
        buf[1:13] = bytes([0xD2, self.ALL_LEDS, self.MODES[look.effect], 0x08, r, g, b, r, g, b, 0x64, speed])
        io.write(bytes(buf))
        if save:
            io.write(bytes([0x00, 0xDE, 0xFF]) + bytes(62))
