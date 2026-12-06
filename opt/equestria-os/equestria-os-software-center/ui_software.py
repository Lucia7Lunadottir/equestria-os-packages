import os
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QScrollArea, QFrame, QListWidget, QListWidgetItem, QMenu,
                             QStackedWidget, QLineEdit, QComboBox, QProgressBar,
                             QGridLayout, QSizePolicy)
from PyQt6.QtCore import Qt, QEvent
from PyQt6.QtGui import QIcon, QPixmap
try:
    import equestria_kit  # noqa: F401
except ImportError:  # запуск из исходников, пакет equestria-qt-kit не установлен
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "equestria-qt-kit"))
from equestria_kit import qt as kit_qt


class ClickableImageLabel(QLabel):
    """Screenshot label that opens the in-app screenshot viewer on click."""
    def __init__(self, on_click=None):
        super().__init__()
        self._local_path = ""
        self._on_click = on_click
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_local_path(self, path):
        self._local_path = path

    def mousePressEvent(self, event):
        if self._local_path and os.path.exists(self._local_path) and self._on_click:
            self._on_click(self)
        super().mousePressEvent(event)


class ScreenshotOverlay(QWidget):
    """Full-size screenshot gallery painted inside the app's own window
    (not a separate top-level window) — same feel as a real app store's
    lightbox. Covers `parent` entirely and deletes itself when dismissed."""

    def __init__(self, paths, index, parent):
        super().__init__(parent)
        self._paths = paths
        self._index = index

        self.setObjectName("ScreenshotOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        kit_qt.style(self, "QWidget#ScreenshotOverlay { background-color: @crust/235@; }")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        nav_css = (
            "QPushButton { background: @surface0/217@; color: @text@; "
            "border: none; border-radius: 20px; font-size: 18px; font-weight: bold; }"
            "QPushButton:hover { background: @surface1/242@; }"
            "QPushButton:disabled { color: @surface1@; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        top_bar = QHBoxLayout()
        self.lbl_counter = QLabel()
        kit_qt.style(self.lbl_counter, "color: @subtext@; font-size: 12px; background: transparent;")
        top_bar.addWidget(self.lbl_counter)
        top_bar.addStretch()
        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(30, 30)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        kit_qt.style(self.btn_close, nav_css)
        self.btn_close.clicked.connect(self.dismiss)
        top_bar.addWidget(self.btn_close)
        layout.addLayout(top_bar)

        body = QHBoxLayout()
        body.setSpacing(8)

        self.btn_prev = QPushButton("‹")
        self.btn_prev.setFixedSize(40, 80)
        self.btn_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        kit_qt.style(self.btn_prev, nav_css)
        self.btn_prev.clicked.connect(self._show_prev)
        body.addWidget(self.btn_prev)

        self.lbl_image = QLabel()
        self.lbl_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_image.setMinimumSize(1, 1)
        # Expanding + Ignored sizeHint: without this the label shrinks back
        # to its current pixmap's size on every layout pass instead of
        # claiming the stretch space the row was given.
        self.lbl_image.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        kit_qt.style(self.lbl_image, "background: transparent;")
        body.addWidget(self.lbl_image, 1)

        self.btn_next = QPushButton("›")
        self.btn_next.setFixedSize(40, 80)
        self.btn_next.setCursor(Qt.CursorShape.PointingHandCursor)
        kit_qt.style(self.btn_next, nav_css)
        self.btn_next.clicked.connect(self._show_next)
        body.addWidget(self.btn_next)

        layout.addLayout(body, 1)

        self._render_current()

        parent.installEventFilter(self)
        self._reposition()
        self.show()
        self.raise_()
        self.setFocus()

    def _reposition(self):
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._reposition()
        return super().eventFilter(obj, event)

    def dismiss(self):
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        self.deleteLater()

    def _render_current(self):
        self.lbl_counter.setText(f"{self._index + 1} / {len(self._paths)}")
        multiple = len(self._paths) > 1
        self.btn_prev.setEnabled(multiple)
        self.btn_next.setEnabled(multiple)
        self._update_pixmap()

    def _update_pixmap(self):
        pix = QPixmap(self._paths[self._index])
        if pix.isNull():
            self.lbl_image.setText("...")
            return
        scaled = pix.scaled(self.lbl_image.size(), Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        self.lbl_image.setPixmap(scaled)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_pixmap()

    def _show_prev(self):
        self._index = (self._index - 1) % len(self._paths)
        self._render_current()

    def _show_next(self):
        self._index = (self._index + 1) % len(self._paths)
        self._render_current()

    def mousePressEvent(self, event):
        # Click on the dimmed background (not on the image/buttons) dismisses.
        if self.childAt(event.pos()) is None:
            self.dismiss()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Left:
            self._show_prev()
        elif event.key() == Qt.Key.Key_Right:
            self._show_next()
        elif event.key() == Qt.Key.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(event)


class EssentialAppRow(QFrame):
    """Рекомендуемая программа: значок, название, описание; справа — отметка
    «установить» или плашка «Установлено»."""

    def __init__(self, app_data, on_toggle, installed_text=""):
        super().__init__()
        self.app_data = app_data
        self.setObjectName("AppRow")
        self.setMinimumHeight(68)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(14)

        icon = QLabel()
        icon.setFixedSize(40, 40)
        icon.setPixmap(QIcon.fromTheme(app_data.package_name,
                                       QIcon.fromTheme("application-x-executable")).pixmap(40, 40))
        layout.addWidget(icon)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        self.lbl_name = QLabel(app_data.display_name)
        self.lbl_name.setObjectName("AppName")
        self.lbl_desc = QLabel(getattr(app_data, 'display_desc', app_data.desc_key))
        self.lbl_desc.setObjectName("AppDesc")
        self.lbl_desc.setWordWrap(True)
        text_layout.addWidget(self.lbl_name)
        text_layout.addWidget(self.lbl_desc)
        layout.addLayout(text_layout, 1)

        self.checkbox = QPushButton("✔")
        self.checkbox.setObjectName("AppToggle")
        self.checkbox.setCheckable(True)
        self.checkbox.setFixedSize(26, 26)
        self.checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
        self.checkbox.toggled.connect(lambda checked: on_toggle(self.app_data, checked))

        if getattr(app_data, "is_installed", False):
            badge = QLabel(installed_text)
            badge.setObjectName("InstalledBadge")
            layout.addWidget(badge)
            self.checkbox.hide()
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(self.checkbox)

    def mousePressEvent(self, event):
        # щелчок по всей строке — то же, что по отметке
        if self.checkbox.isVisible() and event.button() == Qt.MouseButton.LeftButton:
            self.checkbox.toggle()
        super().mousePressEvent(event)


class StoreAppRow(QFrame):
    def __init__(self, pkg_data, action_text, on_action, on_row_click=None):
        super().__init__()
        self.pkg_data = pkg_data
        self._on_row_click = on_row_click
        self.setObjectName("PackageRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(15, 10, 15, 10)

        self.icon_label = QLabel()
        self.icon_label.setFixedSize(40, 40)
        icon_set = False
        if getattr(pkg_data, 'icon_url', None) and os.path.exists(pkg_data.icon_url):
            pix = QPixmap(pkg_data.icon_url)
            if not pix.isNull():
                self.icon_label.setPixmap(
                    pix.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
                )
                icon_set = True
        if not icon_set:
            icon = QIcon.fromTheme(pkg_data.name, QIcon.fromTheme("application-x-executable"))
            self.icon_label.setPixmap(icon.pixmap(40, 40))
        layout.addWidget(self.icon_label)

        info_layout = QVBoxLayout()
        self.lbl_name = QLabel(f"{pkg_data.name} <span style='font-weight:normal; font-size:12px;'>v{pkg_data.version}</span>")
        self.lbl_name.setObjectName("AppName")
        self.lbl_desc = QLabel(pkg_data.desc[:80] + "..." if len(pkg_data.desc) > 80 else pkg_data.desc)
        kit_qt.style(self.lbl_desc, "color: @subtext@; font-size: 12px; background: transparent;")
        info_layout.addWidget(self.lbl_name)
        info_layout.addWidget(self.lbl_desc)
        num_votes = getattr(pkg_data, 'num_votes', 0)
        if num_votes and getattr(pkg_data, 'source_type', '') == 'aur':
            lbl_votes = QLabel(f"⬆ {num_votes} votes")
            kit_qt.style(lbl_votes, "color: @yellow@; font-size: 11px; background: transparent;")
            info_layout.addWidget(lbl_votes)
        layout.addLayout(info_layout, 1)

        self.btn_action = QPushButton(action_text)
        self.btn_action.setObjectName("ListInstallBtn")
        self.btn_action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_action.clicked.connect(lambda: on_action(self.pkg_data))
        layout.addWidget(self.btn_action)

    def mousePressEvent(self, event):
        if self._on_row_click:
            self._on_row_click(self.pkg_data)
        super().mousePressEvent(event)


class AppDetailWidget(QWidget):
    def __init__(self, on_back):
        super().__init__()
        self._on_back = on_back
        self._screenshot_labels = []
        self._setup_ui()

    # Screenshot dimensions
    _SS_W = 360
    _SS_H = 250

    _CSS_BTN_INSTALL = (
        "QPushButton { background-color: @accent@; color: @on_accent@; "
        "border-radius: 8px; padding: 8px 16px; font-weight: bold; font-size: 14px; border: none; }"
        "QPushButton:hover { background-color: @accent_hover@; }"
        "QPushButton:disabled { background-color: @surface1@; color: @subtext@; }"
    )
    _CSS_BTN_REMOVE = (
        "QPushButton { background-color: @red@; color: @on_red@; "
        "border-radius: 8px; padding: 8px 16px; font-weight: bold; font-size: 14px; border: none; }"
        "QPushButton:hover { background-color: @red@; }"
    )
    _CSS_BTN_UPDATE = (
        "QPushButton { background-color: @yellow@; color: @on_yellow@; "
        "border-radius: 8px; padding: 8px 16px; font-weight: bold; font-size: 14px; border: none; }"
        "QPushButton:hover { background-color: @yellow@; }"
    )
    _CSS_COMBO = (
        "QComboBox { background-color: @crust@; border: 1px solid @surface0@; "
        "border-radius: 8px; padding: 6px 12px; color: @text@; }"
        "QComboBox::drop-down { border: none; }"
        "QComboBox QAbstractItemView { background-color: @crust@; color: @text@; "
        "selection-background-color: @surface0@; border: 1px solid @surface0@; }"
    )

    def _setup_ui(self):
        # Direct layout — no outer QScrollArea (it breaks QSS cascade in Qt6)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 12, 20, 15)
        main_layout.setSpacing(8)

        # Back button
        self.btn_back = QPushButton("← Back")
        self.btn_back.setObjectName("DetailBackBtn")
        self.btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back.setFixedWidth(110)
        kit_qt.style(self.btn_back, 
            "QPushButton { background-color: transparent; color: @accent2@; "
            "border: 1px solid @accent2@; border-radius: 6px; padding: 6px 10px; font-weight: bold; }"
            "QPushButton:hover { background-color: @accent2/38@; }"
        )
        self.btn_back.clicked.connect(self._on_back)
        main_layout.addWidget(self.btn_back)

        # Header: icon + info + action
        header_layout = QHBoxLayout()
        header_layout.setSpacing(15)

        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(80, 80)
        self.lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kit_qt.style(self.lbl_icon, 
            "background: @surface0/128@; border-radius: 10px; border: 1px solid @surface1/128@;"
        )
        header_layout.addWidget(self.lbl_icon)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(3)
        self.lbl_app_name = QLabel()
        kit_qt.style(self.lbl_app_name, 
            "color: @text@; font-size: 22px; font-weight: bold; background: transparent;"
        )
        self.lbl_version = QLabel()
        kit_qt.style(self.lbl_version, "color: @subtext@; font-size: 14px; background: transparent;")
        self.lbl_source = QLabel()
        kit_qt.style(self.lbl_source, "color: @accent2@; font-size: 14px; background: transparent;")
        self.lbl_votes = QLabel()
        kit_qt.style(self.lbl_votes, "color: @yellow@; font-size: 13px; background: transparent;")
        self.lbl_votes.hide()
        info_layout.addWidget(self.lbl_app_name)
        info_layout.addWidget(self.lbl_version)
        info_layout.addWidget(self.lbl_source)
        info_layout.addWidget(self.lbl_votes)
        header_layout.addLayout(info_layout, 1)

        action_col = QVBoxLayout()
        action_col.setSpacing(6)
        action_col.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.btn_action = QPushButton("Install")
        self.btn_action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_action.setFixedWidth(160)
        self.btn_action.setMinimumHeight(40)
        kit_qt.style(self.btn_action, self._CSS_BTN_INSTALL)

        # Version selector — inline styled to guarantee visibility
        self.combo_version = QComboBox()
        self.combo_version.setFixedWidth(160)
        kit_qt.style(self.combo_version, self._CSS_COMBO)
        self.combo_version.hide()


        # Source selector (Выбор источника)
        self.combo_source_selector = QComboBox()
        self.combo_source_selector.setFixedWidth(160)
        kit_qt.style(self.combo_source_selector, self._CSS_COMBO)
        self.combo_source_selector.hide()

        action_col.addWidget(self.btn_action)
        action_col.addWidget(self.combo_source_selector)
        action_col.addWidget(self.combo_version)
        header_layout.addLayout(action_col)
        main_layout.addLayout(header_layout)

        # Separator
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        kit_qt.style(sep, "background: @surface0/204@; max-height: 1px; border: none;")
        main_layout.addWidget(sep)

        # AUR warning
        self.lbl_aur_warning = QLabel()
        kit_qt.style(self.lbl_aur_warning, 
            "color: @yellow@; background: @yellow/26@; border-radius: 6px; "
            "padding: 8px; font-size: 13px; border: 1px solid @yellow/76@;"
        )
        self.lbl_aur_warning.setWordWrap(True)
        self.lbl_aur_warning.hide()
        main_layout.addWidget(self.lbl_aur_warning)

        # Description (word-wrapped, limited to 3 lines to save space)
        self.lbl_desc = QLabel()
        kit_qt.style(self.lbl_desc, "color: @subtext@; font-size: 14px; background: transparent;")
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.lbl_desc.setMaximumHeight(80)
        main_layout.addWidget(self.lbl_desc)

        # Screenshots separator + header
        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        kit_qt.style(sep2, "background: @surface0/204@; max-height: 1px; border: none;")
        main_layout.addWidget(sep2)

        self.lbl_screenshots_header = QLabel("Screenshots")
        kit_qt.style(self.lbl_screenshots_header, 
            "color: @accent2@; font-weight: bold; font-size: 11px; "
            "text-transform: uppercase; background: transparent; padding-left: 2px;"
        )
        main_layout.addWidget(self.lbl_screenshots_header)

        # Horizontal screenshot scroll
        # Height = image + margins(10) + thin scrollbar(10)
        _sa_h = self._SS_H + 20
        self.scroll_screenshots = QScrollArea()
        self.scroll_screenshots.setObjectName("ScreenshotScroll")
        self.scroll_screenshots.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_screenshots.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_screenshots.setFixedHeight(_sa_h)
        self.scroll_screenshots.setWidgetResizable(False)
        # Must set style on both the scroll area and its viewport
        kit_qt.style(self.scroll_screenshots, 
            "QScrollArea#ScreenshotScroll { background: transparent; border: none; }"
        )

        self.screenshots_container = QWidget()
        kit_qt.style(self.screenshots_container, "background: transparent;")
        self.screenshots_container.setFixedHeight(self._SS_H + 10)
        self.screenshots_layout = QHBoxLayout(self.screenshots_container)
        self.screenshots_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.screenshots_layout.setContentsMargins(2, 2, 2, 2)
        self.screenshots_layout.setSpacing(10)
        self.scroll_screenshots.setWidget(self.screenshots_container)
        # Set viewport background AFTER setWidget (it recreates the viewport)
        kit_qt.style(self.scroll_screenshots.viewport(), "background: transparent;")

        main_layout.addWidget(self.scroll_screenshots)
        main_layout.addStretch()

    def load_package_group(self, alts_dict, default_source, t_func, installed_set, flatpak_installed_set, upgradable_set, on_install, on_remove, on_source_changed, flatpak_upgradable_set=None):
        self.alts_dict = alts_dict
        self.t_func = t_func
        self.installed_set = installed_set
        self.flatpak_installed_set = flatpak_installed_set
        self.flatpak_upgradable_set = flatpak_upgradable_set or set()
        self.upgradable_set = upgradable_set
        self.on_install = on_install
        self.on_remove = on_remove
        self.on_source_changed = on_source_changed

        # Настраиваем комбобокс источников
        self.combo_source_selector.blockSignals(True)
        self.combo_source_selector.clear()

        # Задаем приоритет и красивые названия
        source_labels = {"pacman": "Pacman (System)", "flatpak": "Flatpak (Flathub)", "aur": "AUR (Community)",
                         "foreign": "DEB/RPM", "pypi": "PyPI (equestria-pip)"}

        for src in ["pypi", "pacman", "flatpak", "aur", "foreign"]:
            if src in alts_dict:
                self.combo_source_selector.addItem(source_labels[src], src)
                if src == default_source:
                    self.combo_source_selector.setCurrentIndex(self.combo_source_selector.count() - 1)

        self.combo_source_selector.blockSignals(False)
        self.combo_source_selector.show() if len(alts_dict) > 1 else self.combo_source_selector.hide()

        try:
            self.combo_source_selector.currentIndexChanged.disconnect()
        except TypeError:
            pass
        self.combo_source_selector.currentIndexChanged.connect(self._switch_source)

        # Загружаем выбранный по умолчанию
        self._switch_source()

    def _switch_source(self):
        source_key = self.combo_source_selector.currentData()
        pkg_data = self.alts_dict[source_key]
        t_func = self.t_func

        self.btn_back.setText("← " + t_func("ui.detail_back"))
        self.lbl_app_name.setText(pkg_data.name)
        self.lbl_version.setText(f"v{pkg_data.version}" if pkg_data.version else "")
        self.lbl_source.setText(t_func("ui.detail_source") + ": " + pkg_data.source)
        self.lbl_desc.setText(pkg_data.desc)
        self.lbl_screenshots_header.setText(t_func("ui.detail_screenshots"))

        # Version selector
        all_versions = getattr(pkg_data, 'all_versions', [])
        if len(all_versions) > 1:
            self.combo_version.blockSignals(True)
            self.combo_version.clear()
            for v in all_versions:
                self.combo_version.addItem(f"v{v}", v)
            self.combo_version.setCurrentIndex(0)
            self.combo_version.blockSignals(False)
            self.combo_version.show()
        else:
            self.combo_version.hide()

        # Icon
        icon_set = False
        if getattr(pkg_data, 'icon_url', None) and os.path.exists(pkg_data.icon_url):
            pix = QPixmap(pkg_data.icon_url)
            if not pix.isNull():
                self.lbl_icon.setPixmap(pix.scaled(80, 80, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                icon_set = True
        if not icon_set:
            theme_icon = QIcon.fromTheme(pkg_data.name, QIcon.fromTheme("application-x-executable"))
            self.lbl_icon.setPixmap(theme_icon.pixmap(80, 80))

        # NumVotes (AUR)
        num_votes = getattr(pkg_data, 'num_votes', 0)
        if pkg_data.source_type == "aur" and num_votes:
            self.lbl_votes.setText(f"⬆ {num_votes} votes")
            self.lbl_votes.show()
        else:
            self.lbl_votes.hide()

        self.lbl_aur_warning.setText(t_func("ui.aur_warning"))
        self.lbl_aur_warning.show() if pkg_data.source_type == "aur" else self.lbl_aur_warning.hide()

        # Action button logic
        try:
            self.btn_action.clicked.disconnect()
        except TypeError:
            pass

        status = getattr(pkg_data, 'status', '')
        if pkg_data.source_type == "flatpak":
            is_installed = bool(pkg_data.app_id and pkg_data.app_id in self.flatpak_installed_set)
            is_upgradable = bool(pkg_data.app_id and pkg_data.app_id in self.flatpak_upgradable_set)
        else:
            # status covers AUR updates found by version comparison,
            # which never make it into the pacman -Qu based set
            is_upgradable = status == "upgradable" or pkg_data.name in self.upgradable_set
            is_installed = pkg_data.name in self.installed_set

        if is_upgradable:
            self.btn_action.setText(t_func("ui.update"))
            self.btn_action.setEnabled(True)
            kit_qt.style(self.btn_action, self._CSS_BTN_UPDATE)
            if self.on_install: self.btn_action.clicked.connect(lambda: self.on_install(pkg_data))
        elif is_installed:
            self.btn_action.setText(t_func("ui.remove"))
            self.btn_action.setEnabled(True)
            kit_qt.style(self.btn_action, self._CSS_BTN_REMOVE)
            if self.on_remove: self.btn_action.clicked.connect(lambda: self.on_remove(pkg_data))
        else:
            self.btn_action.setText(t_func("ui.install"))
            self.btn_action.setEnabled(True)
            kit_qt.style(self.btn_action, self._CSS_BTN_INSTALL)
            if self.on_install: self.btn_action.clicked.connect(lambda: self.on_install(pkg_data))

        # Оповещаем main.py, что источник сменился (чтобы подгрузить нужные скриншоты)
        self.on_source_changed(pkg_data)

    def clear_screenshots(self):
        while self.screenshots_layout.count():
            item = self.screenshots_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.screenshots_container.setMinimumWidth(0)
        self._screenshot_labels = []

    def _on_screenshot_clicked(self, lbl):
        loaded = [l for l in self._screenshot_labels if l._local_path]
        if lbl not in loaded:
            return
        paths = [l._local_path for l in loaded]
        ScreenshotOverlay(paths, loaded.index(lbl), self.window())

    def add_screenshot_placeholder(self):
        lbl = ClickableImageLabel(on_click=self._on_screenshot_clicked)
        self._screenshot_labels.append(lbl)
        lbl.setFixedSize(self._SS_W, self._SS_H)
        kit_qt.style(lbl, 
            "background: @surface0/128@; border-radius: 8px; "
            "border: 1px solid @surface1/128@; color: @subtext@;"
        )
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setText("...")
        self.screenshots_layout.addWidget(lbl)
        count = self.screenshots_layout.count()
        self.screenshots_container.setMinimumWidth(count * (self._SS_W + 10) + 10)
        return lbl

    def set_screenshot_image(self, lbl, local_path):
        pix = QPixmap(local_path)
        if not pix.isNull():
            scaled = pix.scaled(self._SS_W, self._SS_H,
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
            lbl.setPixmap(scaled)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.set_local_path(local_path)
            lbl.setText("")

    def show_no_screenshots(self, t_func):
        self.clear_screenshots()
        lbl = QLabel(t_func("ui.no_screenshots"))
        kit_qt.style(lbl, "color: @subtext@; font-size: 13px; background: transparent;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screenshots_layout.addWidget(lbl)


class Ui_SoftwareCenter:
    def setupUi(self, MainWindow):
        MainWindow.setObjectName("MainWindow")
        MainWindow.resize(1050, 700)
        self.root = QWidget(MainWindow)
        self.root.setObjectName("root")
        MainWindow.setCentralWidget(self.root)

        main_layout = QHBoxLayout(self.root)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(15)

        # --- LEFT PANEL (NAVIGATION) ---
        self.left_panel = QFrame()
        self.left_panel.setObjectName("LeftPanel")
        self.left_panel.setFixedWidth(280)
        left_layout = QVBoxLayout(self.left_panel)

        self.title_label = QLabel("Equestria Software Center")
        self.title_label.setObjectName("TitleLabel")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left_layout.addWidget(self.title_label)

        # Магазин: все программы и обновления — тем же списком, что и категории
        self.store_header = QLabel("App Store")
        self.store_header.setObjectName("CategoryHeader")
        left_layout.addWidget(self.store_header)

        self.store_nav = QListWidget()
        self.store_nav.setObjectName("CategoryList")
        self.store_nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for key in ("all", "updates"):
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.store_nav.addItem(item)
        self.store_nav.setFixedHeight(96)
        left_layout.addWidget(self.store_nav)

        # Рекомендуемые программы по категориям
        self.cat_header = QLabel("Recommended")
        self.cat_header.setObjectName("CategoryHeader")
        left_layout.addWidget(self.cat_header)

        self.cat_list = QListWidget()
        self.cat_list.setObjectName("CategoryList")
        self.cat_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        left_layout.addWidget(self.cat_list, 1)

        # Редкие действия — в одном меню, чтобы не спорили с главной кнопкой
        tools_row = QHBoxLayout()
        tools_row.setSpacing(6)
        self.btn_settings = QPushButton("Settings")
        self.btn_settings.setObjectName("NavBtn")
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_maintenance = QPushButton("Maintenance")
        self.btn_maintenance.setObjectName("NavBtn")
        self.btn_maintenance.setCursor(Qt.CursorShape.PointingHandCursor)
        self.maintenance_menu = QMenu(self.btn_maintenance)
        self.btn_cache_clean = self.maintenance_menu.addAction("Clean Package Cache")
        self.btn_integrity_check = self.maintenance_menu.addAction("Check System Files")
        self.btn_maintenance.setMenu(self.maintenance_menu)
        tools_row.addWidget(self.btn_settings, 1)
        tools_row.addWidget(self.btn_maintenance, 1)
        left_layout.addLayout(tools_row)

        self.btn_update_sys = QPushButton("Update System")
        self.btn_update_sys.setObjectName("UpdateAllBtn")
        self.btn_update_sys.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update_sys.setMinimumHeight(45)
        # Обновление базы — рядом с главной кнопкой: вкладка «Обновления» и
        # каталог видят только локальную базу pacman, и после неудачной
        # загрузки страницы это первое, что нажимают
        self.btn_refresh_db = QPushButton("🔄")
        self.btn_refresh_db.setObjectName("RefreshDbBtn")
        self.btn_refresh_db.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh_db.setFixedSize(45, 45)
        update_row = QHBoxLayout()
        update_row.setSpacing(6)
        update_row.addWidget(self.btn_update_sys, 1)
        update_row.addWidget(self.btn_refresh_db)
        left_layout.addLayout(update_row)

        main_layout.addWidget(self.left_panel)

        # --- RIGHT PANEL (QStackedWidget) ---
        self.right_panel = QFrame()
        self.right_panel.setObjectName("RightPanel")
        right_layout = QVBoxLayout(self.right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.stacked_widget = QStackedWidget()
        right_layout.addWidget(self.stacked_widget)

        # PAGE 0: ESSENTIALS
        self.page_essentials = QWidget()
        page0_layout = QVBoxLayout(self.page_essentials)

        self.scroll_essentials = QScrollArea()
        self.scroll_essentials.setWidgetResizable(True)
        self.scroll_essentials.setObjectName("AppScrollArea")
        self.content_essentials = QWidget()
        self.content_essentials.setObjectName("AppScrollContent")
        self.layout_essentials = QVBoxLayout(self.content_essentials)
        self.layout_essentials.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll_essentials.setWidget(self.content_essentials)

        self.btn_install_essentials = QPushButton("Install Selected")
        self.btn_install_essentials.setObjectName("InstallSelectedBtn")
        self.btn_install_essentials.setMinimumHeight(45)
        self.btn_install_essentials.setCursor(Qt.CursorShape.PointingHandCursor)

        page0_layout.addWidget(self.scroll_essentials)
        page0_layout.addWidget(self.btn_install_essentials)
        self.stacked_widget.addWidget(self.page_essentials)

        # PAGE 1: APP STORE
        self.page_store = QWidget()
        page1_layout = QVBoxLayout(self.page_store)

        # Banner: shown when the local pacman sync database is outdated —
        # the catalog reads only from what's already synced locally, so a
        # stale database silently hides new/updated repo packages. Also
        # doubles as the visible progress indicator while a refresh runs
        # (indeterminate bar — pacman -Sy gives no reliable percentage).
        self.db_stale_banner = QFrame()
        self.db_stale_banner.setObjectName("DbStaleBanner")
        banner_v = QVBoxLayout(self.db_stale_banner)
        banner_v.setContentsMargins(12, 8, 12, 8)
        banner_v.setSpacing(6)

        banner_top = QHBoxLayout()
        self.db_stale_lbl = QLabel("⚠ Package database may be outdated.")
        self.db_stale_lbl.setObjectName("DbStaleLabel")
        self.db_stale_lbl.setWordWrap(True)
        banner_top.addWidget(self.db_stale_lbl, 1)
        self.btn_refresh_db_banner = QPushButton("🔄 Refresh")
        self.btn_refresh_db_banner.setObjectName("DetailBackBtn")
        self.btn_refresh_db_banner.setCursor(Qt.CursorShape.PointingHandCursor)
        banner_top.addWidget(self.btn_refresh_db_banner)
        banner_v.addLayout(banner_top)

        self.db_refresh_progress = QProgressBar()
        self.db_refresh_progress.setObjectName("DbRefreshProgress")
        self.db_refresh_progress.setRange(0, 0)  # indeterminate — no % from pacman -Sy
        self.db_refresh_progress.setTextVisible(False)
        self.db_refresh_progress.setFixedHeight(6)
        self.db_refresh_progress.hide()
        banner_v.addWidget(self.db_refresh_progress)

        self.db_stale_banner.hide()
        page1_layout.addWidget(self.db_stale_banner)

        # Top bar: search + category filter + source filter
        store_top_bar = QHBoxLayout()
        self.search_store = QLineEdit()
        self.search_store.setObjectName("SearchField")
        self.search_store.setPlaceholderText("Search...")
        self.combo_store = QComboBox()
        self.combo_store.setObjectName("CategoryDropdown")
        # данные пункта — категория пакета (по-английски), текст переводится в update_ui_texts
        for cat in ("All", "Software", "Games", "Internet", "Media", "Graphics", "Drivers"):
            self.combo_store.addItem(cat, cat)
        self.combo_source = QComboBox()
        self.combo_source.setObjectName("CategoryDropdown")
        self.combo_source.addItems(["All", "Pacman", "AUR", "Flatpak", "Updates"])

        store_top_bar.addWidget(self.search_store, 3)
        store_top_bar.addWidget(self.combo_store, 1)
        store_top_bar.addWidget(self.combo_source, 1)
        page1_layout.addLayout(store_top_bar)

        # Package scroll area
        self.scroll_store = QScrollArea()
        self.scroll_store.setWidgetResizable(True)
        self.scroll_store.setObjectName("PackageList")
        self.content_store = QWidget()
        self.content_store.setObjectName("ScrollContent")
        self.layout_store = QVBoxLayout(self.content_store)
        self.layout_store.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll_store.setWidget(self.content_store)

        self.store_loading_lbl = QLabel("Loading package database... Please wait.")
        self.store_loading_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kit_qt.style(self.store_loading_lbl, "color: @subtext@; font-size: 16px;")
        self.layout_store.addWidget(self.store_loading_lbl)

        page1_layout.addWidget(self.scroll_store)

        # Pagination
        self.pagination_layout = QHBoxLayout()

        self.btn_prev_page = QPushButton("⬅ Previous")
        self.btn_prev_page.setObjectName("PaginationBtn")
        self.btn_prev_page.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev_page.setFixedWidth(120)

        self.lbl_page_info = QLabel("Page 1 / 1")
        kit_qt.style(self.lbl_page_info, "color: @subtext@; font-weight: bold;")
        self.lbl_page_info.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_next_page = QPushButton("Next ➡")
        self.btn_next_page.setObjectName("PaginationBtn")
        self.btn_next_page.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next_page.setFixedWidth(120)

        self.pagination_layout.addWidget(self.btn_prev_page)
        self.pagination_layout.addWidget(self.lbl_page_info, 1)
        self.pagination_layout.addWidget(self.btn_next_page)

        page1_layout.addLayout(self.pagination_layout)

        self.stacked_widget.addWidget(self.page_store)

        main_layout.addWidget(self.right_panel)
