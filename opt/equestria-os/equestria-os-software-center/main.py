import sys
import os
import json
import csv
import subprocess
import shutil
import time
import threading

from PyQt6.QtWidgets import (QApplication, QMainWindow, QListWidgetItem,
                              QPushButton, QLabel, QVBoxLayout, QWidget, QComboBox,
                              QMessageBox)
from PyQt6.QtGui import QIcon, QFontDatabase, QFont
from PyQt6.QtCore import (Qt, QThread, QTimer, QFileSystemWatcher, QEvent,
                          pyqtSignal)

from models import EssentialData, StoreData
from github_installer import GithubAppRegistry
from utils import (flathub_install_scope, FLATPAK_APPSTREAM, cleanup_screenshot_cache, parse_appstream_uri,
                   parse_flatpakref_uri, FLATPAKREF_SCHEMES, normalize_key, merge_packages,
                   _GENERIC_PACMAN_DESC, guess_cat)
from workers import (stop_all_threads, AppStoreLoader, FlatpakLoader, FlatpakRefResolveThread,
                     AURSearchThread, AURPopularLoader, AURUpgradableLoader, ForeignUpdatesLoader, PypiRebuildLoader, RepoUpdatesLoader,
                     ScreenshotDownloadThread, LocalAppStreamLoader,
                     PacmanInfoLoader)
from ui_software import Ui_SoftwareCenter, EssentialAppRow, StoreAppRow, AppDetailWidget
from settings import load_settings, save_settings, resolve_language
from settings_dialog import SettingsDialog
from install_panel import InstallProgressDialog, cleanup_old_logs
from pacman_repo import FileRepositoryStore, RepositoryError
from install_policy import PacmanInstallPolicy
try:
    import equestria_kit  # noqa: F401
except ImportError:  # запуск из исходников, пакет equestria-qt-kit не установлен
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "equestria-qt-kit"))
from equestria_kit import qt as kit_qt
from equestria_kit.widgets import font_families

# All code comments inside the script are written in English as requested

