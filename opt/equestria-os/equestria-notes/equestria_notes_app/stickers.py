"""notes: stickers — заметки, прикреплённые к экрану поверх всех окон.

Наклейки живут в отдельном процессе (`equestria-notes --stickers`): им не нужно
главное окно, и они остаются на экране, когда оно закрыто. На Wayland каждая
наклейка — поверхность wlr-layer-shell (слой top), меню остаются обычными. Такая наклейка не
перекрывается другими окнами, не прячется по «Свернуть все», не попадает в
Alt+Tab и на панель задач; убирает её только её собственный крестик.
Полноэкранные окна (игры, видео) KWin по-прежнему кладёт поверх.

Текст правится прямо на наклейке и сохраняется в тот же .md-файл; если файл
изменили снаружи (главное окно, другой редактор), наклейка перечитывает его.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
from pathlib import Path
from PyQt6 import sip
from PyQt6.QtCore import QEvent, QMargins, QObject, QPoint, QProcess, QRectF, QSize, QTimer, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QScreen
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout, QWidget
from equestria_kit.autostart import Autostart
from .localization import catalog, live_i18n, tr
from .paths import CONFIG
from .rich_editor import RichEdit
from .storage import note_title, read_text, write_text
from .style import THEME

APP_ID = "equestria-notes-stickers"
STORE = CONFIG.parent / "stickers.json"
MAIN_SCRIPT = Path(__file__).resolve().parents[1] / "equestria_notes.py"
DEFAULT_SIZE = QSize(320, 260)
MIN_SIZE = QSize(200, 140)


def pin_note(path: str) -> bool:
    """Из главного окна: прикрепить заметку. Запускает процесс наклеек; если он
    уже работает, новая копия передаст ему путь и сразу завершится."""
    return QProcess.startDetached(sys.executable, [str(MAIN_SCRIPT), "--stickers", "--pin", os.path.abspath(path)])[0]


# ---------------------------------------------------------------- хранилище
class StickerStore:
    """Список наклеек: путь заметки, экран, положение и размер (stickers.json)."""

    def __init__(self, path: Path = STORE):
        self.path = path
        self.entries: list[dict] = []

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = []
        self.entries = [self._clean(e) for e in data if isinstance(e, dict) and isinstance(e.get("path"), str)]

    @staticmethod
    def _clean(e: dict) -> dict:
        def num(k, d):
            v = e.get(k)
            return int(v) if isinstance(v, (int, float)) else d
        return {"path": e["path"], "screen": e.get("screen") if isinstance(e.get("screen"), str) else "",
                "x": num("x", 40), "y": num("y", 40),
                "w": max(MIN_SIZE.width(), num("w", DEFAULT_SIZE.width())),
                "h": max(MIN_SIZE.height(), num("h", DEFAULT_SIZE.height()))}

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp~")
            tmp.write_text(json.dumps(self.entries, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def find(self, path: str) -> dict | None:
        return next((e for e in self.entries if e["path"] == path), None)

    def add(self, entry: dict) -> None:
        self.entries.append(entry)
        self.save()

    def remove(self, path: str) -> None:
        self.entries = [e for e in self.entries if e["path"] != path]
        self.save()


# ---------------------------------------------------------------- как держаться поверх окон
class Placement:
    """Стратегия: как наклейка встаёт поверх окон и как её двигают.
    Координаты — относительно левого верхнего угла экрана."""

    def prepare(self, w: QWidget) -> None:
        raise NotImplementedError

    def place(self, w: QWidget, screen: QScreen, pos: QPoint) -> None:
        raise NotImplementedError

    def position(self, w: QWidget) -> QPoint:
        raise NotImplementedError

    def begin_move(self, w: QWidget) -> bool:
        """True — перемещение взял на себя композитор (дальше move_by не нужен)."""
        return False

    def move_by(self, w: QWidget, delta: QPoint) -> bool:
        """False — сдвиг пропущен (предыдущий ещё не применён), событие не учитывать."""
        raise NotImplementedError

    @staticmethod
    def clamp(w: QWidget, pos: QPoint) -> QPoint:
        """Наклейка целиком остаётся на экране — шапка и крестик всегда видны."""
        scr = w.screen() or QGuiApplication.primaryScreen()
        g = scr.availableGeometry() if scr else None
        if g is None:
            return QPoint(max(0, pos.x()), max(0, pos.y()))
        x = min(max(0, pos.x()), max(0, g.width() - w.width()))
        y = min(max(0, pos.y()), max(0, g.height() - w.height()))
        return QPoint(x, y)


class FrameShownFilter(QObject):
    """Ловит UpdateRequest окна: Qt присылает его, когда композитор показал кадр."""

    def __init__(self, on_frame):
        super().__init__()
        self._on_frame = on_frame

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.UpdateRequest:
            self._on_frame(obj)
        return False


class LayerShellPlacement(Placement):
    """Wayland: слой top протокола wlr-layer-shell через библиотеку layer-shell-qt.
    У неё нет Python-привязок, поэтому объект LayerShellQt::Window берётся через
    ctypes, а настраивается обычными Qt-свойствами (они объявлены в его metaObject)."""
    LIB = "libLayerShellQtInterface.so.6"
    GET = "_ZN12LayerShellQt6Window3getEP7QWindow"   # LayerShellQt::Window::get(QWindow*)
    SET_MARGINS = "_ZN12LayerShellQt6Window10setMarginsERK8QMargins"   # Window::setMargins(const QMargins&)
    ANCHOR_TOP, ANCHOR_LEFT = 1, 4
    LAYER_TOP = 2
    KEYBOARD_ON_DEMAND = 2

    FRAME_TIMEOUT_MS = 120

    def __init__(self, fns):
        self._get, self._set_margins = fns
        self._layers: dict[int, QObject] = {}
        self._waiting: dict[int, QTimer] = {}   # окно ждёт кадра с новым положением
        self._by_handle: dict[int, int] = {}    # адрес C++ QWindow → id(наклейки)
        self._frames = FrameShownFilter(self._frame_shown)

    @classmethod
    def _load(cls):
        try:
            lib = ctypes.CDLL(cls.LIB)
            get, set_margins = getattr(lib, cls.GET), getattr(lib, cls.SET_MARGINS)
        except (OSError, AttributeError):
            return None
        get.restype, get.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        set_margins.restype, set_margins.argtypes = None, [ctypes.c_void_p, ctypes.c_void_p]
        return get, set_margins

    @classmethod
    def available(cls) -> "LayerShellPlacement | None":
        """После QApplication: Qt действительно работает через Wayland."""
        if QGuiApplication.platformName() != "wayland":
            return None
        fns = cls._load()
        return cls(fns) if fns is not None else None

    def _layer(self, w: QWidget) -> QObject:
        return self._layers[id(w)]

    def prepare(self, w: QWidget) -> None:
        # Слой включается только для этого окна (Window::get сам ставит ему
        # интеграцию layer-shell). Не через QT_WAYLAND_SHELL_INTEGRATION на весь
        # процесс: тогда и меню правой кнопки становилось слоем — на весь экран.
        w.winId()   # создаёт QWindow; сама поверхность появится при show()
        ptr = self._get(sip.unwrapinstance(w.windowHandle()))
        lw = sip.wrapinstance(ptr, QObject)
        lw.setProperty("scope", "equestria-notes-sticker")
        lw.setProperty("layer", self.LAYER_TOP)
        lw.setProperty("anchors", self.ANCHOR_TOP | self.ANCHOR_LEFT)
        lw.setProperty("keyboardInteractivity", self.KEYBOARD_ON_DEMAND)
        lw.setProperty("activateOnShow", False)
        self._layers[id(w)] = lw
        # id() обёртки PyQt не годится: обёртка окна, созданного в C++, пересоздаётся
        self._by_handle[sip.unwrapinstance(w.windowHandle())] = id(w)
        w.windowHandle().installEventFilter(self._frames)
        w.destroyed.connect(lambda *_, k=id(w): self._forget(k))

    def _forget(self, k: int) -> None:
        self._layers.pop(k, None)
        t = self._waiting.pop(k, None)
        if t is not None:
            t.stop()

    def place(self, w: QWidget, screen: QScreen, pos: QPoint) -> None:
        if screen is not None:
            w.setScreen(screen)
        self._set_pos(w, pos)

    def _set_pos(self, w: QWidget, pos: QPoint) -> None:
        # setProperty("margins") молча не срабатывает (QMargins из PyQt не совпадает
        # с типом свойства) — зовём сеттер напрямую: setMargins(const QMargins&)
        p = self.clamp(w, pos)
        m = QMargins(p.x(), p.y(), 0, 0)
        self._set_margins(sip.unwrapinstance(self._layer(w)), sip.unwrapinstance(m))

    def position(self, w: QWidget) -> QPoint:
        m = self._layer(w).property("margins")
        return QPoint(m.left(), m.top()) if isinstance(m, QMargins) else QPoint(0, 0)

    def move_by(self, w: QWidget, delta: QPoint) -> bool:
        # Мышь сообщает координаты относительно наклейки, а новое положение композитор
        # применяет только с кадром. События, пришедшие до этого, ещё в старых
        # координатах — каждое повторило бы тот же сдвиг (наклейка «разгонялась»
        # и улетала). Поэтому новый сдвиг — только после кадра с предыдущим.
        k = id(w)
        if k in self._waiting:
            return False
        self._set_pos(w, self.position(w) + delta)
        t = QTimer(singleShot=True, interval=self.FRAME_TIMEOUT_MS)   # если кадр не придёт
        t.timeout.connect(lambda: self._waiting.pop(k, None))
        self._waiting[k] = t
        w.repaint()                       # коммит поверхности с новыми отступами
        w.windowHandle().requestUpdate()  # UpdateRequest придёт после показа этого кадра
        t.start()
        return True

    def _frame_shown(self, handle) -> None:
        t = self._waiting.pop(self._by_handle.get(sip.unwrapinstance(handle), -1), None)
        if t is not None:
            t.stop()


class FloatingPlacement(Placement):
    """X11 или нет layer-shell-qt: обычное окно без рамки с флагом «поверх всех»."""

    def prepare(self, w: QWidget) -> None:
        w.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)

    def place(self, w: QWidget, screen: QScreen, pos: QPoint) -> None:
        if screen is not None:
            w.setScreen(screen)
        origin = screen.geometry().topLeft() if screen is not None else QPoint(0, 0)
        w.move(origin + self.clamp(w, pos))

    def position(self, w: QWidget) -> QPoint:
        scr = w.screen()
        return w.pos() - (scr.geometry().topLeft() if scr else QPoint(0, 0))

    def begin_move(self, w: QWidget) -> bool:
        h = w.windowHandle()
        return bool(h and h.startSystemMove())

    def move_by(self, w: QWidget, delta: QPoint) -> bool:
        w.move(w.pos() + delta)
        return True


# ---------------------------------------------------------------- виджеты наклейки
class StickerText(RichEdit):
    """Тот же визуальный редактор заметок, но с узкими полями — наклейка маленькая."""
    TEXT_WIDTH = 2000
    SIDE_MIN, TOP, BOTTOM = 4, 2, 8

    def __init__(self, sticker: "StickerWindow"):
        super().__init__()
        self.sticker = sticker

    def contextMenuEvent(self, e) -> None:
        menu = self.createStandardContextMenu(e.pos())
        menu.addSeparator()
        self.sticker.add_actions(menu)
        menu.exec(e.globalPos())
        menu.deleteLater()


class DragHandle(QWidget):
    """Шапка наклейки: за неё наклейку перетаскивают."""

    def __init__(self, sticker: "StickerWindow"):
        super().__init__(sticker)
        self.sticker = sticker
        self._press: QPoint | None = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(e)
        if self.sticker.placement.begin_move(self.sticker):
            self._press = None
            self.sticker.moved_by_system()
            return
        self._press = self.mapTo(self.sticker, e.position().toPoint())
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e) -> None:
        if self._press is None:
            return
        # точка нажатия относительно наклейки: пока наклейка едет за мышью,
        # разница и есть сдвиг (глобальных координат на Wayland нет)
        delta = self.mapTo(self.sticker, e.position().toPoint()) - self._press
        if delta.manhattanLength():
            self.sticker.placement.move_by(self.sticker, delta)

    def mouseReleaseEvent(self, e) -> None:
        if self._press is not None:
            self._press = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.sticker.geometry_changed()

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        self.sticker.add_actions(menu)
        menu.exec(e.globalPos())
        menu.deleteLater()


class ResizeGrip(QWidget):
    """Уголок справа внизу: тянуть — менять размер (левый верхний угол стоит на месте)."""
    SIZE = 16

    def __init__(self, sticker: "StickerWindow"):
        super().__init__(sticker)
        self.sticker = sticker
        self._offset: QPoint | None = None
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        live_i18n.call(self.setToolTip, tr("stickers.resize"))

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            p = self.mapTo(self.sticker, e.position().toPoint())
            self._offset = QPoint(self.sticker.width(), self.sticker.height()) - p

    def mouseMoveEvent(self, e) -> None:
        if self._offset is None:
            return
        p = self.mapTo(self.sticker, e.position().toPoint()) + self._offset
        self.sticker.resize(max(MIN_SIZE.width(), p.x()), max(MIN_SIZE.height(), p.y()))

    def mouseReleaseEvent(self, e) -> None:
        if self._offset is not None:
            self._offset = None
            self.sticker.geometry_changed()

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(THEME["subtext"]), 1.5))
        s = self.SIZE
        for k in (4, 8, 12):
            p.drawLine(s - 2, s - 2 - k, s - 2 - k, s - 2)


class StickerWindow(QWidget):
    """Одна наклейка: шапка с названием и крестиком + редактор текста заметки."""
    RADIUS = 12

    def __init__(self, board: "StickerBoard", entry: dict, placement: Placement):
        super().__init__(None, Qt.WindowType.FramelessWindowHint)
        self.board, self.entry, self.placement = board, entry, placement
        self.path = entry["path"]
        self.mtime = 0.0
        self.dirty = False
        self.loading = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumSize(MIN_SIZE)
        live_i18n.call(self.setWindowTitle, live_i18n.format_text("{0} — Equestria Notes", note_title(self.path)))

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 4, 8, 6)
        root.setSpacing(2)
        self.handle = DragHandle(self)
        head = QHBoxLayout(self.handle)
        head.setContentsMargins(6, 2, 0, 2)
        self.title = QLabel(note_title(self.path))
        self.title.setObjectName("h2")
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        close = QPushButton("✕")
        close.setObjectName("stickerClose")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        live_i18n.call(close.setToolTip, tr("stickers.close"))
        close.clicked.connect(self.close)
        head.addWidget(self.title, 1)
        head.addWidget(close)
        root.addWidget(self.handle)

        self.editor = StickerText(self)
        self.editor.setObjectName("stickerText")
        self.editor.base_dir = os.path.dirname(self.path)
        self.editor.textChanged.connect(self._edited)
        root.addWidget(self.editor, 1)
        self.missing = QLabel()
        self.missing.setObjectName("hint")
        self.missing.setWordWrap(True)
        self.missing.hide()
        root.addWidget(self.missing)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.addStretch()
        bottom.addWidget(ResizeGrip(self))
        root.addLayout(bottom)
        self.setStyleSheet(
            "QTextEdit#stickerText { background: transparent; padding: 0; }"
            "QPushButton#stickerClose { background: transparent; padding: 2px 8px; border-radius: 8px; }"
            "QPushButton#stickerClose:hover { background: rgba(127,127,127,60); }")

        self.save_timer = QTimer(self, singleShot=True, interval=1200)
        self.save_timer.timeout.connect(self.save)
        self.watch = QTimer(self, interval=3000)
        self.watch.timeout.connect(self._check_disk)
        self.watch.start()

        self.resize(entry["w"], entry["h"])
        placement.prepare(self)
        screen = next((s for s in QGuiApplication.screens() if s.name() == entry["screen"]),
                      QGuiApplication.primaryScreen())
        placement.place(self, screen, QPoint(entry["x"], entry["y"]))
        self.load()

    def add_actions(self, menu: QMenu) -> None:
        live_i18n.call(menu.addAction, tr("stickers.remove")).triggered.connect(self.close)

    # --- файл заметки
    def load(self, keep_cursor: bool = False) -> None:
        try:
            text = read_text(self.path)
            self.mtime = os.stat(self.path).st_mtime
        except OSError:
            self._show_missing(True)
            return
        self._show_missing(False)
        pos = self.editor.textCursor().position() if keep_cursor else 0
        sb = self.editor.verticalScrollBar().value() if keep_cursor else 0
        self.loading = True
        self.editor.set_markdown(text)
        self.loading = False
        cur = self.editor.textCursor()
        cur.setPosition(min(pos, max(0, self.editor.document().characterCount() - 1)))
        self.editor.setTextCursor(cur)
        self.editor.verticalScrollBar().setValue(sb)
        self.dirty = False

    def _show_missing(self, missing: bool) -> None:
        self.editor.setReadOnly(missing)
        self.missing.setVisible(missing)
        if missing:
            live_i18n.call(self.missing.setText, tr("stickers.missing", self.path))

    def _edited(self) -> None:
        if self.loading or self.editor.fitting or self.editor.isReadOnly():
            return
        self.dirty = True
        self.save_timer.start()

    def save(self) -> None:
        if not self.dirty:
            return
        try:
            write_text(self.path, self.editor.markdown())
            self.mtime = os.stat(self.path).st_mtime
        except OSError as e:
            live_i18n.call(self.missing.setText, tr("stickers.save_error", e.strerror or e))
            self.missing.show()
            return
        self.dirty = False

    def _check_disk(self) -> None:
        if self.dirty:
            return
        try:
            m = os.stat(self.path).st_mtime
        except OSError:
            if not self.missing.isVisible():
                self._show_missing(True)
            return
        if m != self.mtime or self.missing.isVisible():   # файл правили снаружи / он вернулся
            self.load(keep_cursor=True)

    # --- положение
    def moved_by_system(self) -> None:
        """Перемещение ведёт композитор (X11): итог узнаём чуть позже."""
        QTimer.singleShot(400, self.geometry_changed)

    def geometry_changed(self) -> None:
        pos = self.placement.position(self)
        scr = self.screen()
        self.entry.update(x=pos.x(), y=pos.y(), w=self.width(), h=self.height(),
                          screen=scr.name() if scr else "")
        self.board.store.save()

    # --- отрисовка и закрытие
    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, self.RADIUS, self.RADIUS)
        p.fillPath(path, QColor(THEME["mantle"]))
        p.setPen(QPen(QColor(THEME["accent"]), 2))
        p.drawPath(path)

    def closeEvent(self, e) -> None:
        self.save_timer.stop()
        self.save()
        self.board.unpinned(self)
        super().closeEvent(e)


# ---------------------------------------------------------------- все наклейки
class StickerBoard(QObject):
    """Процесс наклеек: показывает сохранённые, принимает новые от главного окна,
    завершается, когда закрыта последняя (и снимает свой автозапуск)."""
    CASCADE = 32

    def __init__(self, store: StickerStore, placement: Placement, autostart: Autostart):
        super().__init__()
        self.store, self.placement, self.autostart = store, placement, autostart
        self.windows: dict[str, StickerWindow] = {}

    def start(self, pin: str | None) -> bool:
        """False — показывать нечего (процесс можно завершать)."""
        self.store.load()
        for entry in list(self.store.entries):
            self._show(entry)
        if pin:
            self.pin(pin)
        self._sync_autostart()
        return bool(self.windows)

    def pin(self, path: str) -> None:
        path = os.path.normpath(os.path.abspath(path))
        if path in self.windows:
            self.windows[path].raise_()
            return
        if not os.path.isfile(path):
            return
        entry = self.store.find(path)
        if entry is None:
            entry = StickerStore._clean({"path": path, **self._next_spot()})
            self.store.add(entry)
        self._show(entry)
        self._sync_autostart()

    def handle_args(self, args: list) -> None:
        """Аргументы повторного запуска: «--stickers --pin <путь>»."""
        if "--pin" in args:
            i = args.index("--pin")
            if i + 1 < len(args):
                self.pin(args[i + 1])

    def _next_spot(self) -> dict:
        scr = QGuiApplication.primaryScreen()
        width = scr.availableGeometry().width() if scr else 1280
        k = len(self.windows) % 8
        return {"screen": scr.name() if scr else "",
                "x": width - DEFAULT_SIZE.width() - 40 - k * self.CASCADE, "y": 40 + k * self.CASCADE}

    def _show(self, entry: dict) -> None:
        w = StickerWindow(self, entry, self.placement)
        self.windows[w.path] = w
        w.show()

    def unpinned(self, w: StickerWindow) -> None:
        self.windows.pop(w.path, None)
        self.store.remove(w.path)
        self._sync_autostart()
        if not self.windows:
            QTimer.singleShot(0, QApplication.quit)

    def _sync_autostart(self) -> None:
        on = bool(self.windows)
        if on != self.autostart.is_enabled():
            self.autostart.set_enabled(on)


def main(argv: list) -> int:
    """`equestria-notes --stickers [--pin <путь>]` — процесс наклеек."""
    from equestria_kit import themes as kit_themes
    from equestria_kit.single_instance import SingleInstance
    from .style import apply_theme

    pin = None
    if "--pin" in argv:
        i = argv.index("--pin")
        pin = os.path.abspath(argv[i + 1]) if i + 1 < len(argv) else None
    app = QApplication(argv)
    app.setApplicationName("Equestria Notes")
    app.setDesktopFileName("equestria-notes")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)   # выход решает StickerBoard
    instance = SingleInstance(APP_ID)
    if not instance.claim():
        return 0 if instance.notify_running(args=["--stickers"] + (["--pin", pin] if pin else [])) else 1
    catalog.set_language(catalog.lang, persist=False)
    apply_theme(kit_themes.current_name())
    placement = LayerShellPlacement.available() or FloatingPlacement()
    board = StickerBoard(StickerStore(), placement,
                         Autostart("equestria-notes", "Equestria Notes", args=("--stickers",)))

    def retheme(name: str) -> None:
        apply_theme(name)
        for w in board.windows.values():
            w.loading = True
            w.editor.set_markdown(w.editor.markdown())   # цвета ссылок и заголовков — из темы
            w.loading = False
            w.update()
    kit_themes.follow(retheme, kit_themes.current_name)
    instance.on_args(board.handle_args)
    if not board.start(pin):
        return 0
    return app.exec()
