"""pip: naming — имена и версии PyPI ⇄ pacman."""
from __future__ import annotations

import re

from packaging.utils import canonicalize_name

GROUP = "equestria-pypi"   # все пакеты, собранные из PyPI: pacman -Qg equestria-pypi
PREFIX = "pypi-"


def canon(name: str) -> str:
    """«Charset_Normalizer» → «charset-normalizer» (PEP 503)."""
    return canonicalize_name(name)


def package_name(pypi_name: str) -> str:
    """Имя нашего пакета pacman для проекта PyPI: «pypi-<имя>»."""
    return PREFIX + canon(pypi_name)


def pypi_name_of(package: str) -> str:
    return package[len(PREFIX):] if package.startswith(PREFIX) else package


def arch_candidates(pypi_name: str) -> list[str]:
    """Как проект обычно называется в репозиториях Arch: python-<имя>,
    без приставки «py» (PyYAML → python-yaml), без «python-» (python-dateutil)."""
    c = canon(pypi_name)
    out = [f"python-{c}"]
    if c.startswith("python-"):
        out.append(c)
    if c.startswith("py") and len(c) > 3:
        out.append(f"python-{c[2:].lstrip('-')}")
    out.append(c)   # программы: httpie, yt-dlp — только если пакет Arch на Python (проверяет Resolver)
    return list(dict.fromkeys(out))


def pkgver(version: str) -> str:
    """Версия PEP 440 → допустимая в pacman (без «-» и «:»)."""
    return re.sub(r"[^A-Za-z0-9._+]", "_", version)


def upstream_version(arch_version: str) -> str:
    """«1:2.34.2-3» → «2.34.2» (без эпохи и pkgrel)."""
    v = arch_version.split(":", 1)[-1]
    return v.rsplit("-", 1)[0] if "-" in v else v
