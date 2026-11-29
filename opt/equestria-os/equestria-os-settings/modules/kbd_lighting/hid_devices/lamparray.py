"""HID LampArray — the standard lighting protocol (HID Usage Tables, page 0x59; Windows 11 "Dynamic Lighting").

Any brand: the device describes itself (how many lamps, which kind of device), so no table of models is needed.
Taken from OpenRGB's HIDLampArrayController (GPL-2.0). The standard has no built-in animations: only a colour,
which the device does not keep (the login service shows it again).

Reports (ids are read from the report descriptor, they differ between devices):
  LampArrayAttributes  (feature, get)  u16 LampCount, u32 width, u32 height, u32 depth, u32 LampArrayKind, u32 interval
  LampArrayControl     (feature, set)  u8 AutonomousMode — 0: the host draws, 1: the device's own effects
  LampMultiUpdate      (feature, set)  u8 count, u8 flags, u16 ids[8], (R, G, B, intensity)[8]
"""

import struct

from .. import hid
from .base import LightingDevice, Look

PAGE = 0x59
USAGE_LAMP_ARRAY = 0x01
REPORT_USAGES = {0x02: "attributes", 0x20: "attr_request", 0x22: "attr_response",
                 0x50: "multi_update", 0x60: "range_update", 0x70: "control"}
KIND_BY_LAMPARRAY = {1: "keyboard", 2: "mouse"}
ATTRIBUTES_SIZE = 1 + 22
MULTI_UPDATE_LAMPS = 8
MULTI_UPDATE_SIZE = 1 + 2 + 2 * MULTI_UPDATE_LAMPS + 4 * MULTI_UPDATE_LAMPS
FLAG_UPDATE_COMPLETE = 0x01


def report_ids(desc: bytes) -> dict[str, int]:
    """Which report id carries which LampArray report (the same walk as OpenRGB's)."""
    found: dict[int, int] = {}
    page = usage = report_id = collection_usage = 0
    for item in hid.parse_items(desc):
        if item.prefix & 0xFC == 0xA0:                     # Collection
            collection_usage = usage
            if page == PAGE and report_id:
                found[collection_usage] = report_id
        elif item.prefix == 0xC0:
            collection_usage = report_id = 0
        elif item.tag == 0x04:
            page = item.value
        elif item.tag == 0x08:
            usage = item.value
            if len(item.data) == 4:
                local_page, usage = usage >> 16, usage & 0xFFFF
                if local_page == PAGE and report_id:
                    found[usage] = report_id
        elif item.tag == 0x84:
            report_id = item.value
            if page == PAGE and collection_usage:
                found[collection_usage] = report_id
    return {name: found[u] for u, name in REPORT_USAGES.items() if u in found}


def guess_kind(info: hid.HidInfo) -> str | None:
    """Without access to the device: what its other interfaces say (a mouse pointer or a keyboard)."""
    nodes = hid.siblings(info) or [info]
    has_mouse = any(n.has_collection(0x01, 0x02) for n in nodes)
    has_keyboard = any(n.has_collection(0x01, 0x06) for n in nodes)
    if has_mouse and not has_keyboard:
        return "mouse"
    if has_keyboard and not has_mouse:
        return "keyboard"
    lowered = info.name.lower()
    if "mouse" in lowered:
        return "mouse"
    if "keyboard" in lowered:
        return "keyboard"
    return None


class LampArrayDevice(LightingDevice):
    family = "HID LampArray"

    def __init__(self, info: hid.HidInfo, ids: dict[str, int], kind: str, lamp_count: int | None):
        super().__init__(info, info.name or "HID LampArray")
        self.ids = ids
        self.kind = kind
        self.lamp_count = lamp_count

    @classmethod
    def find(cls, info: hid.HidInfo) -> "LampArrayDevice | None":
        if not info.has_collection(PAGE, USAGE_LAMP_ARRAY):
            return None
        ids = report_ids(info.descriptor)
        if "attributes" not in ids or "multi_update" not in ids or "control" not in ids:
            return None
        try:                       # the device's own answer when it can be read (direct access)
            with hid.open_node(info.dev_path) as io:
                lamp_kind, count = cls._attributes(io, ids)
            kind = KIND_BY_LAMPARRAY.get(lamp_kind)   # a lamp array that is neither (a case, a strip): no page yet
        except (OSError, struct.error):
            kind, count = guess_kind(info), None
        if kind is None:
            return None
        return cls(info, ids, kind, count)

    @staticmethod
    def _attributes(io: hid.HidIO, ids: dict[str, int]) -> tuple[int, int]:
        """(LampArrayKind, LampCount) as the device reports them."""
        data = io.get_feature(ids["attributes"], ATTRIBUTES_SIZE)
        count, _w, _h, _d, lamp_kind, _interval = struct.unpack_from("<HIIIII", data, 1)
        return lamp_kind, count

    def effects(self) -> tuple[str, ...]:
        return ("static",)

    def send(self, io: hid.HidIO, look: Look, save: bool) -> None:
        count = self.lamp_count
        if count is None:
            _kind, count = self._attributes(io, self.ids)
        io.set_feature(bytes([self.ids["control"], 0]))           # the host draws from now on
        r, g, b = look.rgb
        lamp_ids = list(range(count))
        for start in range(0, len(lamp_ids), MULTI_UPDATE_LAMPS):
            chunk = lamp_ids[start:start + MULTI_UPDATE_LAMPS]
            last = start + MULTI_UPDATE_LAMPS >= len(lamp_ids)
            ids = chunk + [0] * (MULTI_UPDATE_LAMPS - len(chunk))
            colours = [(r, g, b, 0xFF)] * len(chunk) + [(0, 0, 0, 0)] * (MULTI_UPDATE_LAMPS - len(chunk))
            report = struct.pack("<BBB", self.ids["multi_update"], len(chunk), FLAG_UPDATE_COMPLETE if last else 0)
            report += struct.pack("<8H", *ids)
            report += b"".join(bytes(c) for c in colours)
            io.set_feature(report)
