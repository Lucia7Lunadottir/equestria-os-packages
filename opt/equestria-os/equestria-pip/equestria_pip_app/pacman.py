"""pip: pacman — что известно pacman о системе и как ставить/удалять пакеты."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from functools import cached_property
from pathlib import Path

from .naming import GROUP


class Pacman:
    """Чтение базы pacman (без root) и вызовы sudo/pkexec pacman для изменений."""
    LOCK = Path("/var/lib/pacman/db.lck")
    LOCK_WAIT_S = 600

    def __init__(self, runner=subprocess.run):
        self._run = runner

    def _out(self, *args: str) -> str:
        r = self._run(["pacman", *args], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
        return r.stdout if r.returncode == 0 else ""

    # --- база
    @cached_property
    def sync(self) -> dict[str, str]:
        """Пакеты репозиториев: имя → версия (pacman -Sl)."""
        out = {}
        for line in self._out("-Sl").splitlines():
            parts = line.split()
            if len(parts) >= 3:
                out.setdefault(parts[1], parts[2])
        return out

    @cached_property
    def installed(self) -> dict[str, str]:
        out = {}
        for line in self._out("-Q").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                out[parts[0]] = parts[1]
        return out

    def is_python_package(self, name: str) -> bool:
        """Пакет репозитория написан на Python (зависит от python)?"""
        if name.startswith("python-"):
            return True
        for line in self._out("-Si", name).splitlines():
            if line.startswith("Depends On"):
                deps = line.split(":", 1)[1].split()
                return any(d == "python" or d.startswith(("python>", "python=", "python<", "python-"))
                           for d in deps)
        return False

    def owner(self, path: str) -> str:
        """Пакет, которому принадлежит файл, или «»."""
        out = self._out("-Qqo", path).strip()
        return out.splitlines()[0] if out else ""

    def group(self, name: str = GROUP) -> list[str]:
        return [ln.split()[1] for ln in self._out("-Qg", name).splitlines() if len(ln.split()) >= 2]

    def explicit(self) -> set[str]:
        return set(self._out("-Qqe").split())

    def files(self, package: str) -> list[str]:
        return [ln.split(" ", 1)[1] for ln in self._out("-Ql", package).splitlines() if " " in ln]

    def forget(self) -> None:
        """Сбросить кэш после установки/удаления."""
        self.__dict__.pop("installed", None)

    # --- изменения
    @staticmethod
    def interactive() -> bool:
        """Есть терминал: sudo и вопросы pacman. Нет (уведомление, панель «Центра
        приложений») — пароль окном через pkexec, без вопросов."""
        return sys.stdin is not None and sys.stdin.isatty()

    def wait_unlocked(self) -> None:
        """Сразу после обновления pacman ещё держит базу (хуки) — подождать."""
        end = time.monotonic() + self.LOCK_WAIT_S
        while self.LOCK.exists() and time.monotonic() < end:
            time.sleep(2)

    def _sudo(self, *args: str) -> int:
        self.wait_unlocked()
        if os.geteuid() == 0:
            cmd = ["pacman", *args]
        elif self.interactive():
            cmd = ["sudo", "pacman", *args]
        else:
            cmd = ["pkexec", "pacman", *args, "--noconfirm"]
        return self._run(cmd).returncode

    def install_files(self, files: list[str], as_deps: list[str]) -> int:
        code = self._sudo("-U", *files)
        if code == 0 and as_deps:
            self._sudo("-D", "--asdeps", *as_deps)
        self.forget()
        return code

    def install_repo(self, packages: list[str]) -> int:
        code = self._sudo("-S", "--needed", *packages)
        self.forget()
        return code

    def remove(self, packages: list[str]) -> int:
        code = self._sudo("-Rs", *packages)
        self.forget()
        return code
