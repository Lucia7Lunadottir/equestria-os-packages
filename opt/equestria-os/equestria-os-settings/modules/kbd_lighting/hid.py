"""Plain HID access through /dev/hidrawN (no Qt, no brand knowledge).

  HidInfo        what sysfs tells about one hidraw node: ids, USB interface, top-level collections
  parse_items    the items of a HID report descriptor (HID 1.11, 6.2.2)
  HidIO          output/feature reports and reads on an open node (what hidapi does on Linux)

Used by every protocol in hid_devices/ and by the root helper, which runs the same protocol code.
"""

import fcntl
import glob
import os
import select
from dataclasses import dataclass, field

HIDRAW_ROOT = "/sys/class/hidraw"     # tests point both at a fake tree
DEV_ROOT = "/dev"


def _text(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _bytes(path: str) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


# ── Report descriptor ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Item:
    tag: int          # the prefix byte without its size bits (e.g. 0x04 usage page, 0x08 usage, 0x84 report id)
    prefix: int       # the whole prefix byte (0xA1 collection, 0xC0 end collection)
    data: bytes

    @property
    def value(self) -> int:
        return int.from_bytes(self.data, "little") if self.data else 0


def parse_items(desc: bytes) -> list[Item]:
    items, pos = [], 0
    while pos < len(desc):
        key = desc[pos]
        if key == 0xFE:                                   # long item: size in the next byte
            if pos + 1 >= len(desc):
                break
            size = desc[pos + 1]
            items.append(Item(0xFE, key, desc[pos + 3:pos + 3 + size]))
            pos += 3 + size
            continue
        size = (0, 1, 2, 4)[key & 0x03]
        items.append(Item(key & 0xFC, key, desc[pos + 1:pos + 1 + size]))
        pos += 1 + size
    return items


def top_level_collections(desc: bytes) -> tuple[tuple[int, int], ...]:
    """(usage page, usage) of every top-level collection — what hidapi reports as usage_page/usage."""
    found, page, usage, depth = [], 0, 0, 0
    for item in parse_items(desc):
        if item.tag == 0x04:
            page = item.value
        elif item.tag == 0x08:
            usage = item.value & 0xFFFF if len(item.data) == 4 else item.value
            if len(item.data) == 4:
                page = item.value >> 16
        elif item.prefix & 0xFC == 0xA0:                  # Collection
            if depth == 0:
                found.append((page, usage))
            depth += 1
        elif item.prefix == 0xC0:                         # End Collection
            depth = max(0, depth - 1)
    return tuple(found)


def report_ids(desc: bytes) -> frozenset:
    return frozenset(item.value for item in parse_items(desc) if item.tag == 0x84)


# ── A node ────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class HidInfo:
    node: str                     # "hidraw2"
    bus: int                      # 3 = USB, 5 = Bluetooth, 0x18 = I2C
    vendor: int
    product: int
    interface: int | None         # USB interface number (None off USB)
    name: str
    descriptor: bytes = field(repr=False)
    collections: tuple[tuple[int, int], ...] = ()
    usb_device: str = ""          # sysfs path of the USB device: nodes of one physical device share it
    report_ids: frozenset = frozenset()   # report ids the descriptor declares (empty: reports without an id)

    @property
    def dev_path(self) -> str:
        return os.path.join(DEV_ROOT, self.node)

    def has_report(self, report_id: int) -> bool:
        return report_id in self.report_ids

    def has_collection(self, page: int, usage: int | None = None) -> bool:
        return any(p == page and (usage is None or u == usage) for p, u in self.collections)


def read_info(node: str) -> HidInfo | None:
    device = os.path.join(HIDRAW_ROOT, node, "device")
    uevent = _text(os.path.join(device, "uevent"))
    values = dict(line.split("=", 1) for line in uevent.splitlines() if "=" in line)
    parts = values.get("HID_ID", "").split(":")
    if len(parts) != 3:
        return None
    try:
        bus, vendor, product = (int(p, 16) for p in parts)
    except ValueError:
        return None
    desc = _bytes(os.path.join(device, "report_descriptor"))
    iface_text = _text(os.path.join(device, "..", "bInterfaceNumber")).strip()
    try:
        interface = int(iface_text, 16) if iface_text else None
    except ValueError:
        interface = None
    real = os.path.realpath(device)
    usb_device = os.path.dirname(os.path.dirname(real)) if interface is not None else real
    return HidInfo(node, bus, vendor, product, interface, values.get("HID_NAME", ""), desc,
                   top_level_collections(desc), usb_device, report_ids(desc))


def all_nodes() -> list[HidInfo]:
    found = []
    for path in sorted(glob.glob(os.path.join(HIDRAW_ROOT, "hidraw*"))):
        info = read_info(os.path.basename(path))
        if info is not None:
            found.append(info)
    return found


def siblings(info: HidInfo) -> list[HidInfo]:
    """Every node of the same physical device (one per USB interface)."""
    return [n for n in all_nodes() if n.usb_device == info.usb_device]


# ── Talking to a node ─────────────────────────────────────────────────────────

def _ioc(direction: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord("H") << 8) | nr


def _hidiocsfeature(size: int) -> int:
    return _ioc(3, 0x06, size)


def _hidiocgfeature(size: int) -> int:
    return _ioc(3, 0x07, size)


class HidIO:
    """An open /dev/hidrawN. Reports are given with their report id as the first byte (0 = none), like hidapi."""

    def __init__(self, path: str):
        self.path = path
        self.fd: int = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def __enter__(self) -> "HidIO":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def write(self, report: bytes) -> None:
        """An output report (interrupt or control transfer, as the kernel decides)."""
        os.write(self.fd, bytes(report))

    def set_feature(self, report: bytes) -> None:
        buf = bytearray(report)
        fcntl.ioctl(self.fd, _hidiocsfeature(len(buf)), buf, True)

    def get_feature(self, report_id: int, length: int) -> bytes:
        """`length` includes the report id byte; the answer starts with the report id."""
        buf = bytearray(length)
        buf[0] = report_id
        size = fcntl.ioctl(self.fd, _hidiocgfeature(len(buf)), buf, True)
        return bytes(buf[:size if isinstance(size, int) and size > 0 else length])

    def read(self, length: int = 65, timeout: float = 0.1) -> bytes | None:
        if not select.select([self.fd], [], [], timeout)[0]:
            return None
        try:
            return os.read(self.fd, length)
        except (BlockingIOError, OSError):
            return None

    def drain(self) -> None:
        for _ in range(32):
            if self.read(timeout=0) is None:
                return


def open_node(path: str) -> HidIO:
    """Every protocol opens a device through here (tests put a recording fake in its place)."""
    return HidIO(path)
