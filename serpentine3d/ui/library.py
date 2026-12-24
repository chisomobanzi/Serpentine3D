"""The Library: every tool on one searchable sheet (Ctrl+Shift+P).

It opens on what can take what you hold, best first, with what you ran
lately, what you pinned and every family down the side. Typing searches
names, typed words and what tools do; the arrows move, Enter runs, Ctrl+D
pins, Esc clears the search and then closes. The footer gives the word to
type next time, since the command line stays the fastest way in.

What it lists, and how it finds things, is `library_model`.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem,
                               QStyledItemDelegate, QStyle, QVBoxLayout,
                               QWidget)

from . import capsule_model as cm
from . import library_model as lm
from .icons import command_icon

SIZE = QSize(852, 600)
NAV_W = 188
TILE_H = 74
TILE_MIN_W = 270
RADIUS = 14

_ENTRY = Qt.ItemDataRole.UserRole
_KEY = Qt.ItemDataRole.UserRole + 1
_COUNT = Qt.ItemDataRole.UserRole + 2
_PINNED = Qt.ItemDataRole.UserRole + 3
_RULE = "-"                       # the nav's line between groups

_STYLE = """
QWidget#library { background: transparent; }
QWidget { color: #CFD0D2; font-size: 13px; }
QLineEdit#librarySearch {
    background: #1E1F22; border: 1px solid #45464D; border-radius: 9px;
    color: #E8E9EA; font-size: 14px; padding: 0 8px; min-height: 34px;
}
QLineEdit#librarySearch:focus { border-color: #6A6B72; }
QLabel#libraryKey, QLabel#libraryHints { color: #85868A; font-size: 12px; }
QLabel#libraryHeading { color: #E8E9EA; font-size: 14px; font-weight: 600; }
QLabel#libraryNote { color: #85868A; font-size: 12.5px; }
QLabel#libraryWord { color: #85868A; font-size: 12px; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget#libraryNav { background: #26272B; padding: 10px 8px; }
QFrame#libraryLine { background: #1B1C1F; border: none; }
"""


def _magnifier() -> QIcon:
    pix = QPixmap(22, 22)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor("#9A9B9E"), 1.9, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap))
    p.drawEllipse(QRectF(3.5, 3.5, 12, 12))
    p.drawLine(14, 14, 19, 19)
    p.end()
    return QIcon(pix)


def _two_lines(fm: QFontMetrics, text: str, width: int) -> list[str]:
    """`text` wrapped into at most two lines of `width`, the second ending
    in an ellipsis if there is more."""
    words, lines, line = text.split(), [], ""
    for i, word in enumerate(words):
        trial = f"{line} {word}".strip()
        if fm.horizontalAdvance(trial) <= width or not line:
            line = trial
            continue
        lines.append(line)
        if len(lines) == 1:
            rest = " ".join(words[i:])
            lines.append(fm.elidedText(rest, Qt.TextElideMode.ElideRight,
                                       width))
            return lines
        line = word
    if line:
        lines.append(line)
    return lines[:2]


class _TileDelegate(QStyledItemDelegate):
    """A tool's tile: its icon, its name, the word that types it and a
    line or two on what it does."""

    def paint(self, p, option, index):
        entry = index.data(_ENTRY)
        if entry is None:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(4, 4, -4, -4)
        current = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        path = QPainterPath()
        path.addRoundedRect(r, 9, 9)
        p.fillPath(path, QColor("#3F4047" if current else
                                "#393A40" if hover else "#33343A"))
        if current:
            p.setPen(QPen(QColor("#55565E"), 1))
            p.drawPath(path)
        icon = command_icon(entry.command)
        if icon is not None:
            icon.paint(p, QRect(int(r.left()) + 12, int(r.top()) + 12, 28, 28))
        left = int(r.left()) + 52
        width = int(r.right()) - left - 12
        name = QFont(option.font)
        name.setPixelSize(13)
        name.setWeight(QFont.Weight.DemiBold)
        p.setFont(name)
        p.setPen(QColor("#E8E9EA"))
        fm = QFontMetrics(name)
        top = int(r.top()) + 10
        label = fm.elidedText(entry.label, Qt.TextElideMode.ElideRight,
                              width - 60)
        p.drawText(left, top + fm.ascent(), label)
        word = QFont("monospace")
        word.setStyleHint(QFont.StyleHint.Monospace)
        word.setPixelSize(11)
        p.setFont(word)
        p.setPen(QColor("#85868A"))
        p.drawText(left + fm.horizontalAdvance(label) + 8,
                   top + fm.ascent(), entry.word)
        if index.data(_PINNED):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#D9A441"))
            p.drawEllipse(QRectF(r.right() - 16, r.top() + 12, 6, 6))
        small = QFont(option.font)
        small.setPixelSize(12)
        p.setFont(small)
        p.setPen(QColor("#A4A6AB"))
        sm = QFontMetrics(small)
        y = top + fm.height() + 4
        for line in _two_lines(sm, entry.summary, width):
            p.drawText(left, y + sm.ascent(), line)
            y += sm.height()
        p.restore()

    def sizeHint(self, option, index):
        return self.parent().tile_size()


class _NavDelegate(QStyledItemDelegate):
    """A line of the side list: its name, its count, a gold dot for what
    you hold, and a rule between the groups."""

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect)
        if index.data(_KEY) == _RULE:
            p.fillRect(QRectF(r.left() + 10, r.center().y(),
                              r.width() - 20, 1), QColor("#3D3E44"))
            p.restore()
            return
        current = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        held = index.data(_KEY) == "held"
        if current or hover:
            path = QPainterPath()
            path.addRoundedRect(r.adjusted(0, 1, 0, -1), 6, 6)
            p.fillPath(path, QColor("#4A3F28" if current else "#2F3035"))
        x = r.left() + 10
        if held:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#D9A441"))
            p.drawEllipse(QRectF(x, r.center().y() - 3.5, 7, 7))
            x += 15
        font = QFont(option.font)
        font.setPixelSize(13)
        if current:
            font.setWeight(QFont.Weight.Medium)
        p.setFont(font)
        p.setPen(QColor("#F0D9A8" if current else "#CFD0D2"))
        text_r = QRectF(x, r.top(), r.right() - x - 30, r.height())
        p.drawText(text_r, int(Qt.AlignmentFlag.AlignVCenter), index.data(
            Qt.ItemDataRole.DisplayRole))
        small = QFont(option.font)
        small.setPixelSize(12)
        p.setFont(small)
        p.setPen(QColor("#85868A"))
        p.drawText(QRectF(r.right() - 40, r.top(), 30, r.height()),
                   int(Qt.AlignmentFlag.AlignVCenter
                       | Qt.AlignmentFlag.AlignRight),
                   str(index.data(_COUNT)))
        p.restore()

    def sizeHint(self, option, index):
        return QSize(NAV_W - 16, 13 if index.data(_KEY) == _RULE else 31)


class _Tiles(QListWidget):
    """The grid of tiles, as many columns as fit."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("libraryTiles")
        # a flow of tiles that wraps, each as wide as a column: a grid in
        # icon mode caches sizes, and wraps a row that only just fits
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setItemDelegate(_TileDelegate(self))

    @property
    def columns(self) -> int:
        return max(1, self.viewport().width() // TILE_MIN_W)

    def tile_size(self) -> QSize:
        # one short of filling the row, which would wrap it
        return QSize((self.viewport().width() - 1) // self.columns, TILE_H)

    def viewportEvent(self, event):
        # the viewport, not the list: a scroll bar coming takes its width
        if event.type() == QEvent.Type.Resize:
            self.doItemsLayout()
        return super().viewportEvent(event)


class Library(QWidget):
    """The sheet itself. `run` is given a command's name to run; `held` is
    what the selection holds; `recent` the words lately typed."""

    def __init__(self, parent, run, held: cm.Held | None = None,
                 recent=(), cfg=None, section: str | None = None,
                 shortcut: str = "Ctrl+Shift+P"):
        super().__init__(parent, Qt.WindowType.Popup
                         | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("library")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setStyleSheet(_STYLE)
        self._run = run
        self._cfg = cfg
        self._held = held or cm.Held("nothing", 0)
        self._recent = list(recent)
        self._sections: dict[str, lm.Section] = {}
        self._key: str | None = None      # the section shown, if any

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(16, 10, 16, 10)
        top.setSpacing(12)
        self.search = QLineEdit()
        self.search.setObjectName("librarySearch")
        self.search.addAction(_magnifier(),
                              QLineEdit.ActionPosition.LeadingPosition)
        self.search.setPlaceholderText(
            f"Search {len(lm.entries())} tools by name, word or what "
            "they do")
        self.search.textChanged.connect(self._searched)
        self.search.installEventFilter(self)
        top.addWidget(self.search, 1)
        key = QLabel(shortcut)
        key.setObjectName("libraryKey")
        top.addWidget(key)
        outer.addLayout(top)
        outer.addWidget(self._line())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("libraryNav")
        self.nav.setFixedWidth(NAV_W)
        self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.nav.setMouseTracking(True)
        self.nav.setItemDelegate(_NavDelegate(self.nav))
        self.nav.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.nav.itemClicked.connect(self._nav_clicked)
        body.addWidget(self.nav)
        content = QVBoxLayout()
        content.setContentsMargins(14, 14, 14, 6)
        content.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.heading = QLabel()
        self.heading.setObjectName("libraryHeading")
        head.addWidget(self.heading)
        self.note = QLabel()
        self.note.setObjectName("libraryNote")
        head.addWidget(self.note, 1)
        head.setContentsMargins(4, 0, 0, 0)
        content.addLayout(head)
        self.tiles = _Tiles()
        self.tiles.currentRowChanged.connect(lambda _row: self._say_word())
        self.tiles.itemClicked.connect(self._tile_clicked)
        content.addWidget(self.tiles, 1)
        body.addLayout(content, 1)
        outer.addLayout(body, 1)
        outer.addWidget(self._line())

        foot = QHBoxLayout()
        foot.setContentsMargins(16, 9, 16, 9)
        hints = QLabel("<span style='color:#CFD0D2'>↵</span> Run"
                       "&nbsp;&nbsp;&nbsp;&nbsp;"
                       "<span style='color:#CFD0D2'>Ctrl+D</span> Pin"
                       "&nbsp;&nbsp;&nbsp;&nbsp;"
                       "<span style='color:#CFD0D2'>Esc</span> Close")
        hints.setObjectName("libraryHints")
        foot.addWidget(hints)
        foot.addStretch(1)
        self.word = QLabel()
        self.word.setObjectName("libraryWord")
        foot.addWidget(self.word)
        outer.addLayout(foot)

        self._fill_nav()
        self.show_section(section or self._first_section())

    # -- what it shows --

    def _line(self):
        line = QWidget()
        line.setObjectName("libraryLine")
        line.setFixedHeight(1)
        line.setStyleSheet("background: #1B1C1F;")
        return line

    def _pins(self) -> list[str]:
        if self._cfg is None:
            return list(getattr(self, "_own_pins", []))
        return list(self._cfg.get("library", "pinned", default=[]) or [])

    def _set_pins(self, pins: list[str]):
        if self._cfg is None:
            self._own_pins = list(pins)
        else:
            self._cfg.set("library", "pinned", list(pins))

    def _build_sections(self):
        sections = {}
        held = lm.held_section(self._held)
        if held is not None:
            sections["held"] = held
        sections["recent"] = lm.recent_section(self._recent)
        sections["pinned"] = lm.pinned_section(self._pins())
        for family in lm.families():
            sections[family.key] = family
        self._sections = sections

    def _fill_nav(self):
        self._build_sections()
        self.nav.blockSignals(True)
        self.nav.clear()
        ruled = False
        for key, section in self._sections.items():
            if key not in ("held", "recent", "pinned") and not ruled:
                rule = QListWidgetItem("")
                rule.setData(_KEY, _RULE)
                rule.setFlags(Qt.ItemFlag.NoItemFlags)
                self.nav.addItem(rule)
                ruled = True
            item = QListWidgetItem(section.title)
            item.setData(_KEY, key)
            item.setData(_COUNT, len(section.entries))
            self.nav.addItem(item)
        self.nav.blockSignals(False)
        self._mark_nav()

    def _mark_nav(self):
        for row in range(self.nav.count()):
            if self.nav.item(row).data(_KEY) == self._key:
                self.nav.setCurrentRow(row)
                return
        self.nav.setCurrentRow(-1)

    def _first_section(self) -> str:
        if "held" in self._sections:
            return "held"
        if self._sections["recent"].entries:
            return "recent"
        return lm.FAMILIES[0]

    def show_section(self, key: str):
        """Show one section's tiles, clearing any search."""
        self._build_sections()
        section = self._sections.get(key)
        if section is None:
            return
        self._key = key
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        self._mark_nav()
        self.heading.setText(section.title)
        note = section.note
        if not section.entries and key == "recent":
            note = "Nothing yet. What you run shows here."
        elif not section.entries and key == "pinned":
            note = "Nothing pinned. Ctrl+D on a tool keeps it here."
        self.note.setText(note)
        self._show(section.entries)

    def nav_to(self, title: str):
        for key, section in self._sections.items():
            if section.title == title:
                self.show_section(key)
                return

    def _show(self, entries):
        pins = set(self._pins())
        self.tiles.clear()
        for entry in entries:
            item = QListWidgetItem()
            item.setData(_ENTRY, entry)
            item.setData(_PINNED, entry.command in pins)
            item.setToolTip(f"{entry.label}\n{entry.summary}\n"
                            f"Type: {entry.word}")
            self.tiles.addItem(item)
        if self.tiles.count():
            self.tiles.setCurrentRow(0)
        self._say_word()

    def _searched(self, text: str):
        if not text.strip():
            self.show_section(self._key or self._first_section())
            return
        found = lm.search(text)
        self.nav.setCurrentRow(-1)
        self.heading.setText("Results")
        if found:
            n = len(found)
            self.note.setText(f"{n} tool{'s' if n != 1 else ''} match.")
        else:
            self.note.setText("Nothing matches. Try what it does, like "
                              "“round corner”.")
        self._show(found)

    def _say_word(self):
        entry = self.current_entry()
        self.word.setText(
            "" if entry is None else
            "Next time, type <span style='font-family:monospace;"
            f"color:#CFD0D2'>{entry.word}</span> in the command line.")

    # -- reading it --

    def entry_at(self, row: int) -> lm.Entry | None:
        item = self.tiles.item(row)
        return None if item is None else item.data(_ENTRY)

    def current_entry(self) -> lm.Entry | None:
        return self.entry_at(self.tiles.currentRow())

    # -- doing --

    def run_current(self):
        entry = self.current_entry()
        if entry is None:
            return
        self.close()
        self._run(entry.command)

    def toggle_pin(self):
        entry = self.current_entry()
        if entry is None:
            return
        row = self.tiles.currentRow()
        self._set_pins(lm.toggle_pin(self._pins(), entry.command))
        searching = bool(self.search.text().strip())
        self._fill_nav()
        if self._key == "pinned" and not searching:
            self.show_section("pinned")
            self.tiles.setCurrentRow(min(row, self.tiles.count() - 1))
            return
        item = self.tiles.item(row)
        item.setData(_PINNED, entry.command in self._pins())
        if searching:
            self.nav.setCurrentRow(-1)

    def _move(self, delta: int):
        count = self.tiles.count()
        if not count:
            return
        row = max(0, min(count - 1, self.tiles.currentRow() + delta))
        self.tiles.setCurrentRow(row)
        self.tiles.scrollToItem(self.tiles.item(row))

    def _step_section(self, step: int):
        keys = [k for k in self._sections]
        at = keys.index(self._key) if self._key in keys else -1
        self.show_section(keys[(at + step) % len(keys)])

    def _nav_clicked(self, item):
        key = item.data(_KEY)
        if key and key != _RULE:
            self.show_section(key)
        self.search.setFocus()

    def _tile_clicked(self, item):
        self.tiles.setCurrentItem(item)
        self.run_current()

    def eventFilter(self, obj, event):
        if obj is not self.search or event.type() != QEvent.Type.KeyPress:
            return False
        key, mods = event.key(), event.modifiers()
        cols = self.tiles.columns
        typing = bool(self.search.text())
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.run_current()
        elif key == Qt.Key.Key_Escape:
            if typing:
                self.search.clear()
            else:
                self.close()
        elif key == Qt.Key.Key_D and \
                mods & Qt.KeyboardModifier.ControlModifier:
            self.toggle_pin()
        elif key == Qt.Key.Key_Down:
            self._move(cols)
        elif key == Qt.Key.Key_Up:
            self._move(-cols)
        elif key == Qt.Key.Key_Right and not typing:
            self._move(1)
        elif key == Qt.Key.Key_Left and not typing:
            self._move(-1)
        elif key == Qt.Key.Key_Tab:
            self._step_section(1)
        elif key == Qt.Key.Key_Backtab:
            self._step_section(-1)
        else:
            return False
        return True

    # -- the sheet --

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5,
                                                         -0.5),
                            RADIUS, RADIUS)
        p.fillPath(path, QColor("#2A2B30"))
        p.setPen(QPen(QColor("#4A4B52"), 1))
        p.drawPath(path)

    def open_over(self, window):
        """Show it over `window`, centred and near the top, as big as the
        window allows."""
        size = QSize(min(SIZE.width(), window.width() - 48),
                     min(SIZE.height(), window.height() - 140))
        self.resize(size)
        at = window.mapToGlobal(QPoint((window.width() - size.width()) // 2,
                                       64))
        self.move(at)
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
