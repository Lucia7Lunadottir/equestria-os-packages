"""pip: resolver — что нужно поставить и откуда брать каждый пакет.

Дерево зависимостей вычисляет сам pip (`pip install --dry-run --report`):
ничего не устанавливается, мы получаем точный список проектов и версий.
Дальше по каждому проекту решаем:
  • уже стоит пакетом pacman с подходящей версией → просто зависимость;
  • есть официальный пакет Arch с подходящей версией → зависимость (pacman поставит сам);
  • официальный уже стоит, но версия не подходит → ошибка (иначе конфликт с системой);
  • иначе → собрать свой пакет pypi-<имя>.
"""
from __future__ import annotations

import json
import subprocess
import sys
import sysconfig
import tempfile
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

from .naming import arch_candidates, canon, package_name, upstream_version
from .pacman import Pacman


class ResolveError(Exception):
    """Сообщение для пользователя: (ключ перевода, аргументы)."""

    def __init__(self, key: str, *args):
        super().__init__(key)
        self.key, self.args_ = key, args


@dataclass
class Dist:
    """Проект PyPI из отчёта pip."""
    name: str
    version: str
    url: str = ""
    summary: str = ""
    home: str = ""
    license: str = ""
    requires: list = field(default_factory=list)
    extras: list = field(default_factory=list)
    requested: bool = False


@dataclass
class Plan:
    build: list = field(default_factory=list)      # [Dist] — собрать pypi-<имя>
    system: dict = field(default_factory=dict)     # canon(имя) → пакет pacman, который его даёт
    requested: list = field(default_factory=list)  # canon(имя) проектов, которые просили

    def depends_of(self, d: Dist) -> list[str]:
        """Зависимости пакета pacman для проекта d."""
        out = []
        for name in d.requires:
            pkg = self.system.get(name) or (package_name(name) if any(canon(b.name) == name for b in self.build) else "")
            if pkg and pkg not in out:
                out.append(pkg)
        return out


class Resolver:
    def __init__(self, pacman: Pacman, python: str = sys.executable):
        self.pacman = pacman
        self.python = python

    # --- отчёт pip
    def report(self, specs: list[str], upgrade: bool = False, pip_args: tuple = ()) -> list[Dist]:
        with tempfile.TemporaryDirectory(prefix="equestria-pip-") as tmp:
            rep = Path(tmp) / "report.json"
            cmd = [self.python, "-m", "pip", "install", "--dry-run", "--ignore-installed", "--quiet",
                   "--break-system-packages",   # только --dry-run: в систему pip ничего не пишет
                   "--report", str(rep), *pip_args, *specs]
            if upgrade:
                cmd.insert(4, "--upgrade")
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0 or not rep.exists():
                raise ResolveError("resolver.pip_failed", (r.stderr or r.stdout).strip()[-2000:])
            data = json.loads(rep.read_text(encoding="utf-8"))
        out = []
        for item in data.get("install", []):
            m = item.get("metadata", {})
            urls = m.get("project_url") or []
            home = m.get("home_page") or next((u.split(",", 1)[1].strip() for u in urls if "," in u), "")
            out.append(Dist(name=m.get("name", ""), version=m.get("version", ""),
                            url=item.get("download_info", {}).get("url", ""),
                            summary=(m.get("summary") or "").strip(), home=home or "",
                            license=m.get("license_expression") or "",
                            requires=list(m.get("requires_dist") or []),
                            extras=list(item.get("requested_extras") or []),
                            requested=bool(item.get("requested"))))
        return out

    # --- требования к версиям от всех, кто зависит
    @staticmethod
    def constraints(dists: list[Dist], specs: list[str]) -> tuple[dict, dict]:
        """(canon → SpecifierSet, canon(родителя) → [canon зависимостей])."""
        need: dict[str, SpecifierSet] = {}
        edges: dict[str, list[str]] = {}
        for s in specs:
            try:
                r = Requirement(s)
            except InvalidRequirement:
                continue
            need[canon(r.name)] = need.get(canon(r.name), SpecifierSet()) & r.specifier
        for d in dists:
            deps = []
            for raw in d.requires:
                try:
                    r = Requirement(raw)
                except InvalidRequirement:
                    continue
                envs = [{"extra": e} for e in d.extras] or [{"extra": ""}]
                if r.marker is not None and not any(r.marker.evaluate(e) for e in envs):
                    continue
                n = canon(r.name)
                need[n] = need.get(n, SpecifierSet()) & r.specifier
                deps.append(n)
            edges[canon(d.name)] = deps
        return need, edges

    @staticmethod
    def _fits(version: str, spec: SpecifierSet) -> bool:
        try:
            return spec.contains(Version(version), prereleases=True)
        except InvalidVersion:
            return False

    def system_dists(self) -> dict[str, tuple[str, str]]:
        """Проекты в системном site-packages: canon → (версия, путь к .dist-info)."""
        paths = list(dict.fromkeys([sysconfig.get_path("purelib"), sysconfig.get_path("platlib")]))
        out = {}
        for dist in metadata.distributions(path=paths):
            name = dist.metadata.get("Name") or ""
            p = getattr(dist, "_path", None)
            if name and p is not None:
                out.setdefault(canon(name), (dist.version, str(p)))
        return out

    # --- план
    def plan(self, specs: list[str], upgrade: bool = False, rebuild: set | None = None,
             pip_args: tuple = ()) -> Plan:
        """pip_args — параметры pip из обычной команды (-r файл, -i адрес, --pre …)."""
        dists = self.report(specs, upgrade, tuple(pip_args))
        need, edges = self.constraints(dists, specs)
        installed = self.system_dists()
        plan = Plan(requested=[canon(d.name) for d in dists if d.requested])
        for d in dists:
            n = canon(d.name)
            d.requires = edges.get(n, [])
            spec = need.get(n, SpecifierSet())
            own = package_name(n)
            if rebuild and n in rebuild:
                plan.build.append(d)
                continue
            if n in installed:
                ver, path = installed[n]
                owner = self.pacman.owner(path)
                if owner and self._fits(ver, spec) and not (owner == own and ver != d.version and n in plan.requested):
                    plan.system[n] = owner
                    continue
                if owner and owner != own:
                    raise ResolveError("resolver.system_conflict", d.name, str(spec) or d.version, owner, ver)
            repo = next((c for c in arch_candidates(n)
                         if c in self.pacman.sync and self._fits(upstream_version(self.pacman.sync[c]), spec)
                         and self.pacman.is_python_package(c)), "")
            if repo:   # официальный пакет Arch лучше своей сборки
                plan.system[n] = repo
                continue
            plan.build.append(d)
        return plan
