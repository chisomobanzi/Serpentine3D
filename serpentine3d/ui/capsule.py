"""The capsule: one floating control over the panes.

Holding nothing it offers things to make; holding something, the commands
that can take it; while a command runs, that command's question, at
clicking size and where you are already looking. By default it is a
sliver that opens by itself for a command that asks you something, and
goes back once the command is done; or it stays open, shrinking to a
sliver while the view moves, or stays open even then, or is off, as you
choose (`MODES`).
It keeps to the bottom edge of the panes, all of them together, or to
their left, right or top (`EDGES`); on a side it stands upright, a column
rather than a row.

What it shows is decided in `capsule_model`. This module draws it and
routes its clicks through the same paths typing takes: a command button
runs the command as if its name were typed, an answer chip answers as the
command line's chip would, Done and OK are Enter. Nothing here is a second
way of doing anything.

The widget lives on the window's viewing area, over the panes, rather
than on any one of them: in four views the pane you work in is a corner of
the window, and its foot is the middle of the screen. The window keeps a
`Capsule`, which owns the state and listens to every pane, since whichever
of them turns, the capsule may be over it.
"""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import (QEasingCurve, QEvent, QObject, QPoint, QRect,
                            QRectF, QSize, QSizeF, Qt, QTimer,
                            QVariantAnimation)
from PySide6.QtGui import QAction, QActionGroup, QColor, QPainter, \
    QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QMenu, QSizePolicy, QToolButton, QVBoxLayout,
                               QWidget)

from ..commands.base import resolve
from . import capsule_model as cm
from .icons import command_icon

GAP = 14              # between the pill and the panes' edge
SHADOW = 10           # room around the pill for its shadow
PAD = 6               # inside the pill, around the buttons
BUTTON = 32           # button height, and an icon button's width
SLIVER = QSize(56, 6)  # what is left of it while the view moves
NEAR = QSize(72, 8)   # the sliver with the mouse on it, minimised
HIT = QSize(104, 26)  # where a click on the minimised sliver lands
PROMPT_MAX = 340      # widest a running command's prompt gets
SIDE = 200            # how wide a running command is, upright on a side

OPEN_MS = 200
CLOSE_MS = 120
MORPH_MS = 170
SETTLE_MS = 380       # at rest this long after the view stops, it is back
DRAG_SLOP = 5         # a press that moves this far is a drag, not a click
TUCK_MS = 700         # a peek stays this long after the mouse leaves it

# How present it is, most to least, as the menus list them.
MODES = (("open", "Always open"),
         ("auto", "Shrinks while you orbit"),
         ("minimised", "Minimised until a command runs"),
         ("off", "Off"))

# Where it keeps to, as the menus list them; on a side it stands upright.
EDGES = (("bottom", "Bottom"),
         ("left", "Left"),
         ("right", "Right"),
         ("top", "Top"))


def nearest_edge(width, height, x, y) -> str:
    """The edge of a `width` by `height` frame nearest (x, y)."""
    gaps = {"top": y, "bottom": height - y, "left": x, "right": width - x}
    return min(gaps, key=gaps.get)

_STYLE = """
QWidget#capsuleRow { background: transparent; }
QToolButton {
    border: none; border-radius: 16px; background: transparent;
    color: #E8E9EA; font-size: 13px; padding: 0 11px;
    min-height: 32px; max-height: 32px;
}
QToolButton:hover { background: rgba(255, 255, 255, 0.09); }
QToolButton:pressed { background: rgba(255, 255, 255, 0.17); }
QToolButton::menu-indicator { image: none; width: 0; }
QToolButton#capsuleMaker, QToolButton#capsulePlus,
QToolButton#capsuleMore, QToolButton#capsuleCancel {
    padding: 0; min-width: 32px; max-width: 32px;
}
QToolButton#capsulePlus, QToolButton#capsuleMore,
QToolButton#capsuleCancel { color: #CFD0D2; font-size: 17px; }
QToolButton#capsuleAccept {
    background: #D9A441; color: #1D1B16; font-weight: 600;
    padding: 0 15px;
}
QToolButton#capsuleAccept:hover { background: #E6B65A; }
QToolButton#capsuleAnswer, QToolButton#capsuleOption {
    border: 1px solid #4A4B52; padding: 0 10px;
    min-height: 28px; max-height: 28px; border-radius: 14px;
}
QToolButton#capsuleAnswer[default="true"] {
    border-color: #D9A441; color: #F0D9A8;
}
QLabel { background: transparent; font-size: 13px; }
QLabel#capsuleHeld { color: #CFD0D2; padding: 0 6px 0 2px; }
QLabel#capsuleTitle {
    color: #FFFFFF; font-weight: 600; padding: 0 4px 0 10px;
}
QLabel#capsulePrompt { color: #A4A6AB; padding: 0 4px; }
QLabel#capsuleField {
    background: #1E1F22; border: 1px solid #45464D; border-radius: 9px;
    color: #E8E9EA; padding: 0 10px; min-height: 26px; max-height: 26px;
    font-family: monospace;
}
QLabel#capsuleField[placeholder="true"] { color: #74757B; }
QLabel#capsuleField[placeholder="true"][remembered="true"] {
    color: #C9A867;
}
QFrame#capsuleRule { background: #45464D; border: none; }
"""


