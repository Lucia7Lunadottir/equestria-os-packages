"""SteelSeries mice: Rival 100/105/106/110, Rival 300 (all editions), Rival 310, Sensei TEN / 310, Rival 600, 650, 700,
710, Rival 3, Rival 3 Wireless, Rival 5, Aerox 3 / 5 / 9 (wired and wireless). Protocols from OpenRGB (GPL-2.0):
SteelSeriesRivalController, SteelSeriesSenseiController, SteelSeriesRival3Controller, SteelSeriesRival5Controller,
SteelSeriesAerox3Controller, SteelSeriesAerox5Controller, SteelSeriesAeroxWirelessController.
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad

VID = 0x1038


def _models(rows: list[tuple[int, str]], interface: int = 0, page: int | None = None,
            usage: int | None = None) -> tuple[Match, ...]:
    return tuple(Match(VID, pid, name, interface=interface, usage_page=page, usage=usage) for pid, name in rows)


def _out(io: HidIO, payload: bytes | bytearray | list[int], size: int) -> None:
    """send_usb_msg: report id 0 then the payload."""
    io.write(b"\x00" + pad(payload, size))


class SteelSeriesRival100(TableDevice):
    """Rival 100 family: 05 00 R G B (colour), 07 00 <effect> (1 direct, 2..4 pulsate slow..fast), 09 save."""

    family = "SteelSeries"
    kind = "mouse"
    firmware_save = True
    ZONES = (0,)
    MODELS = _models([(0x1702, "SteelSeries Rival 100"), (0x170C, "SteelSeries Rival 100 DotA 2 Edition"),
                      (0x1814, "SteelSeries Rival 105"), (0x1816, "SteelSeries Rival 106"),
                      (0x1729, "SteelSeries Rival 110")])

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe")

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def _colour(self, io: HidIO, zone: int, rgb: tuple[int, int, int]) -> None:
        _out(io, [0x05, 0x00, *rgb], 9)

    def _effect(self, io: HidIO, zone: int, effect: int) -> None:
        _out(io, [0x07, 0x00, effect], 9)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        effect = 0x01 if look.effect == "static" else 0x02 + look.speed
        for zone in self.ZONES:
            self._colour(io, zone, look.rgb)
            self._effect(io, zone, effect)
        if save:
            _out(io, [0x09], 9)


class SteelSeriesRival300(SteelSeriesRival100):
    """Rival 300 family: 08 <zone+1> R G B, 07 <zone+1> <effect>; logo and wheel."""

    ZONES = (0, 1)
    MODELS = _models([(0x1710, "SteelSeries Rival 300"), (0x1714, "Acer Predator Gaming Mouse (Rival 300)"),
                      (0x1394, "SteelSeries Rival 300 CS:GO Fade Edition"),
                      (0x1716, "SteelSeries Rival 300 CS:GO Fade Edition (stm32)"),
                      (0x171A, "SteelSeries Rival 300 CS:GO Hyperbeast Edition"),
                      (0x1392, "SteelSeries Rival 300 Dota 2 Edition"),
                      (0x1718, "SteelSeries Rival 300 HP Omen Edition")])

    def _colour(self, io: HidIO, zone: int, rgb: tuple[int, int, int]) -> None:
        _out(io, [0x08, zone + 1, *rgb], 9)

    def _effect(self, io: HidIO, zone: int, effect: int) -> None:
        _out(io, [0x07, zone + 1, effect], 9)


class SteelSeriesRival600(TableDevice):
    """Rival 600: 1C 27 00 <1 << zone> R G B (output, no report id prefix) for the 8 zones."""

    family = "SteelSeries"
    kind = "mouse"
    MODELS = _models([(0x1724, "SteelSeries Rival 600"), (0x172E, "SteelSeries Rival 600 Dota 2 Edition")])

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        for zone in range(8):
            io.write(bytes([0x1C, 0x27, 0x00, 1 << zone, *look.rgb]))


class SteelSeriesRival650(TableDevice):
    """Rival 650: four 60-byte packets per zone (0x10..0x17)."""

    family = "SteelSeries"
    kind = "mouse"
    MODELS = _models([(0x172B, "SteelSeries Rival 650"), (0x1726, "SteelSeries Rival 650 Wireless")])

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        r, g, b = look.rgb
        for zone in range(0x10, 0x18):
            first = bytearray(60)
            first[0x00], first[0x04], first[0x06], first[0x07] = 0x03, 0x30, 0x10, 0x27
            first[0x16], first[0x1E] = 0x01, 0x04
            first[0x1F:0x23] = bytes([r, g, b, 0xFF])
            first[0x27], first[0x29], first[0x2C], first[0x2D] = 0xFF, 0x54, 0xFF, 0x54
            first[0x2E:0x32] = bytes([r, g, b, 0x56])
            _out(io, first, 60)
            _out(io, [0x03, 0x00, 0x30, 0x00, 0x2C], 60)
            _out(io, [0x05, 0x00, zone, 0xFF, 0, 0, 0, 0, 0x5C], 60)
            _out(io, [0x1C, 0x00, 0x55, 0x00, 0x46], 60)


class SteelSeriesRival700(TableDevice):
    """Rival 700 / 710: a 579-byte feature report (id 0) 05 00 <zone> R G B … [0x0b] zone [0x0c] 1, logo and wheel."""

    family = "SteelSeries"
    kind = "mouse"
    MODELS = _models([(0x1700, "SteelSeries Rival 700"), (0x1730, "SteelSeries Rival 710")])

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        for zone in (0, 1):
            buf = bytearray(578)
            buf[0x00], buf[0x02] = 0x05, zone
            buf[0x03:0x06] = bytes(look.rgb)
            buf[0x0B], buf[0x0C] = zone, 0x01
            io.set_feature(b"\x00" + bytes(buf))


class SteelSeriesSensei(TableDevice):
    """Rival 310, Sensei TEN / 310: 65-byte packets 5B 00 <zone> … with the colour, the cycle time and the colour
    count; 59 saves."""

    family = "SteelSeries"
    kind = "mouse"
    firmware_save = True
    BREATHING = ((0x27, 0x10), (0x13, 0x88), (0x09, 0xC4))
    MODELS = _models([(0x1720, "SteelSeries Rival 310"), (0x171E, "SteelSeries Rival 310 CS:GO Howl Edition"),
                      (0x1736, "SteelSeries Rival 310 PUBG Edition"), (0x1832, "SteelSeries Sensei TEN"),
                      (0x1834, "SteelSeries Sensei TEN CS:GO Neon Rider Edition"),
                      (0x1722, "SteelSeries Sensei 310")])

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe")

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        r, g, b = look.rgb
        for zone in (0, 1):
            buf = bytearray(65)
            buf[0x00], buf[0x02] = 0x5B, zone
            if look.effect == "static":
                buf[0x13], buf[0x1B] = 0x01, 0x01
                buf[0x1C:0x22] = bytes([r, g, b, r, g, b])
            else:
                dur1, dur2 = self.BREATHING[look.speed]
                buf[0x03], buf[0x04], buf[0x1B] = dur2, dur1, 0x03
                buf[0x1C:0x22] = bytes([r, g, b, r, g, b])
                buf[0x26] = 0x7F
                buf[0x27:0x2A] = bytes([r, g, b])
                buf[0x2A] = 0x7F
            _out(io, buf, 65)
        if save:
            _out(io, [0x59], 9)


class SteelSeriesRival3(TableDevice):
    """Rival 3: 05 00 <zone 1..4> R G B <brightness> per zone, 06 00 <effect> (4 direct, 3/2/1 breathing slow..fast,
    0 spectrum)."""

    family = "SteelSeries"
    kind = "mouse"
    MODELS = _models([(0x1824, "SteelSeries Rival 3 (Old Firmware)"), (0x184C, "SteelSeries Rival 3")], interface=3)

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe", "rainbow_cycle")

    def uses_speed(self, effect: str) -> bool:
        return effect == "breathe"

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        for zone in (1, 2, 3, 4):
            io.write(bytes([0x00, 0x05, 0x00, zone, *look.rgb, 0x64]))
        if look.effect == "static":
            effect = 0x04
        elif look.effect == "rainbow_cycle":
            effect = 0x00
        else:
            effect = 0x03 - look.speed                     # breathing slow 3 … fast 1
        io.write(bytes([0x00, 0x06, 0x00, effect]))


class SteelSeriesAeroxWired(TableDevice):
    """Aerox 3 / 5 wired: feature 00 2D init, then output 00 21 <1 << zone> RGB at 3 + 3·zone, 00 23 <brightness>,
    00 11 00 saves."""

    family = "SteelSeries"
    kind = "mouse"
    firmware_save = True
    MODELS = (Match(VID, 0x1836, "SteelSeries Aerox 3 Wired", interface=3, usage_page=0xFFC0, usage=0x01,
                    params={"zones": 3}),
              Match(VID, 0x1850, "SteelSeries Aerox 5 Wired", interface=3, usage_page=0xFFC0, usage=0x01,
                    params={"zones": 3}))

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.set_feature(pad([0x00, 0x2D], 65))
        for zone in range(self.params["zones"]):
            buf = bytearray(65)
            buf[1], buf[2] = 0x21, 1 << zone
            buf[3 + zone * 3:6 + zone * 3] = bytes(look.rgb)
            io.write(bytes(buf))
        io.write(pad([0x00, 0x23, 0x64], 65))
        if save:
            io.write(pad([0x00, 0x11, 0x00], 65))


class SteelSeriesAeroxWireless(TableDevice):
    """Aerox 3 / 5 / 9 Wireless (and on cable), Rival 3 Wireless: 64-byte output reports 00 21 01 <zone> R G B
    (Rival 3 Wireless: 00 13 <zone> R G B), 00 23 <brightness 0..10>, 00 11 00 saves; through the receiver the
    command byte gets 0x40 and every packet is answered."""

    family = "SteelSeries"
    kind = "mouse"
    firmware_save = True

    @staticmethod
    def _m(pid: int, name: str, wireless: bool, zones: int, rival3: bool = False, aerox9: bool = False) -> Match:
        return Match(VID, pid, name, interface=3, usage_page=0xFFC0, usage=0x01,
                     params={"wireless": wireless, "zones": zones, "rival3": rival3, "aerox9": aerox9})

    MODELS = (
        _m(0x1838, "SteelSeries Aerox 3 Wireless", True, 3),
        _m(0x183A, "SteelSeries Aerox 3 Wireless (cable)", False, 3),
        _m(0x1878, "SteelSeries Aerox 3 CS2 Dragon Lore Edition Wireless", True, 3),
        _m(0x187A, "SteelSeries Aerox 3 CS2 Dragon Lore Edition Wireless (cable)", False, 3),
        _m(0x1890, "SteelSeries Aerox 3 Wireless Gen 2", True, 3),
        _m(0x1852, "SteelSeries Aerox 5 Wireless", True, 3),
        _m(0x1854, "SteelSeries Aerox 5 Wireless (cable)", False, 3),
        _m(0x185C, "SteelSeries Aerox 5 Destiny 2 Edition Wireless", True, 3),
        _m(0x185E, "SteelSeries Aerox 5 Destiny 2 Edition Wireless (cable)", False, 3),
        _m(0x1860, "SteelSeries Aerox 5 Diablo IV Edition Wireless", True, 3),
        _m(0x1862, "SteelSeries Aerox 5 Diablo IV Edition Wireless (cable)", False, 3),
        _m(0x1858, "SteelSeries Aerox 9 Wireless", True, 4, aerox9=True),
        _m(0x185A, "SteelSeries Aerox 9 Wireless (cable)", False, 4, aerox9=True),
        _m(0x1830, "SteelSeries Rival 3 Wireless", False, 3, rival3=True),
    )

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def _write(self, io: HidIO, payload: list[int]) -> None:
        buf = bytearray(pad(payload, 64))
        if self.params["wireless"]:
            buf[1] |= 0x40
        io.write(bytes(buf))
        if self.params["wireless"]:
            io.read(64, timeout=0.2)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        io.set_feature(pad([0x00, 0x2D], 64))
        r, g, b = look.rgb
        for zone in range(self.params["zones"]):
            if self.params["rival3"]:
                self._write(io, [0x00, 0x13, zone, r, g, b])
            elif zone == 3 and self.params["aerox9"]:
                self._write(io, [0x00, 0x26, 0x01, 0x00, r, g, b])
            else:
                self._write(io, [0x00, 0x21, 0x01, zone, r, g, b])
        self._write(io, [0x00, 0x23, 10])
        if save and not self.params["rival3"]:
            self._write(io, [0x00, 0x11, 0x00])


class SteelSeriesRival5(TableDevice):
    """Rival 5: 64-byte feature reports 00 21 FF 03 + ten colours; 00 22 FF 03 turns its rainbow on. It keeps the
    state by itself."""

    family = "SteelSeries"
    kind = "mouse"
    MODELS = (Match(VID, 0x183C, "SteelSeries Rival 5", interface=0, usage_page=0xFFC0, usage=0x01),)

    def effects(self) -> tuple[str, ...]:
        return ("static", "rainbow_cycle")

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        if look.effect == "rainbow_cycle":
            io.set_feature(pad([0x00, 0x22, 0xFF, 0x03], 64))
            return
        io.set_feature(pad([0x00, 0x22], 64))                 # rainbow off
        io.set_feature(pad(bytes([0x00, 0x21, 0xFF, 0x03]) + bytes(look.rgb) * 10, 64))
        io.set_feature(pad([0x00, 0x23, 0x64], 64))
