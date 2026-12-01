"""The View card: a pane's own settings, at the foot of Properties.

How the pane you last clicked draws, where it looks from, its lens and its
stereo, in one place. They were spread over the pane's title menu, a
Display settings window and commands, and the lens and stereo were
commands only. Its header folds it to one line and opens it again, and it
stays as left whether or not anything is selected: opening and folding by
itself with the selection undid the fold you had just made.

It sets the pane directly, as the title menu does, rather than through a
command: a command ends the one in progress, and changing how a pane draws
halfway through a curve should not end the curve. The line at its foot
says what the same change is when typed.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QPainter, QPen,
                           QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox,
                               QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from . import stereo as _stereo
from . import theme
from .camera import FRAME_ASPECTS, ISO_CORNERS, SENSORS

#: The display modes as tiles, in the order you would reach for them; a
#: mode this build's panes don't have is left out.
MODE_TILES = (("shaded", "Shaded"), ("wireframe", "Wireframe"),
              ("ghosted", "Ghosted"), ("technical", "Technical"),
              ("rendered", "Rendered"), ("raytraced", "Raytraced"))
#: Analysis modes: picked again, each goes back to Shaded, as typed.
ANALYSIS = (("zebra", "Zebra"), ("curvature", "Curvature"),
            ("draft", "Draft"))
#: What each mode is when typed, where that isn't its own name.
MODE_COMMANDS = {"curvature": "curvatureanalysis", "draft": "draftanalysis"}

VIEWS = ("perspective", "isometric", "top", "bottom", "front", "back",
         "right", "left")
#: Drawing planes by the word `cplane` takes, with the name each makes.
PLANES = (("world", "World", "World Top"), ("front", "Front", "World Front"),
          ("back", "Back", "World Back"), ("right", "Right", "World Right"),
          ("left", "Left", "World Left"))
LENS_PRESETS = (18, 24, 35, 50, 85, 135)
LENS_SLIDER_MM = (10.0, 200.0)

_LABEL_WIDTH = 72
_QSS = (
    "#viewCard { background: #26272b; }"
    "#viewCardHead { background: #2b2c30; border: none;"
    " border-radius: 0; padding: 0 10px;"
    " text-align: left; }"
    "#viewCardHead:hover { background: #2e2f34; }"
    "#viewCard QToolButton[framed=\"true\"]:checked {"
    " background: #4a3f28; border-color: #d9a441; color: #f0d9a8; }"
    "#viewCard QToolButton[framed=\"true\"] { padding: 3px 2px;"
    " font-size: 12px; }"
    "#viewCard QToolButton[small=\"true\"] { font-size: 11px; }"
    "#viewCard QLabel#note { color: #9a9b9e; font-size: 11px; }"
    "#viewCardMore { background: transparent; border: none;"
    " border-top: 1px solid #3d3e44; border-radius: 0; padding: 7px 0 2px;"
    " text-align: left; color: #9a9b9e; font-size: 12px; }"
    "#viewCardMore:hover { color: #e8e9ea; }"
    "#viewCardBody, #viewCardBody > QWidget { background: #26272b; }"
)


def lens_text(vp) -> str:
    """The lens to half a millimetre: a 45 degree view on Super35 is
    22.5 mm, not 23."""
    return f"{round(vp.camera.focal_length * 2) / 2:g} mm"


def pane_summary(vp, frame: bool = False) -> str:
    """What the pane is set to after its name: the mode, then the lens if
    it has one, then stereo. A parallel view has no lens to give, and a
    sheet no camera. `frame` adds the frame guide, for the card's line."""
    parts = [vp.display_mode.capitalize()]
    model = getattr(vp, "space", "model") == "model"
    if model and vp.camera.projection != "parallel":
        parts.append(lens_text(vp))
    if frame and model and vp.frame_aspect:
        parts.append(_frame_name(vp.frame_aspect))
    if model and getattr(vp, "stereo", False):
        parts.append("Stereo")
    return " · ".join(parts)


