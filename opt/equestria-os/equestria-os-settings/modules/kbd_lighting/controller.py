"""Finds the lighting device of one kind (the keyboard, the mouse); the settings pages, the theme service and the
theme editor use only this.

Every kind has its own settings file and its own page: the keyboard is not the mouse's master, each one is
coloured, animated and themed on its own. `controllers()` gives one controller per kind present on this computer.
"""

import glob
import importlib
import inspect
import os
import pkgutil
import time

from .access import RULE_PATH, Access
from .base import RgbBackend, RgbSetting, SettingsStore, config_dir

_NOT_BACKENDS = {"base", "access", "controller", "hid", "hid_devices"}   # helpers, not backends
HIDRAW_GLOB = "/sys/class/hidraw/hidraw*"

# kind -> its settings file in ~/.config/equestria-os/
KINDS = {"keyboard": "kbd-rgb.json", "mouse": "mouse-rgb.json"}


def backend_classes() -> list[type[RgbBackend]]:
    """Every backend in this package (one class per file), the one tried first at the front."""
    package = importlib.import_module(__package__)
    found = []
    for info in pkgutil.iter_modules(package.__path__):
        if info.name in _NOT_BACKENDS or info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{__package__}.{info.name}")
        found += [c for _, c in inspect.getmembers(module, inspect.isclass)
                  if issubclass(c, RgbBackend) and c is not RgbBackend and c.__module__ == module.__name__
                  and c.id]          # a shared base class (no id of its own) is not a backend
    return sorted(found, key=lambda c: (c.priority, c.id))


def hotplug_signature() -> tuple:
    """Changes when a USB lighting device (a mouse) is plugged in or out."""
    return tuple(sorted(glob.glob(HIDRAW_GLOB)))


class RgbController:
    backend: RgbBackend | None = None
    silent_only: bool = False
    kind: str = "keyboard"

    def __init__(self, store: SettingsStore | None = None, access: Access | None = None,
                 silent_only: bool = False, kind: str = "keyboard"):
        """kind: which device this controller drives ("keyboard", "mouse"; see KINDS).
        silent_only: a device that would ask for a password counts as absent (the theme service, the preview)."""
        self.kind = kind
        self.store = store or SettingsStore(config_dir() / KINDS.get(kind, f"{kind}-rgb.json"))
        self.access = access or Access()
        self.helper = self.access.helper          # the root helper (kept under its old name for the callers)
        self.silent_only = silent_only
        self.refresh()

    def _pick_backend(self) -> RgbBackend | None:
        for cls in backend_classes():
            if cls.device_kind != self.kind:
                continue
            try:
                backend = cls.detect(self.access)
            except Exception:       # a broken backend must never stop the others or the page
                backend = None
            if backend is not None:     # the first that fits is the device's way of talking (as before)
                return backend if (backend.silent or not self.silent_only) else None
        return None

    def refresh(self) -> None:
        """Re-detect (the udev rule may have been added or removed, a mouse plugged in or out)."""
        self.backend = self._pick_backend()

    # -- direct (no password) access -----------------------------------------

    def direct_access_enabled(self) -> bool:
        """The rule is installed and really lets this device be changed without a password (a rule written by an
        older version does not know the mice: then it shows as off, and ticking it again writes the current one)."""
        if not os.path.exists(RULE_PATH):
            return False
        return self.backend is None or not self.backend.can_unlock_direct_access or self.backend.silent

    def set_direct_access(self, enable: bool) -> bool:
        ok = self.helper.set_direct_access(enable)
        if ok and enable:
            for _ in range(20):             # udev applies the new permissions asynchronously
                self.refresh()
                if self.backend is not None and self.backend.silent:
                    break
                time.sleep(0.1)
        self.refresh()
        return ok

    # -- applying -------------------------------------------------------------

    def resolve(self, setting: RgbSetting) -> RgbSetting:
        """An effect this device cannot draw is never swapped for another
        animation: the device just gets the plain colour (static)."""
        if self.backend is None:
            return setting
        if any(e.id == setting.effect for e in self.backend.effects()):
            return setting
        return setting.with_(effect="static")

    def apply(self, setting: RgbSetting, save: bool = False) -> bool:
        if self.backend is None:
            return False
        return self.backend.apply(self.resolve(setting), save)

    def close(self) -> None:
        self.access.close()


def controllers(silent_only: bool = False, access: Access | None = None) -> list[RgbController]:
    """One controller per kind of lighting device present on this computer (keyboard first), sharing one root
    helper so that a password is asked at most once."""
    access = access or Access()
    found = [RgbController(access=access, silent_only=silent_only, kind=kind) for kind in KINDS]
    return [c for c in found if c.backend is not None]
