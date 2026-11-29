"""Roccat mice: Burst Core, Burst Pro, Burst Pro Air, Kone Aimo (+16K), Kone Pro, Kone Pro Air, Kova.
Protocols from OpenRGB (GPL-2.0): RoccatBurstController, RoccatBurstProAirController, RoccatKoneAimoController,
RoccatKoneProController, RoccatKoneProAirController, RoccatKovaController.
(Kone XP is not here: its lighting is part of a whole profile record OpenRGB rebuilds field by field.)
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad, speed_between

VID = 0x1E7D
TAKE_CONTROL = bytes([0x0E, 0x06, 0x01, 0x01, 0x00, 0xFF])


class RoccatBurst(TableDevice):
    """Burst Core / Pro, Kone Pro: 0E 06 01 01 00 FF takes control, then 0D 0B R G B … (11 bytes) — direct colours.
    Burst also has built-in effects in a 63-byte record (report 0x06), checked by a byte sum."""

    family = "Roccat"
    kind = "mouse"
    MODELS = (Match(VID, 0x2DE6, "Roccat Burst Core", interface=3, usage_page=0xFF01, usage=0x01, params={"leds": 1}),
              Match(VID, 0x2DE1, "Roccat Burst Pro", interface=3, usage_page=0xFF01, usage=0x01, params={"leds": 2}))
    EFFECT_MODES = {"breathe": 0x03, "rainbow_wave": 0x0A}

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe", "rainbow_wave")

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        if look.effect == "static":
            io.set_feature(TAKE_CONTROL)
            io.set_feature(pad(bytes([0x0D, 0x0B]) + bytes(look.rgb) * self.params["leds"], 11))
            return
        buf = bytearray(pad(io.get_feature(0x06, 63)[:63], 63))
        buf[0x00:0x06] = bytes([0x06, 0x3F, buf[2], 0x06, 0x06, 0x1F])
        buf[30], buf[31], buf[32], buf[34] = (self.EFFECT_MODES[look.effect], speed_between(0x01, 0x0B, look.speed),
                                             0xFF, 0xFF)
        if look.effect == "breathe":
            buf[36], buf[37] = 0x14, 0xFF
            for i in range(self.params["leds"]):
                buf[38 + 10 * i:41 + 10 * i] = bytes(look.rgb)
        else:
            for i in range(self.params["leds"]):
                buf[38 + 10 * i:41 + 10 * i] = bytes([0xF4, 0x00, 0x00])
        crc = sum(buf[:61])
        buf[61], buf[62] = crc & 0xFF, (crc >> 8) & 0xFF
        io.set_feature(bytes(buf))
        io.set_feature(bytes([0x0E, 0x06, 0x01, 0x00, 0x00, 0xFF]))     # back to the mouse's own effects


class RoccatKonePro(TableDevice):
    family = "Roccat"
    kind = "mouse"
    MODELS = (Match(VID, 0x2C88, "Roccat Kone Pro", interface=3, usage_page=0xFF01, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.set_feature(TAKE_CONTROL)
        io.set_feature(pad(bytes([0x0D, 0x0B]) + bytes(look.rgb) * 2, 11))


class RoccatKoneAimo(TableDevice):
    """Kone Aimo: take control, then one 46-byte feature report 0D 2E with 11 colours of 4 bytes."""

    family = "Roccat"
    kind = "mouse"
    MODELS = (Match(VID, 0x2E27, "Roccat Kone Aimo", interface=0, usage_page=0x0B, usage=0x00),
              Match(VID, 0x2E2C, "Roccat Kone Aimo 16K", interface=0, usage_page=0x0B, usage=0x00))

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.set_feature(TAKE_CONTROL)
        buf = bytearray(46)
        buf[0], buf[1] = 0x0D, 0x2E
        for led in range(11):
            buf[2 + led * 4:5 + led * 4] = bytes(look.rgb)
        io.set_feature(bytes(buf))


class RoccatKova(TableDevice):
    """Kova: 04 00 80 init; the 28-byte profile (report 0x06) is read, its light part changed (flags, wheel and pipe
    colours, mode, speed) and written back with a 16-bit byte sum. Kept in the mouse."""

    family = "Roccat"
    kind = "mouse"
    firmware_save = True
    MODES = {"static": 0x01, "breathe": 0x03, "flash": 0x02}
    MODELS = (Match(VID, 0x2CEE, "Roccat Kova", interface=0, usage_page=0x0B, usage=0x00),)

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.set_feature(bytes([0x04, 0x00, 0x80]))
        buf = bytearray(pad(io.get_feature(0x06, 28)[:28], 28))
        buf[0], buf[1] = 0x06, 28
        buf[14] |= 0x30 | 0x03                     # custom colours, lights on
        buf[15] = 0x00                             # no colour flow
        buf[16], buf[17] = self.MODES[look.effect], look.speed + 1
        buf[18], buf[19:22] = 0x00, bytes(look.rgb)
        buf[22], buf[23:26] = 0x00, bytes(look.rgb)
        total = sum(buf[:26])
        buf[26], buf[27] = total & 0xFF, (total >> 8) & 0xFF
        io.set_feature(bytes(buf))


class RoccatKoneProAir(TableDevice):
    """Kone Pro Air (receiver or cable): a 16-byte output report 00 10 10 0B 00 09 FF FF <bright> <speed> RGB RGB."""

    family = "Roccat"
    kind = "mouse"
    MODELS = (Match(VID, 0x2C8E, "Roccat Kone Pro Air", interface=2, usage_page=0xFF00, usage=0x01),
              Match(VID, 0x2C92, "Roccat Kone Pro Air (Wired)", interface=1, usage_page=0xFF13, usage=0x01))

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.write(pad(bytes([0x00, 0x10, 0x10, 0x0B, 0x00, 0x09, 0xFF, 0xFF, 0xFF, 0x0B]) + bytes(look.rgb) * 2, 16))


class RoccatBurstProAir(TableDevice):
    """Burst Pro Air: 30-byte feature reports, id 0x06 — 06 01 4C 06 14 + four (n, FF, R, G, B) colours, and
    06 01 4C 06 06 <mode> <speed> <brightness> 0F."""

    family = "Roccat"
    kind = "mouse"
    MODES = {"static": 0x01, "flash": 0x02, "breathe": 0x03, "rainbow_wave": 0x04}
    MODELS = (Match(VID, 0x2CA6, "Roccat Burst Pro Air", interface=0, usage_page=0x01, usage=0x02),)

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        colours = bytearray(30)
        colours[0:5] = bytes([0x06, 0x01, 0x4C, 0x06, 0x14])
        for led in range(4):
            colours[5 + 5 * led:10 + 5 * led] = bytes([led + 1, 0xFF, *look.rgb])
        io.set_feature(bytes(colours))
        io.set_feature(pad([0x06, 0x01, 0x4C, 0x06, 0x06, self.MODES[look.effect],
                            speed_between(0x00, 0x0B, look.speed), 0xFF, 0x0F], 30))
