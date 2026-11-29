"""EVGA mice. Protocols from OpenRGB (GPL-2.0).

X20 (wired, and through its USB receiver) — EVGAMouseController: 65-byte feature reports, report id 0
    00 00 00 <connection> 1D 02 81 01 <led> <mode>                            set the mode of one LED
    00 00|A1 00 <connection> 1D 02 00 02 <led> <mode> <bright> <speed> 00 <n> RGB…   colours (A1 = activate)
X12 — EVGAX12Controller: 40-byte feature reports, report id 0x07, EA 02 <command> …
"""

import time

from ..hid import HidIO
from .base import Look, Match, TableDevice

VID = 0x3842
X20_MODES = {"static": 1, "breathe": 2, "rainbow_cycle": 3, "pulse": 4}
X20_RAINBOW = bytes([255, 0, 0, 255, 255, 0, 0, 255, 0, 0, 255, 255, 0, 0, 255, 255, 0, 255, 255, 255, 255])
X20_SPEEDS = (20, 60, 100)


class EvgaX20(TableDevice):
    family = "EVGA"
    kind = "mouse"
    MODELS = (
        Match(VID, 0x2420, "EVGA X20 Gaming Mouse", interface=2, usage_page=0xFFFF, usage=0x00,
              params={"connection": 0}),
        Match(VID, 0x2402, "EVGA X20 (USB receiver)", interface=2, usage_page=0xFFFF, usage=0x00,
              params={"connection": 2}),
    )

    def effects(self) -> tuple[str, ...]:
        return tuple(X20_MODES)

    def uses_speed(self, effect: str) -> bool:
        return effect != "static"

    def _pause(self) -> None:
        if self.params["connection"] == 2:          # the receiver needs time between packets
            time.sleep(0.03)

    def _led(self, io: HidIO, led: int, mode: int, look: Look, activate: bool) -> None:
        buf = bytearray(65)
        buf[0:8] = bytes([0x00, 0xA1 if activate else 0x00, 0x00, self.params["connection"], 0x1D, 0x02, 0x00, 0x02])
        buf[8], buf[9], buf[10], buf[11] = led, mode, 255, X20_SPEEDS[look.speed]
        colours = X20_RAINBOW if look.effect == "rainbow_cycle" else bytes(look.rgb)
        buf[14] = len(colours) // 3
        buf[15:15 + len(colours)] = colours
        io.set_feature(bytes(buf))
        self._pause()

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        mode = X20_MODES[look.effect]
        for led in range(3):
            buf = bytearray(65)
            buf[0:8] = bytes([0x00, 0x00, 0x00, 0x00, 0x1D, 0x02, 0x81, 0x01])
            buf[8], buf[9] = led, mode
            io.set_feature(bytes(buf))
            self._pause()
        for led in range(3):
            self._led(io, led, mode, look, activate=False)
            if look.effect == "breathe":
                self._led(io, led, mode, look, activate=True)


class EvgaX12(TableDevice):
    family = "EVGA"
    kind = "mouse"
    MODELS = (Match(VID, 0x2422, "EVGA X12 Gaming Mouse", interface=1, usage_page=0x0008, usage=0x004B),)
    SLOTS = (0, 2, 3)          # head left, wheel, logo (the head right slot gets the same colour)

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        colours = bytearray(40)
        colours[0:4] = bytes([0x07, 0xEA, 0x02, 0x02])
        for slot in range(4):
            colours[20 + slot] = 0x01
            colours[4 + slot * 4:8 + slot * 4] = bytes([0xFF, *look.rgb])
        io.set_feature(bytes(colours))
        time.sleep(0.005)
        mode = bytearray(40)
        mode[0:4] = bytes([0x07, 0xEA, 0x02, 0x01])
        for slot in range(4):
            mode[4 + slot] = 0x01
        io.set_feature(bytes(mode))
