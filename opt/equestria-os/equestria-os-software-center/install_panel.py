"""
install_panel.py — in-app progress panel for pacman/flatpak/yay operations.

Replaces every Konsole popup in this app (install/remove, database refresh,
cache cleanup, system update...) with a themed panel that shows the same live
output, plus Cancel and, when something goes wrong, Retry/Repair.

Two things drove the design below:

1. Surviving the app being closed. The previous Konsole-based flows spawned a
   fully detached process on purpose (see the comment that used to sit on
   refresh_pacman_db in main.py) -- closing Software Center, or navigating
   away from it when it's embedded in equestria-os-settings, must not kill a
   database sync or install that's already running. QProcess does not give
   us that: Qt kills the child process when the QProcess object is destroyed.
   So the actual command runs as a plain subprocess.Popen with its output
   redirected to a temp file (never a pipe -- a pipe's reunplugged), and this
   dialog just polls that file with a QTimer. If the dialog/app goes away
   mid-run, the OS process keeps running and finishes on its own, exactly
   like the old detached Konsole did; we simply stop watching it.

2. Cancelling a pkexec-elevated pacman run is not a plain kill(). Once pkexec
   successfully execve()s into pacman as root, the pacman process is owned by
   uid 0, and a kill() sent by our own unprivileged process fails with EPERM
   no matter what (a kernel-level permission rule, not a pkexec quirk). The
   only way to actually stop it is to ask for another elevated action --
   'pkexec kill' -- the same authorization dialog the user already saw when
   the operation started.
"""

import os
import subprocess
import signal
import tempfile

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QProgressBar, QMessageBox, QLineEdit, QFrame,
)
try:
    import equestria_kit  # noqa: F401
except ImportError:  # запуск из исходников, пакет equestria-qt-kit не установлен
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "equestria-qt-kit"))
from equestria_kit import qt as kit_qt

# All code comments inside the script are written in English as requested

PACMAN_LOCK_PATH = "/var/lib/pacman/db.lck"
TEMP_LOG_DIR = os.path.join(tempfile.gettempdir(), "equestria-os-software-center")


def cleanup_old_logs(max_age_seconds=6 * 3600):
    """Best-effort sweep of leftover panel log files from past runs (see
    _start below) -- called once at app startup, same idea as
    utils.cleanup_screenshot_cache."""
    if not os.path.isdir(TEMP_LOG_DIR):
        return
    import time
    cutoff = time.time() - max_age_seconds
    for fname in os.listdir(TEMP_LOG_DIR):
        fpath = os.path.join(TEMP_LOG_DIR, fname)
        try:
            if os.path.getmtime(fpath) < cutoff:
                os.remove(fpath)
        except OSError:
            pass


