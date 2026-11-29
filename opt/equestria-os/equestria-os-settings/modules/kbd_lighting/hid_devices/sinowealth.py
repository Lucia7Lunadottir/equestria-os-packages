"""Mice on Sinowealth chips: Glorious Model O / D (wired and wireless), Everest GT-100, ZET Fury Pro, Genesis Xenon 200.
Protocols from OpenRGB (GPL-2.0): SinowealthController, SinowealthGMOWController, SinowealthController1007,
GenesisXenon200Controller.

Most of these keep their whole configuration in one feature report: it is read, the lighting part is changed and
it is written back (as OpenRGB does). The configuration lives in the mouse, so the look stays after power-off.
ZET Fury Pro and Genesis Xenon 200 share one product id; they are told apart by their reports (the Xenon has a
command report 0x08, the Fury Pro does not).
"""

import time

from .. import hid
from ..hid import HidIO
from .base import LightingDevice, Look, Match, TableDevice, pad

VID = 0x258A


def _sibling_with_report(info: hid.HidInfo, report_id: int) -> hid.HidInfo | None:
    for node in [info] + [n for n in hid.siblings(info) if n.node != info.node]:
        if node.has_report(report_id):
            return node
    return None


class _TwoChannelDevice(TableDevice):
    """A device whose configuration report and command report may sit on two interfaces of the same mouse."""

    DATA_REPORT = 0x04
    CMD_REPORT = 0x05
    REQUIRED_REPORTS = (0x04, 0x05)

    def __init__(self, info: hid.HidInfo, match: Match, cmd: hid.HidInfo):
        super().__init__(info, match)
        self.cmd = cmd

    @classmethod
    def find(cls, info: hid.HidInfo) -> "LightingDevice | None":
        for match in cls.MODELS:
            if not match.fits(info) or not info.has_report(cls.DATA_REPORT):
                continue
            if not cls._extra_fits(info):
                continue
            cmd = _sibling_with_report(info, cls.CMD_REPORT)
            if cmd is not None:
                return cls(info, match, cmd)
        return None

    @classmethod
    def _extra_fits(cls, info: hid.HidInfo) -> bool:
        return True

    def apply(self, look: Look, save: bool = False) -> bool:
        if look.effect not in self.effects():
            return False
        try:
            with hid.open_node(self.info.dev_path) as data:
                if self.cmd.node == self.info.node:
                    self.send_two(data, data, look)
                else:
                    with hid.open_node(self.cmd.dev_path) as cmd:
                        self.send_two(data, cmd, look)
            return True
        except OSError:
            return False

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        """The root helper opens only the lighting node; the command node is opened here."""
        if self.cmd.node == self.info.node:
            self.send_two(io, io, look)
        else:
            with hid.open_node(self.cmd.dev_path) as cmd:
                self.send_two(io, cmd, look)

    def send_two(self, data: HidIO, cmd: HidIO, look: Look) -> None:
        raise NotImplementedError


class GloriousModelO(_TwoChannelDevice):
    """Glorious Model O / D (wired), Everest GT-100: a 520-byte configuration (report 0x04), read after the command
    05 11 on report 0x05; written back with byte 3 = 0x7B. Colours are stored R, B, G."""

    family = "Sinowealth (Glorious)"
    kind = "mouse"
    firmware_save = True
    CONFIG_SIZE, CONFIG_USED, CONFIG_MIN = 520, 167, 131
    BRIGHT = 0x04 << 4                       # "high"
    MODELS = (
        Match(VID, 0x0036, "Glorious Model O / O-", usage_page=0xFF00),
        Match(VID, 0x0033, "Glorious Model D / D-", usage_page=0xFF00),
        Match(VID, 0x0029, "Everest GT-100 RGB", usage_page=0xFF00),
    )
    MODES = {"static": 0x02, "breathe": 0x0A, "rainbow_wave": 0x01, "rainbow_cycle": 0x05}

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send_two(self, data: HidIO, cmd: HidIO, look: Look) -> None:
        cmd.set_feature(bytes([0x05, 0x11, 0x00, 0x00, 0x00, 0x00]))
        config = data.get_feature(self.DATA_REPORT, self.CONFIG_SIZE)
        if len(config) < self.CONFIG_MIN:
            raise OSError("the mouse did not give its configuration")
        buf = bytearray(self.CONFIG_SIZE)
        buf[:self.CONFIG_USED] = config[:self.CONFIG_USED]
        buf[0] = self.DATA_REPORT
        buf[0x03], buf[0x06] = 0x7B, 0x00
        buf[0x35] = self.MODES[look.effect]
        r, g, b = look.rgb
        level = self.BRIGHT | (look.speed + 1)
        if look.effect == "static":
            buf[0x38], buf[0x39], buf[0x3A], buf[0x3B] = self.BRIGHT, r, b, g
        elif look.effect == "breathe":
            buf[0x7D], buf[0x7E], buf[0x7F], buf[0x80] = level, r, b, g
        elif look.effect == "rainbow_wave":
            buf[0x36], buf[0x37] = level, 0x00
        else:
            buf[0x54] = level
        data.set_feature(bytes(buf))
        time.sleep(0.05)


