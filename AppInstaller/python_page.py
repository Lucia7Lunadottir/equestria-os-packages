"""Страница мастера «Пакет Python» — для файлов .whl (готовый пакет Python).

Сам .whl ставит equestria-pip: собирает из него настоящий пакет pacman (pypi-<имя>),
поэтому пакет учтён в системе и удаляется pacman. Здесь — только показать, что
будет сделано (`equestria-pip plan`, ничего не ставит), а если equestria-pip ещё
нет — поставить его одной кнопкой.
"""
from __future__ import annotations

import json
import shutil

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QPushButton, QTextEdit, QVBoxLayout, QWizardPage

from ui_common import colored, tr, ui_call

WHEEL_EXT = (".whl",)
PIP = "equestria-pip"


class PythonPackagePage(QWizardPage):
    def __init__(self, next_id: int):
        super().__init__()
        self._next_id = next_id
        ui_call(self.setTitle, tr("python_page.title"))
        ui_call(self.setSubTitle, tr("python_page.subtitle"))
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.info = ui_call(QLabel, "")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.info)
        self.btn_pip = ui_call(QPushButton, tr("python_page.install_support"))
        self.btn_pip.setObjectName("primary")
        self.btn_pip.clicked.connect(self.install_support)
        layout.addWidget(self.btn_pip, 0, Qt.AlignmentFlag.AlignLeft)
        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)
        layout.addWidget(self.log_output, 1)
        self._ready = False
        self._busy = False

    # --- состояние
    def log(self, text: str, role: str | None = None):
        self.log_output.append(colored(text, role) if role else text)

    def _set_ready(self, ready: bool) -> None:
        self._ready = ready
        self.completeChanged.emit()

    def isComplete(self):
        return self._ready and not self._busy

    def nextId(self):
        return self._next_id

    # --- шаги
    def initializePage(self):
        self.log_output.clear()
        self._set_ready(False)
        if shutil.which(PIP) is None:
            ui_call(self.info.setText, tr("python_page.no_support"))
            self.btn_pip.show()
            return
        self.btn_pip.hide()
        self.check_plan()

    def install_support(self):
        """Поставить equestria-pip из репозитория Equestria (пароль — окном)."""
        from install_wizard import run_logged_process
        self._busy = True
        self.btn_pip.setEnabled(False)
        self.completeChanged.emit()
        self.log(tr("python_page.installing_support"))
        run_logged_process(self, "pkexec", ["pacman", "-S", "--needed", "--noconfirm", PIP], self.log,
                           self._support_installed)

    def _support_installed(self, code, _status):
        self._busy = False
        self.btn_pip.setEnabled(True)
        if code == 0 and shutil.which(PIP):
            self.btn_pip.hide()
            self.log(tr("python_page.support_installed"), "green")
            self.check_plan()
        else:
            self.log(tr("python_page.support_failed"), "red")
            self.completeChanged.emit()

    def check_plan(self):
        """`equestria-pip plan <файл>`: что будет собрано и что придёт из репозиториев."""
        from install_wizard import run_logged_process
        self._busy = True
        self._plan_line = None
        ui_call(self.info.setText, tr("python_page.checking"))
        self.completeChanged.emit()

        def on_stdout(line: str):
            if line.startswith("{"):
                self._plan_line = line
            else:
                self.log(line)

        run_logged_process(self, PIP, ["plan", self.wizard().package_path], self.log,
                           self._plan_finished, stdout=on_stdout)

    def _plan_finished(self, _code, _status):
        self._busy = False
        try:
            plan = json.loads(self._plan_line or "")
        except ValueError:
            plan = {"error": str(tr("python_page.plan_failed"))}
        if "error" in plan:
            ui_call(self.info.setText, tr("python_page.cannot_install"))
            self.log(plan["error"], "red")
            self._set_ready(False)
            return
        ui_call(self.info.setText, self.describe(plan))
        self._set_ready(True)

    @staticmethod
    def describe(plan: dict) -> str:
        lines = []
        for r in plan.get("requested", []):
            if "package" in r:
                lines.append(str(tr("python_page.from_repo", r["name"], r["package"])))
            else:
                head = f"{r['name']} {r.get('version', '')}".strip()
                lines.append(head + (f" — {r['summary']}" if r.get("summary") else ""))
        build = plan.get("build", [])
        if build:
            lines.append("")
            lines.append(str(tr("python_page.will_build", len(build))))
            lines += [f"  • {b['package']} {b['version']}" for b in build]
        repos = plan.get("repos", [])
        if repos:
            lines.append("")
            lines.append(str(tr("python_page.from_repos", len(repos))))
            lines += [f"  • {p}" for p in repos]
        if not build and not repos:
            lines.append("")
            lines.append(str(tr("python_page.already_installed")))
        return "\n".join(lines)
