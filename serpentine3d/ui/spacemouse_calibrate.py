"""Calibrate a SpaceMouse: five movements of the cap, then try it.

The steps ask for plain physical movements (push the cap right, pull it
up, push it away, tilt it away, twist it clockwise), each drawn as the
puck on its base between "you" and the screen, and record what the puck
reports for each: its frame (``spacemouse.solve_frame``). The last screen
asks the one real question, whether the cap flies the camera or holds the
model, and lets you feel the answer on a box that moves live with the
cap before you save it as ``spacemouse.axis_map``.
"""

from __future__ import annotations

import math
import time
from itertools import pairwise

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from .spacemouse import (
    _FULL,
    CALIBRATION_STEPS,
    GESTURE_AXES,
    SLIDES,
    mapping_for,
    solve_frame,
    solve_gesture,
)

_AXES = ("X", "Y", "Z", "RX", "RY", "RZ")
_REST = 20             # under this on every axis, the cap is at rest
_ENOUGH = 6 * _FULL    # summed deflection on one axis that completes a step
_LOOP_S = 2.4          # one go of a step's animation


def motion_amount(t: float) -> float:
    """How far along its move a picture is, for a phase t in [0, 1).

    Eases out to the full move, holds it, then is back at rest for a
    moment before going again: never gliding back, which would look like
    the opposite movement.
    """
    t %= 1.0
    if t < 0.5:
        return 0.5 - 0.5 * math.cos(math.pi * t / 0.5)
    return 1.0 if t < 0.85 else 0.0


def _rot_x(p, t):
    x, y, z = p
    return x, y * math.cos(t) - z * math.sin(t), y * math.sin(t) + z * math.cos(t)


def _rot_y(p, t):
    x, y, z = p
    return x * math.cos(t) + z * math.sin(t), y, -x * math.sin(t) + z * math.cos(t)


def _viewer(w, h, yaw, pitch, dist, zoom, lift):
    """A projection: world (x right, y up, z towards you) to the picture
    (x right, y down, depth larger nearer you)."""
    f = min(w, h) * zoom

    def project(p):
        x, y, z = _rot_x(_rot_y(p, yaw), pitch)
        d = dist - z
        return (w / 2 + f * x / d, h / 2 + lift - f * y / d, z)
    return project


