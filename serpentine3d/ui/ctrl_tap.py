"""Telling a tap of Ctrl from Ctrl being used for something else."""

from __future__ import annotations

import sys
import time

from PySide6.QtCore import QEvent, QObject, Qt

# Longer than this and Ctrl was being held, whether or not anything came of it.
TAP_SECONDS = 0.35
# A second tap this soon after the first is a double tap, as in Rhino, where
# it clears every smart point.
DOUBLE_SECONDS = 0.4

_KEY_DOWN = (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride)
_INTERRUPTS = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
               QEvent.Type.Wheel, QEvent.Type.WindowDeactivate)
_WATCHED = frozenset((*_KEY_DOWN, *_INTERRUPTS, QEvent.Type.KeyRelease))

_OTHER_MODIFIERS = (Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier)

# held to change a pick without moving the mouse: Shift flips ortho, Alt
# frees the pick of snaps and guides
_PICK_MODIFIERS = (Qt.Key.Key_Shift, Qt.Key.Key_Alt)


def key_names() -> tuple[str, str]:
    """What to call Ctrl and Alt in text a user reads.

    On macOS Qt's Ctrl is the ⌘ key and its Alt is ⌥; told to tap Ctrl,
    a Mac user would tap Control, which Qt calls Meta.
    """
    return ("⌘", "⌥") if sys.platform == "darwin" else ("Ctrl", "Alt")


class CtrlTap(QObject):
    """Calls `on_tap(double)` when Ctrl goes down and up with nothing between.

    Installed on the application, not a widget. While a command runs the
    keyboard usually belongs to the command line, so a viewport would never
    hear the key. Nothing is consumed: Ctrl+Z and Ctrl+click carry on as
    they always did, and all this does is notice that they were not a tap.
    The window installs it only while a point is wanted and takes it off
    again after, so the rest of the time no event pays for it.

    ShortcutOverride counts as a key going down because a key that fires a
    shortcut never arrives as a KeyPress, and Ctrl+S would read as a tap.

    `on_modifier`, if given, hears Shift or Alt going down or up, which
    change where a pick lands without the mouse moving.

    By felixhudson, from #156.
    """

    def __init__(self, on_tap, parent=None, on_modifier=None):
        super().__init__(parent)
        self._on_tap = on_tap
        self._on_modifier = on_modifier
        self._pressed_at = None
        self._last_tap = None

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind not in _WATCHED:
            return False
        if kind in _INTERRUPTS:
            self._pressed_at = None
            self._last_tap = None
        elif ev.isAutoRepeat():              # Windows repeats a held Ctrl
            pass
        elif ev.key() != Qt.Key.Key_Control:
            if kind != QEvent.Type.KeyRelease:
                self._pressed_at = None
                self._last_tap = None
            if (self._on_modifier is not None and kind != QEvent.Type
                    .ShortcutOverride and ev.key() in _PICK_MODIFIERS):
                self._on_modifier()
        elif kind != QEvent.Type.KeyRelease:
            self._pressed_at = (None if ev.modifiers() & _OTHER_MODIFIERS
                                else time.monotonic())
        elif self._pressed_at is not None:
            now = time.monotonic()
            held = now - self._pressed_at
            self._pressed_at = None
            if held < TAP_SECONDS:
                double = (self._last_tap is not None
                          and now - self._last_tap < DOUBLE_SECONDS)
                self._last_tap = None if double else now
                self._on_tap(double)
        return False
