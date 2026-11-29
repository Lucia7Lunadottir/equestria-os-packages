"""Mouse Backlight module — colour and effects of a mouse with controllable lighting (any supported brand).

  1. The mouse      — which model was found; "search again" after plugging one in.
  2. Colour & effects — the same card as on the keyboard page (lighting_ui.ColorEffectsCard), with the mouse's own
                        effects and its own settings (~/.config/equestria-os/mouse-rgb.json): the mouse is
                        independent of the keyboard.
  3. Password & theme — "change without a password" (the same udev rule as the keyboard's) and following the
                        character theme — by its own switch, the keyboard may follow or not.

Hardware access: modules/kbd_lighting/hid_lighting.py + hid_devices/ (one file per protocol family, see
KEYBOARD-BACKENDS.md).
"""

import os
import sys

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # соседние kbd_rgb_backends, lighting_ui
from base_module import BaseModule  # noqa: E402
from kbd_rgb_backends import RgbController  # noqa: E402
from lighting_ui import (BTN_ACTION, MOUSE_TEXTS, AsyncRunner, ColorEffectsCard, PasswordThemeCard,  # noqa: E402
                         ThemeSyncService, new_card, section, setting_as_shown)
from equestria_kit import qt as kit_qt  # noqa: E402


class MouseBacklightModule(BaseModule):
    module_id = "mod_mouse_backlight"
    display_name_key = "module.mouse_backlight.name"
    description_key = "module.mouse_backlight.desc"
    category = "system"
    icon = "🖱"
    sort_order = 19
    required_binary = ""
    package_name = ""

    def __init__(self, t_func, base_path: str):
        super().__init__(t_func, base_path)
        self._theme_sync = ThemeSyncService()
        self._rgb = RgbController(kind="mouse")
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

        layout.addWidget(self._build_device_card())
        self._color_card = ColorEffectsCard(self.t, self._rgb, MOUSE_TEXTS, self._run_async)
        layout.addWidget(self._color_card)
        self._access_card = PasswordThemeCard(self.t, self._rgb, self._color_card, self._theme_sync,
                                              MOUSE_TEXTS, self._run_async)
        layout.addWidget(self._access_card)
        layout.addStretch()

        wrapper = QWidget()
        wrapper.setObjectName("ContentPage")
        wl = QVBoxLayout(wrapper)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.addWidget(scroll)
        return wrapper

    def _build_device_card(self) -> QWidget:
        card, layout = new_card()
        self._device_title, self._device_hint = section(
            self.t, layout, "mouse_backlight.device_title", "mouse_backlight.device_hint")
        row = QHBoxLayout()
        self._device_lbl = QLabel("")
        self._device_lbl.setObjectName("FieldLabel")
        self._device_lbl.setWordWrap(True)
        row.addWidget(self._device_lbl, stretch=1)
        self._rescan_btn = QPushButton(self.t("mouse_backlight.btn_rescan"))
        kit_qt.style(self._rescan_btn, BTN_ACTION)
        self._rescan_btn.clicked.connect(self.on_shown)
        row.addWidget(self._rescan_btn)
        layout.addLayout(row)
        return card

    # ── Refresh ──────────────────────────────────────────────────────────────

    def on_shown(self) -> None:
        self._rgb.refresh()
        backend = self._rgb.backend
        found = backend is not None
        self._device_lbl.setText(backend.display_name if found else self.t("mouse_backlight.none_found"))
        self._color_card.setVisible(found)
        self._access_card.setVisible(found and backend.can_unlock_direct_access)
        if found:
            self._color_card.set_setting(setting_as_shown(self._rgb))
            self._color_card.refresh()
            self._access_card.refresh()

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
        self._device_title.setText(self.t("mouse_backlight.device_title"))
        self._device_hint.setText(self.t("mouse_backlight.device_hint"))
        self._rescan_btn.setText(self.t("mouse_backlight.btn_rescan"))
        self._color_card.apply_language()
        self._access_card.apply_language()
        self.on_shown()
