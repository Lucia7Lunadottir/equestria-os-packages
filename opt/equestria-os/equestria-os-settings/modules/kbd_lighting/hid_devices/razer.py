"""Razer mice (61 models: Abyssus, Basilisk, Cobra, DeathAdder, Diamondback, Lancehead, Mamba, Naga, Orochi, Viper …).
Protocol from OpenRGB (GPL-2.0), RazerController + RazerDevices (the model table below is generated from them).

Every command is a 91-byte feature report (report id 0):
    00 <status> <transaction id> <remaining:2> <protocol> <data size> <class> <command> <80 arguments> <crc> 00
crc = XOR of bytes 3..88. The model's "matrix type" decides which commands it understands:
    extended   0F 02  <storage> <led> <effect 01 static, 02 breathing, 03 spectrum> …  (args 5..8: 01 R G B)
    standard,  03 0A  <effect 06 static | 03 breathing | 04 spectrum> …
    linear
    custom     03 01 <storage> <led> R G B, then 03 02 <storage> <led> <effect 0 static, 2 breathing, 4 spectrum>
Storage 0 = not saved (the login service shows the look again).
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice

LED_SCROLL, LED_LOGO, LED_BACKLIGHT = 0x01, 0x04, 0x05
CUSTOM_LEDS = {0x0043: (LED_SCROLL, LED_LOGO),          # DeathAdder Chroma
               0x003E: (LED_SCROLL, LED_BACKLIGHT),     # Naga Epic Chroma
               0x0024: (LED_SCROLL,), 0x0025: (LED_SCROLL,)}   # Mamba 2012 wired / wireless


def _m(vid: int, pid: int, name: str, interface: int | None, page: int, usage: int, matrix: str, transaction: int,
       led: int) -> Match:
    return Match(vid, pid, name, interface=interface, usage_page=page, usage=usage,
                 params={"matrix": matrix, "transaction": transaction, "led": led})


def report(transaction: int, command_class: int, command: int, args: list[int]) -> bytes:
    buf = bytearray(91)
    buf[2] = transaction
    buf[6] = len(args)
    buf[7], buf[8] = command_class, command
    buf[9:9 + len(args)] = bytes(args)
    crc = 0
    for value in buf[3:89]:
        crc ^= value
    buf[89] = crc
    return bytes(buf)


class RazerMouse(TableDevice):
    family = "Razer"
    kind = "mouse"
    MODELS = (
    _m(0x1532, 0x006A, 'Razer Abyssus Elite DVa Edition', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x006B, 'Razer Abyssus Essential', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0064, 'Razer Basilisk', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0065, 'Razer Basilisk Essential', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0086, 'Razer Basilisk Ultimate', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x0088, 'Razer Basilisk Ultimate (Wireless)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x0085, 'Razer Basilisk V2', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0099, 'Razer Basilisk V3', 3, 0x0C, 0x01, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00CB, 'Razer Basilisk V3 35K', 3, 0x0C, 0x01, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00AA, 'Razer Basilisk V3 Pro (Wired)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00AB, 'Razer Basilisk V3 Pro (Wireless)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00CC, 'Razer Basilisk V3 Pro 35K (Wired)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00CD, 'Razer Basilisk V3 Pro 35K (Wireless)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00D6, 'Razer Basilisk V3 Pro 35K Phantom Green Edition (Wired)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00D7, 'Razer Basilisk V3 Pro 35K Phantom Green Edition (Wireless)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00B9, 'Razer Basilisk V3 X HyperSpeed', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00A3, 'Razer Cobra', 0, 0x01, 0x02, "extended", 0x1F, 0x05),
    _m(0x1532, 0x00AF, 'Razer Cobra Pro (Wired)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00B0, 'Razer Cobra Pro (Wireless)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x0043, 'Razer DeathAdder Chroma', 0, 0x01, 0x02, "custom", 0x1F, 0x05),
    _m(0x1532, 0x005C, 'Razer DeathAdder Elite', 0, 0x01, 0x02, "extended", 0x3F, 0x00),
    _m(0x1532, 0x006E, 'Razer DeathAdder Essential', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0098, 'Razer DeathAdder Essential V2', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x0071, 'Razer DeathAdder Essential (White Edition)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0084, 'Razer DeathAdder V2', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x008C, 'Razer DeathAdder V2 Mini', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x007C, 'Razer DeathAdder V2 (Wired)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x007D, 'Razer DeathAdder V2 (Wireless)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x004C, 'Razer Diamondback Chroma', 0, 0x01, 0x02, "linear", 0x3F, 0x05),
    _m(0x1532, 0x0059, 'Razer Lancehead 2017 (Wired)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x005A, 'Razer Lancehead 2017 (Wireless)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0070, 'Razer Lancehead 2019 (Wired)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x006F, 'Razer Lancehead 2019 (Wireless)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0060, 'Razer Lancehead Tournament Edition', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0024, 'Razer Mamba 2012 (Wired)', 0, 0x01, 0x02, "custom", 0x3F, 0x05),
    _m(0x1532, 0x0025, 'Razer Mamba 2012 (Wireless)', 0, 0x01, 0x02, "custom", 0x3F, 0x05),
    _m(0x1532, 0x0044, 'Razer Mamba 2015 (Wired)', 0, 0x01, 0x02, "linear", 0x3F, 0x05),
    _m(0x1532, 0x0045, 'Razer Mamba (Wireless)', 0, 0x01, 0x02, "linear", 0x3F, 0x05),
    _m(0x1532, 0x0073, 'Razer Mamba 2018 (Wired)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0072, 'Razer Mamba 2018 (Wireless)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x006C, 'Razer Mamba Elite', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x0046, 'Razer Mamba Tournament Edition', 0, 0x01, 0x02, "linear", 0x3F, 0x05),
    _m(0x1532, 0x0069, 'Razer Mamba Hyperflux (Wired)', 0, 0x01, 0x02, "extended", 0x3F, 0x00),
    _m(0x1532, 0x0053, 'Razer Naga Chroma', 0, 0x01, 0x02, "linear", 0x3F, 0x05),
    _m(0x1532, 0x0093, 'Razer Naga Classic', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x0050, 'Razer Naga Hex V2', 0, 0x01, 0x02, "standard", 0x3F, 0x05),
    _m(0x1532, 0x008D, 'Razer Naga Left Handed', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x0067, 'Razer Naga Trinity', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x008F, 'Razer Naga Pro (Wired)', 0, 0x01, 0x02, "extended", 0x1F, 0x05),
    _m(0x1532, 0x0090, 'Razer Naga Pro (Wireless)', 0, 0x01, 0x02, "extended", 0x1F, 0x05),
    _m(0x1532, 0x00A7, 'Razer Naga Pro V2 (Wired)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00A8, 'Razer Naga Pro V2 (Wireless)', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00E7, 'Razer Naga Pro V3 (Wired)', None, 0x01, 0x03, "extended", 0x1F, 0x00),
    _m(0x1532, 0x00E8, 'Razer Naga Pro V3 (Wireless)', None, 0x01, 0x03, "extended", 0x1F, 0x00),
    _m(0x1532, 0x0091, 'Razer Viper 8kHz', 0, 0x01, 0x02, "extended", 0x1F, 0x05),
    _m(0x1532, 0x008A, 'Razer Viper Mini', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x007A, 'Razer Viper Ultimate (Wired)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x007B, 'Razer Viper Ultimate (Wireless)', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x0078, 'Razer Viper', 0, 0x01, 0x02, "extended", 0x3F, 0x05),
    _m(0x1532, 0x003E, 'Razer Naga Epic Chroma', 0, 0x01, 0x02, "custom", 0x1F, 0x05),
    _m(0x1532, 0x0F1D, 'Razer Mouse Bungee V3 Chroma', 0, 0x01, 0x02, "extended", 0x1F, 0x00),
    )

    def effects(self) -> tuple[str, ...]:
        return ("static", "breathe", "rainbow_cycle")

    def _reports(self, look: Look) -> list[bytes]:
        t, led, matrix = self.params["transaction"], self.params["led"], self.params["matrix"]
        r, g, b = look.rgb
        if matrix == "extended":
            effect = {"static": 0x01, "breathe": 0x02, "rainbow_cycle": 0x03}[look.effect]
            if look.effect == "rainbow_cycle":
                return [report(t, 0x0F, 0x02, [0x00, led, effect, 0x00, 0x00, 0x00])]
            second = 0x01 if look.effect == "breathe" else 0x00
            return [report(t, 0x0F, 0x02, [0x00, led, effect, second, 0x00, 0x01, r, g, b])]
        if matrix in ("standard", "linear"):
            if look.effect == "static":
                return [report(t, 0x03, 0x0A, [0x06, r, g, b])]
            if look.effect == "breathe":
                return [report(t, 0x03, 0x0A, [0x03, 0x01, r, g, b, 0x00, 0x00, 0x00])]
            return [report(t, 0x03, 0x0A, [0x04])]
        effect = {"static": 0, "breathe": 2, "rainbow_cycle": 4}[look.effect]
        out = []
        for custom_led in CUSTOM_LEDS.get(self.match.product, (LED_SCROLL,)):
            if look.effect != "rainbow_cycle":
                out.append(report(t, 0x03, 0x01, [0x00, custom_led, r, g, b]))
            out.append(report(t, 0x03, 0x02, [0x00, custom_led, effect]))
        return out

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        for packet in self._reports(look):
            io.set_feature(packet)
