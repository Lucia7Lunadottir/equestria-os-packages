"""Платформа, на которой запущены «Настройки», и что на ней можно менять.

Зачем: на Steam Deck (SteamOS) корень системы — образ Valve, который
обновляется целиком. pacman -Syu, правка GRUB, sysctl/modprobe, замена
драйверов там ломают систему или конфликтуют с тем, что настроила Valve.
Такие страницы и кнопки на SteamOS не показываются совсем.

Как пользоваться:
    from platform_profile import Feature, current_platform
    if current_platform().allows(Feature.PACKAGES):
        ...  # показать кнопку «Установить»

Модуль целиком прячется через BaseModule.required_features.
Новая платформа = новый подкласс PlatformProfile + строчка в _PROFILES.

Проверить поведение SteamOS на обычной машине:
    EQUESTRIA_PLATFORM=steamos equestria-os-settings
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from functools import lru_cache


class Feature:
    """Виды изменений системы, которые платформа может запретить."""
    PACKAGES = "packages"                  # pacman/yay: установка, удаление, обновление, зеркала
    BOOTLOADER = "bootloader"              # GRUB, параметры ядра, среда восстановления
    KERNEL_TUNING = "kernel_tuning"        # /etc/sysctl.d, /etc/modprobe.d, перезагрузка драйверов, udev
    GPU_DRIVERS = "gpu_drivers"            # смена/настройка драйверов видеокарты
    DISPLAY_WATCHDOG = "display_watchdog"  # сторож дисплея, Direct Scanout + перезапуск KWin
    SNAPSHOTS = "snapshots"                # точки сохранения системы
    SWAP = "swap"                          # swap, zswap, THP
    DISKS = "disks"                        # разметка и форматирование дисков (SteamOS: разделы A/B Valve)


def _read_os_release(path: str = "/etc/os-release") -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep:
                    data[key] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return data


class PlatformProfile(ABC):
    """Что разрешено менять на этой системе."""
    id: str = ""

    @classmethod
    @abstractmethod
    def matches(cls, os_release: dict[str, str]) -> bool:
        """Подходит ли профиль к системе с таким /etc/os-release."""

    @abstractmethod
    def allows(self, feature: str) -> bool:
        """Можно ли показывать то, что делает изменение вида feature."""

    def allows_all(self, features) -> bool:
        return all(self.allows(f) for f in features)


class SteamOSProfile(PlatformProfile):
    """Steam Deck и другие устройства на SteamOS 3."""
    id = "steamos"

    _FORBIDDEN = frozenset({
        Feature.PACKAGES, Feature.BOOTLOADER, Feature.KERNEL_TUNING,
        Feature.GPU_DRIVERS, Feature.DISPLAY_WATCHDOG, Feature.SNAPSHOTS, Feature.SWAP,
        Feature.DISKS,
    })

    @classmethod
    def matches(cls, os_release):
        return os_release.get("ID") == "steamos" or "steamos" in os_release.get("ID_LIKE", "").split()

    def allows(self, feature):
        return feature not in self._FORBIDDEN


class GenericProfile(PlatformProfile):
    """Equestria OS и любой другой Arch: разрешено всё."""
    id = "generic"

    @classmethod
    def matches(cls, os_release):
        return True

    def allows(self, feature):
        return True


# Порядок важен: первый подошедший профиль выигрывает, GenericProfile — последний.
_PROFILES: tuple[type[PlatformProfile], ...] = (SteamOSProfile, GenericProfile)


@lru_cache(maxsize=1)
def current_platform() -> PlatformProfile:
    forced = os.environ.get("EQUESTRIA_PLATFORM", "").strip().lower()
    if forced:
        for cls in _PROFILES:
            if cls.id == forced:
                return cls()
    os_release = _read_os_release()
    for cls in _PROFILES:
        if cls.matches(os_release):
            return cls()
    return GenericProfile()
