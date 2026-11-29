"""USB/Bluetooth lighting devices (hid_devices/) as backends of the lighting pages.

  HidMouseBackend     a mouse — the "Mouse Lighting" page
  HidKeyboardBackend  a separate keyboard (HID LampArray or a brand protocol); a laptop's own keyboard
                      (asus-wmi and friends) comes first, so this one is used on computers without one

The device is written directly when the optional udev rule made /dev/hidrawN writable, otherwise through the
root helper (op "hid_apply"), which finds the device on that node by itself and runs the same protocol code.
"""

import os

from .access import Access
from .base import EFFECTS, Effect, RgbBackend, RgbSetting
from .hid_devices import registry
from .hid_devices.base import LightingDevice, Look

EFFECTS_BY_ID = {e.id: e for e in EFFECTS}


def look_of(setting: RgbSetting) -> Look:
    return Look(setting.effect, setting.scaled_rgb(), setting.speed)


class _HidBackend(RgbBackend):
    firmware_save = False
    can_unlock_direct_access = True

    def __init__(self, device: LightingDevice, access: Access):
        self.device = device
        self.access = access
        self.experimental = device.experimental
        self.firmware_save = device.firmware_save

    @classmethod
    def detect(cls, access: Access) -> "_HidBackend | None":
        found = registry.devices(cls.device_kind)
        return cls(found[0], access) if found else None

    @property
    def display_name(self) -> str:
        return self.device.name

    @property
    def node(self) -> str:
        return self.device.node

    def effects(self) -> tuple[Effect, ...]:
        own = self.device.effects()
        return tuple(EFFECTS_BY_ID[e] for e in own if e in EFFECTS_BY_ID)

    def uses_speed(self, effect: Effect) -> bool:
        return self.device.uses_speed(effect.id)

    @property
    def silent(self) -> bool:
        return os.access(self.device.info.dev_path, os.W_OK)

    def apply(self, setting: RgbSetting, save: bool = False) -> bool:
        if setting.effect not in self.device.effects():
            return False
        try:
            look = look_of(setting)
        except ValueError:
            return False
        save = save and self.device.firmware_save
        if self.silent:
            return self.device.apply(look, save)
        r, g, b = look.rgb
        return self.access.helper.request({"op": "hid_apply", "node": self.device.node, "kind": self.device_kind,
                                           "effect": look.effect, "r": r, "g": g, "b": b,
                                           "speed": look.speed, "save": save})


class HidMouseBackend(_HidBackend):
    id = "hid_mouse"
    priority = 50
    device_kind = "mouse"


class HidKeyboardBackend(_HidBackend):
    id = "hid_keyboard"
    priority = 60               # after the laptop's own keyboard interfaces
    device_kind = "keyboard"
