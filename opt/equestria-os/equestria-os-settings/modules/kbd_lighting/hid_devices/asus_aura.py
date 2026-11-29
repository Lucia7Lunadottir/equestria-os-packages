"""ASUS Aura USB mice (TUF Gaming M3/M5, ROG Gladius, Chakram, Keris, Pugio, Strix Impact, Spatha X).

Protocol from OpenRGB (GPL-2.0), AsusAuraMouseController:

    51 28 <zone> 00 <mode> <brightness> R G B <direction> <random> <speed>    show a look
    50 03                                                                     keep it in the mouse's memory

Every packet is a 64-byte output report (report id 0) on the mouse's vendor channel (usage page 0xFF01).
The mode number is the position of the effect in the model's own list ("none" = an unused number).

Checked on a real TUF Gaming M3 Gen II (29.11.2026): static, breathing and spectrum work; "reactive" (number 3, as
OpenRGB lists it) is neither acknowledged nor shown, so for that model it is "none". Left out of the table: 189e
(two different mice share it in OpenRGB), 18cd Gladius II Origin PNK LTD (another packet layout), the Spatha X dock.
"""

from ..hid import HidIO
from .base import Look, Match, TableDevice, pad, speed_between

ZONES = {"logo": 0, "all": 3}
# Our effect id -> the mouse's name for it. "battery" (colour = charge of a wireless mouse) is not offered.
EFFECT_TO_MODE = {"static": "static", "breathe": "breathing", "rainbow_cycle": "spectrum",
                  "rainbow_wave": "wave", "reactive": "reactive", "comet": "comet"}
SAVE = bytes([0x50, 0x03])


