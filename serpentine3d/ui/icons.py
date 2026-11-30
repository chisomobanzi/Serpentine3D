"""Vector toolbar icons drawn with QPainter — no asset files needed."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap,
)

_STROKE = QColor("#c8c9cc")
_FILL = QColor(200, 201, 204, 70)
_ACCENT = QColor("#d9a441")

SIZE = 22
_SCALE = 2  # draw at 2x for crisp hidpi


def _painter(pix: QPixmap) -> QPainter:
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(_STROKE, 1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    return p


def _dot(p: QPainter, x, y, r=1.6, color=_ACCENT):
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(color))
    p.drawEllipse(QPointF(x, y), r, r)
    p.restore()


# each drawer paints into a 22x22 logical box
def _line(p):
    p.drawLine(4, 18, 18, 4)
    _dot(p, 4, 18)
    _dot(p, 18, 4)


def _polyline(p):
    path = QPainterPath(QPointF(3, 18))
    path.lineTo(8, 6)
    path.lineTo(13, 14)
    path.lineTo(19, 4)
    p.drawPath(path)


def _curve(p):
    path = QPainterPath(QPointF(3, 18))
    path.cubicTo(10, 20, 8, 4, 19, 5)
    p.drawPath(path)
    _dot(p, 3, 18)
    _dot(p, 19, 5)


def _circle(p):
    p.drawEllipse(QRectF(4, 4, 14, 14))


def _arc(p):
    p.drawArc(QRectF(3, 6, 16, 22), 30 * 16, 120 * 16)
    _dot(p, 4.6, 14.5)
    _dot(p, 17.4, 14.5)


def _rect(p):
    p.drawRect(QRectF(4, 6, 14, 10))


def _polygon(p):
    import math
    path = QPainterPath()
    for i in range(6):
        ang = math.radians(60 * i)
        x = 11.0 + 7.2 * math.cos(ang)
        y = 11.0 + 7.2 * math.sin(ang)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    p.drawPath(path)


def _extrude(p):
    p.drawRect(QRectF(5, 12, 12, 6))
    p.drawLine(11, 10, 11, 3)
    p.drawLine(8, 6, 11, 3)
    p.drawLine(14, 6, 11, 3)


def _revolve(p):
    p.drawLine(11, 3, 11, 19)
    p.drawEllipse(QRectF(4, 12, 14, 5))
    path = QPainterPath(QPointF(15, 6))
    path.quadTo(18, 8, 16, 11)
    p.drawPath(path)
    p.drawLine(16, 11, 14.4, 9.4)


def _loft(p):
    path1 = QPainterPath(QPointF(4, 6))
    path1.quadTo(11, 3, 18, 6)
    path2 = QPainterPath(QPointF(4, 16))
    path2.quadTo(11, 13, 18, 16)
    p.drawPath(path1)
    p.drawPath(path2)
    p.drawLine(4, 6, 4, 16)
    p.drawLine(18, 6, 18, 16)


def _planar(p):
    path = QPainterPath(QPointF(6, 5))
    path.lineTo(18, 5)
    path.lineTo(16, 17)
    path.lineTo(4, 17)
    path.closeSubpath()
    p.fillPath(path, _FILL)
    p.drawPath(path)


def _sweep1(p):
    path = QPainterPath(QPointF(4, 17))
    path.cubicTo(8, 17, 12, 8, 18, 6)
    p.drawPath(path)
    p.drawEllipse(QRectF(2, 14.5, 5, 5))


def _sweep2(p):
    path1 = QPainterPath(QPointF(4, 19))
    path1.cubicTo(8, 19, 12, 10, 18, 8)
    path2 = QPainterPath(QPointF(4, 13))
    path2.cubicTo(8, 13, 12, 4, 18, 2.5)
    p.drawPath(path1)
    p.drawPath(path2)
    p.drawEllipse(QRectF(2.2, 13.4, 4.2, 6.5))


def _box(p):
    p.drawRect(QRectF(4, 8, 10, 10))
    p.drawLine(4, 8, 8, 4)
    p.drawLine(14, 8, 18, 4)
    p.drawLine(14, 18, 18, 14)
    p.drawLine(8, 4, 18, 4)
    p.drawLine(18, 4, 18, 14)


def _sphere(p):
    p.drawEllipse(QRectF(4, 4, 14, 14))
    p.drawArc(QRectF(4, 8.5, 14, 5), 180 * 16, 180 * 16)


def _cylinder(p):
    p.drawEllipse(QRectF(6, 3, 10, 4))
    p.drawLine(6, 5, 6, 17)
    p.drawLine(16, 5, 16, 17)
    p.drawArc(QRectF(6, 15, 10, 4), 180 * 16, 180 * 16)


def _cone(p):
    p.drawLine(11, 3, 5, 17)
    p.drawLine(11, 3, 17, 17)
    p.drawArc(QRectF(5, 15, 12, 4), 180 * 16, 180 * 16)


def _tcone(p):
    p.drawEllipse(QRectF(8, 3, 6, 3))
    p.drawLine(8, 4.5, 5, 17)
    p.drawLine(14, 4.5, 17, 17)
    p.drawArc(QRectF(5, 15, 12, 4), 180 * 16, 180 * 16)


def _torus(p):
    p.drawEllipse(QRectF(3, 6, 16, 10))
    p.drawEllipse(QRectF(8, 9.2, 6, 3.6))


def _move(p):
    p.drawLine(11, 4, 11, 18)
    p.drawLine(4, 11, 18, 11)
    for (a, b, c) in [((11, 4), (9, 6), (13, 6)), ((11, 18), (9, 16), (13, 16)),
                      ((4, 11), (6, 9), (6, 13)), ((18, 11), (16, 9), (16, 13))]:
        p.drawLine(*a, *b)
        p.drawLine(*a, *c)


def _copy(p):
    p.drawRect(QRectF(7, 7, 11, 11))
    p.save()
    pen = QPen(_STROKE, 1.4, Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.drawRect(QRectF(4, 4, 11, 11))
    p.restore()


def _rotate(p):
    p.drawArc(QRectF(4.5, 4.5, 13, 13), 40 * 16, 250 * 16)
    p.drawLine(15.5, 3.5, 15.8, 7.4)
    p.drawLine(15.8, 7.4, 12.0, 6.4)
    _dot(p, 11, 11, 1.4)


def _scale(p):
    p.drawRect(QRectF(4, 12, 6, 6))
    p.drawRect(QRectF(8, 4, 10, 10))
    p.drawLine(6, 16, 15, 7)


def _mirror(p):
    p.save()
    pen = QPen(_STROKE, 1.2, Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.drawLine(11, 3, 11, 19)
    p.restore()
    path1 = QPainterPath(QPointF(8, 6))
    path1.lineTo(8, 16)
    path1.lineTo(3, 16)
    path1.closeSubpath()
    p.fillPath(path1, _FILL)
    p.drawPath(path1)
    path2 = QPainterPath(QPointF(14, 6))
    path2.lineTo(14, 16)
    path2.lineTo(19, 16)
    path2.closeSubpath()
    p.drawPath(path2)


def _union(p):
    path = QPainterPath()
    path.addEllipse(QRectF(3, 6, 11, 11))
    path2 = QPainterPath()
    path2.addEllipse(QRectF(8, 5, 11, 11))
    united = path.united(path2)
    p.fillPath(united, _FILL)
    p.drawPath(united)


def _difference(p):
    path = QPainterPath()
    path.addEllipse(QRectF(3, 6, 11, 11))
    path2 = QPainterPath()
    path2.addEllipse(QRectF(8, 5, 11, 11))
    diff = path.subtracted(path2)
    p.fillPath(diff, _FILL)
    p.drawPath(diff)
    p.save()
    p.setPen(QPen(_STROKE, 1.1, Qt.PenStyle.DotLine))
    p.drawPath(path2)
    p.restore()


def _intersection(p):
    path = QPainterPath()
    path.addEllipse(QRectF(3, 6, 11, 11))
    path2 = QPainterPath()
    path2.addEllipse(QRectF(8, 5, 11, 11))
    inter = path.intersected(path2)
    p.fillPath(inter, QBrush(QColor(217, 164, 65, 110)))
    p.save()
    p.setPen(QPen(_STROKE, 1.1, Qt.PenStyle.DotLine))
    p.drawPath(path)
    p.drawPath(path2)
    p.restore()
    p.drawPath(inter)


# Join and Explode are the same four lines from the corners and a gold X in
# the middle: the lines run into it, or are blown back from it.
_SPOKES = ((-1, -1), (1, -1), (-1, 1), (1, 1))


def _gold_x(p, arm, width):
    pen = QPen(_ACCENT, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.save()
    p.setPen(pen)
    p.drawLine(QPointF(11 - arm, 11 - arm), QPointF(11 + arm, 11 + arm))
    p.drawLine(QPointF(11 + arm, 11 - arm), QPointF(11 - arm, 11 + arm))
    p.restore()


def _join(p):
    for dx, dy in _SPOKES:
        p.drawLine(QPointF(11 + 7 * dx, 11 + 7 * dy), QPointF(11, 11))
    _gold_x(p, 2, 3.4)


def _delete(p):
    p.save()
    pen = QPen(QColor("#c95f5f"), 2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(6, 6, 16, 16)
    p.drawLine(16, 6, 6, 16)
    p.restore()


def _trim(p):
    path = QPainterPath(QPointF(3, 16))
    path.quadTo(11, 12, 19, 14)
    p.drawPath(path)
    p.drawLine(13, 4, 9, 19)
    p.save()
    p.setPen(QPen(QColor("#c95f5f"), 1.6, Qt.PenStyle.DotLine))
    p.drawLine(15, 8, 19, 7)
    p.restore()


def _split(p):
    p.drawLine(3, 15, 9, 13)
    p.drawLine(13, 12, 19, 10)
    p.save()
    p.setPen(QPen(_ACCENT, 1.5))
    p.drawLine(11, 4, 11, 19)
    p.restore()


def _offset(p):
    path = QPainterPath(QPointF(4, 17))
    path.quadTo(11, 9, 18, 12)
    p.drawPath(path)
    p.save()
    p.setPen(QPen(_STROKE, 1.3, Qt.PenStyle.DashLine))
    path2 = QPainterPath(QPointF(4, 12))
    path2.quadTo(11, 4, 18, 7)
    p.drawPath(path2)
    p.restore()


def _fillet(p):
    p.drawLine(4, 18, 4, 9)
    p.drawLine(9, 4, 18, 4)
    path = QPainterPath(QPointF(4, 9))
    path.quadTo(4, 4, 9, 4)
    p.save()
    p.setPen(QPen(_ACCENT, 1.7))
    p.drawPath(path)
    p.restore()


def _chamfer(p):
    p.drawLine(4, 18, 4, 9)
    p.drawLine(9, 4, 18, 4)
    p.save()
    pen = QPen(_ACCENT, 1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(4, 9, 9, 4)
    p.restore()


def _explode(p):
    for dx, dy in _SPOKES:
        p.drawLine(QPointF(11 + 4.2 * dx, 11 + 4.2 * dy),
                   QPointF(11 + 8 * dx, 11 + 8 * dy))
    _gold_x(p, 1.6, 2.2)


def _points(p):
    path = QPainterPath(QPointF(3, 17))
    path.cubicTo(8, 8, 14, 8, 19, 15)
    p.drawPath(path)
    p.save()
    p.setPen(QPen(_STROKE, 1.0, Qt.PenStyle.DashLine))
    p.drawLine(3, 17, 8, 6)
    p.drawLine(8, 6, 15, 6)
    p.drawLine(15, 6, 19, 15)
    p.restore()
    _dot(p, 3, 17)
    _dot(p, 8, 6)
    _dot(p, 15, 6)
    _dot(p, 19, 15)


def _text(p):
    """A filled T in the dotted frame picked text is drawn with."""
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(_STROKE))
    p.drawRect(QRectF(6, 6, 10, 2.4))
    p.drawRect(QRectF(9.8, 6, 2.4, 11))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(_ACCENT, 1.1, Qt.PenStyle.DotLine))
    p.drawRect(QRectF(3, 3.5, 16, 16))
    p.restore()


_DRAWERS = {
    "line": _line, "polyline": _polyline, "curve": _curve, "circle": _circle,
    "arc": _arc, "rectangle": _rect, "polygon": _polygon, "text": _text, "extrude": _extrude, "revolve": _revolve,
    "loft": _loft, "planarsrf": _planar, "sweep1": _sweep1, "sweep2": _sweep2,
    "box": _box, "sphere": _sphere, "cylinder": _cylinder,
    "cone": _cone, "tcone": _tcone, "torus": _torus,
    "move": _move, "copy": _copy, "rotate": _rotate, "scale": _scale,
    "mirror": _mirror, "booleanunion": _union,
    "booleandifference": _difference, "booleanintersection": _intersection,
    "join": _join, "delete": _delete, "trim": _trim, "split": _split,
    "offset": _offset, "fillet": _fillet, "chamfer": _chamfer, "explode": _explode,
    "pointson": _points,
}


def command_icon(name: str) -> QIcon | None:
    drawer = _DRAWERS.get(name)
    if drawer is None:
        return None
    pix = QPixmap(SIZE * _SCALE, SIZE * _SCALE)
    pix.setDevicePixelRatio(_SCALE)
    pix.fill(Qt.GlobalColor.transparent)
    p = _painter(pix)
    drawer(p)
    p.end()
    return QIcon(pix)


# -- panel marks ------------------------------------------------------------
# Smaller than the toolbar's: they sit in a dock's title and in its tabs, so
# each drawer paints into a 16x16 logical box with a finer pen.

_MARK = 16


def _mark_pixmap(drawer) -> QPixmap:
    pix = QPixmap(_MARK * _SCALE, _MARK * _SCALE)
    pix.setDevicePixelRatio(_SCALE)
    pix.fill(Qt.GlobalColor.transparent)
    p = _painter(pix)
    pen = p.pen()
    pen.setWidthF(1.25)
    p.setPen(pen)
    drawer(p)
    p.end()
    return pix


def _sliders(p):
    """Properties: values set along rails."""
    for y, knob in ((4, 10.5), (8, 5), (12, 9)):
        p.drawLine(QPointF(2, y), QPointF(14, y))
        p.save()
        p.setBrush(QBrush(QColor("#2e2f34")))
        p.drawEllipse(QPointF(knob, y), 1.9, 1.9)
        p.restore()


def _sheets(p, fill: QColor, edge: QColor | None = None):
    """Layers: a sheet with two more under it. `edge` outlines the top
    sheet too; at tab size a fill alone is a handful of pixels inside a
    grey outline, and the colour does not read."""
    for y in (11, 8):
        p.drawPolyline([QPointF(2, y), QPointF(8, y + 3), QPointF(14, y)])
    top = QPainterPath(QPointF(8, 1.5))
    for x, y in ((14, 4.8), (8, 8.1), (2, 4.8)):
        top.lineTo(x, y)
    top.closeSubpath()
    p.save()
    if edge is not None:
        pen = p.pen()
        pen.setColor(edge)
        p.setPen(pen)
    p.setBrush(QBrush(fill))
    p.drawPath(top)
    p.restore()


def _pointer(p):
    """The selection: what was clicked, in the selection's gold."""
    arrow = QPainterPath(QPointF(4, 1.5))
    for x, y in ((4, 13), (7, 10.2), (9.2, 14.6), (11, 13.8), (8.8, 9.4),
                 (12.6, 9.4)):
        arrow.lineTo(x, y)
    arrow.closeSubpath()
    p.save()
    p.setPen(QPen(QColor(28, 24, 12), 1.0))
    p.setBrush(QBrush(QColor.fromRgbF(1.0, 0.78, 0.25)))
    p.drawPath(arrow)
    p.restore()


