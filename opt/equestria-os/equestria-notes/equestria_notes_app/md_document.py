"""notes: md_document — Markdown ⇄ документ визуального редактора.

Встроенные в Qt setMarkdown()/toMarkdown() теряли и портили разметку: заголовок в
пункте списка склеивался со следующей строкой, «\\*» превращалось в курсив, жёсткий
перенос — в новый абзац, цитаты — в списки, таблицы ломались, строки длиннее 80
знаков переносились. Поэтому чтение — через markdown-it-py (CommonMark + таблицы и
зачёркивание GFM), а запись — своя, без переносов строк.

Учтены особенности Markdown из Google Docs (Файл → Скачать → Markdown):
заголовки 1–6 (в том числе внутри пунктов списка и цитат), маркеры «*» и «-»,
жёсткий перенос двумя пробелами, экранирование «\\! \\- \\.», абзацы с табуляцией
в начале (у Google это отступ абзаца, а не блок кода), таблицы «| :---- |».
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from markdown_it import MarkdownIt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextFrameFormat,
    QTextImageFormat,
    QTextLength,
    QTextListFormat,
    QTextTable,
    QTextTableCellFormat,
    QTextTableFormat,
)
from PyQt6.QtCore import Qt
from .images import BULLETS, FSA, MK
from .style import THEME

P = QTextFormat.Property
QUOTE = P.BlockQuoteLevel.value
CODE_FENCE = P.BlockCodeFence.value
CODE_LANG = P.BlockCodeLanguage.value
HR = P.BlockTrailingHorizontalRulerWidth.value
ALT = P.ImageAltText.value
TITLE = P.ImageTitle.value
_U = P.UserProperty.value
B_CONT = _U + 1      # блок: продолжение пункта списка (глубина пункта 1…)
B_RAW = _U + 2       # блок: HTML / front matter — пишется как есть
L_BULLET = _U + 3    # список: маркер «-», «*», «+» или «.», «)» у нумерованного
L_LOOSE = _U + 4     # список с пустыми строками между пунктами
C_ESC = _U + 5       # символ: в файле был экранирован («\\!»)
C_RAW = _U + 6       # символы: встроенный HTML — пишется как есть
B_QUOTE_ID = _U + 10  # блок: номер цитаты (две цитаты подряд не склеивать в одну)
B_CODE_ID = _U + 11  # блок: номер блока кода (строки одного ``` — одна группа)
C_STRONG = _U + 8    # символы: «**» из файла (в заголовке жирный и так — отличить)
C_EM = _U + 9        # символы: «*» из файла (в заголовке 6 курсив и так — отличить)
T_ALIGN = _U + 7     # таблица: выравнивание колонок, «l,c,r,»
QUOTE_MARGIN = 18    # px на уровень цитаты (как toggle_quote)
NOALT = "eq-noalt"   # старое служебное описание картинки — при записи убирается
HARD_BREAK = " "


class HeadingStyle:
    """Вид заголовков 1–6 (как в Google Docs): размер, цвет темы, курсив.
    Qt при чтении Markdown делает размер «4 − уровень»: H4 не отличался от жирного
    текста, а H5–H6 выходили мельче обычного — поэтому вид задаём сами."""
    LEVELS = 6
    # уровень: (FontSizeAdjustment, ключ цвета темы, курсив)
    TABLE = {1: (3, "accent", False), 2: (2, "accent", False), 3: (1, "text", False),
             4: (0, "accent", False), 5: (0, "subtext", False), 6: (0, "subtext", True)}

    @classmethod
    def char_format(cls, level: int, was_italic_style: bool = False) -> QTextCharFormat:
        """Формат символов для уровня (0 — обычный текст)."""
        f = QTextCharFormat()
        if not level:
            f.setFontWeight(QFont.Weight.Normal)
            f.setProperty(FSA, 0)
            f.setForeground(QColor(THEME["text"]))
            if was_italic_style:
                f.setFontItalic(False)
            return f
        size, color, italic = cls.TABLE[level]
        f.setFontWeight(QFont.Weight.Bold)
        f.setProperty(FSA, size)
        f.setForeground(QColor(THEME[color]))
        if italic or was_italic_style:
            f.setFontItalic(italic)
        return f

    @classmethod
    def is_italic(cls, level: int) -> bool:
        return bool(level) and cls.TABLE[level][2]


# ====================================================================== чтение
@dataclass
class _Run:
    text: str = ""
    style: dict = field(default_factory=dict)   # bold, italic, strike, underline, code, href, sup, sub, esc, raw
    image: dict | None = None                    # src, alt, title


@dataclass
class _ListCtx:
    ordered: bool
    marker: str
    start: int
    loose: bool = False
    qlist: object = None       # QTextList, созданный для первого пункта


@dataclass
class _Block:
    kind: str                  # p, h, code, hr, raw, table
    quote: int = 0
    quote_id: int = 0
    lists: tuple = ()          # цепочка _ListCtx (внешний → внутренний)
    item_start: bool = False   # первый блок пункта (с маркером)
    task: bool | None = None
    level: int = 0             # заголовок
    tabs: int = 0              # отступ абзаца табуляцией
    runs: list = field(default_factory=list)
    lines: list = field(default_factory=list)   # code / raw
    lang: str = ""
    fence: str = "`"
    code_id: int = 0
    rows: list = field(default_factory=list)    # table: [[runs, …], …]
    align: list = field(default_factory=list)


class MarkdownReader:
    """Markdown → QTextDocument."""
    TASK_RE = re.compile(r"^\[([ xX])\](?:[ \t]+|$)")
    FRONT_RE = re.compile(r"\A---[ \t]*\n.*?\n(---|\.\.\.)[ \t]*(\n|\Z)", re.S)
    INLINE_HTML = {"<u>": ("underline", True), "</u>": ("underline", False),
                   "<ins>": ("underline", True), "</ins>": ("underline", False),
                   "<sup>": ("sup", True), "</sup>": ("sup", False),
                   "<sub>": ("sub", True), "</sub>": ("sub", False),
                   "<s>": ("strike", True), "</s>": ("strike", False),
                   "<del>": ("strike", True), "</del>": ("strike", False),
                   "<b>": ("bold", True), "</b>": ("bold", False),
                   "<strong>": ("bold", True), "</strong>": ("bold", False),
                   "<i>": ("italic", True), "</i>": ("italic", False),
                   "<em>": ("italic", True), "</em>": ("italic", False)}
    BR_RE = re.compile(r"^<br\s*/?>$", re.I)

    def __init__(self):
        md = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
        md.disable("code")                    # табуляция в начале — отступ абзаца (Google Docs)
        md.core.ruler.disable("text_join")    # «\\!» — отдельным токеном: запомним экранирование
        self.md = md

    # --- разбор в промежуточные блоки
    def parse(self, text: str) -> list:
        blocks = []
        m = self.FRONT_RE.match(text)
        if m:   # YAML-шапка (Obsidian и т. п.) — как есть
            blocks.append(_Block("raw", lines=m.group(0).rstrip("\n").split("\n")))
            text = text[m.end():]
        src_lines = text.split("\n")
        tokens = self.md.parse(text)
        quote, lists, item_new = 0, [], False
        quote_id, qcount = 0, 0
        ccount = 0
        cur: _Block | None = None
        table: _Block | None = None
        row: list | None = None
        i = 0
        while i < len(tokens):
            t = tokens[i]
            tp = t.type
            if tp == "blockquote_open":
                quote += 1
                if quote == 1:
                    qcount += 1
                    quote_id = qcount
            elif tp == "blockquote_close":
                quote -= 1
                if quote == 0:
                    quote_id = 0
            elif tp in ("bullet_list_open", "ordered_list_open"):
                ordered = tp == "ordered_list_open"
                start = int(t.attrs.get("start", 1)) if ordered else 1
                lists.append(_ListCtx(ordered, t.markup or ("." if ordered else "-"), start,
                                      loose=self._is_loose(tokens, i)))
            elif tp in ("bullet_list_close", "ordered_list_close"):
                lists.pop()
            elif tp == "list_item_open":
                item_new = True
            elif tp in ("paragraph_open", "heading_open"):
                cur = _Block("h" if tp == "heading_open" else "p", quote=quote, quote_id=quote_id, lists=tuple(lists),
                             item_start=item_new and bool(lists),
                             level=int(t.tag[1]) if tp == "heading_open" else 0)
                if not lists and not quote and t.map and tp == "paragraph_open":
                    cur.tabs = self._tabs(src_lines[t.map[0]])
                item_new = False
            elif tp == "inline" and table is not None and row is not None:
                row.append(self._inline(t.children or []))
            elif tp == "inline" and cur is not None:
                children = list(t.children or [])
                if cur.item_start and cur.kind == "p":
                    tm = self.TASK_RE.match(t.content)
                    if tm:
                        cur.task = tm.group(1) in "xX"
                        children = self._strip(children, tm.end())
                cur.runs = self._inline(children)
            elif tp in ("paragraph_close", "heading_close"):
                if cur is not None:
                    blocks.append(cur)
                cur = None
            elif tp == "fence":
                ccount += 1
                blocks.append(self._leaf("code", t, quote, lists, item_new, quote_id=quote_id,
                                         lines=t.content.rstrip("\n").split("\n") if t.content else [""],
                                         lang=t.info.strip(), fence=(t.markup or "`")[0], code_id=ccount))
                item_new = False
            elif tp == "hr":
                blocks.append(self._leaf("hr", t, quote, lists, item_new, quote_id=quote_id))
                item_new = False
            elif tp == "html_block":
                blocks.append(self._leaf("raw", t, quote, lists, item_new, quote_id=quote_id,
                                         lines=t.content.rstrip("\n").split("\n")))
                item_new = False
            elif tp == "table_open":
                table = _Block("table", quote=quote, lists=tuple(lists))
            elif tp == "tr_open":
                row = []
            elif tp in ("th_open", "td_open") and table is not None and not table.rows:
                style = t.attrs.get("style", "") if t.attrs else ""
                table.align.append(next((a[0] for a in ("left", "center", "right") if a in str(style)), ""))
            elif tp == "tr_close" and table is not None:
                table.rows.append(row or [])
                row = None
            elif tp == "table_close" and table is not None:
                blocks.append(table)
                table = None
            elif tp == "list_item_close" and item_new and lists:
                blocks.append(_Block("p", quote=quote, quote_id=quote_id, lists=tuple(lists), item_start=True))   # пустой пункт
                item_new = False
            i += 1
        return blocks

    @staticmethod
    def _leaf(kind, t, quote, lists, item_new, quote_id=0, **kw) -> _Block:
        return _Block(kind, quote=quote, quote_id=quote_id, lists=tuple(lists), item_start=item_new and bool(lists), **kw)

    @staticmethod
    def _is_loose(tokens, i) -> bool:
        """Список «свободный», если его абзацы не скрыты (markdown-it прячет их в плотных)."""
        depth = 0
        for t in tokens[i:]:
            if t.type in ("bullet_list_open", "ordered_list_open"):
                depth += 1
            elif t.type in ("bullet_list_close", "ordered_list_close"):
                depth -= 1
                if depth == 0:
                    return False
            elif depth == 1 and t.type == "paragraph_open":
                return not t.hidden
        return False

    @staticmethod
    def _tabs(line: str) -> int:
        n = 0
        for ch in line:
            if ch == "\t":
                n += 4
            elif ch == " ":
                n += 1
            else:
                break
        return n // 4

    @staticmethod
    def _strip(children: list, n: int) -> list:
        """Убрать первые n символов («[ ] ») из текста пункта."""
        out = []
        for c in children:
            if n > 0 and c.type in ("text", "text_special"):
                take = min(n, len(c.content))
                n -= take
                rest = c.content[take:]
                if rest:
                    c = c.copy(content=rest)
                    out.append(c)
                continue
            out.append(c)
        return out

    def _inline(self, children: list) -> list:
        runs, st = [], {}
        for c in children:
            tp = c.type
            if tp == "text":
                runs.append(_Run(c.content, dict(st)))
            elif tp == "text_special":
                runs.append(_Run(c.content, {**st, "esc": c.info == "escape"}))
            elif tp == "softbreak":
                runs.append(_Run(" ", dict(st)))
            elif tp == "hardbreak":
                runs.append(_Run(HARD_BREAK, dict(st)))
            elif tp == "code_inline":
                runs.append(_Run(c.content, {**st, "code": True}))
            elif tp in ("strong_open", "em_open", "s_open"):
                st[{"strong_open": "bold", "em_open": "italic", "s_open": "strike"}[tp]] = True
            elif tp in ("strong_close", "em_close", "s_close"):
                st.pop({"strong_close": "bold", "em_close": "italic", "s_close": "strike"}[tp], None)
            elif tp == "link_open":
                st["href"] = c.attrs.get("href", "")
            elif tp == "link_close":
                st.pop("href", None)
            elif tp == "image":
                runs.append(_Run(image={"src": c.attrs.get("src", ""), "alt": c.content,
                                        "title": c.attrs.get("title", "") or ""}, style=dict(st)))
            elif tp == "html_inline":
                tag = c.content.strip().lower()
                if self.BR_RE.match(tag):
                    runs.append(_Run(HARD_BREAK, dict(st)))
                elif tag in self.INLINE_HTML:
                    key, on = self.INLINE_HTML[tag]
                    if on:
                        st[key] = True
                    else:
                        st.pop(key, None)
                else:
                    runs.append(_Run(c.content, {**st, "raw": True}))
        return runs

    # --- построение документа
    def build(self, doc: QTextDocument, text: str) -> None:
        blocks = self.parse(text)
        doc.clear()
        cur = QTextCursor(doc)
        fresh = True   # текущий блок пуст и ещё не занят (первый в документе / после таблицы)
        for b in blocks:
            if b.kind == "table":
                if not fresh:
                    cur.insertBlock(QTextBlockFormat(), QTextCharFormat())
                self._table(cur, b)
                cur.movePosition(QTextCursor.MoveOperation.End)
                fresh = True
                continue
            lines = b.lines if b.kind in ("code", "raw") else [None]
            for n, line in enumerate(lines):
                bf = self._block_format(b, n)
                if fresh:
                    cur.setBlockFormat(bf)
                    cur.setCharFormat(QTextCharFormat())
                    fresh = False
                else:
                    cur.insertBlock(bf, QTextCharFormat())
                if n == 0:
                    self._attach_list(cur, b)
                if b.kind in ("code", "raw"):
                    cur.insertText(line, self._mono(b.kind))
                elif b.kind != "hr":
                    self._runs(cur, b.runs)

    def _block_format(self, b: _Block, line_no: int) -> QTextBlockFormat:
        bf = QTextBlockFormat()
        if b.quote:
            bf.setProperty(QUOTE, b.quote)
            bf.setLeftMargin(QUOTE_MARGIN * b.quote)
            if b.quote_id:
                bf.setProperty(B_QUOTE_ID, b.quote_id)
        if b.kind == "h":
            bf.setHeadingLevel(b.level)
        if b.tabs:
            bf.setIndent(b.tabs)
        if b.lists and not b.item_start or (b.lists and line_no > 0):
            bf.setProperty(B_CONT, len(b.lists))
            bf.setIndent(len(b.lists))
        if b.task is not None:
            bf.setMarker(MK.Checked if b.task else MK.Unchecked)
        if b.kind == "code":
            bf.setProperty(CODE_FENCE, b.fence)
            bf.setProperty(B_CODE_ID, b.code_id)
            if b.lang and line_no == 0:
                bf.setProperty(CODE_LANG, b.lang)
            bf.setBackground(QColor(THEME["surface0"]))
            bf.setNonBreakableLines(True)
        elif b.kind == "raw":
            bf.setProperty(B_RAW, True)
        elif b.kind == "hr":
            bf.setProperty(HR, QTextLength(QTextLength.Type.PercentageLength, 100))
        return bf

    def _attach_list(self, cur: QTextCursor, b: _Block) -> None:
        if not (b.lists and b.item_start):
            return
        ctx = b.lists[-1]
        if ctx.qlist is None:
            lf = QTextListFormat()
            depth = len(b.lists)
            lf.setIndent(depth)
            lf.setStyle(QTextListFormat.Style.ListDecimal if ctx.ordered else BULLETS[(depth - 1) % 3])
            if ctx.ordered:
                lf.setStart(ctx.start)
            lf.setProperty(L_BULLET, ctx.marker)
            lf.setProperty(L_LOOSE, ctx.loose)
            ctx.qlist = cur.createList(lf)
        else:
            ctx.qlist.add(cur.block())
        if b.task is not None:   # createList/add сбрасывают маркер — вернуть
            bf = cur.blockFormat()
            bf.setMarker(MK.Checked if b.task else MK.Unchecked)
            cur.setBlockFormat(bf)

    @staticmethod
    def _mono(kind: str) -> QTextCharFormat:
        f = QTextCharFormat()
        f.setFontFixedPitch(True)
        f.setFontFamilies(["monospace"])
        f.setForeground(QColor(THEME["green" if kind == "code" else "subtext"]))
        return f

    @staticmethod
    def char_format(style: dict) -> QTextCharFormat:
        f = QTextCharFormat()
        if style.get("bold"):
            f.setFontWeight(QFont.Weight.Bold)
            f.setProperty(C_STRONG, True)
        if style.get("italic"):
            f.setFontItalic(True)
            f.setProperty(C_EM, True)
        if style.get("strike"):
            f.setFontStrikeOut(True)
        if style.get("underline"):
            f.setFontUnderline(True)
        if style.get("sup"):
            f.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSuperScript)
        elif style.get("sub"):
            f.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSubScript)
        if style.get("code"):
            f.setFontFixedPitch(True)
            f.setFontFamilies(["monospace"])
            f.setForeground(QColor(THEME["green"]))
        if style.get("href") is not None:
            f.setAnchor(True)
            f.setAnchorHref(style["href"])
            f.setForeground(QColor(THEME["accent"]))
            f.setFontUnderline(True)
        if style.get("esc"):
            f.setProperty(C_ESC, True)
        if style.get("raw"):
            f.setProperty(C_RAW, True)
            f.setForeground(QColor(THEME["subtext"]))
        return f

    def _runs(self, cur: QTextCursor, runs: list) -> None:
        for r in runs:
            if r.image is not None:
                fmt = QTextImageFormat()
                fmt.merge(self.char_format(r.style))
                fmt.setName(r.image["src"])
                fmt.setProperty(ALT, r.image["alt"])
                if r.image["title"]:
                    fmt.setProperty(TITLE, r.image["title"])
                cur.insertImage(fmt)
            elif r.text:
                cur.insertText(r.text, self.char_format(r.style))

    def _table(self, cur: QTextCursor, b: _Block) -> None:
        rows = [r for r in b.rows if r is not None]
        ncols = max((len(r) for r in rows), default=1) or 1
        tf = QTextTableFormat()
        tf.setBorder(1)
        tf.setBorderBrush(QColor(THEME["surface2"]))
        tf.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
        tf.setCellPadding(6)
        tf.setCellSpacing(0)
        tf.setBorderCollapse(True)
        tf.setHeaderRowCount(1)
        tf.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
        tf.setProperty(T_ALIGN, ",".join(b.align))
        if b.quote:
            tf.setLeftMargin(QUOTE_MARGIN * b.quote)
        table = cur.insertTable(max(1, len(rows)), ncols, tf)
        aligns = {"l": Qt.AlignmentFlag.AlignLeft, "c": Qt.AlignmentFlag.AlignHCenter,
                  "r": Qt.AlignmentFlag.AlignRight}
        for ri, r in enumerate(rows):
            for ci in range(ncols):
                cell = table.cellAt(ri, ci)
                if ri == 0:
                    cf = QTextTableCellFormat()
                    cf.setBackground(QColor(THEME["surface0"]))
                    cell.setFormat(cf)
                cc = cell.firstCursorPosition()
                a = b.align[ci] if ci < len(b.align) else ""
                if a:
                    bf = cc.blockFormat()
                    bf.setAlignment(aligns[a])
                    cc.setBlockFormat(bf)
                if ci < len(r):
                    self._runs(cc, r[ci])


# ====================================================================== запись
class InlineWriter:
    """Фрагменты одного блока / ячейки → строки Markdown (по жёстким переносам)."""
    ORDER = ("href", "strike", "bold", "italic", "underline", "sup", "sub")
    OPEN = {"strike": "~~", "bold": "**", "italic": "*", "underline": "<u>", "sup": "<sup>", "sub": "<sub>"}
    CLOSE = {"strike": "~~", "bold": "**", "italic": "*", "underline": "</u>", "sup": "</sup>", "sub": "</sub>"}
    FLANK = ("strike", "bold", "italic")   # у этих разделителей пробел внутри недопустим
    ENTITY_RE = re.compile(r"&(#\d+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")
    ORDERED_START_RE = re.compile(r"^\d{1,9}[.)]( |\t|$)")
    AUTOLINK_RE = re.compile(r"\[((?:https?|ftp|mailto):[^\]\s<>\\]+)\]\(\1\)")
    PUNCT = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")

    def __init__(self, heading: int = 0, in_table: bool = False):
        self.heading = heading
        self.in_table = in_table

    # --- стиль фрагмента
    def _style(self, f: QTextCharFormat) -> dict:
        s = {}
        if f.isAnchor() and f.anchorHref():
            s["href"] = f.anchorHref()
        if f.fontStrikeOut():
            s["strike"] = True
        # в заголовке жирный — его обычный вид: «**» только если он был в файле
        if f.boolProperty(C_STRONG) if self.heading else f.fontWeight() > 500:
            s["bold"] = True
        if f.boolProperty(C_EM) if HeadingStyle.is_italic(self.heading) else f.fontItalic():
            s["italic"] = True
        if f.fontUnderline() and "href" not in s:
            s["underline"] = True
        va = f.verticalAlignment()
        if va == QTextCharFormat.VerticalAlignment.AlignSuperScript:
            s["sup"] = True
        elif va == QTextCharFormat.VerticalAlignment.AlignSubScript:
            s["sub"] = True
        return s

    def segments(self, block) -> list:
        """[(текст | None, стиль, формат)] — None у текста означает картинку."""
        out = []
        it = block.begin()
        while not it.atEnd():
            fr = it.fragment()
            f = fr.charFormat()
            if f.isImageFormat():
                for _ in fr.text():
                    out.append((None, self._style(f), f))
            else:
                out.append((fr.text(), self._style(f), f))
            it += 1
        return out

    # --- запись
    def write(self, segments: list) -> list:
        lines, buf = [], []
        stack: list = []   # открытые стили: [(ключ, значение)]
        self._line_start = True

        def emit(s: str) -> None:
            if s:
                buf.append(s)
                self._line_start = False

        def close_to(n: int) -> None:
            while len(stack) > n:
                k, v = stack.pop()
                buf.append(f"]({self._dest(v)})" if k == "href" else self.CLOSE[k])

        segs = self._split_ws(segments)

        def run_length(k, v, i) -> int:
            n = 0
            while i + n < len(segs) and segs[i + n][1].get(k) == v:
                n += 1
            return n

        def apply(style: dict, i: int) -> None:
            keep = 0
            for k, v in stack:
                if style.get(k) == v:
                    keep += 1
                else:
                    break
            close_to(keep)
            # снаружи — то, что длится дольше: «*__Лукарион__ (Lukarion)*», а не два курсива
            new = [k for k in self.ORDER if k in style and all(sk != k for sk, _ in stack)]
            new.sort(key=lambda k: (-run_length(k, style[k], i), k != "href", self.ORDER.index(k)))
            for k in new:
                stack.append((k, style[k]))
                emit("[" if k == "href" else self.OPEN[k])

        for i, (text, style, fmt) in enumerate(segs):
            if text is None:   # картинка
                apply(style, i)
                emit(self._image(fmt))
                continue
            parts = text.split(HARD_BREAK)
            for pi, part in enumerate(parts):
                if pi:
                    close_to(0)   # разметку через перенос не тянем — закрыть и открыть заново
                    lines.append("".join(buf).rstrip(" \t"))
                    buf = []
                    self._line_start = True
                if not part:
                    continue
                apply(style, i)
                if fmt.fontFixedPitch():
                    emit(self._code(part))
                elif fmt.boolProperty(C_RAW):
                    emit(part)
                else:
                    emit(self._escape(part, fmt.boolProperty(C_ESC)))
        close_to(0)
        lines.append("".join(buf).rstrip(" \t") if not self.in_table else "".join(buf).strip())
        return [self.AUTOLINK_RE.sub(r"<\1>", ln) for ln in lines]

    def _split_ws(self, segments: list) -> list:
        """Пробелы на границе, где **, *, ~~ открываются или закрываются, выносятся
        наружу: «** текст**» — не разметка. Внутри длящегося стиля пробелы не трогаем."""
        out = []
        n = len(segments)
        for i, (text, style, fmt) in enumerate(segments):
            if text is None or fmt.fontFixedPitch():
                out.append((text, style, fmt))
                continue
            prev = segments[i - 1][1] if i else {}
            nxt = segments[i + 1][1] if i + 1 < n else {}
            opening = {k for k in self.FLANK if k in style and prev.get(k) != style[k]}
            closing = {k for k in self.FLANK if k in style and nxt.get(k) != style[k]}
            core = text.strip(" \t")
            if not core and (opening or closing):
                out.append((text, {k: v for k, v in style.items() if k not in opening | closing}, fmt))
                continue
            lead = text[:len(text) - len(text.lstrip(" \t"))] if opening else ""
            trail = text[len(text.rstrip(" \t")):] if closing else ""
            if lead:
                out.append((lead, {k: v for k, v in style.items() if k not in opening}, fmt))
            out.append((text[len(lead):len(text) - len(trail)], style, fmt))
            if trail:
                out.append((trail, {k: v for k, v in style.items() if k not in closing}, fmt))
        return out

    @staticmethod
    def _dest(url: str) -> str:
        if not url or re.search(r"[\s()<>]", url):
            return "<" + url.replace("<", "%3C").replace(">", "%3E") + ">"
        return url

    def _image(self, f: QTextCharFormat) -> str:
        img = f.toImageFormat()
        alt = str(img.property(ALT) or "")
        if alt == NOALT:
            alt = ""
        title = str(img.property(TITLE) or "")
        alt = alt.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
        t = ' "' + title.replace('"', '\\"') + '"' if title else ""
        return f"![{alt}]({self._dest(img.name())}{t})"

    def _code(self, s: str) -> str:
        if self.in_table:
            s = s.replace("|", "\\|")
        ticks = "`"
        while ticks in s:
            ticks += "`"
        pad = " " if s.startswith("`") or s.endswith("`") or (s.startswith(" ") and s.endswith(" ") and s.strip()) else ""
        return f"{ticks}{pad}{s}{pad}{ticks}"

    def _escape(self, s: str, was_escaped: bool) -> str:
        out = []
        n = len(s)
        start = self._line_start
        for i, ch in enumerate(s):
            prev = s[i - 1] if i else ""
            nxt = s[i + 1] if i + 1 < n else ""
            esc = False
            if was_escaped and ch in self.PUNCT:
                esc = True
            elif ch == "\\":
                esc = True
            elif ch == "*":
                esc = not ((not prev or prev.isspace()) and (not nxt or nxt.isspace()))
            elif ch == "_":
                esc = not (prev.isalnum() and nxt.isalnum())
            elif ch == "`":
                esc = True
            elif ch == "~":
                esc = prev == "~" or nxt == "~"
            elif ch == "[":
                # «[ ]» / «[x]» (отметки в таблицах) и «[^1]» (сноски) — как есть, если это не ссылка
                esc = not ((re.match(r"\[[ xX]\]", s[i:i + 3]) and s[i + 3:i + 4] not in ("(", "[", ":"))
                           or nxt == "^")
            elif ch == "<":
                esc = nxt.isalpha() or nxt in "/!?"
            elif ch == "!":
                esc = nxt == "["
            elif ch == "&":
                esc = bool(self.ENTITY_RE.match(s, i))
            elif ch == "|":
                esc = self.in_table
            if not esc and start and i == 0:
                esc = self._line_start_escape(s)
            out.append("\\" + ch if esc else ch)
        return "".join(out)

    def _line_start_escape(self, s: str) -> bool:
        """Первый символ строки, из-за которого она стала бы заголовком, списком, цитатой…"""
        ch = s[0]
        if ch == "#" and re.match(r"#{1,6}( |\t|$)", s):
            return True
        if ch in "-+*" and (len(s) == 1 or s[1] in " \t"):
            return True
        if ch == ">":
            return True
        if ch in "-_*=" and re.fullmatch(r"[-_*= \t]+", s):
            return True
        return False

    def fix_ordered_start(self, line: str) -> str:
        """«1. текст» в начале строки абзаца — не нумерованный список: «1\\. текст»."""
        m = self.ORDERED_START_RE.match(line)
        if m:
            d = len(line) - len(line.lstrip("0123456789"))
            return line[:d] + "\\" + line[d:]
        return line


class MarkdownWriter:
    """QTextDocument → Markdown. Без переносов строк; списки, цитаты, таблицы, код."""

    def write(self, doc: QTextDocument) -> str:
        entries = []
        root = doc.rootFrame()
        it = root.begin()
        widths: dict = {}   # глубина списка → отступ содержимого его пункта
        while not it.atEnd():
            frame = it.currentFrame()
            if isinstance(frame, QTextTable):
                entries.append(self._table(frame))
            elif frame is not None:
                pass
            else:
                blk = it.currentBlock()
                e = self._block(blk, widths)
                if e is not None:
                    e["qid"] = blk.blockFormat().intProperty(B_QUOTE_ID)
                    entries.append(e)
            it += 1
        entries = self._group(entries)
        out = []
        for i, e in enumerate(entries):
            if i:
                sep = self._separator(entries[i - 1], e)
                if sep is not None:
                    out.append(sep)
            out.extend(e["lines"])
        return "\n".join(out).rstrip("\n") + "\n" if out else ""

    # --- блоки
    def _block(self, b, widths: dict) -> dict | None:
        bf = b.blockFormat()
        quote = bf.intProperty(QUOTE) if bf.hasProperty(QUOTE) else 0
        qp = "> " * quote
        lst = b.textList()
        level = bf.headingLevel()
        if bf.hasProperty(CODE_FENCE):
            fence = str(bf.property(CODE_FENCE) or "`")[:1] or "`"
            return {"kind": "code", "quote": quote, "lines": [b.text()], "fence": fence,
                    "cid": bf.intProperty(B_CODE_ID),
                    "lang": str(bf.property(CODE_LANG) or ""), "prefix": qp + self._cont_prefix(bf, widths)}
        if bf.boolProperty(B_RAW):
            return {"kind": "raw", "quote": quote, "lines": [qp + b.text()]}
        if bf.hasProperty(HR):
            return {"kind": "hr", "quote": quote, "lines": [qp + self._cont_prefix(bf, widths) + "---"]}
        iw = InlineWriter(heading=level)
        lines = iw.write(iw.segments(b))
        if lst is not None:
            lf = lst.format()
            depth = max(1, lf.indent())
            for d in [d for d in widths if d > depth]:
                del widths[d]
            base = widths.get(depth - 1, 0) if depth > 1 else 0
            marker = self._marker(lst, b)
            widths[depth] = base + len(marker)
            mk = bf.marker()
            task = "[x] " if mk == MK.Checked else "[ ] " if mk == MK.Unchecked else ""
            head = "#" * level + " " if level else ""
            body = [task + head + lines[0]] + [iw.fix_ordered_start(ln) for ln in lines[1:]]
            if not task and not head:
                body[0] = iw.fix_ordered_start(body[0])
            first = (qp + " " * base + marker + body[0]).rstrip() if not body[0] else qp + " " * base + marker + body[0]
            rest = [qp + " " * widths[depth] + ln for ln in body[1:]]
            return {"kind": "item", "quote": quote, "loose": bool(lf.boolProperty(L_LOOSE)),
                    "heading": bool(level), "lines": self._hard([first] + rest)}
        if bf.hasProperty(B_CONT):
            pre = qp + self._cont_prefix(bf, widths)
            if not b.text().strip():
                return None
            if level:
                return {"kind": "cont", "quote": quote, "heading": True,
                        "loose": self._loose_of(b), "lines": [pre + "#" * level + " " + lines[0]]}
            lines = [iw.fix_ordered_start(ln) for ln in lines]
            return {"kind": "cont", "quote": quote, "loose": self._loose_of(b),
                    "lines": self._hard([pre + ln for ln in lines])}
        widths.clear()
        if level:
            return {"kind": "h", "quote": quote, "lines": [qp + "#" * level + (" " + lines[0] if lines[0] else "")]}
        if not b.text().strip():
            return None   # пустой абзац — в Markdown его нет
        tabs = "\t" * max(0, bf.indent())
        lines = [iw.fix_ordered_start(ln) for ln in lines]
        return {"kind": "p", "quote": quote, "lines": self._hard([qp + tabs + ln for ln in lines])}

    @staticmethod
    def _hard(lines: list) -> list:
        """Жёсткий перенос — два пробела в конце строки (как у Google Docs)."""
        return [ln + "  " if i < len(lines) - 1 else ln for i, ln in enumerate(lines)]

    @staticmethod
    def _cont_prefix(bf, widths: dict) -> str:
        if not bf.hasProperty(B_CONT):
            return ""
        d = bf.intProperty(B_CONT)
        return " " * widths.get(d, 2 * d)

    @staticmethod
    def _marker(lst, b) -> str:
        lf = lst.format()
        m = str(lf.property(L_BULLET) or "")
        if lf.style() in (QTextListFormat.Style.ListDecimal, QTextListFormat.Style.ListLowerAlpha,
                          QTextListFormat.Style.ListUpperAlpha, QTextListFormat.Style.ListLowerRoman,
                          QTextListFormat.Style.ListUpperRoman):
            delim = m if m in (".", ")") else "."
            return f"{lf.start() + lst.itemNumber(b)}{delim} "
        return (m if m in ("-", "*", "+") else "-") + " "

    @staticmethod
    def _group(entries: list) -> list:
        """Строки кода подряд → один блок с ограждением; HTML-строки подряд → один блок."""
        out = []
        for e in entries:
            prev = out[-1] if out else None
            if e["kind"] == "code":
                if prev and prev["kind"] == "codegrp" and prev["quote"] == e["quote"] \
                        and prev["cid"] == e["cid"] and prev["prefix"] == e["prefix"]:
                    prev["body"].append(e["lines"][0])
                else:
                    out.append({"kind": "codegrp", "quote": e["quote"], "fence": e["fence"], "cid": e["cid"],
                                "lang": e["lang"], "prefix": e["prefix"], "body": [e["lines"][0]]})
                continue
            if e["kind"] == "raw" and prev and prev["kind"] == "raw" and prev["quote"] == e["quote"]:
                prev["lines"].extend(e["lines"])
                continue
            out.append(e)
        for e in out:
            if e["kind"] == "codegrp":
                body = e.pop("body")
                f = e["fence"] * 3
                while any(ln.lstrip().startswith(f) for ln in body):
                    f += e["fence"]
                p = e["prefix"]
                e["lines"] = [p + f + e["lang"]] + [p + ln if ln else p.rstrip() for ln in body] + [p + f]
                e["kind"] = "code"
        return out

    @staticmethod
    def _loose_of(b) -> bool:
        """Плотность списка, которому принадлежит блок-продолжение (ближайший пункт выше)."""
        p = b.previous()
        while p.isValid():
            if p.textList() is not None:
                return bool(p.textList().format().boolProperty(L_LOOSE))
            if not p.blockFormat().hasProperty(B_CONT):
                break
            p = p.previous()
        return False

    @staticmethod
    def _separator(a: dict, b: dict) -> str | None:
        list_kinds = ("item", "cont")
        if b["kind"] == "item" and a["kind"] in list_kinds and not b.get("loose"):
            return None   # плотный список — без пустых строк
        if b["kind"] == "cont" and a["kind"] in list_kinds and a.get("heading") and not b.get("loose"):
            return None   # после заголовка абзац не склеится — пустая строка не нужна
        q = min(a["quote"], b["quote"])
        if q and a.get("qid", 0) != b.get("qid", 0):
            return ""   # две разные цитаты подряд — пустая строка их разделяет
        return ("> " * q).rstrip() if q else ""

    # --- таблица
    def _table(self, t: QTextTable) -> dict:
        tf = t.format()
        align = str(tf.property(T_ALIGN) or "").split(",")
        rows = []
        for r in range(t.rows()):
            cells = []
            for c in range(t.columns()):
                cell = t.cellAt(r, c)
                if cell.row() != r or cell.column() != c:   # объединённые ячейки
                    cells.append("")
                    continue
                parts = []
                blk = cell.firstCursorPosition().block()   # у QTextTableCell в PyQt нет begin()
                last = cell.lastCursorPosition().position()
                while blk.isValid() and blk.position() <= last:
                    iw = InlineWriter(in_table=True)
                    parts.append("<br>".join(iw.write(iw.segments(blk))))
                    blk = blk.next()
                cells.append("<br>".join(p for p in parts if p))
            rows.append(cells)
        ncols = t.columns()
        sep = []
        for c in range(ncols):
            a = align[c] if c < len(align) else ""
            sep.append({"l": ":----", "c": ":----:", "r": "----:"}.get(a, "-----"))
        lines = ["| " + " | ".join(rows[0]) + " |" if rows else "|  |",
                 "| " + " | ".join(sep) + " |"]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return {"kind": "table", "quote": 0, "lines": lines}