def _hint(command: str) -> str:
    """A tooltip: the command's own first sentence, then its typed word."""
    cd = resolve(command)
    doc = " ".join(((cd.fn.__doc__ or "") if cd else "").split())
    first = doc.split(". ")[0].rstrip(".")
    line = f"{first}." if first else ""
    return f"{line}\nType: {command}" if line else f"Type: {command}"


class _Elided(QLabel):
    """A one-line label that ends in an ellipsis rather than growing past
    `limit`. text() stays the whole text, and so does the tooltip."""

    def __init__(self, text: str, limit: int, parent=None):
        super().__init__(text, parent)
        self.limit = limit
        self.setToolTip(text)

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(min(hint.width(), self.limit), hint.height())

    def minimumSizeHint(self):
        return QSize(min(super().sizeHint().width(), 48),
                     super().minimumSizeHint().height())

    def paintEvent(self, _event):
        painter = QPainter(self)
        room = self.contentsRect()
        text = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, room.width())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(room, int(Qt.AlignmentFlag.AlignVCenter
                                   | Qt.AlignmentFlag.AlignLeft), text)


class _Field(QLabel):
    """Where the typed answer shows. Typing still goes to the command line,
    which keeps the focus; this shows it where your eyes are, and a click
    here puts the cursor there."""

    def __init__(self, placeholder: str, on_click, remembered=False,
                 parent=None):
        super().__init__(parent)
        self.setObjectName("capsuleField")
        self.placeholder = placeholder
        self._on_click = on_click
        # your own last answer, in a warmer grey than the command's default
        self.setProperty("remembered", remembered)
        self.setToolTip("Your last value. Enter uses it, or type another."
                        if remembered else "")
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setMinimumWidth(72)
        self.setMaximumWidth(220)
        self.show_typed("")

    def show_typed(self, typed: str):
        empty = not typed
        self.setText(self.placeholder if empty else typed)
        if self.property("placeholder") != empty:
            self.setProperty("placeholder", empty)
            self.style().unpolish(self)
            self.style().polish(self)

    def mousePressEvent(self, event):
        self._on_click()
        event.accept()


