"""Corsair mice on the second peripheral protocol, connected by cable: Dark Core RGB (Pro) SE, Harpoon Wireless,
Ironclaw Wireless (SE), Katar Pro / V2 / XT, M55 RGB PRO, M65 RGB Ultra, M75, Scimitar Elite RGB (v2).
Protocol from OpenRGB (GPL-2.0), CorsairPeripheralV2Controller (+ Software / Hardware variants).

65-byte output reports, report id 0, command byte 0x08 (wired); every command is answered:
    08 01 03 00 02                    software render mode
    08 02 5F                          lighting control
    08 0D 00 <ctrl>                   start a transaction (ctrl 0x22 "triplets", or 0x01 "colour blocks")
    08 06 00 <len lo> <len hi> 00 00 <data…>   first block, then 08 07 00 <data…> for the rest
    08 05 01 00                       stop the transaction
Colour blocks: R of every LED, then G, then B. Triplets: 12 00, then R G B per LED.
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad

VID = 0x1B1C
WRITE = 0x08
CTRL_TRIPLETS, CTRL_BLOCKS = 0x22, 0x01
SIZE = 65


def _model(pid: int, name: str, leds: int, software: bool) -> Match:
    return Match(VID, pid, name, interface=1, usage_page=0xFF42, params={"leds": leds, "software": software})


class CorsairV2Mouse(TableDevice):
    family = "Corsair"
    kind = "mouse"
    MODELS = (
        _model(0x1B4B, "Corsair Dark Core RGB SE (Wired)", 12, False),
        _model(0x1B7E, "Corsair Dark Core RGB Pro SE (Wired)", 12, False),
        _model(0x1B5E, "Corsair Harpoon Wireless (Wired)", 2, True),
        _model(0x1B4C, "Corsair Ironclaw Wireless (Wired)", 6, True),
        _model(0x2B32, "Corsair Ironclaw Wireless SE (Wired)", 6, True),
        _model(0x1B93, "Corsair Katar Pro", 2, False),
        _model(0x1BBA, "Corsair Katar Pro V2", 2, False),
        _model(0x1BAC, "Corsair Katar Pro XT", 2, False),
        _model(0x1B70, "Corsair M55 RGB PRO", 2, True),
        _model(0x1B9E, "Corsair M65 RGB Ultra Wired", 3, True),
        _model(0x1BB5, "Corsair M65 RGB Ultra Wireless (Wired)", 2, False),
        _model(0x1BF0, "Corsair M75 Gaming Mouse", 2, False),
        _model(0x1BF1, "Corsair M75 Wireless (Wired)", 2, False),
        _model(0x1BE3, "Corsair Scimitar Elite RGB", 5, False),
    )

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    @staticmethod
    def _command(io: HidIO, payload: list[int]) -> bytes | None:
        io.write(pad([0x00, WRITE, *payload], SIZE))
        return io.read(SIZE, timeout=0.05)

    def _start(self, io: HidIO, ctrl: int) -> int:
        answer = self._command(io, [0x0D, 0x00, ctrl])
        return answer[2] if answer and len(answer) > 2 else 0

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        self._command(io, [0x01, 0x03, 0x00, 0x02])          # software render mode
        self._command(io, [0x02, 0x5F])                      # lighting control
        ctrl = CTRL_BLOCKS
        if not self.params["software"]:
            ctrl = CTRL_TRIPLETS
            if self._start(io, ctrl) > 0:                    # the mouse refuses triplets: colour blocks
                ctrl = CTRL_BLOCKS
            self._command(io, [0x05, 0x01, 0x00])
        n = self.params["leds"]
        r, g, b = look.rgb
        if ctrl == CTRL_TRIPLETS:
            data = bytes([0x12, 0x00]) + bytes([r, g, b]) * n
        else:
            data = bytes([r]) * n + bytes([g]) * n + bytes([b]) * n
        io.drain()
        self._start(io, ctrl)
        first = data[:SIZE - 8]
        self._command(io, [0x06, 0x00, len(data) & 0xFF, len(data) >> 8, 0x00, 0x00, *first])
        rest = data[len(first):]
        for i in range(0, len(rest), SIZE - 4):
            io.write(pad(bytes([0x00, WRITE, 0x07, 0x00]) + rest[i:i + SIZE - 4], SIZE))
        self._command(io, [0x05, 0x01, 0x00])
