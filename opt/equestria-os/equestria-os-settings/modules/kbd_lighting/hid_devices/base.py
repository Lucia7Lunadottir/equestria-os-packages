"""What an HID lighting device is, and how a protocol family describes its models (no Qt).

  Look            what to show: effect id (base.EFFECTS), colour already scaled by the virtual brightness, speed 0..2
  LightingDevice  one plugged-in device on one hidraw node: which effects, how to show a look, can it remember it
  TableDevice     the common case: a table of models matched by vendor/product (+ USB interface, + usage page)
  Match           one row of such a table — the same rules OpenRGB's REGISTER_HID_DETECTOR_* use

A protocol file subclasses TableDevice (or LightingDevice for devices found otherwise, e.g. HID LampArray),
fills MODELS and implements `send(io, look, save)`. Everything else (detection, the page, the root helper, the
udev rule) works from that.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from .. import hid
from ..hid import HidInfo, HidIO

KINDS = ("mouse", "keyboard")


@dataclass(frozen=True)
class Look:
    effect: str
    rgb: tuple[int, int, int]
    speed: int = 1               # 0 slow, 1 medium, 2 fast


@dataclass(frozen=True)
class Match:
    vendor: int
    product: int
    name: str
    interface: int | None = None       # USB interface number of the lighting channel
    usage_page: int | None = None      # top-level collection of the lighting channel
    usage: int | None = None
    params: dict = field(default_factory=dict, hash=False, compare=False)   # protocol-specific per-model data
    verified: bool = False             # tried on a real device of this model

    def fits(self, info: HidInfo) -> bool:
        if (info.vendor, info.product) != (self.vendor, self.product):
            return False
        if self.interface is not None and info.interface != self.interface:
            return False
        if self.usage_page is not None and not info.has_collection(self.usage_page, self.usage):
            return False
        return True


class LightingDevice(ABC):
    """One device. Subclasses: one per protocol (or per model family with its own packets)."""

    kind: str = "mouse"                 # "mouse" or "keyboard"
    firmware_save: bool = False         # can the look be kept in the device's own memory?
    family: str = ""                    # brand / family shown nowhere but in logs and tests

    def __init__(self, info: HidInfo, name: str, verified: bool = False):
        self.info = info
        self.name = name
        self.verified = verified

    @classmethod
    @abstractmethod
    def find(cls, info: HidInfo) -> "LightingDevice | None":
        """An instance if `info` is the lighting channel of a device this class drives."""

    @classmethod
    def usb_ids(cls) -> list[tuple[int, int]]:
        """(vendor, product) pairs the "no password" udev rule must cover; [] for classes found otherwise."""
        return []

    @property
    def node(self) -> str:
        return self.info.node

    @property
    def experimental(self) -> bool:
        return not self.verified

    @abstractmethod
    def effects(self) -> tuple[str, ...]:
        """Effect ids (base.EFFECTS) this device draws, "static" first."""

    def uses_speed(self, effect: str) -> bool:
        return False

    @abstractmethod
    def send(self, io: HidIO, look: Look, save: bool) -> None:
        """Show the look (and keep it in the device when `save` and firmware_save). Raises OSError on failure."""

    def apply(self, look: Look, save: bool = False) -> bool:
        if look.effect not in self.effects():
            return False
        try:
            with hid.open_node(self.info.dev_path) as io:
                self.send(io, look, save)
            return True
        except OSError:
            return False


class TableDevice(LightingDevice):
    """A family whose models are a table of USB ids (most of them)."""

    MODELS: tuple[Match, ...] = ()
    REQUIRED_REPORTS: tuple[int, ...] = ()    # report ids the lighting channel must declare (tests build them too)

    def __init__(self, info: HidInfo, match: Match):
        super().__init__(info, match.name, match.verified)
        self.match = match
        self.params = match.params

    @classmethod
    def find(cls, info: HidInfo) -> "TableDevice | None":
        for match in cls.MODELS:
            if match.fits(info):
                return cls(info, match)
        return None

    @classmethod
    def usb_ids(cls) -> list[tuple[int, int]]:
        return sorted({(m.vendor, m.product) for m in cls.MODELS})


def speed_between(slow: int, fast: int, speed: int) -> int:
    """0 slow … 2 fast onto a device's own range (on many devices a larger number is slower)."""
    speed = min(2, max(0, speed))
    return round(slow + (fast - slow) * speed / 2)


def pad(data: bytes | bytearray | list[int], size: int) -> bytes:
    data = bytes(data)
    return data + bytes(max(0, size - len(data)))
