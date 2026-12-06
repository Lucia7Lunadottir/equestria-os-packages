"""notes: rich editor."""
from __future__ import annotations

import base64
import os
import re
from PyQt6.QtCore import QPointF, QRectF, QTimer, QUrl, Qt
from PyQt6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QImage,
    QImageReader,
    QPainter,
    QPen,
    QPolygonF,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextImageFormat,
    QTextListFormat
)
from PyQt6.QtWidgets import QInputDialog, QTextEdit, QToolTip
from equestria_kit import qt as kit_qt
from urllib.parse import unquote
from .images import BULLETS, FSA, IMG_EXTS, MK, resolve_refs, store_image, store_qimage
from .links import LinkFinder
from .md_document import HeadingStyle, L_BULLET, L_LOOSE, MarkdownReader, MarkdownWriter
from .localization import tr
from .style import THEME


def draw_task_box(painter: QPainter, r: QRectF, checked: bool) -> None:
    """Отметка пункта «- [ ] / - [x]» как в Google Docs: скруглённый квадрат,
    у сделанного — заливка акцентом темы и галочка."""
    side = r.width()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    acc = QColor(THEME.get("accent", "#cba6f7"))
    if checked:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(acc)
    else:
        painter.setPen(QPen(QColor(THEME.get("subtext", "#a6adc8")), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(r.adjusted(0.75, 0.75, -0.75, -0.75), side * 0.22, side * 0.22)
    if checked:
        tick = QColor(kit_qt.derived_colors(THEME)["on_accent"]) if "base" in THEME else QColor("#ffffff")
        pen = QPen(tick, max(1.6, side * 0.13))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        x, y = r.left(), r.top()
        painter.drawPolyline(QPolygonF([QPointF(x + side * 0.24, y + side * 0.53), QPointF(x + side * 0.43, y + side * 0.72),
                                        QPointF(x + side * 0.77, y + side * 0.30)]))
    painter.restore()


# отметка в ячейке таблицы: «| [ ] |», «| [x] Сделано |» — в GFM это просто текст,
# поэтому рисуем и переключаем её сами, а в файле она остаётся «[ ]» / «[x]»
TABLE_TASK_RE = re.compile(r"^(\s*)\[([ xX])\]")


class RichEdit(QTextEdit):
    """Редактор «как есть»: Markdown грузится в документ Qt и сохраняется обратно."""
    # Qt 6 при чтении Markdown выбрасывает картинки с пустым описанием «![](файл)».
    # Пока заметка открыта в визуальном режиме, у таких картинок служебное описание,
    # при сохранении оно убирается — файл остаётся байт в байт прежним.
    _reader: MarkdownReader | None = None   # общий на все редакторы (разбор markdown-it)
    _writer = MarkdownWriter()

    def __init__(self):
        super().__init__()
        self.base_dir = ""
        self.fitting = False   # подгонка размера картинок — не правка текста
        self._task_click = False   # нажатие пришлось на отметку списка дел
        self._links = LinkFinder()
        self._link_press = None    # (адрес, точка) — нажали на ссылку; откроется, если не тянули
        self._fit_timer = QTimer(self, singleShot=True, interval=120)
        self._fit_timer.timeout.connect(self.relayout)
        self.setAcceptRichText(True)
        self.setTabStopDistance(32)
        self.setAutoFormatting(QTextEdit.AutoFormattingFlag.AutoBulletList)
        self.document().setDocumentMargin(0)   # поля задаёт relayout() — как у страницы в Google Docs
        self.viewport().setMouseTracking(True)  # «рука» и адрес при наведении на ссылку

    # --- загрузка
    def set_markdown(self, text: str) -> None:
        doc = self.document()
        base = QUrl.fromLocalFile(self.base_dir.rstrip("/\\") + "/")
        self.setUpdatesEnabled(False)
        doc.setBaseUrl(base)
        if RichEdit._reader is None:
            RichEdit._reader = MarkdownReader()
        RichEdit._reader.build(doc, resolve_refs(text, self.base_dir))
        doc.setBaseUrl(base)
        self._drop_stray_task_marks()
        self._restyle()
        self.relayout()
        doc.clearUndoRedoStacks()
        self.setUpdatesEnabled(True)

    def _drop_stray_task_marks(self) -> None:
        """Qt 6 при чтении Markdown оставляет отметку «- [ ]» абзацу или заголовку, идущему
        после списка дел: рядом с обычным текстом рисовалась лишняя галочка, а счётчик дел
        врал. Отметка бывает только у пунктов списка — у остальных блоков её снимаем."""
        b = self.document().begin()
        while b.isValid():
            if b.textList() is None and b.blockFormat().marker() != MK.NoMarker:
                self._set_bf(b, marker=MK.NoMarker)
            b = b.next()

    def _restyle(self) -> None:
        doc, jobs = self.document(), []
        b = doc.begin()
        while b.isValid():
            lvl = b.blockFormat().headingLevel()
            it = b.begin()
            while not it.atEnd():
                fr = it.fragment()
                f = fr.charFormat()
                nf = None
                if f.isAnchor():
                    nf = QTextCharFormat()
                    nf.setForeground(QColor(THEME["accent"]))
                    nf.setFontUnderline(True)
                elif 0 < lvl <= HeadingStyle.LEVELS:
                    nf = HeadingStyle.char_format(lvl)
                if nf is not None:
                    jobs.append((fr.position(), fr.length(), nf))
                it += 1
            b = b.next()
        if jobs:
            c = QTextCursor(doc)
            c.beginEditBlock()
            for pos, ln, nf in jobs:
                c.setPosition(pos)
                c.setPosition(pos + ln, QTextCursor.MoveMode.KeepAnchor)
                c.mergeCharFormat(nf)
            c.endEditBlock()

    def loadResource(self, rtype, name):
        try:
            s = name.toString()
            if s.startswith("data:image/"):
                m = re.match(r"data:image/[\w+.-]+;base64,(.*)$", s, re.S)
                img = QImage.fromData(base64.b64decode(m.group(1))) if m else QImage()
                if not img.isNull():
                    return img
            elif name.scheme() in ("", "file"):
                p = name.toLocalFile() if name.scheme() == "file" else os.path.join(self.base_dir, unquote(s))
                if os.path.isfile(p):
                    img = QImage(p)
                    if not img.isNull():
                        return img
        except Exception:
            pass
        return super().loadResource(rtype, name)

    # --- картинки
    def markdown(self) -> str:
        """Markdown документа (своя запись: Qt toMarkdown() портил разметку)."""
        return self._writer.write(self.document())

    # --- картинки: по ширине текста, как в Okular (но не больше натурального размера)
    def _natural_size(self, name: str):
        if name.startswith("data:image/"):
            img = self.loadResource(QTextDocument.ResourceType.ImageResource.value, QUrl(name))
            return img.size() if isinstance(img, QImage) else None
        if "://" in name and not name.startswith("file://"):
            return None
        path = QUrl(name).toLocalFile() if name.startswith("file://") else os.path.join(self.base_dir, unquote(name))
        sz = QImageReader(path).size()
        return sz if sz.isValid() else None

    # --- вёрстка «как в Google Docs / Okular»: колонка по центру, поля, воздух между абзацами
    TEXT_WIDTH = 760          # максимальная ширина строки, px
    SIDE_MIN, TOP, BOTTOM = 28, 28, 48

    def _content_width(self) -> int:
        return max(160, min(self.TEXT_WIDTH, self.viewport().width() - 2 * self.SIDE_MIN))

    def _max_image_width(self) -> int:
        return self._content_width()

    def relayout(self) -> None:
        """Поля страницы под текущую ширину окна + интервалы абзацев + размер картинок.
        Только отображение: в Markdown не попадает и правкой не считается."""
        doc = self.document()
        side = max(self.SIDE_MIN, (self.viewport().width() - self._content_width()) // 2)
        self.fitting = True
        try:
            root = doc.rootFrame()
            ff = root.frameFormat()
            if (ff.leftMargin(), ff.rightMargin(), ff.topMargin()) != (side, side, self.TOP):
                ff.setLeftMargin(side)
                ff.setRightMargin(side)
                ff.setTopMargin(self.TOP)
                ff.setBottomMargin(self.BOTTOM)
                root.setFrameFormat(ff)
            self._space_blocks()
        finally:
            self.fitting = False
        self.fit_images()

    def _space_blocks(self) -> None:
        c = QTextCursor(self.document())
        b = self.document().begin()
        while b.isValid():
            bf = b.blockFormat()
            lvl = bf.headingLevel()
            if lvl:
                top, bottom = (22, 10) if lvl <= 2 else (16, 6)
            elif b.textList() is not None:
                top, bottom = 0, 4
            else:
                top, bottom = 0, 12
            # +6 px между строками (а не «150 %»: процент раздувал строки с картинками)
            want_lh = QTextBlockFormat.LineHeightTypes.LineDistanceHeight.value
            if (bf.topMargin(), bf.bottomMargin(), bf.lineHeightType(), bf.lineHeight()) != (top, bottom, want_lh, 6):
                nf = QTextBlockFormat()
                nf.setTopMargin(top)
                nf.setBottomMargin(bottom)
                nf.setLineHeight(6, want_lh)
                c.setPosition(b.position())
                c.mergeBlockFormat(nf)
            b = b.next()

    def fit_images(self) -> None:
        doc, maxw, jobs = self.document(), self._max_image_width(), []
        b = doc.begin()
        while b.isValid():
            it = b.begin()
            while not it.atEnd():
                fr = it.fragment()
                if fr.charFormat().isImageFormat():
                    imf = fr.charFormat().toImageFormat()
                    sz = self._natural_size(imf.name())
                    if sz and sz.width() > 0:
                        w = min(sz.width(), maxw)
                        h = sz.height() * w / sz.width()
                        if abs(imf.width() - w) > 0.5 or abs(imf.height() - h) > 0.5:
                            imf.setWidth(w)
                            imf.setHeight(h)
                            jobs.append((fr.position(), fr.length(), imf))
                it += 1
            b = b.next()
        if not jobs:
            return
        self.fitting = True
        try:
            c = QTextCursor(doc)
            for pos, ln, imf in jobs:
                c.setPosition(pos)
                c.setPosition(pos + ln, QTextCursor.MoveMode.KeepAnchor)
                c.setCharFormat(imf)
        finally:
            self.fitting = False

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit_timer.start()   # поля и картинки — под новую ширину

    # --- отметки списка дел: Qt 6 рисует их сам, в обход стилей (квадрат с крестиком),
    # поэтому поверх его отметки рисуем свою — на том же месте, клики работают как прежде
    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        self._paint_task_marks()

    def _paint_task_marks(self) -> None:
        vp = self.viewport()
        dx, dy = -self.horizontalScrollBar().value(), -self.verticalScrollBar().value()
        bg = QColor(THEME.get("mantle", "#181825"))
        painter = None
        b = self.document().begin()
        while b.isValid():
            mk = b.blockFormat().marker()
            lay = b.layout()
            if mk in (MK.Checked, MK.Unchecked) and lay is not None and lay.lineCount():
                line = lay.lineAt(0)
                tx = lay.position().x() + line.x() + dx
                ty = lay.position().y() + line.y() + dy
                if ty > vp.height():
                    break
                if ty + line.height() >= 0:
                    painter = painter or QPainter(vp)
                    size = max(10.0, round(line.ascent() * 0.82))
                    painter.fillRect(QRectF(tx - size * 1.9, ty, size * 1.9 - 1, line.height()), bg)
                    draw_task_box(painter, QRectF(tx - size * 1.3, ty + line.ascent() - size, size, size),
                                  mk == MK.Checked)
            task = self._table_task(b)
            if task is not None and lay is not None and lay.lineCount():
                r = self._table_task_rect(task[0])
                if r.top() > vp.height():
                    break
                if r.bottom() >= 0:
                    painter = painter or QPainter(vp)
                    line = lay.lineAt(0)
                    size = max(10.0, round(line.ascent() * 0.82))
                    w = max(r.width(), size + 2)   # «[ ]» бывает уже самой отметки
                    painter.fillRect(QRectF(r.center().x() - w / 2, r.top(), w, r.height()), bg)
                    draw_task_box(painter, QRectF(r.center().x() - size / 2, r.top() + line.ascent() - size,
                                                  size, size), task[1])
            b = b.next()
        if painter is not None:
            painter.end()

    # --- отметки в ячейках таблиц
    def _table_task(self, b):
        """(позиция «[», отмечено) — если ячейка таблицы начинается с «[ ]» / «[x]»; иначе None."""
        if QTextCursor(b).currentTable() is None:   # у блоков в ячейках нет своей позиции layout
            return None
        m = TABLE_TASK_RE.match(b.text())
        return (b.position() + len(m.group(1)), m.group(2) in "xX") if m else None

    def _table_task_rect(self, pos: int) -> QRectF:
        """Место «[ ]» на экране (координаты viewport)."""
        c = QTextCursor(self.document())
        c.setPosition(pos)
        r0 = self.cursorRect(c)
        c.setPosition(pos + 3)
        r1 = self.cursorRect(c)
        return QRectF(r0.left(), r0.top(), max(1, r1.left() - r0.left()), r0.height())

    def _flip_table_task(self, pos: int, checked: bool) -> None:
        c = QTextCursor(self.document())
        c.setPosition(pos + 1)
        c.setPosition(pos + 2, QTextCursor.MoveMode.KeepAnchor)
        c.insertText(" " if checked else "x")

    def task_counts(self) -> tuple:
        """(сделано, всего): пункты списка дел и отметки в таблицах."""
        done = total = 0
        b = self.document().begin()
        while b.isValid():
            m = b.blockFormat().marker()
            task = self._table_task(b)
            if m != MK.NoMarker:
                total += 1
                done += m == MK.Checked
            elif task is not None:
                total += 1
                done += task[1]
            b = b.next()
        return done, total

    def insert_image_rel(self, rel: str) -> None:
        fmt = QTextImageFormat()
        fmt.setName(rel)
        fmt.setProperty(QTextFormat.Property.ImageAltText, "")
        self.textCursor().insertImage(fmt)
        self.fit_images()

    def insertFromMimeData(self, src) -> None:
        if self.base_dir:
            try:
                if src.hasUrls():
                    imgs = [u.toLocalFile() for u in src.urls()
                            if u.isLocalFile() and u.toLocalFile().lower().endswith(IMG_EXTS)]
                    if imgs:
                        for p in imgs:
                            self.insert_image_rel(store_image(p, self.base_dir))
                        return
                elif src.hasImage():
                    img = src.imageData()
                    if isinstance(img, QImage) and not img.isNull():
                        self.insert_image_rel(store_qimage(img, self.base_dir))
                        return
            except OSError:
                pass
        start = self.textCursor().selectionStart()
        super().insertFromMimeData(src)
        self._linkify(start, self.textCursor().position())   # вставленные адреса — сразу ссылки

    # --- выбор блоков
    def _sel_blocks(self) -> list:
        c, doc = self.textCursor(), self.document()
        blk = doc.findBlock(c.selectionStart())
        end = doc.findBlock(c.selectionEnd()).blockNumber()
        out = []
        while blk.isValid() and blk.blockNumber() <= end:
            out.append(blk)
            blk = blk.next()
        return out

    def _set_bf(self, b, **kw) -> None:
        bf = b.blockFormat()
        if "marker" in kw:
            bf.setMarker(kw["marker"])
        if "indent" in kw:
            bf.setIndent(kw["indent"])
        QTextCursor(b).setBlockFormat(bf)

    # --- символьное форматирование
    def toggle_bold(self) -> None:
        f = QTextCharFormat()
        f.setFontWeight(QFont.Weight.Normal if self.fontWeight() > 500 else QFont.Weight.Bold)
        self.mergeCurrentCharFormat(f)

    def toggle_italic(self) -> None:
        f = QTextCharFormat()
        f.setFontItalic(not self.fontItalic())
        self.mergeCurrentCharFormat(f)

    def toggle_strike(self) -> None:
        f = QTextCharFormat()
        f.setFontStrikeOut(not self.currentCharFormat().fontStrikeOut())
        self.mergeCurrentCharFormat(f)

    def toggle_code(self) -> None:
        on = not self.currentCharFormat().fontFixedPitch()
        f = QTextCharFormat()
        f.setFontFixedPitch(on)
        f.setFontFamilies(["monospace"] if on else [self.document().defaultFont().family()])
        f.setForeground(QColor(THEME["green" if on else "text"]))
        self.mergeCurrentCharFormat(f)

    def insert_link(self) -> None:
        url, ok = QInputDialog.getText(self, tr("common.link"), tr("rich_editor.address"), text="https://")
        url = url.strip()
        if not ok or not url:
            return
        f = QTextCharFormat()
        f.setAnchor(True)
        f.setAnchorHref(url)
        f.setForeground(QColor(THEME["accent"]))
        f.setFontUnderline(True)
        c = self.textCursor()
        if c.hasSelection():
            c.mergeCharFormat(f)
        else:
            c.insertText(url, f)
        self.setTextCursor(c)
        self._stop_link_typing()

    # --- блоки
    def heading_level(self) -> int:
        return self.textCursor().blockFormat().headingLevel()

    def cycle_heading(self) -> None:
        self.set_heading((self.heading_level() + 1) % (HeadingStyle.LEVELS + 1))

    def set_heading(self, lvl: int) -> None:
        """Стиль абзаца для выделенных строк: 0 — обычный текст, 1–6 — заголовок."""
        lvl = max(0, min(HeadingStyle.LEVELS, lvl))
        c = self.textCursor()
        c.beginEditBlock()
        for b in self._sel_blocks():
            bf = b.blockFormat()
            was_italic = HeadingStyle.is_italic(bf.headingLevel())
            bf.setHeadingLevel(lvl)
            bc = QTextCursor(b)
            bc.setBlockFormat(bf)
            bc.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            bc.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            bc.mergeCharFormat(HeadingStyle.char_format(lvl, was_italic))
        c.endEditBlock()

    def toggle_quote(self) -> bool:
        prop = getattr(QTextFormat.Property, "BlockQuoteLevel", None)
        if prop is None:
            return False
        blocks = self._sel_blocks()
        on = not blocks[0].blockFormat().intProperty(prop.value)
        for b in blocks:
            bf = b.blockFormat()
            bf.setProperty(prop.value, 1 if on else 0)
            bf.setLeftMargin(18 if on else 0)
            QTextCursor(b).setBlockFormat(bf)
        return True

    def _make_list(self, blocks: list, style) -> None:
        lst = QTextCursor(blocks[0]).createList(style)
        for b in blocks[1:]:
            lst.add(b)

    def set_list(self, style) -> None:
        blocks = self._sel_blocks()
        cur = blocks[0].textList()
        same = cur and (cur.format().style() == style or
                        (style in BULLETS and cur.format().style() in BULLETS))
        self.textCursor().beginEditBlock()
        if same:
            for b in blocks:
                if b.textList():
                    b.textList().remove(b)
                self._set_bf(b, indent=0, marker=MK.NoMarker)
        else:
            self._make_list(blocks, style)
        self.textCursor().endEditBlock()

    def toggle_task(self) -> None:
        blocks = self._sel_blocks()
        on = blocks[0].blockFormat().marker() == MK.NoMarker
        self.textCursor().beginEditBlock()
        if on and not all(b.textList() for b in blocks):
            self._make_list(blocks, BULLETS[0])
        for b in blocks:
            self._set_bf(b, marker=MK.Unchecked if on else MK.NoMarker)
        self.textCursor().endEditBlock()

    def _flip(self, b) -> None:
        self._set_bf(b, marker=MK.Unchecked if b.blockFormat().marker() == MK.Checked else MK.Checked)

    def toggle_check_here(self) -> None:
        b = self.textCursor().block()
        task = self._table_task(b)
        if task is not None:
            self._flip_table_task(*task)
        elif b.blockFormat().marker() == MK.NoMarker:
            self.toggle_task()
        else:
            self._flip(b)

    def _indent(self, d: int) -> None:
        c = self.textCursor()
        c.beginEditBlock()
        for b in self._sel_blocks():
            lst = b.textList()
            if not lst:
                continue
            old = lst.format()
            ind = old.indent() + d
            if ind < 1 or ind > 8:
                continue
            mk = b.blockFormat().marker()
            lf = QTextListFormat()
            lf.setIndent(ind)
            for prop in (L_BULLET, L_LOOSE):   # маркер «*»/«-» и плотность — как у исходного списка
                if old.hasProperty(prop):
                    lf.setProperty(prop, old.property(prop))
            lf.setStyle(BULLETS[(ind - 1) % 3] if old.style() in BULLETS else old.style())
            bc = QTextCursor(b)
            bc.createList(lf)
            prev = b.previous()
            pl = prev.textList() if prev.isValid() else None
            if pl and pl.format().indent() == ind:
                pl.add(b)
            self._set_bf(b, marker=mk)
        c.endEditBlock()

    def keyPressEvent(self, e) -> None:
        k, mods = e.key(), e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        c = self.textCursor()
        if k in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab) and not c.hasSelection():
            # адрес допечатан — делаем его ссылкой; следующий символ ссылку не продолжает
            b = c.block()
            self._linkify(b.position(), c.position())
            self._stop_link_typing()
            c = self.textCursor()
        if k == Qt.Key.Key_Tab and not ctrl and c.currentList():
            self._indent(1)
            return
        if k == Qt.Key.Key_Backtab and c.currentList():
            self._indent(-1)
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not ctrl:
            b = c.block()
            if b.textList() and not b.text().strip() and not c.hasSelection():
                if b.textList().format().indent() > 1:
                    self._indent(-1)
                else:
                    b.textList().remove(b)
                    self._set_bf(b, indent=0, marker=MK.NoMarker)
                return
            super().keyPressEvent(e)
            nb = self.textCursor().block()
            if nb.blockFormat().marker() == MK.Checked:
                self._set_bf(nb, marker=MK.Unchecked)
            return
        super().keyPressEvent(e)

    # --- мышь: галочки и ссылки
    # Qt 6 сам переключает отметку при отпускании кнопки, но применяет её к блоку
    # под текстовым курсором, а не к блоку под мышью: галочка «перескакивала»
    # на строку с курсором, а в строке с курсором переключалась дважды.
    # Поэтому клик по отметке целиком (нажатие, двойной клик, отпускание) — наш.
    def _task_hit(self, e):
        """Переключатель отметки под мышью (пункт списка дел или «[ ]» в таблице) или None."""
        if e.button() != Qt.MouseButton.LeftButton:
            return None
        pos = e.position().toPoint()
        b = self.cursorForPosition(pos).block()
        task = self._table_task(b)
        if task is not None:
            hit = self._table_task_rect(task[0]).adjusted(-4, -2, 4, 2).contains(e.position())
            return (lambda: self._flip_table_task(*task)) if hit else None
        if b.blockFormat().marker() == MK.NoMarker:
            return None
        r = self.cursorRect(QTextCursor(b))
        if pos.x() < r.left() and r.top() - 2 <= pos.y() <= r.bottom() + 2:
            return lambda: self._flip(b)
        return None

    def mousePressEvent(self, e) -> None:
        flip = self._task_hit(e)
        if flip is not None:
            flip()
            self._task_click = True
            return
        href = self._href_at(e.position().toPoint()) if e.button() == Qt.MouseButton.LeftButton else None
        self._link_press = (href, e.position()) if href else None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._link_press and (e.position() - self._link_press[1]).manhattanLength() > 6:
            self._link_press = None            # тянут — выделяют текст ссылки, а не открывают
        super().mouseMoveEvent(e)
        if e.buttons() == Qt.MouseButton.NoButton:
            href = self._href_at(e.position().toPoint())
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if href else Qt.CursorShape.IBeamCursor)
            if href:
                QToolTip.showText(e.globalPosition().toPoint(), tr("rich_editor.link_tooltip", href), self.viewport())
            else:
                QToolTip.hideText()

    def mouseDoubleClickEvent(self, e) -> None:
        flip = self._task_hit(e)
        if flip is not None:   # второй клик быстрой серии — тоже переключение
            flip()
            self._task_click = True
            return
        super().mouseDoubleClickEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self._task_click and e.button() == Qt.MouseButton.LeftButton:
            self._task_click = False
            return
        press, self._link_press = self._link_press, None
        if e.button() == Qt.MouseButton.LeftButton and press:
            # щелчок по ссылке (без протягивания) — открыть, как в браузере; Ctrl не нужен
            super().mouseReleaseEvent(e)
            if not self.textCursor().hasSelection() and self._href_at(e.position().toPoint()) == press[0]:
                self.open_link(press[0])
            return
        super().mouseReleaseEvent(e)

    # --- ссылки
    def _href_at(self, pt) -> str:
        """Куда ведёт ссылка под точкой: ссылка документа или просто написанный адрес."""
        a = self.anchorAt(pt)
        if a:
            return a
        c = self.cursorForPosition(pt)
        if self.cursorRect(c).adjusted(-12, -2, 12, 2).contains(pt):   # точка над текстом, а не в поле
            found = self._links.at(c.block().text(), c.positionInBlock())
            if found is None and c.positionInBlock():                  # правая половина последней буквы
                found = self._links.at(c.block().text(), c.positionInBlock() - 1)
            if found is not None:
                return found.href
        return ""

    def open_link(self, href: str) -> None:
        u = QUrl(href)
        if u.scheme() in ("http", "https", "mailto", "file"):
            QDesktopServices.openUrl(u)
            return
        p = os.path.join(self.base_dir, unquote(href))   # ссылка на файл рядом с заметкой
        if os.path.isfile(p):
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def _linkify(self, start: int, end: int) -> None:
        """Адреса в блоках диапазона — в ссылки (кроме кода и уже готовых ссылок)."""
        doc = self.document()
        b, last = doc.findBlock(start), doc.findBlock(end)
        jobs = []
        while b.isValid():
            for f in self._links.find(b.text()):
                pos = b.position() + f.start
                probe = QTextCursor(doc)
                probe.setPosition(pos + 1)
                fmt = probe.charFormat()
                if fmt.isAnchor() or fmt.fontFixedPitch():
                    continue
                jobs.append((pos, b.position() + f.end, f.href))
            if b == last:
                break
            b = b.next()
        if not jobs:
            return
        c = QTextCursor(doc)
        c.beginEditBlock()
        for pos, stop, href in jobs:
            nf = QTextCharFormat()
            nf.setAnchor(True)
            nf.setAnchorHref(href)
            nf.setForeground(QColor(THEME["accent"]))
            nf.setFontUnderline(True)
            c.setPosition(pos)
            c.setPosition(stop, QTextCursor.MoveMode.KeepAnchor)
            c.mergeCharFormat(nf)
        c.endEditBlock()

    def _stop_link_typing(self) -> None:
        """Курсор сразу за ссылкой: дальше печатается обычный текст, а не продолжение ссылки."""
        f = self.textCursor().charFormat()
        if not f.isAnchor():
            return
        nf = QTextCharFormat(f)
        # свойства убираем совсем: пустой AnchorHref Qt сохраняет как «[текст]()»
        for prop in (QTextFormat.Property.IsAnchor, QTextFormat.Property.AnchorHref,
                     QTextFormat.Property.AnchorName, QTextFormat.Property.TextUnderlineStyle,
                     QTextFormat.Property.ForegroundBrush):
            nf.clearProperty(prop.value)
        self.setCurrentCharFormat(nf)