class GloriousModelOWireless(TableDevice):
    """Glorious Model O / D Wireless (receiver or cable): three 65-byte feature reports, report id 0 — mode,
    brightness when wired, brightness when wireless."""

    family = "Sinowealth (Glorious)"
    kind = "mouse"
    firmware_save = True
    MODES = {"static": 0x04, "breathe": 0x05, "rainbow_wave": 0x01, "rainbow_cycle": 0x02}
    SPEEDS = (0x14, 0x0B, 0x01)
    MODELS = (
        Match(VID, 0x2022, "Glorious Model O / O- Wireless", usage_page=0xFFFF, usage=0x01),
        Match(VID, 0x2011, "Glorious Model O / O- Wireless (cable)", usage_page=0xFFFF, usage=0x00),
        Match(VID, 0x2023, "Glorious Model D / D- Wireless", usage_page=0xFFFF, usage=0x00),
        Match(VID, 0x2012, "Glorious Model D / D- Wireless (cable)", usage_page=0xFFFF, usage=0x00),
    )

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        mode = bytearray(65)
        mode[0x03], mode[0x05], mode[0x07], mode[0x08] = 0x02, 0x02, 0x01, 0xFF
        mode[0x09] = self.MODES[look.effect]
        r, g, b = look.rgb
        if (r, g, b) == (0, 0, 0):
            r = 1                                   # the mouse treats black as "no colour"
        if look.effect == "static":
            mode[0x04], mode[0x0B] = 0x05, 0x09
            mode[0x0C:0x0F] = bytes([r, g, b])
        elif look.effect == "breathe":
            mode[0x04], mode[0x0B] = 0x08, self.SPEEDS[look.speed]
            mode[0x0C:0x0F] = bytes([r, g, b])
        else:
            mode[0x04], mode[0x0B] = 0x05, self.SPEEDS[look.speed]
            if look.effect == "rainbow_cycle":
                mode[0x0C] = 0xFF
        wired = bytearray(65)
        wired[0x03:0x08] = bytes([0x02, 0x02, 0x02, 0x02, 0x01])
        wired[0x08] = 0xFF
        wireless = bytearray(wired)
        wireless[0x07] = 0x00
        for packet in (mode, wired, wireless):
            time.sleep(0.05)
            io.set_feature(bytes(packet))


class ZetFuryPro(TableDevice):
    """ZET Fury Pro: a 59-byte configuration (report 0x04) read and written back with the mode at 21, the direction
    at 22 and seven colours from 23."""

    family = "Sinowealth"
    kind = "mouse"
    firmware_save = True
    MODES = {"static": 0x20, "breathe": 0x30, "rainbow_wave": 0x10, "rainbow_cycle": 0x50}
    MODELS = (Match(VID, 0x1007, "ZET Fury Pro", interface=1, usage_page=0xFF00, usage=0x01),)
    REQUIRED_REPORTS = (0x04,)
    SIZE = 59

    @classmethod
    def find(cls, info: hid.HidInfo) -> "ZetFuryPro | None":
        if not info.has_report(0x04) or any(n.has_report(0x08) for n in hid.siblings(info) or [info]):
            return None
        return super().find(info)

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        config = io.get_feature(0x04, self.SIZE)
        buf = bytearray(pad(config[:self.SIZE], self.SIZE))
        buf[0] = 0x04
        level = 9 if look.effect == "static" else look.speed + 1       # brightness 1..9, speed 1..3
        buf[21] = self.MODES[look.effect] + level
        buf[22] = 0x00
        buf[23:44] = bytes(look.rgb) * 7
        io.set_feature(bytes(buf))


class GenesisXenon200(_TwoChannelDevice):
    """Genesis Xenon 200: a 154-byte configuration (report 0x04) read and written back with the mode at 0x5D,
    a speed-or-brightness value at 0x60 and the colour at 0x61; then the command report 0x08 is read and sent back."""

    family = "Sinowealth (Genesis)"
    kind = "mouse"
    firmware_save = True
    CMD_REPORT = 0x08
    REQUIRED_REPORTS = (0x04, 0x08)
    MODES = {"static": (0x18, (0xA1, 0xA1, 0xA1)), "breathe": (0x12, (0x51, 0x31, 0x11)),
             "rainbow_cycle": (0x14, (0xC1, 0x81, 0x41))}
    MODELS = (Match(VID, 0x1007, "Genesis Xenon 200", usage_page=0xFF00, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return tuple(self.MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def send_two(self, data: HidIO, cmd: HidIO, look: Look) -> None:
        config = data.get_feature(0x04, 154)
        buf = bytearray(pad(config[:154], 154))
        buf[0] = 0x04
        mode, values = self.MODES[look.effect]
        buf[0x5D], buf[0x60] = mode, values[look.speed]
        buf[0x61:0x64] = bytes(look.rgb)
        data.set_feature(bytes(buf))
        answer = cmd.get_feature(0x08, 9)
        cmd.set_feature(bytes(pad(answer[:9], 9)))
