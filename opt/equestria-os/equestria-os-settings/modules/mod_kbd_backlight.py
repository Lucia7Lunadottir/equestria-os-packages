"""Keyboard Backlight module.

Independent things, each in its own card:

  1. Brightness      — a slider over the real LED levels (sysfs *kbd_backlight).
  2. Colour & effects — colour, animation and speed (shared card, see lighting_ui.py); the password is asked
                        once (root helper through pkexec) and the permission ends when the page is closed.
  3. Password & theme — optional "no password" access (udev rule) and following the character theme.
  4. Keep after sleep — switch for the pg-kbd-backlight-keeper user service that
                        brings the light back after suspend.
  5. ASUS daemon      — asusd also drives the keyboard LEDs on ASUS laptops and
                        can switch them off on resume. The card shows its state
                        and lets the user mask/unmask it (asks for a password
                        through polkit).

Brightness is written through systemd-logind (Session.SetBrightness), so no
root rights are needed for the slider. The mouse has its own page (mod_mouse_backlight.py).
"""

import glob
import os
import subprocess
import sys
import threading

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # соседние kbd_rgb_backends, lighting_ui
from base_module import BaseModule  # noqa: E402
from kbd_rgb_backends import RgbController  # noqa: E402
from lighting_ui import (BTN_ACTION, KEYBOARD_TEXTS, AsyncRunner, ColorEffectsCard, PasswordThemeCard,  # noqa: E402
                         ThemeSyncService, new_card, section, setting_as_shown)
from equestria_kit import qt as kit_qt  # noqa: E402

_LEDS_DIR = "/sys/class/leds"
_BTN_ACTION = BTN_ACTION


# ── Domain objects (no Qt) ────────────────────────────────────────────────────

# ── Domain objects (no Qt) ────────────────────────────────────────────────────

class KbdBacklightDevice:
    """One keyboard-backlight LED from /sys/class/leds."""

    def __init__(self, name: str):
        self.name = name
        self._dir = os.path.join(_LEDS_DIR, name)

    @classmethod
    def find(cls) -> "KbdBacklightDevice | None":
        for path in sorted(glob.glob(os.path.join(_LEDS_DIR, "*kbd_backlight*"))):
            if os.access(os.path.join(path, "brightness"), os.R_OK):
                return cls(os.path.basename(path))
        return None

    def _read_int(self, attr: str, default: int = 0) -> int:
        try:
            with open(os.path.join(self._dir, attr)) as f:
                return int(f.read().strip())
        except (OSError, ValueError):
            return default

    @property
    def max_level(self) -> int:
        return max(1, self._read_int("max_brightness", 1))

    def level(self) -> int:
        return self._read_int("brightness")

    def set_level(self, value: int) -> bool:
        """Write via logind so the unprivileged user can do it."""
        try:
            r = subprocess.run(
                ["busctl", "--system", "call", "org.freedesktop.login1",
                 "/org/freedesktop/login1/session/auto",
                 "org.freedesktop.login1.Session", "SetBrightness",
                 "ssu", "leds", self.name, str(int(value))],
                capture_output=True, timeout=5)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


