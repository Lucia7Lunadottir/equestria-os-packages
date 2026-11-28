"""Parts shared by the lighting pages (keyboard, mouse): the cards and the services they use.

  ColorEffectsCard   effect, colour, colour brightness, speed, "save into the device" with the "not written yet" cue
  PasswordThemeCard  "change without a password" (udev rule) and "follow the character theme"
  ThemeSyncService   the pg-kbd-theme-sync user service: one service for every device; it runs while at least
                     one device follows the theme, and each device follows only by its own switch
  AsyncRunner        runs blocking calls (pkexec, systemctl, hardware writes) off the GUI thread

A page gives a card its RgbController (which device) and its texts (LightingTexts: what is said differs
between "keyboard" and "mouse"); everything else is the same code for both.
"""

import os
import subprocess
import threading
from dataclasses import dataclass

from PyQt6.QtCore import QObject, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFrame, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QSlider, QStyledItemDelegate, QVBoxLayout, QWidget)

import kbd_theme_look
from kbd_rgb_backends import EFFECTS_BY_ID, KINDS, RgbController, RgbSetting, SettingsStore, config_dir, firmware_look

try:
    import equestria_kit  # noqa: F401
except ImportError:  # запуск из исходников, пакет equestria-qt-kit не установлен
    import sys as _sys
    _sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "equestria-qt-kit"))
from equestria_kit import qt as kit_qt

BTN_ACTION = (
    "QPushButton{background:@surface1@;color:@text@;"
    "border-radius:6px;padding:6px 18px;font-size:13px;"
    "border:1px solid @surface2@;}"
    "QPushButton:hover{background:@surface2@;color:white;}"
    "QPushButton:disabled{color:@subtext@;}"
)


