"""
file_conflicts.py — Equestria OS Software Center
Lets the user resolve pacman's "exists in filesystem" conflicts from the
install panel instead of typing `pacman --overwrite ...` by hand.

How a conflict is recognised, without depending on the UI language:
  pacman prints one line per filesystem conflict in the fixed shape
  "<package>: <absolute path> <translated text>". The translated tail is not
  parsed at all — the path is taken as the longest space-separated prefix
  that really exists on disk (paths may contain spaces, e.g. "MLP Cutiemarks").
  Paths that belong to an installed package are dropped: --overwrite cannot
  replace those anyway, so offering them would only mislead the user.

Design (SOLID):
  - FileConflictResolver is the abstract contract InstallProgressDialog
    depends on (DIP); the panel knows nothing about pacman's output format.
  - PacmanFileConflicts is the pacman implementation (SRP: find conflicts,
    build the retry arguments).
"""

import os
import subprocess
from abc import ABC, abstractmethod


class FileConflictResolver(ABC):
    @abstractmethod
    def find_conflicts(self, log_text: str) -> list:
        """Paths the failed run stopped on and that may be overwritten."""

    @abstractmethod
    def args_overwrite_listed(self, args: list, paths: list) -> list:
        """The same command, allowed to replace exactly these paths."""

    @abstractmethod
    def args_overwrite_all(self, args: list) -> list:
        """The same command, allowed to replace any unowned file."""


class PacmanFileConflicts(FileConflictResolver):
    def __init__(self, package: str):
        self.package = package

    # -- recognising -------------------------------------------------------

    def find_conflicts(self, log_text: str) -> list:
        prefix = self.package + ": /"
        found = []
        for line in log_text.splitlines():
            line = line.strip()
            if not line.startswith(prefix):
                continue
            path = self._existing_path(line[len(self.package) + 2:])
            if path and path not in found:
                found.append(path)
        return [p for p in found if not self._owned_by_package(p)]

    @staticmethod
    def _existing_path(text: str):
        words = text.split(" ")
        for n in range(len(words), 0, -1):
            candidate = " ".join(words[:n])
            if os.path.lexists(candidate):
                return candidate
        return None

    @staticmethod
    def _owned_by_package(path: str) -> bool:
        try:
            r = subprocess.run(["pacman", "-Qqo", path],
                               capture_output=True, timeout=10)
            return r.returncode == 0
        except Exception:
            # Can't tell — treat as owned, so it is never offered for overwrite.
            return True

    # -- retry arguments ---------------------------------------------------

    def args_overwrite_listed(self, args: list, paths: list) -> list:
        extra = []
        for p in paths:
            # One flag per path: pacman splits a single value on commas, and the
            # value is a glob, so glob characters in the name are escaped.
            extra += ["--overwrite", self._escape_glob(p)]
        return self._insert(args, extra)

    def args_overwrite_all(self, args: list) -> list:
        return self._insert(args, ["--overwrite", "*"])

    @staticmethod
    def _escape_glob(path: str) -> str:
        return "".join("\\" + c if c in "*?[]\\" else c for c in path)

    def _insert(self, args: list, extra: list) -> list:
        # Options go right before the package name (the last argument).
        clean = self._without_overwrite(args)
        return clean[:-1] + extra + clean[-1:]

    @staticmethod
    def _without_overwrite(args: list) -> list:
        out, skip = [], False
        for a in args:
            if skip:
                skip = False
                continue
            if a == "--overwrite":
                skip = True
                continue
            out.append(a)
        return out