class main_app(QMainWindow, Ui_SoftwareCenter):
    # object, а не int: размер кэша в байтах не влезает в C-int сигнала (16 ГБ > 2^31)
    cache_size_ready = pyqtSignal(object)
    db_refresh_done = pyqtSignal(bool)
    essentials_classified = pyqtSignal(list, list, list)  # (official, aur, github)

    def __init__(self, pending_appstream_id=None, pending_flatpakref_uri=None):
        super().__init__()
        self.base_path = os.path.dirname(os.path.abspath(__file__))
        self.setupUi(self)
        self.setWindowTitle("Equestria Software Center")

        # Set when launched via an "appstream://<id>" link or a
        # "flatpak+https://.../foo.flatpakref" link (both are used across
        # sites, e.g. Flathub's "Install"/"Open in App Center" buttons) —
        # consumed once the Flatpak catalog finishes loading, see
        # _open_pending_appstream_id().
        self._pending_appstream_id = pending_appstream_id
        # Raw "flatpak+https://.../foo.flatpakref" arg, still unresolved —
        # resolved to an app id on a background thread, see start_loaders()
        # and _on_flatpakref_resolved().
        self._pending_flatpakref_uri = pending_flatpakref_uri
        self._flatpak_catalog_ready = False

        self.langs = []
        self.localizations = {}

        # Load persistent settings first so language and source flags are ready
        self._settings = load_settings()
        self.current_lang = ""  # resolved after discover_langs()

        self.essentials_data = []
        self.store_packages = []
        self.flatpak_packages = []
        self.aur_packages = []
        self.flatpak_installed = set()
        self.flatpak_upgradable = set()
        self.installed_packages = set()
        self.upgradable_packages = set()
        # Обновления репозиториев по checkupdates: {имя: (установленная, новая)}.
        # local_upgradable — то, что видит pacman -Qu по локальной базе; чего
        # в нём нет, то без -Sy поставилось бы в старой версии (см. install_package)
        self.repo_updates = {}
        self.local_upgradable = set()
        self.install_policy = PacmanInstallPolicy()
        self.installed_versions = {}
        self.aur_installed = {}
        self.selected_essentials = set()
        self.github_apps = GithubAppRegistry()

        self.filtered_store_packages = []
        self.current_page = 1
        self.items_per_page = 50

        self._current_source = "all"
        self._merged_packages = []
        self._aur_search_thread = None
        self._aur_popular_thread = None
        self._aur_debounce_timer = None
        self._aur_search_gen = 0
        self._aur_popular_cached = []
        self._aur_query_cache = {}
        self._aur_all_search_thread = None
        self._aur_all_search_gen = 0
        self._screenshot_threads = []
        self._screenshot_gen = 0
        self._pacman_info_thread = None
        self._vercmp_cache = {}
        self._last_status_refresh = 0.0
        self._cache_size = None  # None = ещё не посчитан, кнопка без размера
        self._db_refresh_running = False
        self._active_installs = []  # keeps InstallProgressDialog refs alive while running

        self.init_resources()
        cleanup_screenshot_cache()
        cleanup_old_logs()
        self.discover_langs()
        
        # Resolve language: saved preference → system locale → "en"
        self.current_lang = resolve_language(self._settings, self.langs)
        self.load_localizations()
        self.refresh_system_status()
        self.load_essentials_csv()
        self.setup_logic()
        self.update_ui_texts()
        self._refresh_source_combo_repos()

        self.cache_size_ready.connect(self.on_cache_size_ready)
        self.refresh_cache_size()
        self.db_refresh_done.connect(self._on_refresh_db_finished)
        self.essentials_classified.connect(self._on_essentials_classified)
        self._essentials_installing = False

        if self.needs_pacman_init():
            self.run_pacman_init()
        else:
            self.start_loaders()
            self._check_db_staleness()

    # -------------------------------------------------------------------------
    # Startup helpers
    # -------------------------------------------------------------------------

    def needs_pacman_init(self):
        """Проверяет кэш pacman. Возвращает True, если баз нет."""
        sync_dir = "/var/lib/pacman/sync"
        return not os.path.exists(sync_dir) or not any(f.endswith('.db') for f in os.listdir(sync_dir))

    # Каталог App Store читает ТОЛЬКО локально синхронизированные базы
    # pacman — свежий пакет в репозитории останется невидимым, пока кто-то
    # не запустит 'pacman -Sy'. Раньше это происходило только при самом первом
    # запуске (когда баз ещё не было вообще), и дальше требовало терминала.
    DB_STALE_HOURS = 24

    def _sync_db_age_hours(self):
        sync_dir = "/var/lib/pacman/sync"
        try:
            dbs = [f for f in os.listdir(sync_dir) if f.endswith(".db")]
            if not dbs:
                return None
            newest = max(os.path.getmtime(os.path.join(sync_dir, f)) for f in dbs)
            return (time.time() - newest) / 3600
        except OSError:
            return None

    def _check_db_staleness(self):
        age = self._sync_db_age_hours()
        if age is not None and age >= self.DB_STALE_HOURS:
            self.db_stale_lbl.setText(self.t("ui.db_stale").format(int(age)))
            self.db_stale_banner.show()
        else:
            self.db_stale_banner.hide()

    def refresh_pacman_db(self):
        """Ручное обновление баз pacman (кнопка/баннер) — без полного
        'Update System': только синхронизация, установленные пакеты не трогает.

        Раньше запускалось в отдельном окне Konsole именно затем, чтобы
        закрытие Software Center (или переход на другую страницу Настроек)
        не прерывало синхронизацию. Панель (install_panel.py) даёт то же самое
        другим способом: сам pacman идёт через обычный detached subprocess.Popen,
        а не QProcess, так что переживает закрытие диалога/приложения точно так
        же — просто мы перестаём видеть его прогресс."""
        if self._db_refresh_running:
            return
        self._db_refresh_running = True

        self.btn_refresh_db.setEnabled(False)
        self.btn_refresh_db_banner.setEnabled(False)
        self.db_stale_lbl.setText(self.t("ui.refresh_db_running"))
        self.db_refresh_progress.show()
        self.db_stale_banner.show()

        self._run_in_panel(
            self.t("ui.refresh_db_running"), "pkexec", ["pacman", "-Sy", "--noconfirm"],
            elevated=True, uses_pacman_db=True, on_done=self._on_refresh_db_finished,
        )

    def _on_refresh_db_finished(self, ok: bool):
        self._db_refresh_running = False
        self.btn_refresh_db.setEnabled(True)
        self.btn_refresh_db_banner.setEnabled(True)
        self.db_refresh_progress.hide()

        if ok:
            self.db_stale_banner.hide()
            self.start_loaders()
            self.refresh_system_status()
        else:
            self.db_stale_lbl.setText(self.t("ui.refresh_db_error"))

    def run_pacman_init(self):
        """Первый запуск: баз pacman ещё нет вообще, без них магазин пуст."""
        self.store_loading_lbl.setText(self.t("ui.loading"))
        self.store_loading_lbl.show()

        self._run_in_panel(
            self.t("install.title_init_db"), "pkexec", ["pacman", "-Sy", "--noconfirm"],
            elevated=True, uses_pacman_db=True,
            on_done=lambda _ok: self.start_loaders(),
        )

    def start_loaders(self):
        """Запускает все рабочие потоки для получения данных."""
        self.store_loading_lbl.setText(self.t("ui.loading"))

        self.loader = AppStoreLoader()
        self.loader.finished.connect(self.on_store_loaded)
        self.loader.start()

        if ((self._settings.get("enable_flatpak", True) or self._pending_appstream_id
                or self._pending_flatpakref_uri)
                and shutil.which("flatpak") and os.path.exists(FLATPAK_APPSTREAM)):
            self.flatpak_loader = FlatpakLoader()
            self.flatpak_loader.finished.connect(self.on_flatpak_loaded)
            self.flatpak_loader.start()
        else:
            # No Flatpak support available at all — resolve immediately so
            # the user gets a message instead of a silently ignored request.
            self._flatpak_catalog_ready = True
            if self._pending_appstream_id:
                QTimer.singleShot(0, self._open_pending_appstream_id)

        if self._pending_flatpakref_uri:
            self._flatpakref_resolve_thread = FlatpakRefResolveThread(self._pending_flatpakref_uri)
            self._flatpakref_resolve_thread.resolved.connect(self._on_flatpakref_resolved)
            self._flatpakref_resolve_thread.start()

        if self._settings.get("enable_aur", True):
            self._aur_popular_thread = AURPopularLoader()
            self._aur_popular_thread.finished.connect(self._on_aur_popular_loaded)
            self._aur_popular_thread.start()

        # Проверка обновлений AUR идёт всегда: enable_aur выключает только
        # автообновление, но установленные AUR-пакеты должны показывать
        # свои обновления в любом случае.
        self._aur_upgradable_loader = AURUpgradableLoader()
        self._aur_upgradable_loader.finished.connect(self._on_aur_upgradable_loaded)
        self._aur_upgradable_loader.start()

        self._load_repo_updates()

        # Программы из DEB/RPM (equestria-installer): их обновления — в разделе «Обновления»
        self.foreign_updates: list = []
        self._load_foreign_updates()

        # Пакеты из PyPI (equestria-pip) после обновления Python — пересобрать
        self.pypi_stale: list = []
        self._load_pypi_stale()

        self._flatpak_watcher = QFileSystemWatcher()
        flatpak_dir = os.path.dirname(FLATPAK_APPSTREAM)
        if os.path.exists(flatpak_dir):
            self._flatpak_watcher.addPath(flatpak_dir)
        self._flatpak_watcher.directoryChanged.connect(self._on_flatpak_dir_changed)

    def closeEvent(self, event):
        threads = [
            getattr(self, '_aur_search_thread', None),
            getattr(self, '_aur_popular_thread', None),
            getattr(self, '_aur_all_search_thread', None),
            getattr(self, '_aur_upgradable_loader', None),
            getattr(self, '_pacman_info_thread', None),
            getattr(self, 'loader', None),
            getattr(self, 'flatpak_loader', None),
        ]
        threads += getattr(self, '_screenshot_threads', [])
        for t in threads:
            if t is not None and t.isRunning():
                t.quit()
                t.wait(500)
        stop_all_threads()
        event.accept()

    def init_resources(self):
        self.custom_font_family = "sans-serif"
        f_path = os.path.join(self.base_path, "equestria_cyrillic.ttf")
        families = font_families(f_path)
        if families:
            self.custom_font_family = families[0]
            self.title_label.setFont(QFont(self.custom_font_family, 24))

        icon_path = os.path.join(self.base_path, "equestria-os-software-center.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        qss_path = os.path.join(self.base_path, "style.qss")
        if os.path.exists(qss_path):
            with open(qss_path, "r", encoding="utf-8") as f:
                # Qt's QSS url() treats a bare local path literally rather than
                # percent-decoding it, so %20-escaping spaces actually breaks
                # local file resolution (verified) -- pass the raw path.
                base = self.base_path.replace("\\", "/")
                qss = (f.read()
                       .replace("{{TITLE_FONT}}", f'"{self.custom_font_family}"')
                       .replace("{{BASE_PATH}}", base))
                kit_qt.style(self, qss)

    def discover_langs(self):
        locale_dir = os.path.join(self.base_path, "locales")
        if os.path.isdir(locale_dir):
            self.langs = sorted(f[:-5] for f in os.listdir(locale_dir) if f.endswith(".json"))
        if not self.langs:
            self.langs = ["en", "ru"]

    def refresh_system_status(self):
        try:
            res = subprocess.run(["pacman", "-Q"], capture_output=True, text=True)
            self.installed_versions = dict(line.split()[:2] for line in res.stdout.splitlines()
                                           if len(line.split()) >= 2)
            self.installed_packages = set(self.installed_versions)
            res_upd = subprocess.run(["pacman", "-Qu"], capture_output=True, text=True)
            self.local_upgradable = {line.split()[0] for line in res_upd.stdout.splitlines() if line}
            self.upgradable_packages = self.local_upgradable | self._pending_repo_updates()

            res_foreign = subprocess.run(["pacman", "-Qm"], capture_output=True, text=True)
            self.aur_installed = {}
            for line in res_foreign.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    self.aur_installed[parts[0]] = parts[1]

            self.flatpak_upgradable = set()
            if shutil.which("flatpak"):
                # Re-read the installed Flatpak apps too: this set used to be
                # filled only once, when the catalog loaded, so Install/Remove
                # buttons stayed stale after any later flatpak install/remove.
                res_inst = subprocess.run(
                    ["flatpak", "list", "--app", "--columns=application"],
                    capture_output=True, text=True
                )
                if res_inst.returncode == 0:
                    self.flatpak_installed = {
                        line.strip() for line in res_inst.stdout.splitlines() if line.strip()
                    }
                res_flat = subprocess.run(
                    ["flatpak", "list", "--updates", "--columns=application"],
                    capture_output=True, text=True
                )
                self.flatpak_upgradable = {
                    line.strip() for line in res_flat.stdout.splitlines() if line.strip()
                }
        except Exception:
            pass

    def _pending_repo_updates(self):
        """Обновления из checkupdates, которые ещё не поставлены (версия та же)."""
        return {name for name, (old, _new) in self.repo_updates.items()
                if self.installed_versions.get(name) == old}

    def _load_repo_updates(self):
        self._repo_updates_loader = RepoUpdatesLoader()
        self._repo_updates_loader.finished.connect(self._on_repo_updates_loaded)
        self._repo_updates_loader.start()

    def _on_repo_updates_loaded(self, updates):
        if updates is None:  # нет сети и т.п. — остаётся то, что видит pacman -Qu
            return
        self.repo_updates = updates
        self.upgradable_packages |= self._pending_repo_updates()
        self._apply_repo_versions()
        self.filter_store()

    def _apply_repo_versions(self):
        """Каталог читает локальную базу — версия в нём старая. Показываем ту,
        что встанет при обновлении (её нашёл checkupdates)."""
        for pkg in self.store_packages:
            if pkg.source_type == "pacman" and pkg.name in self.repo_updates:
                pkg.version = self.repo_updates[pkg.name][1]

    def event(self, e):
        # Fallback for anything the panel's on_done callback didn't catch --
        # e.g. an install that finished while the window was closed (its
        # process survives that, see install_panel.py) -- re-read system
        # state whenever the window regains focus.
        if e.type() == QEvent.Type.WindowActivate:
            self._refresh_status_throttled()
        return super().event(e)

    def _refresh_status_throttled(self):
        now = time.monotonic()
        if now - self._last_status_refresh < 10:
            return
        self._last_status_refresh = now

        old_aur_installed = dict(self.aur_installed)
        # pacman -Qu never sees AUR packages, so their upgradable flags
        # (found by yay at startup) must survive the refresh — but only
        # while the installed version is unchanged.
        aur_flagged = {n for n in self.upgradable_packages if n in old_aur_installed}
        self.refresh_system_status()
        self.upgradable_packages |= {
            n for n in aur_flagged
            if self.aur_installed.get(n) == old_aur_installed.get(n)
        }

        self.load_essentials_csv()
        if self.store_packages or self.aur_packages:
            self.filter_store()
        # Also refresh the open detail page, otherwise its Install/Remove
        # button keeps showing the old state after a change made elsewhere.
        if self.stacked_widget.currentIndex() == 2 and getattr(self.page_detail, "alts_dict", None):
            current = self.page_detail.alts_dict.get(self.page_detail.combo_source_selector.currentData())
            if current is not None:
                self.open_app_detail(current)

    def _compute_status(self, pkg):
        """Sets pkg.status from the current installed/upgradable system state."""
        if pkg.source_type == "pypi":   # в списке — только те, что надо пересобрать
            pkg.status = "upgradable" if any(u["name"] == pkg.name for u in self.pypi_stale) else "installed"
            return
        if pkg.source_type == "foreign":   # DEB/RPM: установлена (в этом списке — только с обновлением)
            pkg.status = "upgradable" if any(u["name"] == pkg.name for u in self.foreign_updates) else "installed"
            return
        if pkg.source_type == "flatpak":
            if pkg.app_id in self.flatpak_upgradable:
                pkg.status = "upgradable"
            elif pkg.app_id in self.flatpak_installed:
                pkg.status = "installed"
            else:
                pkg.status = "available"
            return
        if pkg.name in self.upgradable_packages:
            pkg.status = "upgradable"
        elif pkg.name in self.installed_packages:
            if pkg.source_type == "aur" and self._aur_version_newer(pkg.name, pkg.version):
                pkg.status = "upgradable"
            else:
                pkg.status = "installed"
        else:
            pkg.status = "available"

    def _aur_version_newer(self, name, rpc_version):
        """Fallback update check: AUR RPC version vs installed (pacman -Qm).

        Covers the window before/without `yay -Qu --aur` results.
        """
        installed = self.aur_installed.get(name)
        if not installed or not rpc_version or installed == rpc_version:
            return False
        key = (rpc_version, installed)
        cached = self._vercmp_cache.get(key)
        if cached is None:
            cached = False
            try:
                res = subprocess.run(["vercmp", rpc_version, installed],
                                     capture_output=True, text=True)
                cached = int(res.stdout.strip() or 0) > 0
            except Exception:
                pass
            self._vercmp_cache[key] = cached
        return cached

    # -------------------------------------------------------------------------
    # Localization
    # -------------------------------------------------------------------------

    def load_localizations(self):
        locale_dir = os.path.join(self.base_path, "locales")
        lang_file = os.path.join(locale_dir, f"{self.current_lang}.json")
        if not os.path.exists(lang_file):
            lang_file = os.path.join(locale_dir, "en.json")
        if os.path.exists(lang_file):
            with open(lang_file, encoding="utf-8") as f:
                self.localizations = json.load(f)
        else:
            self.localizations = {}

    def t(self, key):
        return self.localizations.get(key, key)

    # -------------------------------------------------------------------------
    # Essentials tab
    # -------------------------------------------------------------------------

    def load_essentials_csv(self):
        csv_path = os.path.join(self.base_path, "EquestriaApps.csv")
        if not os.path.exists(csv_path):
            return
        self.essentials_data = []
        cats = set()
        with open(csv_path, newline='', encoding='utf-8') as f:
            for row in csv.DictReader(f, delimiter=';'):
                app = EssentialData(row['PackageName'], row['DisplayName'],
                                    row['CategoryKey'], row['DescKey'])
                app.is_installed = (self.github_apps.is_installed(app.package_name, self.installed_packages)
                                    if self.github_apps.owns(app.package_name)
                                    else app.package_name in self.installed_packages)
                self.essentials_data.append(app)
                cats.add(app.category_key)

        self.cat_list.clear()
        item_all = QListWidgetItem(self.t("ui.all"))
        item_all.setData(Qt.ItemDataRole.UserRole, "All")
        self.cat_list.addItem(item_all)
        for c in sorted(cats):
            item = QListWidgetItem(
                self.t(c) if c in self.localizations else c.replace("cat.", "").capitalize()
            )
            item.setData(Qt.ItemDataRole.UserRole, c)
            self.cat_list.addItem(item)
        if self.stacked_widget.currentIndex() == 0:
            self.cat_list.setCurrentRow(0)
        self.render_essentials("All")

    def render_essentials(self, filter_cat_key="All"):
        while self.layout_essentials.count():
            item = self.layout_essentials.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for app in self.essentials_data:
            if filter_cat_key == "All" or app.category_key == filter_cat_key:
                app.display_desc = self.t(app.desc_key)
                row = EssentialAppRow(app, self.toggle_essential, self.t("ui.installed"))
                row.checkbox.blockSignals(True)
                row.checkbox.setChecked(app.package_name in self.selected_essentials)
                row.checkbox.blockSignals(False)
                self.layout_essentials.addWidget(row)

    def toggle_essential(self, app_data, is_checked):
        if is_checked:
            self.selected_essentials.add(app_data.package_name)
        else:
            self.selected_essentials.discard(app_data.package_name)
        self.update_install_button_text()

    def update_install_button_text(self):
        count = len(self.selected_essentials)
        txt = (self.t("ui.install_btn_sel").replace("{0}", str(count))
               if count > 0 else self.t("ui.install_btn_empty"))
        self.btn_install_essentials.setText(txt)
        self.btn_install_essentials.setEnabled(count > 0)

    # -------------------------------------------------------------------------
    # UI wiring
    # -------------------------------------------------------------------------

    def setup_logic(self):
        self.cat_list.itemClicked.connect(self.on_cat_clicked)
        self.store_nav.itemClicked.connect(self.on_store_nav_clicked)
        self.search_store.textChanged.connect(self._on_search_changed)
        self.combo_store.currentIndexChanged.connect(self.filter_store)
        self.combo_source.currentIndexChanged.connect(self._on_source_changed)
        self.btn_prev_page.clicked.connect(self.go_prev_page)
        self.btn_next_page.clicked.connect(self.go_next_page)
        self.btn_update_sys.clicked.connect(self.execute_system_update)
        self.btn_integrity_check.triggered.connect(self.execute_integrity_check)
        self.btn_cache_clean.triggered.connect(self.execute_cache_clean)
        self.btn_install_essentials.clicked.connect(self.install_selected_essentials)
        self.btn_refresh_db.clicked.connect(self.refresh_pacman_db)
        self.btn_refresh_db_banner.clicked.connect(self.refresh_pacman_db)

        self.btn_settings.clicked.connect(self.open_settings_dialog)

        self.page_detail = AppDetailWidget(self._go_back_from_detail)
        self.stacked_widget.addWidget(self.page_detail)

    def change_language(self):
        # Legacy stub preserved to avoid external reference disruptions
        pass

    def open_settings_dialog(self):
        dlg = SettingsDialog(
            parent=self,
            settings=self._settings,
            available_langs=self.langs,
            t=self.t,
            on_save=self._apply_settings,
        )
        dlg.exec()
        # Repository add/edit/remove writes to pacman.conf immediately (see
        # RepositoryManagerDialog / FileRepositoryStore), independent of this
        # dialog's own Save/Cancel -- so refresh regardless of dlg's result.
        self._refresh_source_combo_repos()

    def _apply_settings(self, new_settings: dict):
        old_enable_aur = self._settings.get("enable_aur", True)
        old_enable_flatpak = self._settings.get("enable_flatpak", True)

        self._settings = new_settings
        save_settings(self._settings)

        # Language payload updates tracking
        new_lang = resolve_language(new_settings, self.langs)
        if new_lang != self.current_lang:
            self.current_lang = new_lang
            self.load_localizations()
            self.update_ui_texts()
            self.load_essentials_csv()
            if self.store_packages:
                self.filter_store()


        # Source runtime validation tracking flags updates
        enable_aur = new_settings.get("enable_aur", True)
        enable_flatpak = new_settings.get("enable_flatpak", True)

        if enable_aur and not old_enable_aur:
            if not self._aur_popular_cached:
                self._aur_popular_thread = AURPopularLoader()
                self._aur_popular_thread.finished.connect(self._on_aur_popular_loaded)
                self._aur_popular_thread.start()
            self._aur_upgradable_loader = AURUpgradableLoader()
            self._aur_upgradable_loader.finished.connect(self._on_aur_upgradable_loaded)
            self._aur_upgradable_loader.start()
        elif not enable_aur and old_enable_aur:
            self._aur_popular_cached = []
            self._aur_query_cache = {}
            self.aur_packages = []
            self._rebuild_merged()
            self.filter_store()

        if enable_flatpak and not old_enable_flatpak:
            if shutil.which("flatpak") and os.path.exists(FLATPAK_APPSTREAM):
                self.flatpak_loader = FlatpakLoader()
                self.flatpak_loader.finished.connect(self.on_flatpak_loaded)
                self.flatpak_loader.start()
        elif not enable_flatpak and old_enable_flatpak:
            self.flatpak_packages = []
            self._rebuild_merged()
            self.filter_store()

    def update_ui_texts(self):
        self.cat_header.setText(self.t("ui.essentials_header"))
        self.store_header.setText(self.t("ui.store_header"))
        self.store_nav.item(0).setText(self.t("ui.nav_all_apps"))
        self.store_nav.item(1).setText(self.t("ui.source_updates"))
        self.btn_maintenance.setText(self.t("ui.maintenance"))
        self.btn_integrity_check.setText(self.t("ui.integrity_check"))
        self.apply_cache_btn_text()
        self.btn_update_sys.setText(self.t("ui.update_all"))
        self.search_store.setPlaceholderText(self.t("ui.search_placeholder"))
        self.btn_prev_page.setText(self.t("ui.prev_page"))
        self.btn_next_page.setText(self.t("ui.next_page"))
        self.store_loading_lbl.setText(self.t("ui.loading"))
        
        self.btn_settings.setText(self.t("ui.settings_btn"))
        self.btn_settings.setToolTip(self.t("settings.title"))
        for i in range(self.combo_store.count()):
            self.combo_store.setItemText(i, self.t("ui.storecat." + self.combo_store.itemData(i).lower()))

        self.combo_source.blockSignals(True)
        self.combo_source.setItemText(0, self.t("ui.source_all"))
        self.combo_source.setItemText(1, self.t("ui.source_pacman"))
        self.combo_source.setItemText(2, self.t("ui.source_aur"))
        self.combo_source.setItemText(3, self.t("ui.source_flatpak"))
        self.combo_source.setItemText(4, self.t("ui.source_updates"))
        self.combo_source.blockSignals(False)
        self.update_install_button_text()

        self.btn_refresh_db.setAccessibleName(self.t("ui.refresh_db_sidebar_btn"))
        self.btn_refresh_db.setToolTip(self.t("ui.refresh_db_tooltip"))
        self.btn_refresh_db_banner.setText(self.t("ui.refresh_db_btn"))
        if self.db_stale_banner.isVisible() and not self._db_refresh_running:
            self._check_db_staleness()

    def on_cat_clicked(self, item):
        self.store_nav.clearSelection()
        self.stacked_widget.setCurrentIndex(0)
        self.render_essentials(item.data(Qt.ItemDataRole.UserRole))

    def on_store_nav_clicked(self, item):
        """«Все программы» / «Обновления»: магазин с нужным фильтром источника."""
        self.cat_list.clearSelection()
        self.stacked_widget.setCurrentIndex(1)
        # индексы постоянных пунктов фильтра — см. _on_source_changed
        self.combo_source.setCurrentIndex({"all": 0, "updates": 4}[item.data(Qt.ItemDataRole.UserRole)])

    # -------------------------------------------------------------------------
    # Store data loading
    # -------------------------------------------------------------------------

    def _rebuild_merged(self):
        self._merged_packages = merge_packages(self.store_packages, self.flatpak_packages)
        if self._aur_popular_cached:
            pacman_names = {normalize_key(p.name) for p in self.store_packages}
            for aur_pkg in self._aur_popular_cached:
                if normalize_key(aur_pkg.name) not in pacman_names:
                    self._merged_packages.append(aur_pkg)

    def on_store_loaded(self, packages):
        self.store_packages = packages
        self._apply_repo_versions()
        self._rebuild_merged()
        self.store_loading_lbl.hide()
        self.filter_store()

    def on_flatpak_loaded(self, packages):
        self.flatpak_packages = packages
        try:
            res = subprocess.run(
                ["flatpak", "list", "--app", "--columns=application"],
                capture_output=True, text=True
            )
            self.flatpak_installed = {
                line.strip() for line in res.stdout.splitlines() if line.strip()
            }
        except Exception:
            self.flatpak_installed = set()
        self._rebuild_merged()
        if self._current_source in ("flatpak", "all"):
            self.filter_store()
        self._flatpak_catalog_ready = True
        if not self._pending_flatpakref_uri:
            self._open_pending_appstream_id()

    def _on_flatpakref_resolved(self, app_id):
        """Callback for FlatpakRefResolveThread — see start_loaders()."""
        self._pending_flatpakref_uri = None
        if not app_id:
            return
        self._pending_appstream_id = app_id
        if self._flatpak_catalog_ready:
            self._open_pending_appstream_id()

    def _open_pending_appstream_id(self):
        """Jump straight to the detail page for an "appstream://<id>" or
        "flatpak+https://.../foo.flatpakref" link the app was launched with
        (see __main__, utils.parse_appstream_uri and utils.parse_flatpakref_uri)."""
        app_id = self._pending_appstream_id
        if not app_id:
            return
        self._pending_appstream_id = None

        pkg = next((p for p in self.flatpak_packages if p.app_id == app_id), None)
        if pkg is None:
            target_key = normalize_key(app_id.split('.')[-1])
            pkg = next((p for p in self.flatpak_packages
                        if p.app_id and normalize_key(p.app_id.split('.')[-1]) == target_key),
                       None)

        if pkg is not None:
            self.open_app_detail(pkg)
        else:
            QMessageBox.warning(
                self, self.t("ui.flatpak_ref_not_found_title"),
                self.t("ui.flatpak_ref_not_found_body").format(name=app_id))

    def _on_flatpak_dir_changed(self, _path):
        if os.path.exists(FLATPAK_APPSTREAM):
            self.flatpak_loader = FlatpakLoader()
            self.flatpak_loader.finished.connect(self.on_flatpak_loaded)
            self.flatpak_loader.start()

    # -------------------------------------------------------------------------
    # Filtering / search
    # -------------------------------------------------------------------------

    # Fixed entries created in ui_software.py: All, Pacman, AUR, Flatpak, Updates.
    # Custom repositories (see pacman_repo.py) are appended after these, one
    # item per [section] the user added in Settings -> Manage Repositories.
    _FIXED_SOURCE_COUNT = 5

    def _refresh_source_combo_repos(self):
        try:
            repo_names = [r.name for r in FileRepositoryStore().list_repositories()]
        except RepositoryError:
            repo_names = []

        combo = self.combo_source
        current_index = combo.currentIndex()
        current_data = combo.itemData(current_index)  # None for the 5 fixed entries
        combo.blockSignals(True)
        while combo.count() > self._FIXED_SOURCE_COUNT:
            combo.removeItem(combo.count() - 1)
        for name in repo_names:
            combo.addItem(name, f"repo:{name}")

        if current_data:
            # Was on a custom-repo entry: keep it selected, unless that repo
            # was just removed, in which case fall back to "All".
            idx = combo.findData(current_data)
            combo.setCurrentIndex(idx if idx != -1 else 0)
            combo.blockSignals(False)
            if idx == -1:
                self._current_source = "all"
                self.filter_store()
            return
        # Was on one of the 5 fixed entries -- those keep their original
        # indices regardless of how many repo entries follow them.
        combo.setCurrentIndex(current_index)
        combo.blockSignals(False)

    def _on_source_changed(self, index):
        source_map = {0: "all", 1: "pacman", 2: "aur", 3: "flatpak", 4: "updates"}
        if index in source_map:
            self._current_source = source_map[index]
        else:
            self._current_source = self.combo_source.itemData(index) or "all"
        self.filter_store()

    def _on_search_changed(self, text):
        if self._current_source == "aur":
            if self._aur_debounce_timer:
                self._aur_debounce_timer.stop()
            self._aur_debounce_timer = QTimer()
            self._aur_debounce_timer.setSingleShot(True)
            self._aur_debounce_timer.timeout.connect(
                lambda: self._trigger_aur_search(text)
            )
            self._aur_debounce_timer.start(500)
        else:
            self.filter_store()
            if self._current_source == "all" and text.strip():
                if self._aur_debounce_timer:
                    self._aur_debounce_timer.stop()
                self._aur_debounce_timer = QTimer()
                self._aur_debounce_timer.setSingleShot(True)
                self._aur_debounce_timer.timeout.connect(
                    lambda t=text.strip(): self._trigger_aur_search_for_all(t)
                )
                self._aur_debounce_timer.start(600)

    def filter_store(self):
        source = self._current_source
        if source == "aur":
            query = self.search_store.text().strip()
            if query:
                self._trigger_aur_search(query)
            elif self._aur_popular_cached:
                self._on_aur_popular_loaded(self._aur_popular_cached)
            else:
                self._load_aur_popular()
            return
        if source == "flatpak":
            if not shutil.which("flatpak"):
                self._show_flatpak_bootstrap_prompt(no_binary=True)
                return
            if not self.flatpak_packages:
                if not os.path.exists(FLATPAK_APPSTREAM):
                    self._show_flatpak_bootstrap_prompt()
                    return
                self._show_store_message(self.t("ui.loading"))
                return
            self._filter_packages(self.flatpak_packages)
            return
        if source == "updates":
            self._filter_packages(self._merged_packages, source)
            return
        if source == "all":
            self._filter_packages(self._merged_packages, source)
            query = self.search_store.text().strip()
            if query and query in self._aur_query_cache:
                self._append_aur_to_all(self._aur_query_cache[query])
            return
        if source.startswith("repo:"):
            repo_name = source[len("repo:"):]
            self._filter_packages([p for p in self.store_packages if p.source == repo_name], source)
            return
        self._filter_packages(self.store_packages, source)

    @staticmethod
    def _norm(s):
        return s.lower().replace('-', ' ').replace('_', ' ').replace('.', ' ')

    def _filter_packages(self, packages, source="all"):
        query = self.search_store.text().lower().strip()
        query_norm = self._norm(query)
        cat = self.combo_store.currentData()
        self.filtered_store_packages = []

        for pkg in packages:
            self._compute_status(pkg)

            if source == "updates" and pkg.status != "upgradable":
                continue
            if query:
                name_norm = self._norm(pkg.name)
                desc_norm = self._norm(pkg.desc)
                if (query not in pkg.name.lower() and query_norm not in name_norm
                        and query not in pkg.desc.lower() and query_norm not in desc_norm):
                    continue
            if cat != "All" and pkg.category != cat:
                continue
            self.filtered_store_packages.append(pkg)

        if source == "updates":
            covered = {p.name for p in self.filtered_store_packages}
            for name, version in self.aur_installed.items():
                if name not in self.upgradable_packages or name in covered:
                    continue
                pkg = StoreData(name, version, "AUR package", "AUR", source_type="aur")
                pkg.status = "upgradable"
                pkg.category = guess_cat(name)
                self.filtered_store_packages.append(pkg)
            for u in self.foreign_updates:
                if query and query not in u["name"].lower():
                    continue
                pkg = StoreData(u["name"], u["latest"],
                                self.t("ui.foreign_desc").replace("{0}", u["installed"]), "DEB/RPM",
                                source_type="foreign")
                pkg.status = "upgradable"
                pkg.category = guess_cat(u["name"])
                self.filtered_store_packages.append(pkg)
            for u in self.pypi_stale:
                if query and query not in u["name"].lower():
                    continue
                pkg = StoreData(u["name"], u["version"], self.t("ui.pypi_rebuild_desc"), "PyPI",
                                source_type="pypi")
                pkg.status = "upgradable"
                pkg.category = guess_cat(u["name"])
                self.filtered_store_packages.append(pkg)

        self.current_page = 1
        self.render_store_page()

    # -------------------------------------------------------------------------
    # AUR helpers
    # -------------------------------------------------------------------------

    def _load_aur_popular(self):
        self._show_store_message(self.t("ui.loading"))
        self._aur_popular_thread = AURPopularLoader()
        self._aur_popular_thread.finished.connect(self._on_aur_popular_loaded)
        self._aur_popular_thread.start()

    def _on_aur_popular_loaded(self, pkgs):
        self._aur_popular_cached = pkgs
        if self._current_source == "aur" and not self.search_store.text().strip():
            for pkg in pkgs:
                self._compute_status(pkg)
            self.aur_packages = pkgs
            self.filtered_store_packages = list(pkgs)
            self.current_page = 1
            self.render_store_page()
        else:
            self._rebuild_merged()
            if self._current_source == "all":
                self.filter_store()

    def _load_foreign_updates(self):
        self._foreign_loader = ForeignUpdatesLoader()
        self._foreign_loader.loaded.connect(self._on_foreign_updates_loaded)
        self._foreign_loader.start()

    def _load_pypi_stale(self):
        self._pypi_loader = PypiRebuildLoader()
        self._pypi_loader.loaded.connect(self._on_pypi_stale_loaded)
        self._pypi_loader.start()

    def _on_pypi_stale_loaded(self, items):
        self.pypi_stale = items
        if self._current_source == "updates":
            self.filter_store()

    def _on_foreign_updates_loaded(self, items):
        self.foreign_updates = items
        if self._current_source == "updates":
            self.filter_store()

    def _on_aur_upgradable_loaded(self, pkgs):
        if pkgs:
            self.upgradable_packages |= pkgs
            self.filter_store()

    def _trigger_aur_search(self, query):
        if not query:
            self._show_store_message(self.t("ui.aur_placeholder"))
            return
        if query in self._aur_query_cache:
            self._on_aur_results(self._aur_query_cache[query], self._aur_search_gen, query)
            return
        self._aur_search_gen += 1
        gen = self._aur_search_gen
        self._aur_search_thread = AURSearchThread(query)
        self._aur_search_thread.finished.connect(
            lambda pkgs, g=gen, q=query: self._on_aur_results(pkgs, g, q)
        )
        self._aur_search_thread.start()

    def _on_aur_results(self, pkgs, gen, query=None):
        if query:
            self._aur_query_cache[query] = pkgs
        if gen != self._aur_search_gen or self._current_source != "aur":
            return
        for pkg in pkgs:
            self._compute_status(pkg)
        self.aur_packages = pkgs
        self.filtered_store_packages = list(pkgs)
        self.current_page = 1
        self.render_store_page()

    def _trigger_aur_search_for_all(self, query):
        if self._current_source != "all" or not query:
            return
        if query in self._aur_query_cache:
            self._append_aur_to_all(self._aur_query_cache[query])
            return
        self._aur_all_search_gen += 1
        gen = self._aur_all_search_gen
        self._aur_all_search_thread = AURSearchThread(query)
        self._aur_all_search_thread.finished.connect(
            lambda pkgs, g=gen, q=query: self._on_aur_results_for_all(pkgs, g, q)
        )
        self._aur_all_search_thread.start()

    def _on_aur_results_for_all(self, pkgs, gen, query):
        if gen != self._aur_all_search_gen or self._current_source != "all":
            return
        if query != self.search_store.text().strip():
            return
        self._aur_query_cache[query] = pkgs
        self._append_aur_to_all(pkgs)

    def _append_aur_to_all(self, aur_pkgs):
        if self._current_source != "all":
            return
        cat = self.combo_store.currentData()
        existing = {normalize_key(p.name) for p in self.filtered_store_packages}
        added = False
        for pkg in aur_pkgs:
            if normalize_key(pkg.name) not in existing:
                if cat != "All" and pkg.category != cat:
                    continue
                self._compute_status(pkg)
                self.filtered_store_packages.append(pkg)
                added = True
        if added:
            self.render_store_page()

    # -------------------------------------------------------------------------
    # Rendering
    # -------------------------------------------------------------------------

    def _show_store_message(self, msg):
        # store_loading_lbl must survive: update_ui_texts() calls setText on it
        while self.layout_store.count() > 0:
            item = self.layout_store.takeAt(0)
            if item.widget() and item.widget() != self.store_loading_lbl:
                item.widget().deleteLater()
        self.store_loading_lbl.hide()
        lbl = QLabel(msg)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kit_qt.style(lbl, "color: @subtext@; font-size: 16px;")
        self.layout_store.addWidget(lbl)
        self.lbl_page_info.setText("")
        self.btn_prev_page.setEnabled(False)
        self.btn_next_page.setEnabled(False)

    def _show_flatpak_bootstrap_prompt(self, no_binary=False):
        while self.layout_store.count() > 0:
            item = self.layout_store.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(12)

        if no_binary:
            lbl_title = QLabel(self.t("ui.flatpak_not_installed_title"))
            kit_qt.style(lbl_title, "color: @text@; font-size: 18px; font-weight: bold; background: transparent;")
            lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

            lbl_desc = QLabel(self.t("ui.flatpak_not_installed_desc"))
            kit_qt.style(lbl_desc, "color: @subtext@; font-size: 14px; background: transparent;")
            lbl_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_desc.setWordWrap(True)

            btn = QPushButton(self.t("ui.flatpak_install_btn"))
            btn.setObjectName("DetailActionBtn")
            btn.setFixedWidth(250)
            btn.setMinimumHeight(40)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(self._run_flatpak_install)
            layout.addWidget(lbl_title)
            layout.addWidget(lbl_desc)
            layout.addSpacing(20)
            layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignCenter)
        else:
            lbl_title = QLabel(self.t("ui.flatpak_not_setup"))
            kit_qt.style(lbl_title, "color: @text@; font-size: 18px; font-weight: bold; background: transparent;")
            lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

            lbl_desc = QLabel(self.t("ui.flatpak_init_desc"))
            kit_qt.style(lbl_desc, "color: @subtext@; font-size: 14px; background: transparent;")
            lbl_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_desc.setWordWrap(True)

            btn = QPushButton(self.t("ui.flatpak_init_btn"))
            btn.setObjectName("DetailActionBtn")
            btn.setFixedWidth(250)
            btn.setMinimumHeight(40)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(self._run_flatpak_bootstrap)
            layout.addWidget(lbl_title)
            layout.addWidget(lbl_desc)
            layout.addSpacing(20)
            layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.layout_store.addWidget(container)
        self.lbl_page_info.setText("")
        self.btn_prev_page.setEnabled(False)
        self.btn_next_page.setEnabled(False)

    def _run_flatpak_install(self):
        self._run_in_panel(
            self.t("ui.flatpak_init_btn"), "pkexec", ["pacman", "-S", "--noconfirm", "flatpak"],
            elevated=True, uses_pacman_db=True,
            on_done=lambda ok: self.filter_store() if ok else None,
        )

    def _run_flatpak_bootstrap(self):
        cmd = (
            "pkexec flatpak remote-add --if-not-exists flathub "
            "https://dl.flathub.org/repo/flathub.flatpakrepo && flatpak update -y"
        )
        self._run_in_panel(
            self.t("ui.flatpak_init_btn"), "bash", ["-c", cmd],
            elevated=False, uses_pacman_db=False,
            on_done=lambda ok: self.filter_store() if ok else None,
        )

    def render_store_page(self):
        while self.layout_store.count() > 0:
            item = self.layout_store.takeAt(0)
            if item.widget() and item.widget() != self.store_loading_lbl:
                item.widget().deleteLater()
        total = len(self.filtered_store_packages)
        if total == 0 and not self.store_loading_lbl.isVisible():
            key = "ui.no_updates" if self._current_source == "updates" else "ui.nothing_found"
            lbl = QLabel(self.t(key))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            kit_qt.style(lbl, "color: @subtext@; font-size: 16px;")
            self.layout_store.addWidget(lbl)
        pages = max(1, (total + self.items_per_page - 1) // self.items_per_page)
        start = (self.current_page - 1) * self.items_per_page
        for pkg in self.filtered_store_packages[start:start + self.items_per_page]:
            if pkg.status == "upgradable":
                txt = self.t("ui.update")
            elif pkg.status == "installed":
                txt = self.t("ui.installed")
            else:
                txt = self.t("ui.install")
            row = StoreAppRow(pkg, txt, self.install_package, on_row_click=self.open_app_detail)
            if pkg.status == "upgradable":
                kit_qt.style(row.btn_action, "background-color: @yellow@; color: @on_accent@;")
            elif pkg.status == "installed":
                row.btn_action.setEnabled(False)
            self.layout_store.addWidget(row)
        page_txt = (self.t("ui.page_info")
                    .replace("{0}", str(self.current_page))
                    .replace("{1}", str(pages))
                    .replace("{2}", str(total)))
        self.lbl_page_info.setText(page_txt)
        self.btn_prev_page.setEnabled(self.current_page > 1)
        self.btn_next_page.setEnabled(self.current_page < pages)

    def go_prev_page(self):
        if self.current_page > 1:
            self.current_page -= 1
            self.render_store_page()
            self.scroll_store.verticalScrollBar().setValue(0)

    def go_next_page(self):
        pages = (len(self.filtered_store_packages) + self.items_per_page - 1) // self.items_per_page
        if self.current_page < pages:
            self.current_page += 1
            self.render_store_page()
            self.scroll_store.verticalScrollBar().setValue(0)

    # -------------------------------------------------------------------------
    # App detail
    # -------------------------------------------------------------------------

    def open_app_detail(self, pkg_data):
        target_name = normalize_key(pkg_data.name)
        target_app_id = (normalize_key(pkg_data.app_id.split('.')[-1])
                         if pkg_data.app_id else target_name)

        alts = {pkg_data.source_type: pkg_data}

        if "pacman" not in alts:
            for p in self.store_packages:
                if normalize_key(p.name) in (target_name, target_app_id):
                    alts["pacman"] = p
                    break

        if "flatpak" not in alts:
            for p in self.flatpak_packages:
                p_key = normalize_key(p.app_id.split('.')[-1]) if p.app_id else ""
                if normalize_key(p.name) in (target_name, target_app_id) or \
                        p_key in (target_name, target_app_id):
                    alts["flatpak"] = p
                    break

        if "aur" not in alts:
            for p in self.aur_packages:
                if normalize_key(p.name) in (target_name, target_app_id):
                    alts["aur"] = p
                    break

        for p in alts.values():
            self._compute_status(p)

        self.page_detail.load_package_group(
            alts_dict=alts,
            default_source=pkg_data.source_type,
            t_func=self.t,
            installed_set=self.installed_packages,
            flatpak_installed_set=self.flatpak_installed,
            upgradable_set=self.upgradable_packages,
            flatpak_upgradable_set=self.flatpak_upgradable,
            on_install=self.install_package,
            on_remove=self.remove_package,
            on_source_changed=self._load_detail_content,
        )
        self.stacked_widget.setCurrentIndex(2)

    def _go_back_from_detail(self):
        self.stacked_widget.setCurrentIndex(1)

    def _load_detail_content(self, pkg_data):
        """Called whenever the source selector changes in the detail view."""
        self._load_detail_screenshots(pkg_data)
        self._load_pacman_desc_if_needed(pkg_data)

    def _load_pacman_desc_if_needed(self, pkg_data):
        """If the package is from Pacman and has a generic description, fetch it on-demand."""
        if pkg_data.source_type != "pacman":
            return
        if pkg_data.desc not in (_GENERIC_PACMAN_DESC, ""):
            return
        self._pacman_info_thread = PacmanInfoLoader(pkg_data.name)
        self._pacman_info_thread.finished.connect(
            lambda desc, p=pkg_data: self._on_pacman_desc_loaded(desc, p)
        )
        self._pacman_info_thread.start()

    def _on_pacman_desc_loaded(self, desc, pkg_data):
        if not desc:
            return
        pkg_data.desc = desc
        try:
            self.page_detail.lbl_desc.setText(desc)
        except RuntimeError:
            pass

    # -------------------------------------------------------------------------
    # Screenshots
    # -------------------------------------------------------------------------

    def _load_detail_screenshots(self, pkg_data):
        self._screenshot_threads = []
        self._screenshot_gen += 1
        gen = self._screenshot_gen
        self.page_detail.clear_screenshots()

        if pkg_data.source_type == "flatpak":
            if pkg_data.screenshot_urls:
                self._start_screenshot_downloads(pkg_data.screenshot_urls, gen)
            else:
                self.page_detail.show_no_screenshots(self.t)
        elif pkg_data.source_type == "aur":
            self.page_detail.show_no_screenshots(self.t)
        else:
            if pkg_data.screenshot_urls:
                self._start_screenshot_downloads(pkg_data.screenshot_urls, gen)
            else:
                loader = LocalAppStreamLoader(pkg_data.name)
                loader.finished.connect(
                    lambda urls, g=gen: self._on_local_appstream_loaded(urls, pkg_data, g)
                )
                loader.start()
                self._screenshot_threads.append(loader)

    def _on_local_appstream_loaded(self, urls, pkg_data, gen):
        if gen != self._screenshot_gen:
            return
        pkg_data.screenshot_urls = urls
        if urls:
            self._start_screenshot_downloads(urls, gen)
        else:
            self.page_detail.show_no_screenshots(self.t)

    def _start_screenshot_downloads(self, urls, gen):
        self.page_detail.clear_screenshots()
        for url in urls[:5]:
            lbl = self.page_detail.add_screenshot_placeholder()
            t = ScreenshotDownloadThread(url)
            t.done.connect(lambda u, path, l=lbl, g=gen: self._on_screenshot_done(u, path, l, g))
            t.start()
            self._screenshot_threads.append(t)

    def _on_screenshot_done(self, _url, path, lbl, gen):
        if gen != self._screenshot_gen:
            return
        if not path:
            try:
                lbl.setText("")
            except RuntimeError:
                pass
            return
        try:
            self.page_detail.set_screenshot_image(lbl, path)
        except RuntimeError:
            pass

    # -------------------------------------------------------------------------
    # Package actions
    # -------------------------------------------------------------------------

    def install_package(self, pkg):
        conflicts = None  # only pacman installs can offer to overwrite files
        if pkg.source_type == "pypi":
            # пересборка под новый Python: собирает equestria-pip, пароль — окном (pkexec)
            program, args, elevated = "equestria-pip", ["rebuild"], False
        elif pkg.source_type == "foreign":
            # DEB/RPM: скачивание с сайта производителя и установка — в equestria-installer
            # (он сам запрашивает пароль через pkexec)
            program, args, elevated = "equestria-installer", ["--update-foreign", pkg.name], False
        elif pkg.source_type == "aur":
            # By default yay shells out to plain 'sudo' for its privileged step,
            # which needs a real interactive terminal for the password prompt.
            # --sudo pkexec swaps that for the same graphical polkit prompt the
            # pacman branch below already uses, so this can run in the panel too.
            program, args, elevated = "yay", ["-S", "--noconfirm", "--sudo", "pkexec", pkg.name], False
        elif pkg.source_type == "flatpak":
            if getattr(pkg, 'status', '') == "upgradable":
                program, args, elevated = "flatpak", ["update", "-y", pkg.app_id], False
            else:
                scope = flathub_install_scope("flathub")
                args = ["install", "-y"] + ([scope] if scope else []) + ["flathub", pkg.app_id]
                program, elevated = "flatpak", False
        else:
            # Если обновление нашёл только checkupdates, локальная база старая и -S
            # переустановил бы ту же версию — тогда сначала синхронизация (-Sy).
            sync_db = pkg.name in self.repo_updates and pkg.name not in self.local_upgradable
            program, elevated = "pkexec", True
            args = self.install_policy.install_args(pkg.name, sync_db)
            conflicts = self.install_policy.conflict_resolver(pkg.name)

        title = self.t("install.title_installing").replace("{0}", pkg.name)
        self._run_in_panel(title, program, args, elevated,
                            uses_pacman_db=pkg.source_type != "flatpak",
                            on_done=lambda ok: self._on_package_action_done(pkg, ok),
                            conflicts=conflicts)

    def remove_package(self, pkg):
        if pkg.source_type == "foreign":
            bridge = "/usr/lib/equestria-installer/foreign_bridge.py"
            program, args, elevated = "pkexec", ["python3", bridge, "uninstall", pkg.name], True
        elif pkg.source_type == "flatpak":
            program, args, elevated = "flatpak", ["uninstall", "-y", pkg.app_id], False
        else:
            program, args, elevated = "pkexec", ["pacman", "-Rs", "--noconfirm", pkg.name], True

        title = self.t("install.title_removing").replace("{0}", pkg.name)
        self._run_in_panel(title, program, args, elevated,
                            uses_pacman_db=pkg.source_type != "flatpak",
                            on_done=lambda ok: self._on_package_action_done(pkg, ok))

    def _run_in_panel(self, title, program, args, elevated, uses_pacman_db=False, on_done=None,
                      conflicts=None):
        """Opens the progress panel and runs program+args in it. Returns the
        dialog so callers than need it (e.g. to disable a button while the
        panel is open) can hold onto it -- most callers can ignore it."""
        dlg = InstallProgressDialog(self, self.t, title, program, args, elevated, uses_pacman_db,
                                    conflicts=conflicts)
        self._active_installs.append(dlg)

        def _cleanup(_result):
            if dlg in self._active_installs:
                self._active_installs.remove(dlg)

        dlg.finished.connect(_cleanup)
        if on_done is not None:
            dlg.install_done.connect(on_done)
        dlg.show()
        return dlg

    def _on_package_action_done(self, pkg, success):
        if not success:
            return
        if pkg.source_type == "foreign":
            self.foreign_updates = [u for u in self.foreign_updates if u["name"] != pkg.name]
            self._load_foreign_updates()
        if pkg.source_type == "pypi":
            self.pypi_stale = []
            self._load_pypi_stale()
        self.refresh_system_status()
        self._compute_status(pkg)
        self.load_essentials_csv()
        if self.stacked_widget.currentIndex() == 2:
            self.open_app_detail(pkg)
        else:
            self.filter_store()

    def install_selected_essentials(self):
        if not self.selected_essentials or self._essentials_installing:
            return
        self._essentials_installing = True
        self.btn_install_essentials.setEnabled(False)

        # Каждая строка CSV может содержать несколько имён через пробел
        # (напр. "nvidia-utils lib32-nvidia-utils") — разворачиваем в плоский список.
        names = []
        for entry in self.selected_essentials:
            names.extend(entry.split())

        def _classify():
            official, aur, github = [], [], []
            for name in names:
                if self.github_apps.owns(name):
                    github.append(self.github_apps.key_of(name))
                    continue
                r = subprocess.run(["pacman", "-Si", name], capture_output=True)
                (official if r.returncode == 0 else aur).append(name)
            self.essentials_classified.emit(official, aur, github)

        threading.Thread(target=_classify, daemon=True).start()

    def _on_essentials_classified(self, official: list, aur: list, github: list):
        self._essentials_installing = False
        self.update_install_button_text()

        # Обычные пакеты и AUR ставятся РАЗНЫМИ менеджерами: pacman не знает
        # об AUR-именах и обрывает ВСЮ транзакцию, если среди целей есть хоть
        # одно неизвестное (проверено: 'pacman -S unityhub krita' не поставит
        # даже krita). Поэтому — два отдельных шага в одном запуске панели.
        steps = []
        if official:
            steps.append(
                "echo '==> Installing from official repositories...'; echo; "
                f"pkexec pacman -S --noconfirm {' '.join(official)}; echo; "
            )
        if aur:
            steps.append(
                "echo '==> Installing from AUR...'; echo; "
                f"yay -S --noconfirm --sudo pkexec {' '.join(aur)}; echo; "
            )
        if github:
            # Из GitHub Releases в ~/.local — без root, поэтому не pkexec.
            installer = os.path.join(self.base_path, "github_installer.py")
            steps.append(
                "echo '==> Installing from GitHub Releases...'; echo; "
                f"python3 -I '{installer}' install {' '.join(github)}; echo; "
            )
        if not steps:
            return
        cmd = "".join(steps)

        def _on_essentials_done(ok):
            self.refresh_system_status()
            self.load_essentials_csv()
            self.render_essentials()

        self._run_in_panel(
            self.t("ui.install_btn_sel").replace("{0}", str(len(official) + len(aur) + len(github))),
            "bash", ["-c", cmd], elevated=False, uses_pacman_db=True,
            on_done=_on_essentials_done,
        )

    def execute_integrity_check(self):
        cmd = (
            "echo '[1/2] Pacman + AUR packages (pacman -Qkk)...'; echo; "
            "result=$(pacman -Qkk 2>&1 | grep -v ': 0 missing files, 0 altered files'); "
            "if [ -z \"$result\" ]; then "
            "  echo 'All pacman/AUR files are intact.'; "
            "else "
            "  echo 'Issues found:'; echo; echo \"$result\"; "
            "fi; "
            "echo; "
            "if command -v flatpak >/dev/null 2>&1; then "
            "  echo '[2/2] Flatpak (flatpak repair --user)...'; echo; "
            "  flatpak repair --user; "
            "else "
            "  echo '[2/2] Flatpak not installed, skipping.'; "
            "fi"
        )
        self._run_in_panel(
            self.t("ui.integrity_check"), "bash", ["-c", cmd],
            elevated=False, uses_pacman_db=False,
        )

    def fmt_size(self, n):
        units = {"ru": ["Б", "КБ", "МБ", "ГБ"],
                 "uk": ["Б", "КБ", "МБ", "ГБ"]}.get(self.current_lang, ["B", "KB", "MB", "GB"])
        size = float(n)
        unit = units[0]
        for unit in units:
            if size < 1024 or unit == units[-1]:
                break
            size /= 1024
        return f"{int(size)} {unit}" if unit == units[0] else f"{size:.1f} {unit}"

    @staticmethod
    def calc_cache_size():
        """Суммарный размер кэша пакетов: /var/cache/pacman/pkg + ~/.cache/yay."""
        total = 0
        try:
            with os.scandir("/var/cache/pacman/pkg") as it:
                for e in it:
                    try:
                        if e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
        yay_dir = os.path.expanduser("~/.cache/yay")
        for root, dirs, files in os.walk(yay_dir, onerror=lambda e: None):
            for f in files:
                try:
                    total += os.lstat(os.path.join(root, f)).st_size
                except OSError:
                    pass
        return total

    def refresh_cache_size(self):
        threading.Thread(
            target=lambda: self.cache_size_ready.emit(self.calc_cache_size()),
            daemon=True).start()

    def on_cache_size_ready(self, size):
        self._cache_size = size
        self.apply_cache_btn_text()

    def apply_cache_btn_text(self):
        if self._cache_size:
            self.btn_cache_clean.setText(
                self.t("ui.cache_clean_size").replace("{0}", self.fmt_size(self._cache_size)))
        else:
            self.btn_cache_clean.setText(self.t("ui.cache_clean"))

    def execute_cache_clean(self):
        # Обычная очистка оставляет копии установленных версий (у pacman это
        # страховка для отката без интернета) — поэтому даём выбор режима.
        box = QMessageBox(self)
        box.setWindowTitle(self.t("ui.cache_clean"))
        size_txt = self.fmt_size(self._cache_size) if self._cache_size else "?"
        box.setText(self.t("cache.mode_text").replace("{0}", size_txt))
        btn_normal = box.addButton(self.t("cache.mode_normal"), QMessageBox.ButtonRole.AcceptRole)
        btn_full = box.addButton(self.t("cache.mode_full"), QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton(self.t("ui.cancel"), QMessageBox.ButtonRole.RejectRole)
        # Системный QMessageBox светлый — натягиваем стили приложения (см. style.qss)
        btn_normal.setObjectName("DetailActionBtn")
        btn_full.setObjectName("CacheCleanBtn")
        btn_cancel.setObjectName("DetailBackBtn")
        for b in (btn_normal, btn_full, btn_cancel):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumSize(110, 36)
            # QSS по objectName не применится без переполировки: имя задано после создания
            b.style().unpolish(b)
            b.style().polish(b)
        box.exec()
        if box.clickedButton() is not btn_normal and box.clickedButton() is not btn_full:
            return

        if box.clickedButton() is btn_full:
            # Полная: весь кэш pacman, включая копии установленных пакетов
            pacman_step = (
                "if command -v paccache >/dev/null 2>&1; then "
                "  pkexec bash -c 'rm -rf /var/cache/pacman/pkg/download-*; paccache -rvk0'; "
                "else "
                # pacman -Scc --noconfirm отвечает на вопрос по умолчанию «нет» — не подходит
                "  pkexec bash -c 'rm -rf /var/cache/pacman/pkg/download-*; "
                "find /var/cache/pacman/pkg -maxdepth 1 -type f -name \"*.pkg.tar*\" -delete'; "
                "fi; "
            )
        else:
            pacman_step = (
                "if command -v paccache >/dev/null 2>&1; then "
                "  pkexec bash -c 'rm -rf /var/cache/pacman/pkg/download-*; paccache -rvk2; paccache -rvuk0'; "
                "else "
                "  pkexec bash -c 'rm -rf /var/cache/pacman/pkg/download-*; pacman -Sc --noconfirm'; "
                "fi; "
            )

        cmd = (
            "echo '=== Package Cache Cleanup ==='; echo; "
            "echo '[1/3] Pacman cache...'; "
            + pacman_step +
            "echo; "
            "if command -v yay >/dev/null 2>&1; then "
            "  echo '[2/3] AUR build cache (yay)...'; "
            "  yay -Sc --noconfirm --sudo pkexec; "
            "  echo 'Removing yay build directory (~/.cache/yay)...'; "
            "  rm -rf ~/.cache/yay/; echo 'Done.'; echo; "
            "else "
            "  echo '[2/3] yay not found, skipping AUR cache.'; echo; "
            "fi; "
            "if command -v flatpak >/dev/null 2>&1; then "
            "  echo '[3/3] Flatpak unused runtimes...'; "
            "  flatpak uninstall --unused -y; echo; "
            "else "
            "  echo '[3/3] Flatpak not installed, skipping.'; echo; "
            "fi; "
            "echo 'All done!'"
        )
        self._run_in_panel(
            self.t("ui.cache_clean"), "bash", ["-c", cmd],
            elevated=False, uses_pacman_db=False,
            on_done=lambda _ok: self.refresh_cache_size(),
        )

    def execute_system_update(self):
        do_pacman = self._settings.get("update_pacman", True)
        do_aur = self._settings.get("update_aur", True) and self._settings.get("enable_aur", True)
        do_flatpak = (self._settings.get("update_flatpak", True)
                      and self._settings.get("enable_flatpak", True))
        do_foreign = self._settings.get("update_foreign", True) and os.path.exists(ForeignUpdatesLoader.CLI_MODULE)

        steps = []
        step_n = 0

        if do_pacman:
            step_n += 1
            steps.append(
                f"echo '==> [{step_n}] Updating official repositories (pacman)...'; echo; "
                "LOG=$(mktemp /tmp/equestria_update.XXXXXX.log); "
                "pkexec pacman -Syu --noconfirm 2>&1 | tee \"$LOG\"; "
                "EXIT=${PIPESTATUS[0]}; "
                "if [ $EXIT -ne 0 ] && grep -qE "
                "'Operation too slow|failed to retrieve|не удалось получить' \"$LOG\"; then "
                "  echo; echo '==> Mirror failure detected. Re-ranking mirrors...'; "
                "  COUNTRY=$(curl -s --max-time 5 https://ipinfo.io/country 2>/dev/null | tr -d '\\n\\r'); "
                "  [ -z \"$COUNTRY\" ] && COUNTRY='DE,US,FR,GB'; "
                "  pkexec pg-rankmirrors-backend rank \"$COUNTRY\" "
                "    && echo '==> Mirrors updated. Retrying...' || true; "
                "  echo; pkexec pacman -Syu --noconfirm 2>&1 | tee \"$LOG\"; EXIT=${PIPESTATUS[0]}; "
                "fi; "
                "if [ $EXIT -ne 0 ] && grep -q 'are in conflict' \"$LOG\"; then "
                "  echo; echo '==> Package conflict detected. Resolving automatically...'; "
                "  CONFLICT_PKGS=$(grep -oP '(?<=Remove )[^?]+' \"$LOG\" | tr -d ' ' | tr '\\n' ' '); "
                "  if [ -n \"$CONFLICT_PKGS\" ]; then "
                "    pkexec pacman -Rdd --noconfirm $CONFLICT_PKGS; "
                "    echo '==> Retrying update...'; echo; "
                "    pkexec pacman -Syu --noconfirm 2>&1 | tee \"$LOG\"; "
                "  fi; "
                "fi; "
                "rm -f \"$LOG\"; echo; "
                # пришёл новый Python — пакеты из PyPI (equestria-pip) пересобрать сразу
                "if command -v equestria-pip >/dev/null 2>&1; then "
                "  if [ -n \"$(equestria-pip stale)\" ]; then "
                "    echo '==> Rebuilding PyPI packages for the new Python (equestria-pip)...'; echo; "
                "    equestria-pip rebuild; echo; "
                "  fi; "
                "fi; "
            )

        if do_aur:
            step_n += 1
            steps.append(
                f"echo '==> [{step_n}] Updating AUR packages (yay)...'; echo; "
                "if command -v yay >/dev/null 2>&1; then "
                "  AUR_PKGS=$(yay -Qua 2>/dev/null | awk '{print $1}'); "
                "  if [ -n \"$AUR_PKGS\" ]; then "
                "    for pkg in $AUR_PKGS; do "
                "      echo \"-- $pkg\"; "
                "      yay -S --noconfirm --sudo pkexec \"$pkg\" "
                "        || echo \"==> Warning: $pkg skipped (build/dependency error)\"; "
                "      echo; "
                "    done; "
                "  else "
                "    echo 'AUR packages are up to date.'; "
                "  fi; "
                "else "
                "  echo 'yay not found — skipping AUR update.'; "
                "fi; echo; "
            )

        if do_flatpak:
            step_n += 1
            steps.append(
                f"echo '==> [{step_n}] Updating Flatpak apps...'; echo; "
                "if command -v flatpak >/dev/null 2>&1; then "
                "  flatpak update -y; "
                "else "
                "  echo 'flatpak not installed — skipping.'; "
                "fi; echo; "
            )

        if do_foreign:
            step_n += 1
            steps.append(
                f"echo '==> [{step_n}] Updating DEB/RPM apps (equestria-installer)...'; echo; "
                "equestria-installer --update-foreign; echo; "
            )

        if not steps:
            QMessageBox.information(self, self.t("ui.update_all"),
                                     self.t("ui.update_no_sources"))
            return

        cmd = "".join(steps) + "echo 'All done!'"
        self._run_in_panel(
            self.t("ui.update_all"), "bash", ["-c", cmd],
            elevated=False, uses_pacman_db=True,
        )


def _install_crash_guards():
    """PyQt6 calls abort() on any unhandled exception inside a slot/callback,
    which kills the window silently while a running install (a detached
    process) carries on. Log the exception instead and keep the app alive."""
    import faulthandler
    import traceback
    log_dir = os.path.expanduser("~/.cache/equestria-os-software-center")
    log_path = os.path.join(log_dir, "crash.log")
    try:
        os.makedirs(log_dir, exist_ok=True)
        fh = open(log_path, "a", buffering=1)
        faulthandler.enable(file=fh)
    except OSError:
        fh = None

    def _hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        sys.stderr.write(text)
        if fh:
            try:
                fh.write(time.strftime("%F %T ") + text)
            except OSError:
                pass

    sys.excepthook = _hook
    threading.excepthook = lambda a: _hook(a.exc_type, a.exc_value, a.exc_traceback)


if __name__ == "__main__":
    _install_crash_guards()
    app = QApplication(sys.argv)
    kit_qt.ThemeManager(app)  # общая тема Equestria OS: следит за переключателем персонажей
    app.setDesktopFileName("equestria-os-software-center")

    pending_appstream_id = None
    pending_flatpakref_uri = None
    for arg in sys.argv[1:]:
        app_id = parse_appstream_uri(arg)
        if app_id:
            pending_appstream_id = app_id
            break
        if arg.startswith(FLATPAKREF_SCHEMES):
            # Resolved on a background thread once the window is up (see
            # main_app.start_loaders) — a network fetch here would delay the
            # window appearing at all.
            pending_flatpakref_uri = arg
            break
        if arg.lower().endswith(".flatpakref") and os.path.isfile(arg):
            # Local file, no network needed — resolve inline.
            app_id = parse_flatpakref_uri(arg)
            if app_id:
                pending_appstream_id = app_id
            break

    win = main_app(pending_appstream_id=pending_appstream_id,
                    pending_flatpakref_uri=pending_flatpakref_uri)
    win.showMaximized()   # сразу на весь экран: каталог в маленьком окне смотрится тесно
    sys.exit(app.exec())