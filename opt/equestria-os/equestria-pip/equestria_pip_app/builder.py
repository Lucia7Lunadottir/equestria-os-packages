"""pip: builder — проект PyPI → настоящий пакет pacman (pypi-<имя>).

1. `pip wheel --no-deps` скачивает готовый wheel (или собирает его из исходников
   во временном окружении — система не затрагивается);
2. рядом пишется PKGBUILD: файлы ставит `python -m installer` (как у пакетов Arch);
3. `makepkg` собирает пакет. Ставит его pacman — значит, он учтён, удаляется
   `pacman -R`, а конфликт файлов с официальным пакетом pacman не пропустит.
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

from .naming import GROUP, package_name, pkgver
from .resolver import Dist, Plan


class BuildError(Exception):
    def __init__(self, key: str, *args):
        super().__init__(key)
        self.key, self.args_ = key, args


def cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "equestria-pip"


class PackageBuilder:
    def __init__(self, python: str = sys.executable, root: Path | None = None, run=subprocess.run):
        self.python = python
        self.root = root or cache_dir()
        self._run = run
        self.index_args: list = []   # -i / --extra-index-url … из обычной команды pip

    def build(self, d: Dist, plan: Plan, pkgrel: int = 1) -> Path:
        work = self.root / f"{package_name(d.name)}-{pkgver(d.version)}-{pkgrel}"
        work.mkdir(parents=True, exist_ok=True)
        wheel = self._wheel(d, work)
        (work / "PKGBUILD").write_text(self.pkgbuild(d, plan, wheel, pkgrel), encoding="utf-8")
        r = self._run(["makepkg", "-f", "--nodeps", "--noconfirm", "--noprogressbar"], cwd=work,
                      capture_output=True, text=True)
        built = sorted(work.glob(f"{package_name(d.name)}-*.pkg.tar.*"))
        if r.returncode != 0 or not built:
            raise BuildError("builder.makepkg_failed", d.name, (r.stderr or r.stdout).strip()[-2000:])
        return built[-1]

    def _wheel(self, d: Dist, work: Path) -> Path:
        for old in work.glob("*.whl"):
            old.unlink()
        local = self.local_source(d)
        if local is not None and local.suffix == ".whl":   # скачанный .whl (AppInstaller) — его и берём
            target = work / local.name
            shutil.copyfile(local, target)
            return target
        # папка проекта («pip install .») или архив исходников — собрать из него; иначе — с PyPI
        source = str(local) if local is not None else f"{d.name}=={d.version}"
        r = self._run([self.python, "-m", "pip", "wheel", "--no-deps", "--quiet", "-w", str(work),
                       *self.index_args, source], capture_output=True, text=True)
        wheels = sorted(work.glob("*.whl"))
        if r.returncode != 0 or not wheels:
            raise BuildError("builder.wheel_failed", d.name, (r.stderr or r.stdout).strip()[-2000:])
        return wheels[0]

    @staticmethod
    def local_source(d: Dist) -> Path | None:
        """Локальный источник из отчёта pip (file://): .whl, архив или папка проекта."""
        if not d.url.startswith("file://"):
            return None
        p = Path(unquote(urlparse(d.url).path))
        return p if p.exists() else None

    @staticmethod
    def arch_of(wheel: Path) -> str:
        """«…-py3-none-any.whl» → any; платформенный wheel → x86_64."""
        return "any" if wheel.name.endswith("-none-any.whl") else "x86_64"

    def pkgbuild(self, d: Dist, plan: Plan, wheel: Path, pkgrel: int) -> str:
        q = shlex.quote
        name = package_name(d.name)
        summary = re.sub(r"\s+", " ", d.summary)[:200] or d.name
        deps = ["python"] + plan.depends_of(d)
        sha = hashlib.sha256(wheel.read_bytes()).hexdigest()
        lic = d.license if re.fullmatch(r"[A-Za-z0-9.+\-() ]+", d.license or "") else "LicenseRef-PyPI"
        lines = [
            "# Создано equestria-pip из PyPI — не редактировать вручную",
            f"pkgname={name}",
            f"pkgver={pkgver(d.version)}",
            f"pkgrel={pkgrel}",
            f"pkgdesc={q(summary + ' (PyPI)')}",
            f"arch=({self.arch_of(wheel)})",
            f"url={q(d.home or 'https://pypi.org/project/' + d.name + '/')}",
            f"license=({q(lic)})",
            "depends=(" + " ".join(q(x) for x in deps) + ")",
            f"provides=({q(f'python-{name[5:]}={pkgver(d.version)}')})",
            f"conflicts=({q('python-' + name[5:])})",
            f"groups=({GROUP})",
            "options=(!strip !debug)",
            f"source=({q(wheel.name)})",
            f"sha256sums=({sha})",
            "",
            "package() {",
            '    python -m installer --destdir="$pkgdir" "$srcdir"/' + q(wheel.name),
            "}",
            "",
        ]
        return "\n".join(lines)
