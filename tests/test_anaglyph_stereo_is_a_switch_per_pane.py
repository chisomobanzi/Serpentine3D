"""Turning anaglyph stereo on and setting it up (GitHub #132).

Stereo belongs to a pane, like its display mode: one pane in red and cyan
beside three ordinary ones is how you check the glasses against the model.
How far apart the eyes stand and how the colours are shared are the same
for every pane and kept between sessions. The lens, the other half of the
request, is the Camera command's already.
"""

from __future__ import annotations

import pytest

from serpentine3d.ui import stereo
from serpentine3d.utils.config import Config


@pytest.fixture
def win(monkeypatch, tmp_path):
    monkeypatch.setenv("SERP3D_CONFIG", str(tmp_path / "s.json"))
    monkeypatch.setenv("SERP3D_NO_RECOVER", "1")
    from serpentine3d.app import MainWindow
    w = MainWindow()
    yield w
    w.mark_saved()
    w.close()


def _said(win):
    lines = []
    win.processor.ctx.add_echo_listener(lines.append)
    return lines


def _menu_action(menu, text):
    for act in menu.actions():
        if act.text().replace("&", "") == text:
            return act
    return None


def test_the_command_turns_it_on_and_off_in_this_pane(win):
    said = _said(win)
    assert not win.viewport.stereo
    win.processor.run("stereo")
    win.processor.provide_text("")          # Enter: the default, Toggle
    assert win.viewport.stereo
    assert not any(vp.stereo for vp in win.aux_viewports)
    assert any("on" in line.lower() for line in said)
    win.processor.run("stereo toggle")
    assert not win.viewport.stereo
    assert not win.processor.busy


def test_anaglyph_is_another_name_for_it(win):
    win.processor.run("anaglyph toggle")
    assert win.viewport.stereo


def test_separation_is_kept_between_sessions(win, tmp_path):
    win.processor.run("stereo separation 5")
    assert win.viewport.stereo_settings()[0] == pytest.approx(5.0)
    again = Config(str(tmp_path / "s.json"))
    assert again.get("display", "stereo_separation") == pytest.approx(5.0)


def test_setting_the_separation_turns_stereo_on(win):
    # Nobody sets the eyes up to look at them in mono.
    win.processor.run("stereo separation 4")
    assert win.viewport.stereo


def test_separation_stays_in_a_range_eyes_can_fuse(win):
    win.processor.run("stereo separation 0")
    assert win.viewport.stereo_settings()[0] > 0
    win.processor.run("stereo separation 500")
    assert win.viewport.stereo_settings()[0] <= 20


def test_the_colours_are_kept_between_sessions(win, tmp_path):
    win.processor.run("stereo colours grey")
    assert win.viewport.stereo_settings()[1] == "grey"
    again = Config(str(tmp_path / "s.json"))
    assert again.get("display", "stereo_colours") == "grey"


def test_it_offers_every_colour_mix(win):
    win.processor.run("stereo colours")
    offered = [o.lower().replace(" ", "")
               for o in win.processor.request.options]
    for mode in stereo.MODES:
        assert stereo.LABELS[mode].lower().replace(" ", "") in offered
    win.processor.provide_text("")
    assert win.viewport.stereo_settings()[1] == stereo.DEFAULT_MODE


def test_a_setting_it_does_not_know_falls_back(win):
    win.viewport.config.set("display", "stereo_colours", "plaid")
    assert win.viewport.stereo_settings()[1] == stereo.DEFAULT_MODE


@pytest.mark.parametrize("typed, expected", [
    ("abc", stereo.DEFAULT_SEPARATION), (None, stereo.DEFAULT_SEPARATION),
    ("nan", stereo.DEFAULT_SEPARATION), (1000, 20.0), (-3, 0.1), ("4", 4.0)])
def test_a_hand_edited_separation_cannot_stop_the_pane(win, typed, expected):
    # Read every frame: a value that raised would leave the pane blank.
    win.viewport.config.set("display", "stereo_separation", typed)
    assert win.viewport.stereo_settings()[0] == pytest.approx(expected)


def test_technical_view_says_it_stays_flat(win):
    # Technical's hidden-line picture is worked out for one camera; it is
    # drawn as it was, and the command says so rather than seem to fail.
    win.viewport.set_display_mode("technical")
    said = _said(win)
    win.processor.run("stereo toggle")
    assert win.viewport.stereo
    assert any("technical" in line.lower() for line in said)


def test_the_pane_menu_switches_its_own_pane(win):
    aux = win.aux_viewports[0]
    win._set_active_viewport(win.viewport)
    menu = win._viewport_menu(aux)
    act = _menu_action(menu, "Anaglyph Stereo")
    assert act is not None
    assert not act.isChecked()
    act.trigger()
    assert aux.stereo and not win.viewport.stereo
    assert _menu_action(win._viewport_menu(aux), "Anaglyph Stereo").isChecked()


def test_the_view_menu_has_it(win):
    view_menu = None
    for act in win.menuBar().actions():
        if act.text().replace("&", "") == "View":
            view_menu = act.menu()
    labels = [a.text().replace("&", "") for a in view_menu.actions()]
    assert "Anaglyph Stereo" in labels