def _page(p):
    """Sheets: one page standing up, its corner folded, and the lines of
    its title block along the foot."""
    path = QPainterPath()
    path.moveTo(3.5, 1.5)
    path.lineTo(9.5, 1.5)
    path.lineTo(12.5, 4.5)
    path.lineTo(12.5, 14.5)
    path.lineTo(3.5, 14.5)
    path.closeSubpath()
    p.save()
    p.setBrush(QBrush(_FILL))
    p.drawPath(path)
    p.restore()
    p.drawLine(QPointF(9.5, 1.5), QPointF(9.5, 4.5))
    p.drawLine(QPointF(9.5, 4.5), QPointF(12.5, 4.5))
    p.drawLine(QPointF(5.5, 11.5), QPointF(10.5, 11.5))


def sheet_mark() -> QIcon:
    """A sheet's tab mark in Properties: the Sheets list's own glyph."""
    return QIcon(_mark_pixmap(_page))


def panel_icon(name: str) -> QPixmap:
    """The mark at the left of a panel's title: "properties", "layers" or
    "sheets"."""
    if name == "sheets":
        return _mark_pixmap(_page)
    if name == "layers":
        return _mark_pixmap(lambda p: _sheets(p, _FILL))
    return _mark_pixmap(_sliders)


def layer_mark(rgb) -> QIcon:
    """A layer's tab mark: the Layers panel's own glyph, its top sheet in
    the layer's colour, so the tab says both what it is and which."""
    color = QColor.fromRgbF(*rgb)
    return QIcon(_mark_pixmap(lambda p: _sheets(p, color, color)))