def _frame_name(aspect) -> str:
    for name, value in FRAME_ASPECTS.items():
        if value is not None and aspect is not None \
                and abs(value - aspect) < 1e-6:
            return name
    return "Off" if not aspect else f"{aspect:.2f}"


def _mode_icon(mode: str) -> QIcon:
    """A ball drawn the way the mode draws, small enough for a tile."""
    w, h, r = 30, 22, 9.0
    pix = QPixmap(w * 2, h * 2)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    cx, cy = w / 2, h / 2
    ink = QColor("#cfd0d2")

    def ball(lit, dark, glint=None, alpha=255):
        g = QRadialGradient(cx - 3, cy - 3, r * 1.4)
        a, b = QColor(lit), QColor(dark)
        a.setAlpha(alpha)
        b.setAlpha(alpha)
        g.setColorAt(0, a)
        g.setColorAt(1, b)
        p.setBrush(QBrush(g))
        p.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
        if glint:
            p.setBrush(QColor(glint))
            p.drawEllipse(int(cx - 5), int(cy - 6), 4, 4)

    if mode == "raytraced":
        p.setPen(Qt.PenStyle.NoPen)
        shadow = QColor(0, 0, 0, 140)
        p.setBrush(shadow)
        p.drawEllipse(int(cx - 7), int(h - 4), 18, 3)
    p.setPen(Qt.PenStyle.NoPen)
    if mode == "shaded":
        ball("#c9ccd1", "#5c5f65", "#e8e9ea")
    elif mode in ("rendered", "raytraced"):
        ball("#efe1c6", "#7d6546", "#fbf3e4")
    elif mode == "ghosted":
        ball("#c9ccd1", "#5c5f65", alpha=90)
        p.setPen(QPen(ink, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
    elif mode == "technical":
        p.setBrush(QColor("#1e1f22"))
        p.setPen(QPen(QColor("#e8e9ea"), 1.6))
        p.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
    else:                                       # wireframe
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ink, 1.0))
        p.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
        p.drawEllipse(int(cx - r), int(cy - r * 0.38), int(2 * r),
                      int(2 * r * 0.38))
        p.drawEllipse(int(cx - r * 0.38), int(cy - r), int(2 * r * 0.38),
                      int(2 * r))
    p.end()
    return QIcon(pix)


def _section_font() -> QFont:
    font = QFont(theme.mono_family())
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPixelSize(11)
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
    return font


def _framed(text: str, checkable: bool = True,
            small: bool = False) -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setProperty("framed", True)
    b.setProperty("small", small)
    # As narrow as the dock asks: the text decides the width otherwise,
    # and five frame names ran the card wider than a 280 px panel.
    b.setMinimumWidth(20)
    b.setCheckable(checkable)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return b


