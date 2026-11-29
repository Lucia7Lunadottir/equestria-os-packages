"""Finds the protocol files of this package and the devices plugged in (no Qt).

Used by the backends (../hid_lighting.py) and by the root helper: both find a device the same way, so the helper
never has to trust what a caller says a node is.
"""

import importlib
import inspect
import pkgutil

from .. import hid
from .base import LightingDevice, TableDevice

_NOT_PROTOCOLS = {"base", "registry"}


def device_classes() -> list[type[LightingDevice]]:
    package = importlib.import_module(__package__)
    found = []
    for info in pkgutil.iter_modules(package.__path__):
        if info.name in _NOT_PROTOCOLS or info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{__package__}.{info.name}")
        found += [c for _, c in inspect.getmembers(module, inspect.isclass)
                  if issubclass(c, LightingDevice) and not inspect.isabstract(c)
                  and c not in (LightingDevice, TableDevice) and c.__module__ == module.__name__]
    # Classes with a table of exact ids are tried before the generic ones (HID LampArray).
    return sorted(found, key=lambda c: (0 if issubclass(c, TableDevice) else 1, c.__module__, c.__name__))


def device_on(info: hid.HidInfo, classes: list[type[LightingDevice]] | None = None) -> LightingDevice | None:
    for cls in classes or device_classes():
        try:
            device = cls.find(info)
        except Exception:        # one broken protocol file must not hide the others
            device = None
        if device is not None:
            return device
    return None


def devices(kind: str | None = None) -> list[LightingDevice]:
    """Every lighting device plugged in (one per physical device), optionally of one kind."""
    classes = device_classes()
    found, seen = [], set()
    for info in hid.all_nodes():
        if info.usb_device in seen:
            continue
        device = device_on(info, classes)
        if device is not None and (kind is None or device.kind == kind):
            found.append(device)
            seen.add(info.usb_device)
    return found


def device_at(node: str) -> LightingDevice | None:
    """The device whose lighting channel is /dev/<node> — what the root helper asks."""
    info = hid.read_info(node)
    return device_on(info) if info is not None else None


def usb_ids() -> list[tuple[int, int]]:
    """Ids the "no password" rule covers: every table model, plus devices found otherwise that are plugged in now."""
    ids = set()
    for cls in device_classes():
        ids.update(cls.usb_ids())
    ids.update((d.info.vendor, d.info.product) for d in devices())
    return sorted(ids)