def _hull(points):
    """Convex hull of (x, y, depth) points, by x and y."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


# ------------------------------------------------------------ the puck

_BASE_R, _BASE_H = 1.0, 0.26
_CAP_R, _CAP_FOOT, _CAP_TOP = 0.62, 0.32, 0.92
_SEGS = 40


def _cap(p, gesture, a):
    """A point of the cap, moved an amount a (0..1) of one gesture."""
    x, y, z = p
    y -= _CAP_FOOT
    if gesture == "tilt_away":           # top leans towards the screen
        x, y, z = _rot_x((x, y, z), -math.radians(22) * a)
    elif gesture == "twist_cw":          # clockwise, looking down
        x, y, z = _rot_y((x, y, z), -math.radians(50) * a)
    y += _CAP_FOOT
    if gesture == "right":
        x += 0.38 * a
    elif gesture == "up":
        y += 0.32 * a
    elif gesture == "away":
        z -= 0.42 * a
    return x, y, z


def _ring(r, y):
    return [(r * math.cos(2 * math.pi * i / _SEGS), y,
             r * math.sin(2 * math.pi * i / _SEGS)) for i in range(_SEGS)]


def _arrow_path(gesture):
    """The arrow for a gesture, as world points along it."""
    if gesture == "right":
        return [(-0.2 + 0.08 * i, 0.0, 1.25) for i in range(11)]
    if gesture == "up":
        return [(1.12, 0.55 + 0.07 * i, 0.0) for i in range(11)]
    if gesture == "away":
        return [(1.35, 0.0, 0.7 - 0.16 * i) for i in range(11)]
    if gesture == "tilt_away":
        r = 0.98
        return [(0.0, _CAP_FOOT + r * math.sin(math.radians(a)),
                 r * math.cos(math.radians(a))) for a in range(50, 131, 8)]
    if gesture == "twist_cw":
        r = 0.86
        return [(r * math.sin(math.radians(a)), _CAP_TOP + 0.02,
                 -r * math.cos(math.radians(a))) for a in range(-35, 76, 10)]
    return []


def puck_on_screen(gesture: str, a: float, w: int, h: int) -> dict:
    """The puck for one step, its cap an amount a (0..1) into the move.

    Shapes are lists of (x, y, depth) in the picture: x right, y down,
    depth larger nearer you. The base never moves; the notch on the cap
    points at twelve o'clock, towards the screen.
    """
    project = _viewer(w, h, math.radians(-22), math.radians(34), 7.5, 1.55, 30)

    def proj_all(pts):
        return [project(p) for p in pts]

    cap_foot = [_cap(p, gesture, a) for p in _ring(_CAP_R, _CAP_FOOT)]
    cap_top = [_cap(p, gesture, a) for p in _ring(_CAP_R, _CAP_TOP)]
    rest_foot, rest_top = _ring(_CAP_R, _CAP_FOOT), _ring(_CAP_R, _CAP_TOP)
    base_foot, base_top = _ring(_BASE_R, 0.0), _ring(_BASE_R, _BASE_H)
    mid = (_CAP_FOOT + _CAP_TOP) / 2
    return {
        "screen": proj_all([(-0.95, 0.45, -2.6), (0.95, 0.45, -2.6),
                            (0.95, 1.45, -2.6), (-0.95, 1.45, -2.6)]),
        "you": project((-0.95, 0.0, 1.7)),
        "base_side": _hull(proj_all(base_foot + base_top)),
        "base_top": proj_all(base_top),
        "ghost_side": _hull(proj_all(rest_foot + rest_top)),
        "ghost_top": proj_all(rest_top),
        "cap_side": _hull(proj_all(cap_foot + cap_top)),
        "cap_top": proj_all(cap_top),
        "notch": (project(_cap((0.0, _CAP_TOP, 0.0), gesture, a)),
                  project(_cap((0.0, _CAP_TOP, -0.82 * _CAP_R), gesture, a))),
        "cap_centre": project(_cap((0.0, mid, 0.0), gesture, a)),
        "cap_top_centre": project(_cap((0.0, _CAP_TOP, 0.0), gesture, a)),
        "cap_foot_centre": project(_cap((0.0, _CAP_FOOT, 0.0), gesture, a)),
        "arrow": proj_all(_arrow_path(gesture)),
    }


# ------------------------------------------------------------ the box

_CUBE = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
         (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
_FACES = {"front": (4, 5, 6, 7), "back": (1, 0, 3, 2), "top": (3, 7, 6, 2),
          "bottom": (0, 1, 5, 4), "right": (5, 1, 2, 6), "left": (0, 4, 7, 3)}


def _posed(p, pose):
    s = pose.get("scale", 1.0)
    x, y, z = (0.45 * s * v for v in p)
    x, y, z = _rot_x((x, y, z), pose.get("tip", 0.0))    # top towards you
    x, y, z = _rot_y((x, y, z), pose.get("spin", 0.0))   # front swings right
    return x + pose.get("tx", 0.0), y + pose.get("ty", 0.0), z


def _box_view(w, h):
    return _viewer(w, h, math.radians(-28), math.radians(18), 5.0, 1.5, 0)


def cube_on_screen(pose: dict, w: int, h: int) -> dict:
    """The live box in a pose (scale, tx, ty, spin, tip; all optional),
    as {face: four (x, y, depth) corners}."""
    project = _box_view(w, h)
    pts = [project(_posed(p, pose)) for p in _CUBE]
    return {name: [pts[i] for i in idx] for name, idx in _FACES.items()}


def floor_on_screen(pose: dict, w: int, h: int) -> list:
    """The floor the box stands on, as picture line segments, so moving
    and zooming have something to be seen against."""
    project = _box_view(w, h)
    lines = []
    for i in range(-3, 4):
        k = i * 0.7
        for a, b in (((k, -1.0, -2.1), (k, -1.0, 2.1)),
                     ((-2.1, -1.0, k), (2.1, -1.0, k))):
            lines.append((project(_posed(a, pose)), project(_posed(b, pose))))
    return lines


# ------------------------------------------------------------ pictures

_INK = QColor(45, 45, 50)
_BASE_SIDE, _BASE_TOP = QColor(58, 61, 68), QColor(80, 84, 94)
_CAP_SIDE, _CAP_TOP_C = QColor(150, 153, 160), QColor(212, 215, 222)
_NOTCH = QColor(232, 146, 60)
_FACE_COLOURS = {"front": QColor(232, 146, 60), "top": QColor(110, 165, 230)}
_SIDE_COLOUR = QColor(158, 160, 166)


def _poly(points):
    return QPolygonF([QPointF(p[0], p[1]) for p in points])


def _arrow(p, points, colour, width=2.6):
    if len(points) < 2:
        return
    p.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for a, b in pairwise(points):
        p.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))
    (ax, ay, _), (bx, by, _) = points[-2], points[-1]
    ang = math.atan2(by - ay, bx - ax)
    head = [QPointF(bx, by)] + [
        QPointF(bx - 11 * math.cos(ang + s), by - 11 * math.sin(ang + s))
        for s in (-0.45, 0.45)]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(colour)
    p.drawPolygon(QPolygonF(head))


class _StepPicture(QWidget):
    """The puck doing what the current step asks, over and over."""

    W, H = 320, 200

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.W, self.H)
        self.gesture = CALIBRATION_STEPS[0][0]
        self.phase = 0.0

    def set_gesture(self, gesture):
        self.gesture, self.phase = gesture, 0.0
        self.update()

    def advance(self, seconds):
        self.phase = (self.phase + seconds / _LOOP_S) % 1.0
        self.update()

    def paintEvent(self, _ev):
        pal = self.palette()
        text = pal.color(QPalette.ColorRole.Text)
        pic = puck_on_screen(self.gesture, motion_amount(self.phase), self.W, self.H)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), pal.color(QPalette.ColorRole.Base))
        # the screen, behind
        p.setPen(QPen(text, 1.4))
        p.setBrush(pal.color(QPalette.ColorRole.AlternateBase))
        p.drawPolygon(_poly(pic["screen"]))
        small = QFont(self.font())
        small.setPointSizeF(max(7.0, small.pointSizeF() - 1))
        p.setFont(small)
        sx = sum(q[0] for q in pic["screen"]) / 4
        sy = sum(q[1] for q in pic["screen"]) / 4
        p.drawText(QPointF(sx - 18, sy + 4), "screen")
        # the base, which never moves
        p.setPen(QPen(_INK, 1.2))
        p.setBrush(_BASE_SIDE)
        p.drawPolygon(_poly(pic["base_side"]))
        p.setBrush(_BASE_TOP)
        p.drawPolygon(_poly(pic["base_top"]))
        # where the cap started
        ghost = QColor(text)
        ghost.setAlpha(110)
        p.setPen(QPen(ghost, 1.2, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.gesture != "twist_cw":
            p.drawPolygon(_poly(pic["ghost_side"]))
        # the cap
        p.setPen(QPen(_INK, 1.2))
        p.setBrush(_CAP_SIDE)
        p.drawPolygon(_poly(pic["cap_side"]))
        p.setBrush(_CAP_TOP_C)
        p.drawPolygon(_poly(pic["cap_top"]))
        a, b = pic["notch"]
        p.setPen(QPen(_NOTCH, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))
        _arrow(p, pic["arrow"], pal.color(QPalette.ColorRole.Highlight))
        # you, in front
        p.setPen(QPen(text, 1))
        yx, yy, _ = pic["you"]
        p.drawText(QPointF(yx - 12, min(yy, self.H - 6)), "you")
        p.end()


class _LiveBox(QWidget):
    """A box on a floor that moves as the cap does, through a mapping."""

    W, H = 320, 200

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.W, self.H)
        self.pose: dict = {}

    def recentre(self):
        self.pose = {}
        self.update()

    def nudge(self, act: dict):
        """One motion's worth of camera actions (each about -1..1)."""
        q = self.pose
        q["tx"] = max(-1.6, min(1.6, q.get("tx", 0.0) + 0.05 * act["pan_x"]))
        q["ty"] = max(-1.2, min(1.2, q.get("ty", 0.0) - 0.05 * act["pan_y"]))
        q["scale"] = max(0.4, min(2.5, q.get("scale", 1.0) * math.exp(0.04 * act["zoom"])))
        q["spin"] = q.get("spin", 0.0) + 0.05 * act["orbit_x"]
        q["tip"] = max(-1.3, min(1.3, q.get("tip", 0.0) + 0.05 * act["orbit_y"]))
        self.update()

    def paintEvent(self, _ev):
        pal = self.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), pal.color(QPalette.ColorRole.Base))
        grid = QColor(pal.color(QPalette.ColorRole.Text))
        grid.setAlpha(70)
        p.setPen(QPen(grid, 1))
        for a, b in floor_on_screen(self.pose, self.W, self.H):
            p.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))
        faces = cube_on_screen(self.pose, self.W, self.H)
        p.setPen(QPen(_INK, 1.2))
        for name in sorted(faces, key=lambda n: sum(c[2] for c in faces[n])):
            p.setBrush(_FACE_COLOURS.get(name, _SIDE_COLOUR))
            p.drawPolygon(_poly(faces[name]))
        p.end()