def selection_mark() -> QIcon:
    return QIcon(_mark_pixmap(_pointer))


# -- layer switches -------------------------------------------------------
# What the Layers list draws instead of check boxes. A switch that is in its
# usual state (shown, unlocked) is drawn quietly and the unusual one stands
# out, so a glance down the column finds the hidden and the locked layers.

_SWITCH_INK = {"on": QColor("#b8b9bd"), "off": QColor(150, 151, 156, 110),
               "locked": QColor("#e8e9ea"), "inherited": QColor("#7a7b80")}
_switches: dict = {}


def _eye(p, open_: bool):
    almond = QPainterPath(QPointF(2, 8))
    almond.quadTo(QPointF(8, 1.8), QPointF(14, 8))
    almond.quadTo(QPointF(8, 14.2), QPointF(2, 8))
    p.drawPath(almond)
    p.save()
    p.setBrush(QBrush(p.pen().color()))
    p.drawEllipse(QPointF(8, 8), 2.0, 2.0)
    p.restore()
    if not open_:
        p.drawLine(QPointF(3, 13.5), QPointF(13, 2.5))


def _padlock(p, shut: bool):
    p.drawRoundedRect(QRectF(4, 7.5, 8, 6.5), 1.3, 1.3)
    shackle = QPainterPath(QPointF(5.6, 7.5))
    if shut:
        shackle.lineTo(5.6, 5.2)
        shackle.arcTo(QRectF(5.6, 2.8, 4.8, 4.8), 180, -180)
        shackle.lineTo(10.4, 7.5)
    else:
        # lifted clear of the body, its right leg hanging free
        shackle.lineTo(5.6, 3.9)
        shackle.arcTo(QRectF(5.6, 1.5, 4.8, 4.8), 180, -180)
        shackle.lineTo(10.4, 5.4)
    p.drawPath(shackle)