class _Dot(QWidget):
    """The gold dot that says 'this is what you hold'."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(14, BUTTON)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#D9A441"))
        p.drawEllipse(QRectF(4, BUTTON / 2 - 3.5, 7, 7))


class CapsuleWidget(QWidget):
    """The pill itself: a shadow, a rounded body and a row of controls,
    drawn at whatever size the capsule's animations have it at."""

    def __init__(self, capsule: "Capsule", parent: QWidget):
        super().__init__(parent)
        self.setObjectName("capsule")
        self.capsule = capsule
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(_STYLE)
        self.row: QWidget | None = None
        self._press: QPoint | None = None
        self._grab = QPoint()            # where on the pill the drag took it
        self._dragging = False

    def set_row(self, row: QWidget):
        if self.row is not None:
            # off the pill at once, not when Qt gets round to deleting it,
            # or for a moment there are two rows of buttons to find
            self.row.hide()
            self.row.setParent(None)
            self.row.deleteLater()
        self.row = row
        row.setParent(self)
        row.resize(row.sizeHint())
        row.show()

    def paintEvent(self, _event):
        t = self.capsule.openness
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pill = self.capsule.pill
        # round ends on a row or a column of buttons; a wider column, a
        # running command on a side, keeps a button's curve at its corners
        radius = min(pill.width(), pill.height(), BUTTON + 2 * PAD) / 2
        if t > 0.02:
            # a soft shadow, as rings fading outward
            for i in range(1, 6):
                grow = i * 1.6 * t
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, int(26 * t / i)))
                p.drawRoundedRect(pill.adjusted(-grow, -grow + 2,
                                                grow, grow + 2),
                                  radius + grow, radius + grow)
        body = QColor(42, 43, 48, int(150 + 92 * t))
        if t < 0.5:
            # nearly closed it reads as a handle, light on the model, and
            # gold while a command waits behind it
            body = (QColor(217, 164, 65, 230) if self.capsule.busy_tint
                    else QColor(226, 227, 230, 220) if self.capsule.near
                    else QColor(200, 201, 205, 160))
        path = QPainterPath()
        path.addRoundedRect(pill, radius, radius)
        p.fillPath(path, body)
        if t > 0.5:
            p.setPen(QPen(QColor(255, 255, 255, 30), 1))
            p.drawPath(path)

    # -- drag it to another edge --

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._grab = event.position().toPoint()
            self._dragging = False
        event.accept()

    def mouseMoveEvent(self, event):
        if self._press is None:
            return
        at = event.globalPosition().toPoint()
        if (not self._dragging
                and (at - self._press).manhattanLength() > DRAG_SLOP):
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._dragging:
            area = self.parentWidget()
            to = area.mapFromGlobal(at) - self._grab
            self.move(max(0, min(area.width() - self.width(), to.x())),
                      max(0, min(area.height() - self.height(), to.y())))
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._dragging:
            # it goes to the edge the mouse let go nearest, wherever the
            # pill itself had got to
            frame = self.capsule.frame()
            at = (self.parentWidget().mapFromGlobal(
                event.globalPosition().toPoint()) - frame.topLeft())
            self.unsetCursor()
            self.capsule.set_edge(nearest_edge(frame.width(), frame.height(),
                                               at.x(), at.y()))
        elif self._press is not None:
            self.capsule.peek()          # a click on the sliver opens it
        self._press = None
        self._dragging = False
        event.accept()

    def enterEvent(self, event):
        self.capsule.mouse_near(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.capsule.mouse_near(False)
        super().leaveEvent(event)

    def contextMenuEvent(self, event):
        self.capsule._context_menu().popup(event.globalPos())
        event.accept()


class Capsule(QObject):
    """The capsule's state and wiring, kept by the window. The widget it
    draws with sits on the viewing area, over every pane."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.mode = window.cfg.get("capsule", "mode", default="minimised")
        if self.mode not in dict(MODES):
            self.mode = "minimised"
        self.edge = window.cfg.get("capsule", "edge", default="bottom")
        if self.edge not in dict(EDGES):
            self.edge = "bottom"
        self._widget: CapsuleWidget | None = None
        self._panes: list = []       # every pane it listens to
        self._key = None
        self._view: cm.RunView | None = None
        self._field: _Field | None = None
        self._accept: QToolButton | None = None
        self._overflow: list = []
        self._held = cm.Held("nothing", 0)
        self._peeking = False        # opened from the minimised sliver
        self.near = False            # the mouse is on it
        self.pill = QRectF()         # where the pill is drawn in the widget
        self.openness = self._rest()
        self._size = QSizeF()        # the pill's full size, as it morphs
        self._target = QSizeF()
        self._held_down = False      # a button is down in a pane
        self._press_at: QPoint | None = None

        self._open_anim = QVariantAnimation(self)
        self._open_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._open_anim.valueChanged.connect(self._set_openness)
        self._morph = QVariantAnimation(self)
        self._morph.setDuration(MORPH_MS)
        self._morph.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._morph.valueChanged.connect(self._set_size)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE_MS)
        self._settle.timeout.connect(self.settle_now)
        self._pending = QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.setInterval(0)
        self._pending.timeout.connect(self.refresh_now)
        self._tuck_later = QTimer(self)
        self._tuck_later.setSingleShot(True)
        self._tuck_later.setInterval(TUCK_MS)
        self._tuck_later.timeout.connect(self._tuck_if_left)

        # One set of choices, which View › Capsule and a right-click on
        # the capsule both show, so the two can never disagree.
        group = QActionGroup(self)
        self.mode_actions: list[QAction] = []
        for mode, label in MODES:
            action = QAction(label, self)
            action.setCheckable(True)
            action.setChecked(mode == self.mode)
            action.triggered.connect(
                lambda _=False, m=mode: self.set_mode(m))
            group.addAction(action)
            self.mode_actions.append(action)
        group = QActionGroup(self)
        self.edge_actions: list[QAction] = []
        for edge, label in EDGES:
            action = QAction(label, self)
            action.setCheckable(True)
            action.setChecked(edge == self.edge)
            action.triggered.connect(
                lambda _=False, e=edge: self.set_edge(e))
            group.addAction(action)
            self.edge_actions.append(action)

        window.selection.add_listener(self.refresh)
        window.processor.add_listener(self.refresh)
        window.command_line.input.textChanged.connect(self._typed)

    # -- public --

    @property
    def widget(self) -> CapsuleWidget | None:
        w = self._widget
        return w if w is not None and shiboken6.isValid(w) else None

    def refresh(self):
        """Look again soon: selection and command changes come in bursts,
        and one rebuild after the burst is all the capsule needs."""
        self._pending.start()

    def refresh_now(self):
        self._pending.stop()
        # Bare paper takes notes, dimensions and hatches, not the model's
        # makers and verbs, so the capsule waits there until a command runs.
        resting_on_paper = (not self.window.processor.busy
                            and self.window.ctx.on_bare_paper())
        if not self.shown or resting_on_paper:
            if self.widget is not None:
                self.widget.hide()
            return
        self._attach()
        self._rebuild_if_changed()
        self._place()
        self.widget.show()
        self.widget.raise_()
        if (self._view is not None
                and not cm.answered_elsewhere(self.window.processor)):
            # a command is asking: minimised, it opens for the question
            # without a click, and goes back once the command is done
            self.peek()
        if (self._peeking and not self.window.processor.busy
                and not self.near and not self._tuck_later.isActive()):
            self._tuck_later.start()     # the command it stayed for is done

    @property
    def shown(self) -> bool:
        return self.mode != "off"

    @property
    def busy_tint(self) -> bool:
        """Minimised with a command waiting behind it, as it is while
        the view turns mid-command: the sliver says so."""
        return self.mode == "minimised" and self.window.processor.busy

    def set_mode(self, mode: str):
        """One of `MODES`, kept for next time."""
        self.mode = mode
        self.window.cfg.set("capsule", "mode", mode)
        for action, (each, _label) in zip(self.mode_actions, MODES):
            action.setChecked(each == mode)
        self._peeking = False
        self._tuck_later.stop()
        self.refresh_now()
        self._animate_openness(self._rest(), OPEN_MS)

    def peek(self):
        """Open the minimised capsule until the mouse leaves it, or, with
        a command running, until that command is done: its options turn
        up while you work in the view, and are there to click. A click on
        the sliver peeks, and so does any command that asks something."""
        if self.mode != "minimised" or self._peeking:
            return
        self._peeking = True
        self._tuck_later.stop()
        self._animate_openness(1.0, OPEN_MS)

    def tuck(self):
        """Back down to the sliver, from a peek."""
        self._tuck_later.stop()
        if not self._peeking:
            return
        self._peeking = False
        self._animate_openness(self._rest(), CLOSE_MS)

    def mouse_near(self, near: bool):
        self.near = near
        if near:
            self._tuck_later.stop()
        elif self._peeking:
            self._tuck_later.start()
        self._place()

    @property
    def upright(self) -> bool:
        """On a side it is a column rather than a row."""
        return self.edge in ("left", "right")

    def set_edge(self, edge: str):
        """One of `EDGES`, kept for next time."""
        for action, (each, _label) in zip(self.edge_actions, EDGES):
            action.setChecked(each == edge)
        if edge == self.edge:
            self._place()                # a drag let go where it was
            return
        self.edge = edge
        self.window.cfg.set("capsule", "edge", edge)
        # laid out again for the edge, at once: a row turning into a
        # column on its way across the panes is no help to anyone
        self._key = None
        self._morph.stop()
        self._size = self._target = QSizeF()
        self.refresh_now()

    def fill_menu(self, menu) -> QMenu:
        """How present it is, then where, into `menu`; gives back the
        Position submenu."""
        menu.addActions(self.mode_actions)
        menu.addSeparator()
        where = menu.addMenu("Position")
        where.addActions(self.edge_actions)
        return where

    def collapse(self):
        """Down to a sliver while the view moves."""
        self._settle.stop()
        self._animate_openness(0.0, CLOSE_MS)

    def settle_now(self):
        """Back as it rests: the view has stopped."""
        self._settle.stop()
        self._animate_openness(self._rest(), OPEN_MS)

    def finish_animation(self):
        """Jump every running animation to where it was going."""
        for anim in (self._open_anim, self._morph):
            if anim.state() == QVariantAnimation.State.Running:
                end = anim.endValue()
                anim.stop()
                (self._set_openness if anim is self._open_anim
                 else self._set_size)(end)

    # -- the panes it sits over --

    def frame(self) -> QRect:
        """Where the panes draw, in the viewing area's coordinates: all of
        it but the title bars along its top, which a capsule on top would
        otherwise sit on. Its edges are the capsule's edges."""
        area = self.window.viewport_area
        frame = area.rect()
        tops = [pane.mapTo(area, QPoint(0, 0)).y()
                for pane in self.window.all_viewports()
                if pane.window() is self.window]   # not one floated out
        if tops:
            frame.setTop(max(frame.top(), min(tops)))
        return frame

    def _attach(self):
        """The widget on the viewing area, made once, and an ear on every
        pane, the ones opened since included."""
        area = self.window.viewport_area
        if self.widget is None:
            self._widget = CapsuleWidget(self, area)
            self._key = None              # a new widget has no row yet
            # a pane docked in later is a child stacked above the capsule,
            # and the area resizing moves the edges it keeps to
            area.installEventFilter(self)
        w = self.window
        known = [vp for vp in [w.viewport, *w.aux_viewports,
                               *w.dock_viewports] if shiboken6.isValid(vp)]
        for pane in known:
            if not any(pane is p for p in self._panes):
                pane.installEventFilter(self)
                pane.cameraMoved.connect(self._camera_moved)
        self._panes = known

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.window.viewport_area:
            if kind in (QEvent.Type.Resize, QEvent.Type.ChildAdded):
                self.refresh()
            return False
        if not any(obj is p for p in self._panes):
            return False
        if kind in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self.refresh()                # the panes' frame has changed
        elif kind == QEvent.Type.MouseButtonPress:
            self._press_at = event.position().toPoint()
        elif kind == QEvent.Type.MouseMove and self._press_at is not None:
            moved = event.position().toPoint() - self._press_at
            if (not self._held_down
                    and moved.manhattanLength() > DRAG_SLOP):
                self._held_down = True
                if self._view_moves():
                    self.collapse()
        elif kind == QEvent.Type.MouseButtonRelease:
            self._press_at = None
            if self._held_down:
                self._held_down = False
                if self._shrinks():
                    self._settle.start()
        elif kind == QEvent.Type.Wheel:
            if self._view_moves():
                self.collapse()
                self._settle.start()
        return False

    def _view_moves(self) -> bool:
        """The view has begun to move: True if the capsule makes way for
        it. A peek tucks away, unless a command is keeping it open; always
        open stays as it is."""
        if self._peeking and not self.window.processor.busy:
            self.tuck()
        return self._shrinks()

    def _shrinks(self) -> bool:
        """Whether it shrinks while the view moves and comes back after:
        as it does by default, and when a peek is open for a command."""
        return self.mode == "auto" or (self._peeking
                                       and self.window.processor.busy)

    def _camera_moved(self):
        if not self._view_moves():
            return
        if self.openness > 0.0 or self._open_anim.state() == \
                QVariantAnimation.State.Running:
            self.collapse()
        if not self._held_down:
            self._settle.start()

    def _rest(self) -> float:
        """How open it is with the view still."""
        return 0.0 if self.mode == "minimised" and not self._peeking else 1.0

    def _tuck_if_left(self):
        if self.window.processor.busy:
            return               # open for the command; done, it tucks then
        widget = self.widget
        if QApplication.activePopupWidget() is not None or (
                widget is not None and widget.underMouse()):
            self._tuck_later.start()     # a menu off it is open, or back
            return
        self.tuck()

    # -- what it shows --

    def _room(self) -> int:
        """How long the row, or the column, may be."""
        frame = self.frame()
        side = frame.height() if self.upright else frame.width()
        return max(120, side - 2 * (GAP + SHADOW + PAD))

    def _length(self, size: QSize) -> int:
        return size.height() if self.upright else size.width()

    def _rebuild_if_changed(self):
        view = cm.running_from(self.window.processor)
        held = None if view is not None else cm.held_from(
            self.window.selection)
        key = (view, held, self.edge, self._room())
        if key == self._key:
            return
        self._key = key
        self._view = view
        if view is not None:
            row = self._running_row(view)
        else:
            row = self._held_row(held)
        self.widget.set_row(row)
        self._resize_to(row.sizeHint())

    def _new_row(self, upright=None):
        row = QWidget()
        row.setObjectName("capsuleRow")
        row.setStyleSheet(_STYLE)
        upright = self.upright if upright is None else upright
        layout = QVBoxLayout(row) if upright else QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        return row, layout

    def _small(self, layout, widget):
        """An icon button or a rule: in the middle of a column, upright."""
        if self.upright:
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
        else:
            layout.addWidget(widget)

    def _wide(self, widget):
        """Upright, a button as wide as the column it is in."""
        if self.upright:
            widget.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Fixed)
        return widget

    def _button(self, name, text="", tip="", on_click=None):
        button = QToolButton()
        button.setObjectName(name)
        button.setText(text)
        button.setToolTip(tip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoRaise(True)
        if on_click is not None:
            button.clicked.connect(lambda _=False: on_click())
        return button

    def _rule(self):
        rule = QFrame()
        rule.setObjectName("capsuleRule")
        rule.setFixedSize(QSize(18, 1) if self.upright else QSize(1, 18))
        return rule

    def _held_row(self, held: cm.Held) -> QWidget:
        verbs = cm.verbs_for(held)
        room = self._room()
        while True:
            row, layout = self._new_row()
            self._fill_held(layout, held, verbs)
            if self._length(row.sizeHint()) <= room or not verbs:
                break
            row.setParent(None)
            row.deleteLater()
            verbs = verbs[:-1]
        # what did not fit leads the ⋯ list
        self._overflow = [v for v in cm.verbs_for(held) if v not in verbs]
        self._held = held
        return row

    def _fill_held(self, layout, held, verbs):
        plus = self._button("capsulePlus", "+",
                            "Make something: every maker, by family")
        plus.setAccessibleName("Make")
        plus.clicked.connect(lambda _=False, b=plus: self._popup(
            b, self._make_menu()))
        self._small(layout, plus)
        if held.kind == "nothing":
            self._small(layout, self._rule())
            for maker in verbs:
                button = self._button(
                    "capsuleMaker",
                    tip=f"{maker.label}\n{_hint(maker.command)}",
                    on_click=lambda c=maker.command: self._run(c))
                button.setAccessibleName(maker.label)
                icon = command_icon(maker.command)
                if icon is not None:
                    button.setIcon(icon)
                    button.setIconSize(QSize(22, 22))
                else:
                    button.setText(maker.label[:2])
                self._small(layout, button)
            return
        self._small(layout, self._rule())
        label = QLabel(held.label)
        label.setObjectName("capsuleHeld")
        if self.upright:
            # the dot and what you hold, on a line of their own
            head, line = self._new_row(upright=False)
            line.addStretch(1)
            line.addWidget(_Dot())
            line.addWidget(label)
            line.addStretch(1)
            layout.addWidget(head)
        else:
            layout.addWidget(_Dot())
            layout.addWidget(label)
        for verb in verbs:
            if verb.children:
                button = self._button("capsuleVerb", verb.label + "  ▾",
                                      f"{verb.label}: "
                                      + ", ".join(c.label
                                                  for c in verb.children))
                button.setAccessibleName(verb.label)
                button.clicked.connect(
                    lambda _=False, v=verb, b=button: self._popup(
                        b, self._fold_menu(v)))
            else:
                button = self._button("capsuleVerb", verb.label,
                                      _hint(verb.command),
                                      lambda c=verb.command: self._run(c))
            layout.addWidget(self._wide(button))
        dropped = len(verbs) < len(cm.verbs_for(held))
        if cm.more_for(held) or dropped:
            self._small(layout, self._rule())
            more = self._button(
                "capsuleMore", "⋯",
                "Everything else that can take what you hold")
            more.setAccessibleName("More")
            more.clicked.connect(lambda _=False, b=more: self._popup(
                b, self._more_menu(held)))
            self._small(layout, more)

    def _running_row(self, view: cm.RunView) -> QWidget:
        if self.upright:
            return self._running_column(view)
        row, layout = self._new_row()
        title = QLabel(view.title)
        title.setObjectName("capsuleTitle")
        layout.addWidget(title)
        prompt_text = view.prompt
        if view.picked:
            prompt_text += f" · {view.picked} picked"
        prompt = _Elided(prompt_text, PROMPT_MAX)
        prompt.setObjectName("capsulePrompt")
        if view.detail:
            prompt.setToolTip(view.detail)
        prompt.setSizePolicy(QSizePolicy.Policy.Preferred,
                             QSizePolicy.Policy.Fixed)
        layout.addWidget(prompt)
        self._field = None
        if view.field:
            placeholder = view.placeholder or (
                "click, or type" if view.field == "point" else "type")
            self._field = _Field(placeholder, self.window.command_line.focus,
                                 view.remembered)
            layout.addWidget(self._field)
        for name, value in view.options:
            chip = self._button(
                "capsuleOption", f"{name}  {value}",
                f"Click to change {name}",
                lambda n=name: self.window._on_option_chip(n))
            layout.addWidget(chip)
        for word in view.answers:
            chip = self._button(
                "capsuleAnswer", word, f"Answer {word}",
                lambda w=word: self.window._on_keyword_chip(w))
            chip.setProperty("default", word == view.default_answer)
            layout.addWidget(chip)
        self._accept = self._button("capsuleAccept", view.accept or "OK",
                                    "Enter", self._enter)
        layout.addWidget(self._accept)
        cancel = self._button("capsuleCancel", "×", "Cancel (Esc)",
                              self._cancel)
        cancel.setAccessibleName("Cancel")
        layout.addWidget(cancel)
        self._typed(self.window.command_line.input.text())
        # the prompt gives up room first when the panes are narrow
        spare = self._room() - row.sizeHint().width()
        if spare < 0:
            prompt.limit = max(48, prompt.sizeHint().width() + spare)
            prompt.updateGeometry()
        return row

    def _running_column(self, view: cm.RunView) -> QWidget:
        """The question upright, on a side: the name and ×, then the
        question in full, the value, the choices, and OK, one under
        another and as wide as each other."""
        row, layout = self._new_row()
        head, line = self._new_row(upright=False)
        title = QLabel(view.title)
        title.setObjectName("capsuleTitle")
        line.addWidget(title, 1)
        cancel = self._button("capsuleCancel", "×", "Cancel (Esc)",
                              self._cancel)
        cancel.setAccessibleName("Cancel")
        line.addWidget(cancel)
        head.setFixedWidth(SIDE)
        layout.addWidget(head)
        prompt_text = view.prompt
        if view.picked:
            prompt_text += f" · {view.picked} picked"
        prompt = QLabel(prompt_text)
        prompt.setObjectName("capsulePrompt")
        prompt.setWordWrap(True)
        if view.detail:
            prompt.setToolTip(view.detail)
        layout.addWidget(prompt)
        prompt.ensurePolished()          # the row's font, before measuring
        prompt.setFixedSize(SIDE, prompt.heightForWidth(SIDE))
        self._field = None
        if view.field:
            placeholder = view.placeholder or (
                "click, or type" if view.field == "point" else "type")
            self._field = _Field(placeholder, self.window.command_line.focus,
                                 view.remembered)
            self._field.setFixedWidth(SIDE)
            layout.addWidget(self._field)
        for name, value in view.options:
            layout.addWidget(self._wide(self._button(
                "capsuleOption", f"{name}  {value}",
                f"Click to change {name}",
                lambda n=name: self.window._on_option_chip(n))))
        for word in view.answers:
            chip = self._button(
                "capsuleAnswer", word, f"Answer {word}",
                lambda w=word: self.window._on_keyword_chip(w))
            chip.setProperty("default", word == view.default_answer)
            layout.addWidget(self._wide(chip))
        self._accept = self._wide(self._button(
            "capsuleAccept", view.accept or "OK", "Enter", self._enter))
        layout.addWidget(self._accept)
        self._typed(self.window.command_line.input.text())
        return row

    def _typed(self, text: str):
        """Mirror what is typed, and offer OK once there is something."""
        if self._view is None or self.widget is None:
            return
        typed = text.strip()
        if self._field is not None and shiboken6.isValid(self._field):
            self._field.show_typed(typed)
        if self._accept is not None and shiboken6.isValid(self._accept):
            label = self._view.accept or ("OK" if typed else "")
            self._accept.setText(label or "OK")
            self._accept.setVisible(bool(label))
            row = self.widget.row
            if row is not None:
                row.resize(row.sizeHint())
                self._resize_to(row.sizeHint())

    # -- menus --

    def _make_menu(self) -> QMenu:
        menu = QMenu(self.widget)
        for family, makers in cm.more_for(cm.Held("nothing", 0)):
            menu.addSection(family)
            for maker in makers:
                action = menu.addAction(maker.label,
                                        lambda c=maker.command: self._run(c))
                icon = command_icon(maker.command)
                if icon is not None:
                    action.setIcon(icon)
        self._library_entry(menu)
        return menu

    def _more_menu(self, held) -> QMenu:
        """What did not fit on the row, then a line per family that opens
        its own list. Every command in one list ran to sixty lines for a
        solid: the strip again, turned on its side."""
        menu = QMenu(self.widget)
        for verb in self._overflow:
            if verb.children:
                menu.addMenu(self._fold_menu(verb, menu))
                continue
            action = menu.addAction(verb.label,
                                    lambda c=verb.command: self._run(c))
            action.setToolTip(_hint(verb.command))
        if self._overflow:
            menu.addSeparator()
        for family, verbs in cm.more_for(held):
            sub = menu.addMenu(family)
            for verb in verbs:
                action = sub.addAction(verb.label,
                                       lambda c=verb.command: self._run(c))
                action.setToolTip(_hint(verb.command))
            sub.setToolTipsVisible(True)
        menu.setToolTipsVisible(True)
        self._library_entry(menu, "held")
        return menu

    def _fold_menu(self, verb, parent=None) -> QMenu:
        menu = QMenu(verb.label, parent or self.widget)
        menu.setToolTipsVisible(True)
        for one in verb.children:
            action = menu.addAction(one.label,
                                    lambda c=one.command: self._run(c))
            action.setToolTip(_hint(one.command))
        return menu

    def _context_menu(self) -> QMenu:
        """Right-click: how present it is, where, and the tool strip."""
        menu = QMenu(self.widget)
        self.fill_menu(menu)
        menu.addSeparator()
        menu.addAction(self.window._tools_toolbar.toggleViewAction())
        return menu

    def _library_entry(self, menu, section=None):
        menu.addSeparator()
        action = menu.addAction(
            "Library…", lambda: self.window._show_library(section))
        action.setShortcut("Ctrl+Shift+P")

    def _popup(self, button, menu):
        menu.popup(self._popup_at(button, menu.sizeHint()))

    def _popup_at(self, button, size: QSize) -> QPoint:
        """Where a menu `size` big opens off `button`: clear of the pill,
        on the side away from the edge the capsule is on."""
        r = QRect(button.mapToGlobal(QPoint(0, 0)), button.size())
        away = PAD + 6
        if self.edge == "top":
            return QPoint(r.left(), r.bottom() + 1 + away)
        if self.edge == "left":
            return QPoint(r.right() + 1 + away, r.top())
        if self.edge == "right":
            return QPoint(r.left() - size.width() - away, r.top())
        return QPoint(r.left(), r.top() - size.height() - away)

    # -- doing --

    def _run(self, command: str):
        self.window.command_line.run_command(command)
        self.window.command_line.focus()

    def _enter(self):
        self.window.command_line.submit_input()
        self.window.command_line.focus()

    def _cancel(self):
        self.window.command_line.input.clear()
        self.window._cancel()
        self.window.command_line.focus()

    # -- size and place --

    def _animate_openness(self, target: float, ms: int):
        if self._open_anim.state() == QVariantAnimation.State.Running:
            if self._open_anim.endValue() == target:
                return
            self._open_anim.stop()
        if abs(self.openness - target) < 1e-3:
            return
        self._open_anim.setDuration(ms)
        self._open_anim.setStartValue(float(self.openness))
        self._open_anim.setEndValue(float(target))
        self._open_anim.start()

    def _set_openness(self, value):
        self.openness = float(value)
        self._place()

    def _set_size(self, value):
        self._size = QSizeF(value)
        self._place()

    def _resize_to(self, content: QSize):
        """Grow or shrink the pill round `content`, the row it carries."""
        size = QSizeF(content.width() + 2 * PAD, content.height() + 2 * PAD)
        if self._size.isEmpty():
            self._size = self._target = size
            self._place()
        elif size != self._target:
            self._target = size
            self._morph.stop()
            self._morph.setStartValue(QSizeF(self._size))
            self._morph.setEndValue(size)
            self._morph.start()

    def _place(self):
        widget = self.widget
        if widget is None:
            return
        frame = self.frame()
        t = self.openness
        tucked = self.mode == "minimised" and not self._peeking
        sliver = NEAR if tucked and self.near else SLIVER
        hit = HIT
        if self.upright:
            sliver, hit = sliver.transposed(), hit.transposed()
        full = self._size
        pill_w = sliver.width() + (full.width() - sliver.width()) * t
        pill_h = sliver.height() + (full.height() - sliver.height()) * t
        margin = SHADOW * t
        w = round(pill_w + 2 * margin)
        h = round(pill_h + 2 * margin)
        if self.mode == "minimised":
            # a sliver is a small thing to hit; the click lands round it
            w, h = max(w, hit.width()), max(h, hit.height())
        # the pill's middle: halfway along its edge, GAP in from it
        cx = frame.x() + frame.width() / 2
        cy = frame.y() + frame.height() / 2
        if self.edge == "top":
            cy = frame.y() + GAP + pill_h / 2
        elif self.edge == "left":
            cx = frame.x() + GAP + pill_w / 2
        elif self.edge == "right":
            cx = frame.x() + frame.width() - GAP - pill_w / 2
        else:
            cy = frame.y() + frame.height() - GAP - pill_h / 2
        widget.setGeometry(round(cx - w / 2), round(cy - h / 2), w, h)
        self.pill = QRectF((w - pill_w) / 2, (h - pill_h) / 2, pill_w, pill_h)
        if tucked and t < 0.75:
            widget.setToolTip("Click to open the capsule. Right-click for "
                              "how it shows.")
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            widget.setToolTip("")
            widget.unsetCursor()
        row = widget.row
        if row is not None:
            row.setVisible(t > 0.75)
            size = row.sizeHint()
            row.resize(size)
            row.move(round((w - size.width()) / 2),
                     round((h - size.height()) / 2))
        widget.update()