# ------------------------------------------------------------ dialog


class SpaceMouseCalibrationDialog(QDialog):
    """Five movements, then a choice you can feel, then Save.

    ``parent`` is whatever it opens over: the main window, or a modal
    Settings, which would otherwise block it.
    """

    saved = Signal()

    def __init__(self, window, rest_ms: int = 300, parent=None):
        super().__init__(parent or window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Calibrate SpaceMouse")
        self.setMinimumWidth(400)
        self.nav = window.spacemouse
        self.cfg = window.cfg
        self.rest_ms = rest_ms
        self.step = 0
        self.samples: dict[str, list] = {}
        self.frame = None
        self.mode = "camera"
        self.flips: set[str] = set()
        self._held: list = []
        self._live = [0] * 6
        self._moved_at = 0.0
        self._last_tick = time.monotonic()

        lay = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setStyleSheet("color: palette(mid);")
        lay.addWidget(self.title)
        self.headline = QLabel()
        self.headline.setStyleSheet("font-size: 18px; font-weight: bold;")
        lay.addWidget(self.headline)
        self.picture = _StepPicture(self)
        lay.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignHCenter)
        self.live = _LiveBox(self)
        lay.addWidget(self.live, 0, Qt.AlignmentFlag.AlignHCenter)
        self.instruction = QLabel()
        self.instruction.setWordWrap(True)
        lay.addWidget(self.instruction)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(10)
        lay.addWidget(self.progress)

        # the choice, on the last screen
        self.choice = QWidget()
        cl = QVBoxLayout(self.choice)
        cl.setContentsMargins(0, 0, 0, 0)
        self.camera_mode = QRadioButton(
            "The cap flies the camera: push right and you move right")
        self.model_mode = QRadioButton(
            "The cap holds the model: push right and the model moves right")
        group = QButtonGroup(self)
        for rb in (self.camera_mode, self.model_mode):
            group.addButton(rb)
            cl.addWidget(rb)
        self.camera_mode.setChecked(True)
        group.buttonToggled.connect(self._choice_changed)
        flips = QHBoxLayout()
        flips.addWidget(QLabel("Turn round:"))
        self.flip_boxes = {}
        for key, label in (("pan", "pan"), ("zoom", "zoom"), ("orbit", "orbit")):
            cb = QCheckBox(label)
            cb.toggled.connect(self._choice_changed)
            flips.addWidget(cb)
            self.flip_boxes[key] = cb
        flips.addStretch(1)
        recentre = QPushButton("Recentre")
        recentre.clicked.connect(self.live.recentre)
        flips.addWidget(recentre)
        cl.addLayout(flips)
        lay.addWidget(self.choice)

        self.message = QLabel()
        self.message.setWordWrap(True)
        lay.addWidget(self.message)

        self.raw_toggle = QCheckBox("Show raw axes")
        lay.addWidget(self.raw_toggle)
        self.raw = QWidget()
        grid = QGridLayout(self.raw)
        grid.setContentsMargins(0, 0, 0, 0)
        self._bars = []
        for i, name in enumerate(_AXES):
            bar = QProgressBar()
            bar.setRange(0, int(_FULL))
            bar.setTextVisible(False)
            bar.setMaximumHeight(10)
            value = QLabel("0")
            value.setFixedWidth(48)
            grid.addWidget(QLabel(name), i, 0)
            grid.addWidget(bar, i, 1)
            grid.addWidget(value, i, 2)
            self._bars.append((bar, value))
        self.raw.setVisible(False)
        self.raw_toggle.toggled.connect(self._show_raw)
        lay.addWidget(self.raw)
        if self.nav.source is None:
            lay.addWidget(QLabel(f"No SpaceMouse is connected: {self.nav.status()}"))

        row = QHBoxLayout()
        self.back_button = QPushButton("Back")
        self.back_button.clicked.connect(self._back)
        row.addWidget(self.back_button)
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(self._save)
        row.addWidget(self.save_button)
        lay.addLayout(row)

        self.nav.capture = self._on_motion
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._show_step()

    def _show_raw(self, on):
        self.raw.setVisible(on)
        self.adjustSize()

    # ------------------------------------------------------------ steps

    def _show_step(self):
        done = self.step >= len(CALIBRATION_STEPS)
        self.back_button.setEnabled(self.step > 0)
        self.progress.setValue(0)
        self.progress.setVisible(not done)
        self.picture.setVisible(not done)
        self.live.setVisible(False)
        self.choice.setVisible(False)
        self.message.setText("")
        if not done:
            gesture, headline, hint = CALIBRATION_STEPS[self.step]
            self.title.setText(f"Step {self.step + 1} of {len(CALIBRATION_STEPS)}")
            self.headline.setText(headline)
            self.picture.set_gesture(gesture)
            self.instruction.setText(f"{hint} Hold it for a second, then let go.")
            self.save_button.setEnabled(False)
            self.adjustSize()
            return
        self.frame, problems = solve_frame(self.samples)
        if problems:
            self.title.setText("Almost")
            self.headline.setText("Some steps need doing again")
            self.instruction.setText("Press Back to redo them:")
            self.message.setText("\n".join(self._in_words(p) for p in problems))
            self.save_button.setEnabled(False)
        else:
            self.title.setText("Done")
            self.headline.setText("Try it")
            self.instruction.setText(
                "Move the cap and watch the box. If it goes the wrong way, "
                "change the choice below, then Save. (Saving turns the "
                "Invert switches in Settings\u00a0>\u00a0Mouse off: this "
                "decides every direction.)")
            self.live.setVisible(True)
            self.live.recentre()
            self.choice.setVisible(True)
            self.save_button.setEnabled(True)
        self.adjustSize()

    @staticmethod
    def _in_words(problem: str) -> str:
        for gesture, headline, _hint in CALIBRATION_STEPS:
            problem = problem.replace(gesture, f"'{headline}'")
        return problem

    def _back(self):
        if self.step == 0:
            return
        self.step -= 1
        self.samples.pop(CALIBRATION_STEPS[self.step][0], None)
        self._held = []
        self.frame = None
        self._show_step()

    def _choice_changed(self, *_):
        self.mode = "model" if self.model_mode.isChecked() else "camera"
        self.flips = {k for k, cb in self.flip_boxes.items() if cb.isChecked()}
        self.live.recentre()

    def current_mapping(self):
        """The axis map the choice on screen would save, or None."""
        if self.frame is None:
            return None
        return mapping_for(self.frame, self.mode, self.flips)

    # ------------------------------------------------------------ motion

    def _on_motion(self, m):
        self._live = list(m)
        if max(abs(v) for v in m) >= _REST:
            self._moved_at = time.monotonic()
            if self.step < len(CALIBRATION_STEPS):
                self._held.append(list(m))
            elif self.frame is not None:
                act = {a: sign * m[axis] / _FULL
                       for a, (axis, sign) in self.current_mapping().items()}
                self.live.nudge(act)

    def _tick(self):
        now = time.monotonic()
        self.picture.advance(now - self._last_tick)
        self._last_tick = now
        resting = now - self._moved_at > self.rest_ms / 1000
        if resting:
            self._live = [0] * 6
        for (bar, label), v in zip(self._bars, self._live):
            bar.setValue(min(int(abs(v)), int(_FULL)))
            label.setText(f"{int(v):+d}")
        if self.step >= len(CALIBRATION_STEPS) or not self._held:
            return
        axes = GESTURE_AXES[CALIBRATION_STEPS[self.step][0]]
        most = max(sum(abs(s[i]) for s in self._held) for i in axes)
        self.progress.setValue(int(min(1.0, most / _ENOUGH) * 100))
        if not resting:
            return
        if most < _ENOUGH:
            other = [i for i in range(6) if i not in axes]
            if max(sum(abs(s[i]) for s in self._held) for i in other) >= _ENOUGH:
                # the other kind of movement: a tilt on a slide step, or
                # the other way round
                self.message.setText(
                    "That turned the cap. This one is a slide: move it "
                    "without tilting or twisting it." if axes == SLIDES else
                    "That slid the cap. This one is a tilt or a twist: "
                    "lean or turn it without sliding it.")
                self._held = []
                self.progress.setValue(0)
                return
            self.message.setText("Nearly: hold it there a little longer.")
            return
        if solve_gesture(self._held, axes) is None:
            self.message.setText(
                "That moved more than one way at once. Try again, "
                "moving only the one way.")
            self._held = []
            self.progress.setValue(0)
            return
        self.samples[CALIBRATION_STEPS[self.step][0]] = self._held
        self._held = []
        self.step += 1
        self._show_step()
        if self.step < len(CALIBRATION_STEPS):
            self.message.setText("Got it.")

    # ------------------------------------------------------------ finish

    def _save(self):
        mapping = self.current_mapping()
        if not mapping:
            return
        self.cfg.set("spacemouse", "axis_map",
                     {a: [axis, sign] for a, (axis, sign) in mapping.items()})
        for key in ("invert_pan", "invert_zoom", "invert_orbit"):
            self.cfg.set("spacemouse", key, False)
        self.saved.emit()
        self.accept()

    def done(self, result):
        self._timer.stop()
        if self.nav.capture == self._on_motion:
            self.nav.capture = None
        super().done(result)
