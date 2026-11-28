"""ASUS Aura USB mice (TUF Gaming M3/M5, ROG Gladius, Chakram, Keris, Pugio, Strix Impact, Spatha X).

Verified on a TUF Gaming M3 Gen II (0b05:1a9b); the other models come from OpenRGB's table and are
marked experimental. The protocol (from OpenRGB, AsusAuraMouseController):

    51 28 <zone> 00 <mode> <brightness> R G B <direction> <random> <speed>    show a look
    50 03                                                                     keep it in the mouse's memory

Every packet is a 64-byte HID output report (report id 0) on the mouse's vendor channel (usage page 0xFF01).
The mode number is the position of the effect in the model's own list (asus_aura_mice.json).

The channel (/dev/hidrawN) belongs to root: written directly when the optional udev rule made it writable
for the user, otherwise through the root helper (op "aura_mouse"), which builds the same packets itself.
"""

import glob
import json
import os
from dataclasses import dataclass
from pathlib import Path

from .access import Access
from .base import EFFECTS, Effect, RgbBackend, RgbSetting

HIDRAW_ROOT = "/sys/class/hidraw"     # tests point both at a fake tree
DEV_ROOT = "/dev"
TABLE_PATH = Path(__file__).with_name("asus_aura_mice.json")
PACKET_SIZE = 64
SAVE_PACKET = bytes([0x50, 0x03])
ZONES = {"logo": 0, "all": 3}

# Our effect id -> the mouse's name for it. "battery" (colour = charge level of a wireless mouse) is not offered.
EFFECT_TO_MODE = {"static": "static", "breathe": "breathing", "rainbow_cycle": "spectrum",
                  "rainbow_wave": "wave", "reactive": "reactive", "comet": "comet"}


@dataclass(frozen=True)
class MouseModel:
    pid: int
    name: str
    interface: int
    brightness_max: int
    speed_min: int
    speed_max: int
    zone: str
    modes: tuple[str, ...]
    verified: bool

    def mode_number(self, effect_id: str) -> int | None:
        name = EFFECT_TO_MODE.get(effect_id)
        return self.modes.index(name) if name in self.modes else None

    def speed_value(self, speed: int) -> int:
        """0 slow … 2 fast onto the model's own range (on some models a larger number is slower)."""
        speed = min(2, max(0, speed))
        return round(self.speed_min + (self.speed_max - self.speed_min) * speed / 2)


def load_models(path: Path = TABLE_PATH) -> dict[int, MouseModel]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {int(m["pid"], 16): MouseModel(int(m["pid"], 16), m["name"], int(m["interface"]),
                                              int(m["brightness_max"]), int(m["speed_min"]),
                                              int(m["speed_max"]), m["zone"], tuple(m["modes"]),
                                              bool(m.get("verified")))
                for m in data["mice"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def update_packet(model: MouseModel, mode: int, rgb: tuple[int, int, int], speed: int) -> bytes:
    r, g, b = rgb
    return bytes([0x51, 0x28, ZONES.get(model.zone, 3), 0x00, mode, model.brightness_max,
                  r, g, b, 0x00, 0x00, model.speed_value(speed)])


def report(payload: bytes) -> bytes:
    """Report id 0 + the payload padded to 64 bytes: what is written into /dev/hidrawN."""
    return b"\x00" + payload.ljust(PACKET_SIZE, b"\x00")


def _read(path: str, mode: str = "r"):
    try:
        with open(path, mode) as f:
            return f.read()
    except OSError:
        return None


def find_mice(models: dict[int, MouseModel]) -> list[tuple[str, MouseModel]]:
    """(hidraw name, model) of every plugged-in ASUS mouse from the table, on its lighting channel."""
    found = []
    for path in sorted(glob.glob(os.path.join(HIDRAW_ROOT, "hidraw*"))):
        device = os.path.join(path, "device")
        uevent = _read(os.path.join(device, "uevent")) or ""
        hid_id = next((line.split("=", 1)[1] for line in uevent.splitlines() if line.startswith("HID_ID=")), "")
        parts = hid_id.split(":")
        if len(parts) != 3 or parts[0] != "0003" or int(parts[1], 16) != 0x0B05:
            continue
        model = models.get(int(parts[2], 16))
        if model is None:
            continue
        iface = (_read(os.path.join(device, "..", "bInterfaceNumber")) or "").strip()
        desc = _read(os.path.join(device, "report_descriptor"), "rb") or b""
        if iface.isdigit() and int(iface, 16) == model.interface and desc[:3] == b"\x06\x01\xff":
            found.append((os.path.basename(path), model))
    return found


class AuraMouseBackend(RgbBackend):
    id = "asus_aura_mouse"
    priority = 50
    device_kind = "mouse"
    firmware_save = True                # 50 03 keeps the look in the mouse itself
    can_unlock_direct_access = True

    def __init__(self, node: str, model: MouseModel, access: Access):
        self.node = node
        self.model = model
        self.access = access
        self.experimental = not model.verified

    @classmethod
    def detect(cls, access: Access) -> "AuraMouseBackend | None":
        mice = find_mice(load_models())
        if not mice:
            return None
        node, model = mice[0]
        return cls(node, model, access)

    @property
    def display_name(self) -> str:
        return self.model.name

    @property
    def dev_path(self) -> str:
        return os.path.join(DEV_ROOT, self.node)

    def uses_speed(self, effect: Effect) -> bool:
        """Only the wave has a speed on these mice, and only on models with a speed range."""
        return effect.id == "rainbow_wave" and self.model.speed_min != self.model.speed_max

    def effects(self) -> tuple[Effect, ...]:
        return tuple(e for e in EFFECTS if self.model.mode_number(e.id) is not None)

    @property
    def silent(self) -> bool:
        return os.access(self.dev_path, os.W_OK)

    def apply(self, setting: RgbSetting, save: bool = False) -> bool:
        mode = self.model.mode_number(setting.effect)
        if mode is None:
            return False
        try:
            rgb = setting.scaled_rgb()
        except ValueError:
            return False
        if self.silent:
            return self._write_directly(mode, rgb, setting.speed, save)
        return self.access.helper.request({"op": "aura_mouse", "node": self.node, "mode": mode,
                                           "r": rgb[0], "g": rgb[1], "b": rgb[2],
                                           "speed": setting.speed, "save": save})

    def _write_directly(self, mode: int, rgb: tuple[int, int, int], speed: int, save: bool) -> bool:
        packets = [update_packet(self.model, mode, rgb, speed)] + ([SAVE_PACKET] if save else [])
        try:
            fd = os.open(self.dev_path, os.O_RDWR | os.O_NONBLOCK)
        except OSError:
            return False
        try:
            for payload in packets:
                _drain(fd)          # the mouse answers every packet; old answers are not needed
                os.write(fd, report(payload))
            _drain(fd)
            return True
        except OSError:
            return False
        finally:
            os.close(fd)


def _drain(fd: int) -> None:
    for _ in range(16):
        try:
            if not os.read(fd, PACKET_SIZE + 1):
                return
        except (BlockingIOError, OSError):
            return