def run(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


# ── Services ──────────────────────────────────────────────────────────────────

class ThemeSyncService:
    """pg-kbd-theme-sync user service — lighting follows the character theme.

    Not enabled by default: it only runs while some device follows the theme, so it costs no memory otherwise.
    Which devices follow is written in each device's own settings (follow_theme); the service reads them.
    """

    UNIT = "pg-kbd-theme-sync.service"

    def is_installed(self) -> bool:
        return os.path.exists("/usr/lib/systemd/user/" + self.UNIT)

    def is_enabled(self) -> bool:
        r = run(["systemctl", "--user", "is-enabled", self.UNIT], 10)
        return r is not None and r.stdout.strip() == "enabled"

    def set_enabled(self, enabled: bool) -> bool:
        cmd = ["systemctl", "--user", "enable" if enabled else "disable", "--now", self.UNIT]
        r = run(cmd, 15)
        return r is not None and r.returncode == 0

    @staticmethod
    def anyone_follows() -> bool:
        return any(SettingsStore(config_dir() / name).load().follow_theme for name in KINDS.values())

    def set_following(self, store: SettingsStore, setting: RgbSetting) -> bool:
        """Remember this device's choice, then run the service while at least one device follows."""
        store.save(setting)
        return self.set_enabled(self.anyone_follows())


class _CallWorker(QObject):
    """Runs a blocking callable off the GUI thread and reports success."""
    done = pyqtSignal(bool)

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            ok = bool(self._fn())
        except Exception:
            ok = False
        self.done.emit(ok)


class AsyncRunner:
    def __init__(self):
        self._workers: list[_CallWorker] = []

    def __call__(self, fn, on_done) -> None:
        worker = _CallWorker(fn)
        worker.done.connect(on_done)
        worker.done.connect(lambda _ok, w=worker: self._workers.remove(w))
        self._workers.append(worker)
        threading.Thread(target=worker.run, daemon=True).start()


# ── Card building blocks ──────────────────────────────────────────────────────

def new_card() -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("InlineCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(12)
    return card, layout


def themed_combo() -> QComboBox:
    """A combo box whose list highlights the hovered item in the theme's accent (style.qss, ::item rules):
    with the default delegate Breeze paints the hover in its own colour instead."""
    combo = QComboBox()
    combo.setItemDelegate(QStyledItemDelegate(combo))
    return combo


def section(t, layout: QVBoxLayout, title_key: str, hint_key: str) -> tuple[QLabel, QLabel]:
    title = QLabel(t(title_key))
    title.setObjectName("SectionTitle")
    layout.addWidget(title)
    hint = QLabel(t(hint_key))
    hint.setObjectName("FieldHint")
    hint.setWordWrap(True)
    layout.addWidget(hint)
    return title, hint


@dataclass(frozen=True)
class LightingTexts:
    """Text keys that differ between the device pages (the rest — effect names, labels — are shared)."""
    color_hint: str
    btn_save: str
    saved_ok: str
    save_hint: str
    save_state_dirty: str
    save_state_clean: str
    save_state_auto: str
    experimental_note: str
    follow_hint: str
    access_hint: str = "kbd_backlight.access_hint"


KEYBOARD_TEXTS = LightingTexts(
    color_hint="kbd_backlight.color_hint", btn_save="kbd_backlight.btn_save", saved_ok="kbd_backlight.saved_ok",
    save_hint="kbd_backlight.save_hint", save_state_dirty="kbd_backlight.save_state_dirty",
    save_state_clean="kbd_backlight.save_state_clean", save_state_auto="kbd_backlight.save_state_auto",
    experimental_note="kbd_backlight.experimental_note", follow_hint="kbd_backlight.follow_hint")

MOUSE_TEXTS = LightingTexts(
    color_hint="mouse_backlight.color_hint", btn_save="mouse_backlight.btn_save", saved_ok="mouse_backlight.saved_ok",
    save_hint="mouse_backlight.save_hint", save_state_dirty="mouse_backlight.save_state_dirty",
    save_state_clean="mouse_backlight.save_state_clean", save_state_auto="mouse_backlight.save_state_auto",
    experimental_note="mouse_backlight.experimental_note", follow_hint="mouse_backlight.follow_hint",
    access_hint="mouse_backlight.access_hint")


# ── Card: colour & effects ────────────────────────────────────────────────────

class ColorEffectsCard(QFrame):
    """Effect, colour, colour brightness and speed of one device; changes are shown at once and remembered;
    "save" writes the look into the device's own memory (where it has one)."""

    _SPEED_KEYS = ("kbd_backlight.speed_slow", "kbd_backlight.speed_medium", "kbd_backlight.speed_fast")

    def __init__(self, t, controller: RgbController, texts: LightingTexts, run_async: AsyncRunner):
        super().__init__()
        self.setObjectName("InlineCard")
        self.t = t
        self._rgb = controller
        self._texts = texts
        self._run_async = run_async
        self._setting = controller.store.load()
        self.follow_service_on = False     # the theme service runs for this device: it saves by itself
        self._build()

    @property
    def setting(self) -> RgbSetting:
        return self._setting

    def set_setting(self, setting: RgbSetting) -> None:
        self._setting = setting

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        self._title, self._hint = section(self.t, layout, "kbd_backlight.color_title", self._texts.color_hint)

        self._row_labels = []

        def row(label_key: str, widget: QWidget):
            r = QHBoxLayout()
            lbl = QLabel(self.t(label_key))
            lbl.setObjectName("FieldLabel")
            lbl.setMinimumWidth(110)
            r.addWidget(lbl)
            r.addWidget(widget)
            r.addStretch()
            layout.addLayout(r)
            self._row_labels.append((lbl, label_key))
            return lbl

        self._effect_combo = themed_combo()
        row("kbd_backlight.effect_label", self._effect_combo)
        self._color_btn = QPushButton("")
        self._color_btn.setMinimumWidth(130)
        self._color_btn.clicked.connect(self._pick_color)
        row("kbd_backlight.color_label", self._color_btn)
        self._intensity_slider = QSlider(Qt.Orientation.Horizontal)
        self._intensity_slider.setRange(1, 100)
        self._intensity_slider.setMinimumWidth(220)
        self._intensity_value_lbl = QLabel("")
        self._intensity_value_lbl.setObjectName("FieldLabel")
        self._intensity_value_lbl.setMinimumWidth(48)
        intensity_box = QWidget()
        ib = QHBoxLayout(intensity_box)
        ib.setContentsMargins(0, 0, 0, 0)
        ib.addWidget(self._intensity_slider)
        ib.addWidget(self._intensity_value_lbl)
        row("kbd_backlight.intensity_label", intensity_box)
        self._intensity_slider.valueChanged.connect(self._on_intensity_changed)
        self._speed_combo = themed_combo()
        self._speed_lbl = row("kbd_backlight.speed_label", self._speed_combo)

        save_row = QHBoxLayout()
        self._save_btn = QPushButton(self.t(self._texts.btn_save))
        kit_qt.style(self._save_btn, BTN_ACTION)
        self._save_btn.clicked.connect(self._save)
        save_row.addWidget(self._save_btn)
        self._status = QLabel("")
        self._status.setObjectName("FieldHint")
        save_row.addWidget(self._status)
        save_row.addStretch()
        layout.addLayout(save_row)

        self._experimental_lbl = QLabel(self.t(self._texts.experimental_note))
        self._experimental_lbl.setObjectName("FieldHint")
        self._experimental_lbl.setWordWrap(True)
        self._experimental_lbl.hide()
        layout.addWidget(self._experimental_lbl)

        self._save_state_lbl = QLabel("")
        self._save_state_lbl.setWordWrap(True)
        layout.addWidget(self._save_state_lbl)
        self._save_hint_lbl = QLabel(self.t(self._texts.save_hint))
        self._save_hint_lbl.setObjectName("FieldHint")
        self._save_hint_lbl.setWordWrap(True)
        layout.addWidget(self._save_hint_lbl)

        # A pulsing "save" button while the look is not in the device's memory yet.
        self._pulse = QVariantAnimation(self)
        self._pulse.setDuration(1400)
        self._pulse.setStartValue(0.45)
        self._pulse.setKeyValueAt(0.5, 1.0)
        self._pulse.setEndValue(0.45)
        self._pulse.setLoopCount(-1)
        self._pulse.valueChanged.connect(self._paint_save_pulse)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(self._preview)
        self._effect_combo.currentIndexChanged.connect(self._on_effect_changed)
        self._speed_combo.currentIndexChanged.connect(self._on_speed_changed)

    # -- filling from the device --

    def refresh(self) -> None:
        """(Re)build the lists from the current device and setting; show what the device offers."""
        backend = self._rgb.backend
        if backend is None:
            return
        for combo in (self._effect_combo, self._speed_combo):
            combo.blockSignals(True)
            combo.clear()
        self._setting = self._rgb.resolve(self._setting)
        for e in backend.effects():
            self._effect_combo.addItem(self.t(e.label_key), e.id)
        for i, key in enumerate(self._SPEED_KEYS):
            self._speed_combo.addItem(self.t(key), i)
        self._effect_combo.setCurrentIndex(max(0, self._effect_combo.findData(self._setting.effect)))
        self._speed_combo.setCurrentIndex(self._setting.speed)
        for combo in (self._effect_combo, self._speed_combo):
            combo.blockSignals(False)
        self._intensity_slider.blockSignals(True)
        self._intensity_slider.setValue(self._setting.intensity)
        self._intensity_slider.blockSignals(False)
        self._intensity_value_lbl.setText(f"{self._setting.intensity}%")
        # A device on which no effect has a speed (e.g. the TUF M3 Gen II) does not show the row at all.
        has_speed = any(backend.uses_speed(e) for e in backend.effects())
        self._speed_lbl.setVisible(has_speed)
        self._speed_combo.setVisible(has_speed)
        firmware = backend.firmware_save
        self._experimental_lbl.setVisible(backend.experimental)
        for widget in (self._save_btn, self._save_hint_lbl, self._save_state_lbl):
            widget.setVisible(firmware)
        self._update_color_button()
        self._update_enabled()
        self.update_save_state()

    def apply_language(self) -> None:
        self._title.setText(self.t("kbd_backlight.color_title"))
        self._hint.setText(self.t(self._texts.color_hint))
        for lbl, key in self._row_labels:
            lbl.setText(self.t(key))
        self._save_btn.setText(self.t(self._texts.btn_save))
        self._save_hint_lbl.setText(self.t(self._texts.save_hint))
        self._experimental_lbl.setText(self.t(self._texts.experimental_note))

    def _update_color_button(self):
        color = self._setting.color
        light = QColor(color).lightness() > 140
        self._color_btn.setText(color.upper())
        self._color_btn.setStyleSheet(
            f"QPushButton{{background:{color};color:{'#000' if light else '#fff'};"
            "border-radius:6px;padding:6px 18px;border:1px solid #888;}")

    def _update_enabled(self):
        effect = EFFECTS_BY_ID.get(self._setting.effect)
        backend = self._rgb.backend
        self._color_btn.setEnabled(bool(effect and effect.uses_color))
        # Scaling the colour only makes sense when the effect has a colour.
        self._intensity_slider.setEnabled(bool(effect and effect.uses_color))
        self._speed_combo.setEnabled(bool(effect and backend and backend.uses_speed(effect)))

    # -- user changes --

    def _on_effect_changed(self, _index: int):
        effect_id = self._effect_combo.currentData()
        if effect_id:
            self._setting = self._setting.with_(effect=effect_id)
            self._update_enabled()
            self._note_change()

    def _on_intensity_changed(self, value: int):
        self._setting = self._setting.with_(intensity=value)
        self._intensity_value_lbl.setText(f"{value}%")
        self._note_change()

    def _on_speed_changed(self, _index: int):
        speed = self._speed_combo.currentData()
        if speed is not None:
            self._setting = self._setting.with_(speed=int(speed))
            self._note_change()

    def _pick_color(self):
        chosen = QColorDialog.getColor(QColor(self._setting.color), self, self.t("kbd_backlight.color_label"))
        if chosen.isValid():
            self._setting = self._setting.with_(color=chosen.name())
            self._update_color_button()
            self._note_change()

    def _note_change(self):
        """Any change: show it on the device soon, remember it at once (the theme service uses these settings when
        the theme changes) and update the "not written" cue."""
        self.update_save_state()
        self._debounce.start()

    def _preview(self):
        setting = self._setting
        self._status.setText("")

        def work():
            self._rgb.store.save(setting)          # remembered even if it is not written into the device
            return self._rgb.apply(setting)

        self._run_async(work, self._after_preview)

    def _after_preview(self, ok: bool):
        if not ok:
            self._status.setText(self.t("kbd_backlight.action_failed"))

    def _save(self):
        setting = self._setting
        self._save_btn.setEnabled(False)

        def work():
            self._rgb.store.save(setting)
            ok = self._rgb.apply(setting, save=True)
            if ok:   # remember what is now in the device's memory, to know when something is not written yet
                self._rgb.store.save_in_keyboard(firmware_look(self._rgb.resolve(setting)))
            return ok

        self._run_async(work, self._after_saved)

    def _after_saved(self, ok: bool):
        self._save_btn.setEnabled(True)
        self._status.setText(self.t(self._texts.saved_ok if ok else "kbd_backlight.action_failed"))
        self.update_save_state()

    # -- "not written into the device yet" cue --

    def _is_unsaved(self) -> bool:
        if self._rgb.backend is None or not self._rgb.backend.firmware_save:
            return False
        return firmware_look(self._rgb.resolve(self._setting)) != self._rgb.store.load_in_keyboard()

    def update_save_state(self):
        if self._rgb.backend is None or not self._rgb.backend.firmware_save:
            self._stop_pulse()          # nothing to write into the device: no reminder, no pulsing button
            return
        if self.follow_service_on:
            # The theme service writes the look into the device's memory by itself: nothing to remind about.
            self._save_state_lbl.setStyleSheet(f"color:{kit_qt.theme_color('subtext').name()};")
            self._save_state_lbl.setText(self.t(self._texts.save_state_auto))
            self._stop_pulse()
        elif self._is_unsaved():
            warn = kit_qt.theme_color("yellow").name()
            self._save_state_lbl.setStyleSheet(f"color:{warn};font-weight:600;")
            self._save_state_lbl.setText(self.t(self._texts.save_state_dirty))
            if self._pulse.state() != QVariantAnimation.State.Running:
                self._pulse.start()
        else:
            ok = kit_qt.theme_color("green").name()
            self._save_state_lbl.setStyleSheet(f"color:{ok};")
            self._save_state_lbl.setText(self.t(self._texts.save_state_clean))
            self._stop_pulse()

    def _stop_pulse(self):
        self._pulse.stop()
        kit_qt.style(self._save_btn, BTN_ACTION)

    def _paint_save_pulse(self, value):
        accent = kit_qt.theme_color("accent")
        r, g, b = accent.red(), accent.green(), accent.blue()
        self._save_btn.setStyleSheet(
            f"QPushButton{{background:rgba({r},{g},{b},{int(255 * float(value))});color:white;font-weight:700;"
            f"border-radius:6px;padding:6px 18px;font-size:13px;border:1px solid rgb({r},{g},{b});}}")

    def stop(self) -> None:
        self._pulse.stop()


# ── Card: password & theme ────────────────────────────────────────────────────

class PasswordThemeCard(QFrame):
    """"Change without a password" (the udev rule, shared by every device) and "follow the theme" (this device)."""

    def __init__(self, t, controller: RgbController, color_card: ColorEffectsCard, theme_sync: ThemeSyncService,
                 texts: LightingTexts, run_async: AsyncRunner):
        super().__init__()
        self.setObjectName("InlineCard")
        self.t = t
        self._rgb = controller
        self._color = color_card
        self._theme_sync = theme_sync
        self._texts = texts
        self._run_async = run_async
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        self._title, self._hint = section(t, layout, "kbd_backlight.access_title", texts.access_hint)
        self._access_cb = QCheckBox(t("kbd_backlight.access_toggle"))
        self._access_cb.toggled.connect(self._on_access_toggled)
        layout.addWidget(self._access_cb)
        self._follow_cb = QCheckBox(t("kbd_backlight.follow_toggle"))
        self._follow_cb.toggled.connect(self._on_follow_toggled)
        layout.addWidget(self._follow_cb)
        self._follow_hint = QLabel(t(texts.follow_hint))
        self._follow_hint.setObjectName("FieldHint")
        self._follow_hint.setWordWrap(True)
        layout.addWidget(self._follow_hint)

    def apply_language(self) -> None:
        self._title.setText(self.t("kbd_backlight.access_title"))
        self._hint.setText(self.t(self._texts.access_hint))
        self._access_cb.setText(self.t("kbd_backlight.access_toggle"))
        self._follow_cb.setText(self.t("kbd_backlight.follow_toggle"))

    def _on_access_toggled(self, checked: bool):
        self._access_cb.setEnabled(False)
        self._run_async(lambda: self._rgb.set_direct_access(checked), self._after_change)

    def _on_follow_toggled(self, checked: bool):
        self._follow_cb.setEnabled(False)
        setting = self._color.setting.with_(follow_theme=checked)
        self._color.set_setting(setting)
        self._run_async(lambda: self._theme_sync.set_following(self._rgb.store, setting), self._after_change)

    def _after_change(self, ok: bool):
        if not ok:
            QMessageBox.warning(self, self.t("kbd_backlight.access_title"), self.t("kbd_backlight.action_failed"))
        self.refresh()

    def refresh(self) -> None:
        silent = bool(self._rgb.backend and self._rgb.backend.silent)
        self._access_cb.blockSignals(True)
        self._access_cb.setChecked(self._rgb.direct_access_enabled())
        self._access_cb.blockSignals(False)
        self._access_cb.setEnabled(True)
        following = bool(self._theme_sync.is_enabled() and self._rgb.store.load().follow_theme)
        self._color.follow_service_on = following
        self._color.update_save_state()
        self._follow_cb.blockSignals(True)
        self._follow_cb.setChecked(following)
        self._follow_cb.blockSignals(False)
        # Following needs a way to write without a password prompt each time.
        installed = self._theme_sync.is_installed()
        self._follow_cb.setEnabled(silent and installed)
        if not silent:
            hint = "kbd_backlight.follow_needs_access"
        elif not installed:
            hint = "kbd_backlight.follow_not_installed"
        else:
            hint = self._texts.follow_hint
        self._follow_hint.setText(self.t(hint))


def setting_as_shown(controller: RgbController) -> RgbSetting:
    """The device's saved setting, with the theme's colour/effect on top while following the theme
    (so an action on the page keeps the theme's colour instead of resetting it)."""
    saved = controller.store.load()
    try:
        backend = controller.backend
        available = {e.id for e in backend.effects()} if backend else None
        return kbd_theme_look.apply_theme_view(saved, available)
    except Exception:   # the page must open even if theme data is unreadable
        return saved