class AsusAuraMouse(TableDevice):
    family = "ASUS Aura"
    kind = "mouse"
    firmware_save = True

    MODELS = (
    Match(0x0B05, 0x18DD, 'ASUS ROG Gladius II Core', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'reactive')}),
    Match(0x0B05, 0x1845, 'ASUS ROG Gladius II', interface=2, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (255, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet')}),
    Match(0x0B05, 0x1877, 'ASUS ROG Gladius II Origin', interface=2, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (255, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet')}),
    Match(0x0B05, 0x18B1, 'ASUS ROG Gladius II Origin COD', interface=2, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (255, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet')}),
    Match(0x0B05, 0x18A0, 'ASUS ROG Gladius II Wireless', interface=2, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive', 'none', 'battery')}),
    Match(0x0B05, 0x197B, 'ASUS ROG Gladius III', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (255, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x197D, 'ASUS ROG Gladius III Wireless USB', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (255, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x197F, 'ASUS ROG Gladius III Wireless 2.4Ghz', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (255, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1981, 'ASUS ROG Gladius III Wireless Bluetooth', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (255, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1A70, 'ASUS ROG Gladius III Wireless AimPoint USB', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (255, 1), 'zone': 'logo', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive', 'none', 'battery')}),
    Match(0x0B05, 0x1A72, 'ASUS ROG Gladius III Wireless AimPoint 2.4Ghz', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (255, 1), 'zone': 'logo', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive', 'none', 'battery')}),
    Match(0x0B05, 0x18E5, 'ASUS ROG Chakram (Wireless)', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (15, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x18E3, 'ASUS ROG Chakram (Wired)', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (15, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1958, 'ASUS ROG Chakram Core', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'reactive')}),
    Match(0x0B05, 0x1A18, 'ASUS ROG Chakram X USB', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (15, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1A1A, 'ASUS ROG Chakram X 2.4GHz', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (15, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1977, 'ASUS ROG Spatha X USB', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (15, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1979, 'ASUS ROG Spatha X 2.4GHz', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (15, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1846, 'ASUS ROG Pugio', interface=2, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (255, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet')}),
    Match(0x0B05, 0x1906, 'ASUS ROG Pugio II (Wired)', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (15, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1908, 'ASUS ROG Pugio II (Wireless)', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (15, 1), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'wave', 'reactive', 'comet', 'battery')}),
    Match(0x0B05, 0x1847, 'ASUS ROG Strix Impact', interface=2, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'logo', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive')}),
    Match(0x0B05, 0x18E1, 'ASUS ROG Strix Impact II', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'reactive')}),
    Match(0x0B05, 0x1956, 'ASUS ROG Strix Impact II Electro Punk', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'reactive')}),
    Match(0x0B05, 0x19D2, 'ASUS ROG Strix Impact II Moonlight White', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'reactive')}),
    Match(0x0B05, 0x1947, 'ASUS ROG Strix Impact II Wireless USB', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'reactive', 'none', 'none', 'battery')}),
    Match(0x0B05, 0x1949, 'ASUS ROG Strix Impact II Wireless 2.4 Ghz', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'reactive', 'none', 'none', 'battery')}),
    Match(0x0B05, 0x1A88, 'ASUS ROG Strix Impact III', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive')}),
    Match(0x0B05, 0x195C, 'ASUS ROG Keris', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'reactive')}),
    Match(0x0B05, 0x195E, 'ASUS ROG Keris Wireless USB', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive', 'none', 'battery')}),
    Match(0x0B05, 0x1960, 'ASUS ROG Keris Wireless 2.4Ghz', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive', 'none', 'battery')}),
    Match(0x0B05, 0x1962, 'ASUS ROG Keris Wireless Bluetooth', interface=0, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'all', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive', 'none', 'battery')}),
    Match(0x0B05, 0x1A66, 'ASUS ROG Keris Wireless AimPoint USB', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (0, 0), 'zone': 'logo', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive', 'none', 'battery')}),
    Match(0x0B05, 0x1A68, 'ASUS ROG Keris Wireless AimPoint 2.4Ghz', interface=0, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (0, 0), 'zone': 'logo', 'modes': ('static', 'breathing', 'spectrum', 'none', 'reactive', 'none', 'battery')}),
    Match(0x0B05, 0x1910, 'ASUS TUF Gaming M3', interface=1, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'logo', 'modes': ('static', 'breathing', 'spectrum', 'reactive')}),
    Match(0x0B05, 0x1A9B, 'ASUS TUF Gaming M3 Gen II', interface=2, usage_page=0xFF01,
          params={'brightness_max': 100, 'speed': (0, 0), 'zone': 'logo', 'modes': ('static', 'breathing', 'spectrum', 'none')}, verified=True),
    Match(0x0B05, 0x1898, 'ASUS TUF Gaming M5', interface=2, usage_page=0xFF01,
          params={'brightness_max': 4, 'speed': (0, 0), 'zone': 'logo', 'modes': ('static', 'breathing', 'spectrum', 'reactive')}),
    )

    def mode_number(self, effect: str) -> int | None:
        name = EFFECT_TO_MODE.get(effect)
        modes = self.params["modes"]
        return modes.index(name) if name in modes else None

    def effects(self) -> tuple[str, ...]:
        return tuple(e for e in EFFECT_TO_MODE if self.mode_number(e) is not None)

    def uses_speed(self, effect: str) -> bool:
        slow, fast = self.params["speed"]
        return effect == "rainbow_wave" and slow != fast

    def update_packet(self, look: Look) -> bytes:
        r, g, b = look.rgb
        mode = self.mode_number(look.effect)
        if mode is None:
            raise ValueError(look.effect)
        return bytes([0x51, 0x28, ZONES.get(self.params["zone"], 3), 0x00, mode, self.params["brightness_max"],
                      r, g, b, 0x00, 0x00, speed_between(*self.params["speed"], look.speed)])

    def send(self, io: HidIO, look: Look, save: bool) -> None:
        for payload in [self.update_packet(look)] + ([SAVE] if save else []):
            io.drain()                       # the mouse answers every packet; old answers are not needed
            io.write(b"\x00" + pad(payload, 64))
            io.read(timeout=0.05)