class InstallProgressDialog(QDialog):
    """Runs one program+args as a detached subprocess and tails its output.

    elevated=True means the process itself runs as root via pkexec, which
    changes how Cancel has to work (see module docstring, point 2).
    uses_pacman_db=True enables the post-failure stale-lock check (point 2's
    sibling problem: an interrupted pacman leaves /var/lib/pacman/db.lck
    behind even after the process is gone).
    """

    install_done = pyqtSignal(bool)  # emits True on a clean (exit code 0) finish

    POLL_MS = 150
    CANCEL_KILL_TIMEOUT_MS = 6000
    CANCEL_STUCK_TIMEOUT_MS = 10000
    PLAIN_KILL_TIMEOUT_MS = 3000

    def __init__(self, parent, t, title: str, program: str, args: list,
                 elevated: bool, uses_pacman_db: bool = False, conflicts=None):
        super().__init__(parent)
        # Optional file_conflicts.FileConflictResolver: when set, a run that
        # stops on files already on disk offers to overwrite them (no terminal).
        self.conflicts = conflicts
        self._conflict_paths = []
        self.t = t
        self.program = program
        self.args = args
        self.elevated = elevated
        self.uses_pacman_db = uses_pacman_db

        self._proc = None
        self._log_path = None
        self._file_pos = 0
        self._pending = ""
        self._running = False
        self._success = False
        self._cancel_requested = False

        self.setObjectName("InstallProgressDialog")
        self.setWindowTitle(title)
        self.setMinimumSize(520, 360)
        self.setModal(False)
        self._load_stylesheet()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("InstallTitleLabel")
        layout.addWidget(self.lbl_title)

        self.lbl_status = QLabel(self.t("install.status_running"))
        self.lbl_status.setObjectName("InstallStatusLabel")
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        self.progress = QProgressBar()
        self.progress.setObjectName("InstallProgressBar")
        self.progress.setRange(0, 0)  # indeterminate: pacman/flatpak don't give a clean overall %
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("InstallLogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        layout.addWidget(self.log_view, 1)

        # Interactive input row: some tools (e.g. flatpak asking which remote to
        # use) wait for an answer on stdin. The process's stdin is a pipe, and
        # whatever is typed here is written to it followed by a newline.
        input_row = QHBoxLayout()
        self.input_field = QLineEdit()
        self.input_field.setObjectName("InstallInputField")
        self.input_field.setPlaceholderText(self.t("install.input_placeholder"))
        self.input_field.returnPressed.connect(self._send_input)
        self.btn_send = QPushButton(self.t("install.btn_send"))
        self.btn_send.setObjectName("DetailActionBtn")
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.clicked.connect(self._send_input)
        input_row.addWidget(self.input_field, 1)
        input_row.addWidget(self.btn_send)
        layout.addLayout(input_row)
        self._set_input_enabled(False)

        self._build_conflict_box(layout)

        buttons = QHBoxLayout()
        self.btn_repair = QPushButton(self.t("install.btn_repair"))
        self.btn_repair.setObjectName("CacheCleanBtn")
        self.btn_repair.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_repair.clicked.connect(self._do_repair)
        self.btn_repair.hide()

        self.btn_retry = QPushButton(self.t("install.btn_retry"))
        self.btn_retry.setObjectName("DetailActionBtn")
        self.btn_retry.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_retry.clicked.connect(self._do_retry)
        self.btn_retry.hide()

        self.btn_cancel = QPushButton(self.t("install.btn_cancel"))
        self.btn_cancel.setObjectName("DetailBackBtn")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self._confirm_cancel)

        self.btn_close = QPushButton(self.t("install.btn_close"))
        self.btn_close.setObjectName("DetailActionBtn")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setEnabled(False)
        self.btn_close.clicked.connect(self.accept)

        buttons.addWidget(self.btn_repair)
        buttons.addWidget(self.btn_retry)
        buttons.addStretch()
        buttons.addWidget(self.btn_cancel)
        buttons.addWidget(self.btn_close)
        layout.addLayout(buttons)

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll)

        self._start()

    def _load_stylesheet(self):
        base_path = os.path.dirname(os.path.abspath(__file__))
        qss_path = os.path.join(base_path, "style.qss")
        if not os.path.exists(qss_path):
            return
        with open(qss_path, "r", encoding="utf-8") as f:
            base = base_path.replace("\\", "/")
            kit_qt.style(self, f.read().replace("{{BASE_PATH}}", base))

    # -------------------------------------------------------------------
    # Running the command
    # -------------------------------------------------------------------

    def _start(self):
        self._file_pos = 0
        self._pending = ""
        self._cancel_requested = False
        os.makedirs(TEMP_LOG_DIR, exist_ok=True)
        fd, self._log_path = tempfile.mkstemp(dir=TEMP_LOG_DIR, suffix=".log")
        try:
            with os.fdopen(fd, "wb") as log_fh:
                # start_new_session detaches from our controlling terminal/process
                # group -- belt and suspenders alongside not using QProcess, so
                # this survives our own process exiting, not just this dialog.
                self._proc = subprocess.Popen(
                    [self.program] + self.args,
                    stdin=subprocess.PIPE,
                    stdout=log_fh, stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
        except OSError:
            self._running = False
            self._success = False
            self.lbl_status.setText(self.t("install.status_failed").replace("{0}", self.program))
            self.btn_close.setEnabled(True)
            self.install_done.emit(False)
            return

        self._running = True
        self._set_input_enabled(True)
        self.poll_timer.start(self.POLL_MS)

    # -------------------------------------------------------------------
    # Interactive input (answers to prompts such as "Which do you want to use [0-2]:")
    # -------------------------------------------------------------------

    def _set_input_enabled(self, enabled: bool):
        self.input_field.setEnabled(enabled)
        self.btn_send.setEnabled(enabled)
        if enabled:
            self.input_field.setFocus()

    def _send_input(self):
        if not self._running or self._proc is None or self._proc.stdin is None:
            return
        text = self.input_field.text()
        try:
            self._proc.stdin.write((text + "\n").encode("utf-8"))
            self._proc.stdin.flush()
        except (OSError, ValueError):
            # Process already closed its stdin / exited.
            return
        # Echo the answer into the log (the child's own output has no echo
        # because it isn't attached to a terminal).
        if self._pending:
            self.log_view.appendPlainText(self._pending + text)
            self._pending = ""
        else:
            self.log_view.appendPlainText("> " + text)
        self.input_field.clear()

    def _poll(self):
        try:
            with open(self._log_path, "rb") as f:
                f.seek(self._file_pos)
                chunk = f.read()
                self._file_pos = f.tell()
        except OSError:
            chunk = b""
        if chunk:
            self._feed(chunk.decode("utf-8", "replace"))

        ret = self._proc.poll()
        if ret is not None:
            self.poll_timer.stop()
            self._finalize(ret)

    def _feed(self, data: str):
        self._pending += data.replace("\r\n", "\n")
        while True:
            idx_n = self._pending.find("\n")
            idx_r = self._pending.find("\r")
            if idx_n == -1 and idx_r == -1:
                break
            if idx_r != -1 and (idx_n == -1 or idx_r < idx_n):
                line, self._pending = self._pending[:idx_r], self._pending[idx_r + 1:]
                self._show_live_line(line)
            else:
                line, self._pending = self._pending[:idx_n], self._pending[idx_n + 1:]
                self._commit_line(line)
        if self._pending:
            self._show_live_line(self._pending)

    def _commit_line(self, line: str):
        if line.strip():
            self.log_view.appendPlainText(line)
            self.lbl_status.setText(line.strip())

    def _show_live_line(self, line: str):
        # Progress-bar-style '\r' updates (download percentages, etc.) -- shown
        # as the current status only, not spammed into the scrollable log.
        if line.strip():
            self.lbl_status.setText(line.strip())

    # -------------------------------------------------------------------
    # Completion
    # -------------------------------------------------------------------

    def _finalize(self, exit_code):
        self._running = False
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self._set_input_enabled(False)
        try:
            if self._proc is not None and self._proc.stdin:
                self._proc.stdin.close()
        except OSError:
            pass
        self.btn_cancel.setEnabled(False)
        self.btn_close.setEnabled(True)

        if self._cancel_requested:
            self._success = False
            self.lbl_status.setText(self.t("install.status_cancelled"))
            self.lbl_status.setObjectName("InstallStatusWarn")
            self.btn_retry.show()
        elif exit_code == 0:
            self._success = True
            self.lbl_status.setText(self.t("install.status_success"))
            self.lbl_status.setObjectName("InstallStatusOk")
        else:
            self._success = False
            self.lbl_status.setText(self.t("install.status_failed").replace("{0}", str(exit_code)))
            self.lbl_status.setObjectName("InstallStatusError")
            self.btn_retry.show()
        self.lbl_status.style().unpolish(self.lbl_status)
        self.lbl_status.style().polish(self.lbl_status)

        if not self._success:
            self._check_recoverable()
            self._offer_overwrite()

        self.install_done.emit(self._success)

    # -------------------------------------------------------------------
    # Stale pacman lock recovery (only relevant after a cancel/failure)
    # -------------------------------------------------------------------

    def _pacman_process_running(self) -> bool:
        try:
            r = subprocess.run(["pgrep", "-x", "pacman"], capture_output=True, timeout=3)
            return r.returncode == 0
        except Exception:
            # Can't verify -- assume it might still be running rather than
            # risk deleting a lock that's actually protecting a live transaction.
            return True

    def _check_recoverable(self):
        if not self.uses_pacman_db:
            return
        if not os.path.exists(PACMAN_LOCK_PATH):
            return
        if self._pacman_process_running():
            return
        self.lbl_status.setText(self.lbl_status.text() + "  " + self.t("install.lock_stale"))
        self.btn_repair.show()

    def _do_repair(self):
        self.btn_repair.setEnabled(False)
        self.log_view.appendPlainText(self.t("install.repairing"))
        try:
            r = subprocess.run(["pkexec", "rm", "-f", PACMAN_LOCK_PATH], timeout=30)
            ok = r.returncode == 0 and not os.path.exists(PACMAN_LOCK_PATH)
        except Exception:
            ok = False

        if ok:
            self.log_view.appendPlainText(self.t("install.repair_done"))
            self.btn_repair.hide()
        else:
            self.log_view.appendPlainText(self.t("install.repair_failed"))
            self.btn_repair.setEnabled(True)

    # -------------------------------------------------------------------
    # File conflicts: "these files already exist on disk" -> let the user
    # choose to overwrite them right here instead of typing pacman commands.
    # -------------------------------------------------------------------

    def _build_conflict_box(self, layout):
        self.conflict_box = QFrame()
        self.conflict_box.setObjectName("InstallConflictBox")
        box = QVBoxLayout(self.conflict_box)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(8)

        self.lbl_conflict = QLabel(self.t("install.conflict_text"))
        self.lbl_conflict.setObjectName("InstallStatusWarn")
        self.lbl_conflict.setWordWrap(True)
        box.addWidget(self.lbl_conflict)

        self.conflict_list = QPlainTextEdit()
        self.conflict_list.setObjectName("InstallLogView")
        self.conflict_list.setReadOnly(True)
        self.conflict_list.setMaximumHeight(110)
        box.addWidget(self.conflict_list)

        row = QHBoxLayout()
        self.btn_overwrite_listed = QPushButton(self.t("install.btn_overwrite_listed"))
        self.btn_overwrite_listed.setObjectName("DetailActionBtn")
        self.btn_overwrite_listed.clicked.connect(self._overwrite_listed)
        self.btn_overwrite_all = QPushButton(self.t("install.btn_overwrite_all"))
        self.btn_overwrite_all.setObjectName("CacheCleanBtn")
        self.btn_overwrite_all.clicked.connect(self._confirm_overwrite_all)
        for b in (self.btn_overwrite_listed, self.btn_overwrite_all):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(b)
        row.addStretch()
        box.addLayout(row)

        self.conflict_box.hide()
        layout.addWidget(self.conflict_box)

    def _read_full_log(self) -> str:
        try:
            with open(self._log_path, "rb") as f:
                return f.read().decode("utf-8", "replace")
        except (OSError, TypeError):
            return self.log_view.toPlainText()

    def _offer_overwrite(self):
        if self.conflicts is None or self._cancel_requested:
            return
        self._conflict_paths = self.conflicts.find_conflicts(self._read_full_log())
        if not self._conflict_paths:
            return
        self.conflict_list.setPlainText("\n".join(self._conflict_paths))
        self.conflict_box.show()

    def _overwrite_listed(self):
        self._restart_with(self.conflicts.args_overwrite_listed(self.args, self._conflict_paths))

    def _confirm_overwrite_all(self):
        box = QMessageBox(self)
        box.setWindowTitle(self.t("install.overwrite_all_title"))
        box.setText(self.t("install.overwrite_all_text"))
        btn_yes = box.addButton(self.t("install.btn_overwrite_all"), QMessageBox.ButtonRole.DestructiveRole)
        btn_no = box.addButton(self.t("install.btn_cancel"), QMessageBox.ButtonRole.RejectRole)
        btn_yes.setObjectName("CacheCleanBtn")
        btn_no.setObjectName("DetailBackBtn")
        for b in (btn_yes, btn_no):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumSize(110, 36)
            b.style().unpolish(b)
            b.style().polish(b)
        box.exec()
        if box.clickedButton() is btn_yes:
            self._restart_with(self.conflicts.args_overwrite_all(self.args))

    def _restart_with(self, args):
        self.args = args
        self.conflict_box.hide()
        self._do_retry(self.t("install.retrying_overwrite"))

    def _do_retry(self, note=None):
        self.conflict_box.hide()
        self.btn_retry.hide()
        self.btn_repair.hide()
        self.btn_close.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.progress.setRange(0, 0)
        self.log_view.appendPlainText("")
        self.log_view.appendPlainText("--- " + (note or self.t("install.retrying")) + " ---")
        self.lbl_status.setObjectName("InstallStatusLabel")
        self.lbl_status.setText(self.t("install.status_running"))
        self.lbl_status.style().unpolish(self.lbl_status)
        self.lbl_status.style().polish(self.lbl_status)
        self._start()

    # -------------------------------------------------------------------
    # Cancel
    # -------------------------------------------------------------------

    def _confirm_cancel(self):
        if not self._running:
            return
        box = QMessageBox(self)
        box.setWindowTitle(self.t("install.cancel_confirm_title"))
        box.setText(self.t("install.cancel_confirm_text"))
        btn_yes = box.addButton(self.t("install.cancel_yes"), QMessageBox.ButtonRole.DestructiveRole)
        btn_no = box.addButton(self.t("install.cancel_no"), QMessageBox.ButtonRole.RejectRole)
        btn_yes.setObjectName("CacheCleanBtn")
        btn_no.setObjectName("DetailBackBtn")
        for b in (btn_yes, btn_no):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumSize(110, 36)
            b.style().unpolish(b)
            b.style().polish(b)
        box.exec()
        if box.clickedButton() is btn_yes:
            self._do_cancel()

    def _do_cancel(self):
        if not self._running or self._proc is None:
            return
        self._cancel_requested = True
        self.btn_cancel.setEnabled(False)
        self.lbl_status.setText(self.t("install.cancelling"))

        pid = self._proc.pid
        if self.elevated:
            # See module docstring, point 2: this process runs as root, so
            # stopping it needs its own pkexec call rather than a plain signal.
            subprocess.Popen(["pkexec", "kill", "-TERM", str(pid)])
            QTimer.singleShot(self.CANCEL_KILL_TIMEOUT_MS, lambda: self._escalate_cancel(pid))
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            QTimer.singleShot(self.PLAIN_KILL_TIMEOUT_MS, lambda: self._force_kill(pid))

        # If the elevated kill's own auth prompt gets dismissed/denied, don't
        # leave Cancel stuck disabled forever -- let the user try again.
        QTimer.singleShot(self.CANCEL_STUCK_TIMEOUT_MS, self._reset_cancel_if_still_running)

    def _escalate_cancel(self, pid):
        if self._running:
            subprocess.Popen(["pkexec", "kill", "-KILL", str(pid)])

    def _force_kill(self, pid):
        if self._running:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def _reset_cancel_if_still_running(self):
        if self._running:
            self._cancel_requested = False
            self.btn_cancel.setEnabled(True)
            self.lbl_status.setText(self.t("install.status_running"))

    # -------------------------------------------------------------------

    def reject(self):
        # Esc / the window's [X]: the underlying task survives regardless (see
        # module docstring, point 1), so just close the viewer -- no need to
        # confirm anything the way the Cancel button does.
        super().reject()
