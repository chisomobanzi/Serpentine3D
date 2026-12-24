"""A question with a few answers can be answered with a click.

Mirror's "Keep original? (Yes/No) <Yes>" could only be answered by typing
or by Enter, which a hand on the mouse has to leave it for. Rhino puts a
prompt's answers on its command line to click, so the answers show as
chips beside the prompt, the default marked, clicking one the same as
typing it (QA, 2026-09-30). A long list, every block or every layout, is
a list to type from rather than a row of buttons, so it gets none.

Mirror's question has since become its Copy option, so New's "Clear the
scene? (Yes/No) <No>" is the question asked here.
"""

from __future__ import annotations

import pytest

from serpentine3d.commands.base import OptionReq
from serpentine3d.core import geometry as g


@pytest.fixture
def window():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from serpentine3d.app import MainWindow
    w = MainWindow()
    w.resize(1200, 800)
    try:
        yield w
    finally:
        if w.processor.busy:
            w.processor.cancel()
        w.mark_saved()
        w.close()


def _at_clear_the_scene(w):
    line = w.scene.add(g.make_line((10, 0, 0), (20, 0, 0)), name="L")
    w.run_command("new")
    assert w.processor.busy
    return line


def _chips(w):
    return {c.text(): c for c in w.command_line._keyword_chips}


def test_the_answers_show_as_chips_with_the_default_marked(window):
    _at_clear_the_scene(window)

    chips = _chips(window)

    assert list(chips) == ["Yes", "No"]
    assert chips["No"].property("default") is True
    assert chips["Yes"].property("default") is not True


def test_clicking_an_answer_answers(window):
    _at_clear_the_scene(window)

    _chips(window)["Yes"].click()

    assert not window.processor.busy
    assert len(window.scene.objects) == 0


def test_clicking_the_default_answers_with_it(window):
    line = _at_clear_the_scene(window)

    _chips(window)["No"].click()

    assert not window.processor.busy
    assert window.scene.get(line.id) is not None


def test_the_chips_go_when_the_question_is_answered(window):
    _at_clear_the_scene(window)
    _chips(window)["No"].click()

    assert _chips(window) == {}


def test_a_long_list_of_answers_gets_no_chips(window):
    w = window
    w.processor.request = OptionReq(
        "Block to insert", options=[f"Block{i}" for i in range(12)],
        default="Block0")
    try:
        assert w.processor.keyword_chips() == []
    finally:
        w.processor.request = None