def _run(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


class SleepKeeperService:
    """pg-kbd-backlight-keeper user service.

    It is enabled for everyone by the package. "Off" is a per-user mask, which
    overrides the global enablement without touching system files.
    """

    UNIT = "pg-kbd-backlight-keeper.service"

    def is_installed(self) -> bool:
        return os.path.exists("/usr/lib/systemd/user/" + self.UNIT)

    def is_enabled(self) -> bool:
        r = _run(["systemctl", "--user", "is-enabled", self.UNIT], 10)
        return r is not None and r.stdout.strip() != "masked" and self.is_installed()

    def set_enabled(self, enabled: bool) -> bool:
        if enabled:
            steps = [["systemctl", "--user", "unmask", self.UNIT],
                     ["systemctl", "--user", "start", self.UNIT]]
        else:
            steps = [["systemctl", "--user", "mask", "--now", self.UNIT]]
        results = [_run(s, 15) for s in steps]
        return all(r is not None and r.returncode == 0 for r in results)


class AsusDaemon:
    """asusd — ASUS laptop daemon that also manages the keyboard LEDs."""

    UNIT = "asusd.service"

    def is_installed(self) -> bool:
        return os.path.exists("/usr/lib/systemd/system/" + self.UNIT) or self.is_masked()

    def is_masked(self) -> bool:
        return os.path.realpath("/etc/systemd/system/" + self.UNIT) == "/dev/null"

    def is_running(self) -> bool:
        r = _run(["systemctl", "is-active", self.UNIT], 10)
        return r is not None and r.stdout.strip() == "active"

    def set_masked(self, masked: bool) -> bool:
        if masked:
            cmd = ["pkexec", "systemctl", "mask", "--now", self.UNIT]
        else:
            cmd = ["pkexec", "systemctl", "unmask", self.UNIT]
        r = _run(cmd, 120)
        return r is not None and r.returncode == 0


# ── Module ────────────────────────────────────────────────────────────────────

class KbdBacklightModule(BaseModule):
    module_id = "mod_kbd_backlight"
    display_name_key = "module.kbd_backlight.name"
    description_key = "module.kbd_backlight.desc"
    category = "system"
    icon = "⌨"
    sort_order = 18
    required_binary = ""
    package_name = ""

    def __init__(self, t_func, base_path: str):
        super().__init__(t_func, base_path)
        self._device = KbdBacklightDevice.find()
        self._keeper = SleepKeeperService()
        self._asusd = AsusDaemon()
        self._theme_sync = ThemeSyncService()
        self._rgb = RgbController(kind="keyboard")
        self._run_async = AsyncRunner()

    # ── Build ─────────────────────────────────────────────────────────────────

    def build_widget(self) -> QWidget:
        outer = QWidget()
        outer.setObjectName("ContentPage")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(outer)
        scroll.setObjectName("ContentPage")

        layout = QVBoxLayout(outer)
        layout.setContentsMargins(40, 30, 40, 30)
        layout.setSpacing(20)

        self._title_lbl = QLabel(self.t(self.display_name_key))
        self._title_lbl.setObjectName("ModTitle")
        layout.addWidget(self._title_lbl)

        self._desc_lbl = QLabel(self.t(self.description_key))
        self._desc_lbl.setObjectName("ModDesc")
        self._desc_lbl.setWordWrap(True)
        layout.addWidget(self._desc_lbl)

        self._none_lbl = QLabel(self.t("kbd_backlight.none_found"))
        self._none_lbl.setObjectName("FieldHint")
        self._none_lbl.setWordWrap(True)
        layout.addWidget(self._none_lbl)

        self._level_card = self._build_level_card()
        layout.addWidget(self._level_card)
        self._color_card = ColorEffectsCard(self.t, self._rgb, KEYBOARD_TEXTS, self._run_async)
        layout.addWidget(self._color_card)
        self._access_card = PasswordThemeCard(self.t, self._rgb, self._color_card, self._theme_sync,
                                              KEYBOARD_TEXTS, self._run_async)
        layout.addWidget(self._access_card)
        self._keeper_card = self._build_keeper_card()
        layout.addWidget(self._keeper_card)
        self._asusd_card = self._build_asusd_card()
        layout.addWidget(self._asusd_card)
        layout.addStretch()

        wrapper = QWidget()
        wrapper.setObjectName("ContentPage")
        wl = QVBoxLayout(wrapper)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.addWidget(scroll)
        return wrapper

    @staticmethod
    def _new_card() -> tuple[QFrame, QVBoxLayout]:
        return new_card()

    def _section(self, layout: QVBoxLayout, title_key: str, hint_key: str):
        return section(self.t, layout, title_key, hint_key)

    # -- Card 1: brightness --

    def _build_level_card(self) -> QFrame:
        card, layout = self._new_card()
        self._level_title, self._level_hint = self._section(
            layout, "kbd_backlight.level_title", "kbd_backlight.level_hint")

        row = QHBoxLayout()
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self._slider.setPageStep(1)
        row.addWidget(self._slider, stretch=1)
        self._level_lbl = QLabel("")
        self._level_lbl.setObjectName("FieldLabel")
        self._level_lbl.setMinimumWidth(110)
        row.addWidget(self._level_lbl)
        layout.addLayout(row)

        self._debounce = QTimer(self._slider)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._apply_level)
        self._slider.valueChanged.connect(self._on_slider_changed)
        return card

    def _level_text(self, value: int) -> str:
        device = self._device
        maximum = device.max_level if device else 1
        if maximum == 3:
            keys = ["off", "low", "medium", "high"]
            return self.t("kbd_backlight.level_" + keys[value])
        if value == 0:
            return self.t("kbd_backlight.level_off")
        return f"{value} / {maximum}"

    def _on_slider_changed(self, value: int):
        self._level_lbl.setText(self._level_text(value))
        self._debounce.start()

    def _apply_level(self):
        if self._device is None:
            return
        value = self._slider.value()
        threading.Thread(target=self._device.set_level, args=(value,), daemon=True).start()


    # -- Card 2: keep after sleep --

    def _build_keeper_card(self) -> QFrame:
        card, layout = self._new_card()
        self._keeper_title, self._keeper_hint = self._section(
            layout, "kbd_backlight.keeper_title", "kbd_backlight.keeper_hint")
        self._keeper_cb = QCheckBox(self.t("kbd_backlight.keeper_toggle"))
        self._keeper_cb.toggled.connect(self._on_keeper_toggled)
        layout.addWidget(self._keeper_cb)
        return card

    def _on_keeper_toggled(self, checked: bool):
        self._keeper_cb.setEnabled(False)
        self._run_async(lambda: self._keeper.set_enabled(checked),
                        self._after_keeper_change)

    def _after_keeper_change(self, ok: bool):
        if not ok:
            QMessageBox.warning(self.get_widget(), self.t(self.display_name_key),
                                self.t("kbd_backlight.action_failed"))
        self._refresh_keeper()

    # -- Card 3: asusd --

    def _build_asusd_card(self) -> QFrame:
        card, layout = self._new_card()
        self._asusd_title, self._asusd_hint = self._section(
            layout, "kbd_backlight.asusd_title", "kbd_backlight.asusd_hint")
        self._asusd_state_lbl = QLabel("")
        self._asusd_state_lbl.setObjectName("FieldLabel")
        self._asusd_state_lbl.setWordWrap(True)
        layout.addWidget(self._asusd_state_lbl)

        row = QHBoxLayout()
        self._asusd_btn = QPushButton("")
        kit_qt.style(self._asusd_btn, _BTN_ACTION)
        self._asusd_btn.clicked.connect(self._on_asusd_clicked)
        row.addWidget(self._asusd_btn)
        row.addStretch()
        layout.addLayout(row)
        return card

    def _on_asusd_clicked(self):
        mask = not self._asusd.is_masked()
        if mask:
            answer = QMessageBox.question(
                self.get_widget(), self.t("kbd_backlight.asusd_title"),
                self.t("kbd_backlight.asusd_confirm"))
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._asusd_btn.setEnabled(False)
        self._run_async(lambda: self._asusd.set_masked(mask), self._after_asusd_change)

    def _after_asusd_change(self, ok: bool):
        if not ok:
            QMessageBox.warning(self.get_widget(), self.t("kbd_backlight.asusd_title"),
                                self.t("kbd_backlight.action_failed"))
        self._refresh_asusd()


    # ── Refresh ──────────────────────────────────────────────────────────────

    def on_shown(self) -> None:
        self._device = KbdBacklightDevice.find()
        device = self._device
        has_led = device is not None
        self._none_lbl.setVisible(not has_led)
        self._level_card.setVisible(has_led)
        self._keeper_card.setVisible(has_led and self._keeper.is_installed())
        self._rgb.refresh()
        has_rgb = self._rgb.backend is not None
        self._color_card.setVisible(has_rgb)
        self._access_card.setVisible(has_rgb and self._rgb.backend.can_unlock_direct_access)
        if has_rgb:
            self._color_card.set_setting(setting_as_shown(self._rgb))
            self._color_card.refresh()
            self._access_card.refresh()
        self._asusd_card.setVisible(self._asusd.is_installed())
        if device is not None:
            self._refresh_level(device)
            self._refresh_keeper()
        if self._asusd.is_installed():
            self._refresh_asusd()

    def _refresh_level(self, device: KbdBacklightDevice):
        self._slider.blockSignals(True)
        self._slider.setRange(0, device.max_level)
        self._slider.setValue(device.level())
        self._slider.blockSignals(False)
        self._level_lbl.setText(self._level_text(self._slider.value()))

    def _refresh_keeper(self):
        self._keeper_cb.blockSignals(True)
        self._keeper_cb.setChecked(self._keeper.is_enabled())
        self._keeper_cb.blockSignals(False)
        self._keeper_cb.setEnabled(True)

    def _refresh_asusd(self):
        if self._asusd.is_masked():
            state, button = "kbd_backlight.asusd_state_masked", "kbd_backlight.asusd_btn_unmask"
        elif self._asusd.is_running():
            state, button = "kbd_backlight.asusd_state_running", "kbd_backlight.asusd_btn_mask"
        else:
            state, button = "kbd_backlight.asusd_state_stopped", "kbd_backlight.asusd_btn_mask"
        self._asusd_state_lbl.setText(self.t(state))
        self._asusd_btn.setText(self.t(button))
        self._asusd_btn.setEnabled(True)


    def on_hidden(self) -> None:
        # The root helper lives only while this page is open; the pulsing cue only while it is seen.
        self._rgb.close()
        if self._widget:
            self._color_card.stop()

    def apply_language(self) -> None:
        if not self._widget:
            return
        self._title_lbl.setText(self.t(self.display_name_key))
        self._desc_lbl.setText(self.t(self.description_key))
        self._none_lbl.setText(self.t("kbd_backlight.none_found"))
        self._level_title.setText(self.t("kbd_backlight.level_title"))
        self._level_hint.setText(self.t("kbd_backlight.level_hint"))
        self._color_card.apply_language()
        self._access_card.apply_language()
        self._keeper_title.setText(self.t("kbd_backlight.keeper_title"))
        self._keeper_hint.setText(self.t("kbd_backlight.keeper_hint"))
        self._keeper_cb.setText(self.t("kbd_backlight.keeper_toggle"))
        self._asusd_title.setText(self.t("kbd_backlight.asusd_title"))
        self._asusd_hint.setText(self.t("kbd_backlight.asusd_hint"))
        self.on_shown()