def _note(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("note")
    label.setWordWrap(True)
    return label


class _Elided(QLabel):
    """A label that gives up the end of its text, with an ellipsis, when
    the line is too short for all of it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Preferred)

    def setText(self, text: str):
        self._full = text
        self._fit()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()

    def _fit(self):
        shown = self.fontMetrics().elidedText(
            self._full, Qt.TextElideMode.ElideRight, max(self.width(), 0))
        super().setText(shown)


class _Head(QPushButton):
    """The card's one line: a chevron, VIEW, the pane, and what it is set
    to. The whole line opens and folds the card."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("viewCardHead")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(34)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(8)
        self.chevron = QLabel()
        self.kind = QLabel("View")
        self.kind.setFont(_section_font())
        self.kind.setStyleSheet(f"color: {theme.ACCENT}; background: "
                                "transparent;")
        self.place = QLabel()
        self.place.setStyleSheet("color: #e8e9ea; background: transparent;")
        self.summary = _Elided()
        self.summary.setStyleSheet(f"color: {theme.TEXT_MUTED}; "
                                   "font-size: 11px; background: "
                                   "transparent;")
        self.summary.setAlignment(Qt.AlignmentFlag.AlignRight
                                  | Qt.AlignmentFlag.AlignVCenter)
        for w in (self.chevron, self.kind, self.place):
            row.addWidget(w)
        row.addWidget(self.summary, 1)
        self.set_open(True)

    def set_open(self, on: bool):
        self.chevron.setText("▾" if on else "▸")
        self.chevron.setStyleSheet(f"color: {theme.TEXT_MUTED}; "
                                   "background: transparent;")
        self.setAccessibleName(
            ("Fold" if on else "Open") + " the pane's view settings")


class ViewCard(QWidget):
    """The settings of `viewport_source()`, the pane you last clicked."""

    openChanged = Signal(bool)
    moreChanged = Signal(bool)
    contentChanged = Signal()       # rows shown or hidden: a new height

    def __init__(self, viewport_source, parent=None):
        super().__init__(parent)
        self._source = viewport_source
        self._loading = False
        self._open = True
        self._echo = ""
        self._watched: set[int] = set()
        self.setObjectName("viewCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(_QSS)

        self.head = _Head(self)
        self.head.clicked.connect(self.toggle)

        body = QWidget()
        body.setObjectName("viewCardBody")
        col = QVBoxLayout(body)
        col.setContentsMargins(theme.PANEL_INSET, 10, theme.PANEL_INSET, 12)
        col.setSpacing(10)
        # What you change all the time: how it draws, where it looks from,
        # the lens and stereo. The rest waits behind More.
        col.addWidget(self._build_display())
        self.key_rows = self._build_key_rows()
        col.addWidget(self.key_rows)
        self.sheet_note = _note("A sheet has no camera of its own: its "
                                "details have theirs.")
        col.addWidget(self.sheet_note)
        self._more = False
        self.more_button = QPushButton()
        self.more_button.setObjectName("viewCardMore")
        self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_button.clicked.connect(self.toggle_more)
        col.addWidget(self.more_button)
        self.more_panel = self._build_more()
        col.addWidget(self.more_panel)
        col.addStretch(1)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("viewCardBody")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self.head)
        box.addWidget(self.scroll, 1)
        self._show_echo()
        self._apply_more()
        self._apply_open()
        self.refresh()

    # -- building --

    def _rule(self) -> QWidget:
        line = QWidget()
        line.setFixedHeight(1)
        line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        line.setStyleSheet("background: #3d3e44;")
        return line

    @staticmethod
    def _grid() -> QGridLayout:
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.setColumnMinimumWidth(0, _LABEL_WIDTH)
        grid.setColumnStretch(1, 1)
        return grid

    @staticmethod
    def _row(grid, label, widget):
        r = grid.rowCount()
        if label:
            grid.addWidget(QLabel(label), r, 0)
        if isinstance(widget, QWidget):
            grid.addWidget(widget, r, 1)
        else:
            grid.addLayout(widget, r, 1)

    @staticmethod
    def _segments(names, small=False):
        row = QHBoxLayout()
        row.setSpacing(0)
        buttons = {}
        for key, text in names:
            b = _framed(text, small=small)
            row.addWidget(b)
            buttons[key] = b
        return row, buttons

    def _build_display(self):
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        top = QHBoxLayout()
        name = QLabel("Display")
        name.setFont(_section_font())
        name.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        top.addWidget(name)
        top.addStretch(1)
        top.addWidget(_note("this pane"))
        col.addLayout(top)
        from .viewport import Viewport
        tiles = QGridLayout()
        tiles.setSpacing(6)
        self.mode_buttons = {}
        here = [m for m in MODE_TILES if m[0] in Viewport.DISPLAY_MODES]
        for i, (mode, text) in enumerate(here):
            b = _framed(text)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIcon(_mode_icon(mode))
            b.setIconSize(QSize(30, 22))
            b.clicked.connect(lambda _=False, m=mode: self.pick_mode(m))
            tiles.addWidget(b, i // 3, i % 3)
            self.mode_buttons[mode] = b
        col.addLayout(tiles)
        return box

    def _build_key_rows(self):
        box = QWidget()
        grid = self._grid()
        box.setLayout(grid)
        self.view_combo = QComboBox()
        for name in VIEWS:
            self.view_combo.addItem(name.capitalize(), name)
        self.view_combo.activated.connect(
            lambda i: self.look_from(self.view_combo.itemData(i)))
        self._row(grid, "Looking from", self.view_combo)
        self.corner_combo = QComboBox()
        for corner in ISO_CORNERS:
            self.corner_combo.addItem(corner.capitalize(), corner)
        self.corner_combo.setToolTip("The corner an isometric view looks "
                                     "from, tilted the same from each")
        self.corner_combo.activated.connect(
            lambda i: self.set_iso_corner(self.corner_combo.itemData(i)))
        self.corner_label = QLabel("Corner")
        r = grid.rowCount()
        grid.addWidget(self.corner_label, r, 0)
        grid.addWidget(self.corner_combo, r, 1)
        lens_row = QHBoxLayout()
        lens_row.setSpacing(8)
        self.lens_slider = QSlider(Qt.Orientation.Horizontal)
        lo, hi = LENS_SLIDER_MM
        self.lens_slider.setRange(int(lo * 2), int(hi * 2))
        self.lens_slider.valueChanged.connect(
            lambda v: self._lens_moved(v / 2.0))
        self.lens_box = QDoubleSpinBox()
        self.lens_box.setRange(1.0, 2000.0)
        self.lens_box.setDecimals(1)
        self.lens_box.setSingleStep(0.5)
        self.lens_box.setSuffix(" mm")
        self.lens_box.setKeyboardTracking(False)
        self.lens_box.valueChanged.connect(self._lens_moved)
        lens_row.addWidget(self.lens_slider, 1)
        lens_row.addWidget(self.lens_box)
        self.lens_label = QLabel("Lens")
        r = grid.rowCount()
        grid.addWidget(self.lens_label, r, 0)
        grid.addLayout(lens_row, r, 1)
        return box

    def _build_more(self):
        """The nitty-gritty, in plain rows."""
        from .viewport import Viewport
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 2, 0, 0)
        col.setSpacing(8)

        grid = self._grid()
        row, self.analysis_buttons = self._segments(
            [a for a in ANALYSIS if a[0] in Viewport.DISPLAY_MODES])
        for mode, b in self.analysis_buttons.items():
            b.clicked.connect(lambda _=False, m=mode: self.pick_mode(m))
        self.mode_buttons.update(self.analysis_buttons)
        self._row(grid, "Analysis", row)
        row, self.iso_buttons = self._segments(
            [(None, "By mode"), (True, "On"), (False, "Off")])
        for value, b in self.iso_buttons.items():
            b.setToolTip("The wires across a surface. By mode is off in "
                         "Rendered and on elsewhere.")
            b.clicked.connect(lambda _=False, v=value: self.set_isocurves(v))
        self._row(grid, "Isocurves", row)
        self.edges_box = QCheckBox("Surface edges")
        self.edges_box.toggled.connect(self._edges_ticked)
        self._row(grid, "", self.edges_box)
        col.addLayout(grid)

        # what a sheet has no use for
        self.more_model = QWidget()
        grid = self._grid()
        self.more_model.setLayout(grid)
        self.eye_boxes = self._coords("Where the camera stands")
        self._row(grid, "Camera at", self._coord_row(self.eye_boxes))
        self.target_boxes = self._coords("The point it looks at and "
                                         "orbits around")
        self._row(grid, "Looking at", self._coord_row(self.target_boxes))
        self.plane_combo = QComboBox()
        self.plane_combo.activated.connect(self._plane_activated)
        self._row(grid, "Drawing plane", self.plane_combo)
        self.grid_box = QCheckBox("Grid")
        self.grid_box.toggled.connect(self._grid_ticked)
        self._row(grid, "", self.grid_box)
        presets = QHBoxLayout()
        presets.setSpacing(4)
        self.preset_buttons = {}
        for mm in LENS_PRESETS:
            b = _framed(str(mm), small=True)
            b.setToolTip(f"A {mm} mm lens")
            b.clicked.connect(lambda _=False, v=mm: self.set_lens(v))
            presets.addWidget(b)
            self.preset_buttons[mm] = b
        self._row(grid, "Lenses", presets)
        self.sensor_combo = QComboBox()
        for name in SENSORS:
            self.sensor_combo.addItem(name, name)
        self.sensor_combo.activated.connect(
            lambda i: self.set_sensor(self.sensor_combo.itemData(i)))
        self._row(grid, "Sensor", self.sensor_combo)
        self.fov_note = _note()
        self._row(grid, "", self.fov_note)
        row, self.frame_buttons = self._segments(
            [(name, name) for name in ("Off", "2.39", "1.85", "16:9", "4:3")],
            small=True)
        for name, b in self.frame_buttons.items():
            b.clicked.connect(lambda _=False, n=name: self.set_frame(n))
        self._row(grid, "Frame", row)

        self.stereo_box = QCheckBox("Red/cyan stereo")
        self.stereo_box.setToolTip("Anaglyph stereo in this pane, for "
                                   "red/cyan glasses")
        self.stereo_box.toggled.connect(self._stereo_ticked)
        self._row(grid, "", self.stereo_box)
        self.stereo_more = QWidget()
        more = self._grid()
        self.stereo_more.setLayout(more)
        sep_row = QHBoxLayout()
        sep_row.setSpacing(8)
        lo, hi = _stereo.SEPARATION_RANGE
        self.sep_slider = QSlider(Qt.Orientation.Horizontal)
        self.sep_slider.setRange(int(round(lo * 10)), int(round(hi * 10)))
        self.sep_slider.valueChanged.connect(
            lambda v: self._separation_moved(v / 10.0))
        self.sep_box = QDoubleSpinBox()
        self.sep_box.setRange(lo, hi)
        self.sep_box.setDecimals(1)
        self.sep_box.setSingleStep(0.5)
        self.sep_box.setSuffix(" %")
        self.sep_box.setKeyboardTracking(False)
        self.sep_box.setToolTip("How far apart the eyes stand, as a share "
                                "of the distance to the target. The same "
                                "in every pane in stereo.")
        self.sep_box.valueChanged.connect(self._separation_moved)
        sep_row.addWidget(self.sep_slider, 1)
        sep_row.addWidget(self.sep_box)
        self._row(more, "Stereo eyes", sep_row)
        self.colours_combo = QComboBox()
        self.colours_combo.setToolTip("How the two pictures share the "
                                      "colours. The same in every pane.")
        for mode in _stereo.MODES:
            self.colours_combo.addItem(_stereo.LABELS[mode], mode)
        self.colours_combo.activated.connect(
            lambda i: self.set_colours(self.colours_combo.itemData(i)))
        self._row(more, "Colours", self.colours_combo)
        grid.addWidget(self.stereo_more, grid.rowCount(), 0, 1, 2)
        col.addWidget(self.more_model)

        self.echo_label = QLabel()
        self.echo_label.setTextFormat(Qt.TextFormat.RichText)
        self.echo_label.setStyleSheet(f"color: {theme.TEXT_MUTED}; "
                                      "font-size: 11px;")
        col.addWidget(self.echo_label)
        return panel

    def _coords(self, tip: str) -> list:
        boxes = []
        for axis in "XYZ":
            box = QDoubleSpinBox()
            box.setRange(-1e9, 1e9)
            box.setDecimals(2)
            box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            box.setKeyboardTracking(False)
            box.setMinimumWidth(20)
            box.setSizePolicy(QSizePolicy.Policy.Ignored,
                              QSizePolicy.Policy.Fixed)
            box.setToolTip(f"{tip}: {axis}")
            box.setAccessibleName(f"{tip}, {axis}")
            box.editingFinished.connect(self._coords_edited)
            boxes.append(box)
        return boxes

    @staticmethod
    def _coord_row(boxes):
        row = QHBoxLayout()
        row.setSpacing(4)
        for box in boxes:
            row.addWidget(box, 1)
        return row

    def eye(self) -> list:
        return [b.value() for b in self.eye_boxes]

    def target(self) -> list:
        return [b.value() for b in self.target_boxes]

    def more_is_open(self) -> bool:
        return self._more

    def toggle_more(self):
        """Show or fold the nitty-gritty; it stays as left for the session,
        whichever pane is picked."""
        self._more = not self._more
        self._apply_more()

    def _apply_more(self):
        self.more_panel.setVisible(self._more)
        self.moreChanged.emit(self._more)
        self.more_button.setText(("▾  Less" if self._more else "▸  More"))
        self.more_button.setToolTip(
            "" if self._more else "Analysis, isocurves, edges, where the "
            "camera is, drawing plane, grid, lenses, sensor, frame guide "
            "and red/cyan stereo")

    # -- which pane, and open or folded --

    def viewport(self):
        vp = self._source() if self._source is not None else None
        if vp is None:
            return None
        try:
            vp.objectName()                     # still there?
        except RuntimeError:
            return None
        return vp

    def is_open(self) -> bool:
        return self._open

    def toggle(self):
        self._open = not self._open
        self._apply_open()

    def _apply_open(self):
        on = self.is_open()
        self.scroll.setVisible(on)
        self.head.set_open(on)
        # folded, no drag can make it more than its line
        self.setMaximumHeight(16777215 if on else self.head.height())
        self.openChanged.emit(on)

    def natural_height(self) -> int:
        """As tall as the card needs to show what it shows, unscrolled."""
        if not self.is_open():
            return self.head.height()
        body = self.scroll.widget()
        return self.head.height() + body.sizeHint().height()

    def summary_text(self) -> str:
        return f"{self.head.place.text()} · {self.head.summary.text()}"

    # -- reading the pane --

    def _watch(self, vp):
        """Hear about the pane's changes however they are made: typed, from
        its title menu, or here."""
        if id(vp) in self._watched:
            return
        self._watched.add(id(vp))
        for signal in (vp.displayModeChanged, vp.viewSettingsChanged):
            signal.connect(lambda *_a, v=vp: self._pane_changed(v))
        vp.viewChanged.connect(lambda *_a, v=vp: self._pane_changed(v))
        vp.cameraMoved.connect(lambda v=vp: self._camera_moved(v))
        vp.destroyed.connect(lambda *_a, k=id(vp): self._watched.discard(k))

    def _pane_changed(self, vp):
        if vp is self.viewport():
            self.refresh()

    def _camera_moved(self, vp):
        """Every repaint after a move: only the numbers, and not the one
        being typed in."""
        if vp is self.viewport():
            self._read_camera(vp)

    def _read_camera(self, vp):
        for boxes, values in ((self.eye_boxes, vp.camera.position),
                              (self.target_boxes, vp.camera.target)):
            for box, value in zip(boxes, values):
                if not box.hasFocus():
                    with QSignalBlocker(box):
                        box.setValue(float(value))

    def refresh(self):
        vp = self.viewport()
        self.setVisible(vp is not None)
        if vp is None:
            return
        self._watch(vp)
        self._loading = True
        try:
            self._read(vp)
        finally:
            self._loading = False

    def _read(self, vp):
        model = getattr(vp, "space", "model") == "model"
        place = vp._view_name.capitalize() if model else "Sheet"
        self.head.place.setText(place)
        self.head.summary.setText(pane_summary(vp, frame=True))
        for mode, b in self.mode_buttons.items():
            b.setChecked(vp.display_mode == mode)
        override = vp._iso_override
        for value, b in self.iso_buttons.items():
            b.setChecked(override is value)
        with QSignalBlocker(self.edges_box):
            self.edges_box.setChecked(vp.shows_edges())

        for w in (self.key_rows, self.more_model):
            w.setVisible(model)
        self.sheet_note.setVisible(not model)
        if not model:
            return
        i = self.view_combo.findData(vp._view_name)
        with QSignalBlocker(self.view_combo):
            self.view_combo.setCurrentIndex(max(i, 0))
        iso = vp._view_name == "isometric"
        self.corner_label.setVisible(iso)
        self.corner_combo.setVisible(iso)
        with QSignalBlocker(self.corner_combo):
            self.corner_combo.setCurrentIndex(
                max(self.corner_combo.findData(vp.iso_corner), 0))
        self._read_camera(vp)
        parallel = vp.camera.projection == "parallel"
        self._read_plane(vp)
        with QSignalBlocker(self.grid_box):
            self.grid_box.setChecked(vp.grid_visible)

        cam = vp.camera
        no_lens = (f"{place} is a parallel view, so it has no lens. Turn "
                   "to Perspective to use one.") if parallel else ""
        for w in (self.lens_label, self.lens_slider, self.lens_box,
                  self.sensor_combo, *self.preset_buttons.values()):
            w.setEnabled(not parallel)
            w.setToolTip(no_lens)
        mm = cam.focal_length
        with QSignalBlocker(self.lens_box):
            self.lens_box.setValue(mm)
        lo, hi = LENS_SLIDER_MM
        with QSignalBlocker(self.lens_slider):
            self.lens_slider.setValue(int(round(min(max(mm, lo), hi) * 2)))
        for preset, b in self.preset_buttons.items():
            b.setChecked(abs(mm - preset) < 0.05)
        self.fov_note.setText(f"{cam.fov:.1f}° vertical, on "
                              f"{cam.sensor_name}")
        with QSignalBlocker(self.sensor_combo):
            self.sensor_combo.setCurrentIndex(
                max(self.sensor_combo.findData(cam.sensor_name), 0))
        frame = _frame_name(vp.frame_aspect)
        for name, b in self.frame_buttons.items():
            b.setChecked(name == frame)

        with QSignalBlocker(self.stereo_box):
            self.stereo_box.setChecked(vp.stereo)
        if self.stereo_more.isHidden() == vp.stereo:
            self.stereo_more.setVisible(vp.stereo)
            self.contentChanged.emit()
        sep, colours = vp.stereo_settings()
        with QSignalBlocker(self.sep_box):
            self.sep_box.setValue(sep)
        with QSignalBlocker(self.sep_slider):
            self.sep_slider.setValue(int(round(sep * 10)))
        with QSignalBlocker(self.colours_combo):
            self.colours_combo.setCurrentIndex(
                max(self.colours_combo.findData(colours), 0))

    def _read_plane(self, vp):
        names = {made: key for key, _text, made in PLANES}
        with QSignalBlocker(self.plane_combo):
            self.plane_combo.clear()
            for key, text, _made in PLANES:
                self.plane_combo.addItem(text, key)
            key = names.get(vp.cplane.name)
            if key is None:
                # one set by hand (3Point), named as the pane names it
                self.plane_combo.insertItem(0, vp.cplane.name, None)
                self.plane_combo.setCurrentIndex(0)
            else:
                self.plane_combo.setCurrentIndex(
                    self.plane_combo.findData(key))

    def checked_mode(self) -> str | None:
        return next((m for m, b in self.mode_buttons.items()
                     if b.isChecked()), None)

    # -- setting the pane --

    def _say(self, typed: str):
        self._echo = typed
        self._show_echo()

    def _show_echo(self):
        if not self._echo:
            self.echo_label.setText("Every setting here is also a command.")
            return
        mono = theme.mono_family()
        self.echo_label.setText(
            "Same as typing&nbsp;&nbsp;<span style=\"font-family: "
            f"'{mono}'; color: #e8e9ea; background: #1a1b1f;\">"
            f"&nbsp;{self._echo}&nbsp;</span>")

    def echo_text(self) -> str:
        return self._echo

    def pick_mode(self, mode: str):
        vp = self.viewport()
        if vp is None:
            return
        if mode in dict(ANALYSIS) and vp.display_mode == mode:
            mode = "shaded"
        vp.set_display_mode(mode)
        self._say(MODE_COMMANDS.get(mode, mode))
        self.refresh()

    def set_isocurves(self, value):
        vp = self.viewport()
        if vp is None:
            return
        vp.set_isocurves(value)
        word = {None: "default", True: "on", False: "off"}[value]
        self._say(f"isocurves {word}")
        self.refresh()

    def _edges_ticked(self, on):
        if not self._loading:
            vp = self.viewport()
            if vp is not None:
                vp.set_edges(bool(on))
                self._say(f"surfaceedges {'on' if on else 'off'}")

    def look_from(self, name: str):
        vp = self.viewport()
        if vp is None or name not in VIEWS:
            return
        vp.go_to_view(name)
        self._say(name)

    def set_iso_corner(self, corner: str):
        vp = self.viewport()
        if vp is not None and corner in ISO_CORNERS:
            vp.set_iso_corner(corner)

    def place_camera(self, eye, target):
        vp = self.viewport()
        if vp is None:
            return
        if vp.place_camera(eye, target):
            def point(p):
                return ",".join(f"{round(float(c), 3):g}" for c in p)
            self._say(f"camera place {point(eye)} {point(target)}")
        self.refresh()

    def _coords_edited(self):
        if not self._loading:
            self.place_camera(self.eye(), self.target())

    def set_drawing_plane(self, key: str):
        from ..core import cplane as cp
        vp = self.viewport()
        if vp is None or key not in cp.PRESETS:
            return
        vp.set_cplane(cp.PRESETS[key]())
        self._say(f"cplane {key}")

    def _plane_activated(self, i):
        key = self.plane_combo.itemData(i)
        if key is not None:
            self.set_drawing_plane(key)

    def set_grid(self, on: bool):
        vp = self.viewport()
        if vp is not None:
            vp.set_grid_visible(on)
            self._say("grid")

    def _grid_ticked(self, on):
        if not self._loading:
            self.set_grid(bool(on))

    def set_lens(self, mm: float):
        vp = self.viewport()
        if vp is None or not math.isfinite(mm) or mm < 1.0:
            return
        vp.set_lens(float(mm))
        self._say(f"camera lens {float(mm):g}")

    def _lens_moved(self, mm):
        if not self._loading:
            self.set_lens(mm)

    def set_sensor(self, name: str):
        vp = self.viewport()
        if vp is not None and name in SENSORS:
            vp.set_sensor(name)
            self._say(f"camera sensor {name}")

    def set_frame(self, name: str):
        vp = self.viewport()
        if vp is not None and name in FRAME_ASPECTS:
            vp.set_frame_aspect(FRAME_ASPECTS[name])
            self._say(f"camera frame {name}")

    def set_stereo(self, on: bool):
        vp = self.viewport()
        if vp is not None:
            vp.set_stereo(on)
            self._say("stereo toggle")

    def _stereo_ticked(self, on):
        if not self._loading:
            self.set_stereo(bool(on))

    def set_separation(self, percent: float):
        vp = self.viewport()
        if vp is not None:
            kept = vp.set_stereo_separation(percent)
            self._say(f"stereo separation {kept:g}")

    def _separation_moved(self, percent):
        if not self._loading:
            self.set_separation(percent)

    def set_colours(self, mode: str):
        vp = self.viewport()
        if vp is not None and mode in _stereo.MODES:
            vp.set_stereo_colours(mode)
            self._say(f"stereo colours {_stereo.LABELS[mode].lower()}")
