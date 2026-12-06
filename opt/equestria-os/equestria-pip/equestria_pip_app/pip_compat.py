"""pip: pip_compat — обычная команда `pip` без ошибки externally-managed-environment.

Пакет кладёт обёртки pip / pip3 в /usr/lib/equestria-pip/bin и ставит эту папку в
начало PATH (environment.d — вся сессия, profile.d — консоль). Обёртка зовёт
`equestria-pip pip-compat <имя> <аргументы pip>`, а здесь решается:
  • pip install / uninstall вне виртуального окружения → equestria-pip (пакеты pacman);
  • всё остальное (list, show, freeze…), любой pip внутри venv/conda и случаи, где
    человек явно хочет свой каталог (--target, --prefix, --root, -e, …) → настоящий pip.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

REAL_DIR = "/usr/bin"

# параметры pip install со значением: (передать в pip при подборе пакетов, нужен ли он и для pip wheel)
VALUE_OPTS = {
    "-r": "pass", "--requirement": "pass", "-c": "pass", "--constraint": "pass",
    "-i": "index", "--index-url": "index", "--extra-index-url": "index", "-f": "index", "--find-links": "index",
    "--trusted-host": "index", "--proxy": "index", "--cert": "index", "--client-cert": "index",
    "--timeout": "index", "--retries": "index", "--keyring-provider": "index",
    "--no-binary": "pass", "--only-binary": "pass",
    # не меняют, что ставить, — отбрасываем
    "--upgrade-strategy": "drop", "--progress-bar": "drop", "--root-user-action": "drop", "--log": "drop",
    "--cache-dir": "drop", "--exists-action": "drop", "--src": "drop",
}
FLAG_PASS = {"--pre", "--no-index", "--prefer-binary"}
FLAG_INDEX = {"--no-index", "--isolated"}
FLAG_DROP = {"-U", "--upgrade", "--user", "-q", "--quiet", "-v", "--verbose", "--no-cache-dir",
             "--disable-pip-version-check", "--no-input", "--force-reinstall", "-I", "--ignore-installed",
             "--no-warn-script-location", "--no-warn-conflicts", "--no-color", "-y", "--yes",
             "--require-virtualenv", "--no-build-isolation", "--use-pep517", "--compile", "--no-compile"}
# человек явно хочет «не в систему» или то, что пакетом pacman не сделать — настоящий pip
REAL_PIP = {"-t", "--target", "--prefix", "--root", "-e", "--editable", "--dry-run", "--report",
            "--break-system-packages", "--python", "-h", "--help", "-d", "--dest"}


@dataclass
class PipCall:
    command: str = ""                               # install / uninstall / …
    specs: list = field(default_factory=list)      # проекты и пути (., ./x.whl)
    pip_args: list = field(default_factory=list)   # в pip при подборе (-r файл, -i адрес, --pre…)
    index_args: list = field(default_factory=list)  # и в pip wheel при сборке (-i, --extra-index-url…)
    upgrade: bool = False
    use_real: bool = False                          # отдать настоящему pip


def in_virtualenv(env=os.environ) -> bool:
    return bool(env.get("VIRTUAL_ENV") or env.get("CONDA_PREFIX") or env.get("EQUESTRIA_PIP_REAL"))


def parse(args: list[str]) -> PipCall:
    call = PipCall()
    i = 0
    # общие параметры до команды (pip -q install …)
    while i < len(args) and args[i].startswith("-"):
        if args[i] in REAL_PIP or args[i] in ("-V", "--version"):
            call.use_real = True
            return call
        i += 1
    if i >= len(args):
        call.use_real = True
        return call
    call.command = args[i]
    if call.command not in ("install", "uninstall"):
        call.use_real = True
        return call
    rest = args[i + 1:]
    j = 0
    while j < len(rest):
        a = rest[j]
        name, eq, value = a.partition("=") if a.startswith("--") else (a, "", "")
        if name in REAL_PIP:
            call.use_real = True
            return call
        if name in VALUE_OPTS:
            if not eq:
                j += 1
                value = rest[j] if j < len(rest) else ""
            kind = VALUE_OPTS[name]
            if kind in ("pass", "index"):
                call.pip_args += [name, value]
            if kind == "index":
                call.index_args += [name, value]
        elif a in ("-U", "--upgrade"):
            call.upgrade = True
        elif a in FLAG_PASS or a in FLAG_INDEX:
            call.pip_args.append(a)
            if a in FLAG_INDEX:
                call.index_args.append(a)
        elif a in FLAG_DROP:
            pass
        elif a.startswith("-"):
            call.use_real = True   # незнакомый параметр — не угадываем, пусть решает pip
            return call
        else:
            call.specs.append(a)
        j += 1
    if not call.specs and not any(x in ("-r", "--requirement") for x in call.pip_args):
        call.use_real = True       # «pip install» без пакетов — пусть pip покажет подсказку
    return call


def real_pip(name: str) -> str:
    """Настоящий pip рядом: pip3.14 → /usr/bin/pip3.14, иначе /usr/bin/pip."""
    path = os.path.join(REAL_DIR, os.path.basename(name) or "pip")
    return path if os.path.exists(path) else os.path.join(REAL_DIR, "pip")