def switch_glyph(kind: str, state: str) -> QPixmap:
    """The glyph for a layer switch: `kind` "visible" or "locked", and
    `state` "on" or "off", or "inherited" for a lock that is closed by a
    parent rather than by the layer itself."""
    key = (kind, state)
    if key not in _switches:
        if kind == "visible":
            ink = _SWITCH_INK["on" if state == "on" else "off"]
            drawer = lambda p: _eye(p, state == "on")  # noqa: E731
        else:
            ink = _SWITCH_INK["locked" if state == "on" else state]
            drawer = lambda p: _padlock(p, state != "off")  # noqa: E731

        def inked(p, drawer=drawer, ink=ink):
            pen = p.pen()
            pen.setColor(ink)
            p.setPen(pen)
            drawer(p)
        _switches[key] = _mark_pixmap(inked)
    return _switches[key]


def swatch(rgb) -> QIcon:
    """A small rounded square of colour, for a drop-down entry that is a
    colour: the Ink and Layer colour of a hatch, or one picked for it."""
    def draw(p):
        p.setPen(QPen(QColor(0, 0, 0, 110), 1))
        p.setBrush(QColor.fromRgbF(*rgb[:3]))
        p.drawRoundedRect(QRectF(2.5, 2.5, 11, 11), 2.5, 2.5)
    return QIcon(_mark_pixmap(draw))
