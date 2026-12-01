"""
install_policy.py — Equestria OS Software Center
Which pacman arguments a repository package is installed with, and for which
packages the install panel offers to resolve file conflicts.

Nothing is overwritten automatically: when pacman stops with "exists in
filesystem", the panel shows the files and the user chooses (see
file_conflicts.py and InstallProgressDialog).
"""

from file_conflicts import PacmanFileConflicts


class PacmanInstallPolicy:
    """Builds the pacman argument list for installing one repo package."""

    # Packages whose install panel offers "overwrite these files / everything".
    OVERWRITE_CHOICE_PACKAGES = frozenset({
        "equestria-os-character-theme",
    })

    def install_args(self, name: str, sync_db: bool) -> list:
        # Одиночное обновление — `-S <пакет>`, БЕЗ -u: «-Syu» обновлял всю систему.
        return ["pacman", "-Sy" if sync_db else "-S", "--noconfirm", name]

    def conflict_resolver(self, name: str):
        """PacmanFileConflicts for packages that get the choice, else None."""
        if name in self.OVERWRITE_CHOICE_PACKAGES:
            return PacmanFileConflicts(name)
        return None
