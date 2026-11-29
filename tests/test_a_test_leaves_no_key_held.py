"""A key a test holds down is let go of when the test ends.

Qt remembers the modifier keys of the last input it was given, and goes on
reporting them as held. A test that clicked with Ctrl+Shift left Shift down
for every test after it in the same process, and ortho, which Shift turns
off for as long as it is held, then lay nowhere near where the tests that
asked for it said: three of them failed, but only when run after that one.
conftest lets go of any key a test leaves held.

The second test checks on the first, so it only means something when both
run in the same process; under xdist they may not, and it skips.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

_HELD = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
_clicked: list[bool] = []


def test_a_test_clicks_with_ctrl_and_shift_held():
    pane = QWidget()
    pane.resize(100, 100)
    pane.show()
    QTest.mouseClick(pane, Qt.MouseButton.LeftButton, _HELD, QPoint(5, 5))
    assert QApplication.queryKeyboardModifiers() == _HELD
    _clicked.append(True)
    pane.close()


def test_by_the_next_test_no_key_is_held():
    if not _clicked:
        pytest.skip("the click was in another worker")
    assert (QApplication.queryKeyboardModifiers()
            == Qt.KeyboardModifier.NoModifier)
