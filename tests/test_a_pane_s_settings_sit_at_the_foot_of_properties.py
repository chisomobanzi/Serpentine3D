"""A pane's settings sit at the foot of Properties, in a View card.

How a pane draws, where it looks from, its lens and its stereo were spread
over a title menu, a Display settings window and commands, and the lens
and stereo had no control at all. The card puts them in one place, for the
pane you last clicked, at the foot of Properties. Open or folded to one
line is yours to say and stays as you left it, whether or not anything is
selected: it opened by itself on letting go of a selection, undoing the
fold you had just made. Each pane's title also says what it is set to, so
four panes can be read at a glance.

The card sets the pane directly rather than through a command, so changing
the display mode in the middle of drawing a curve doesn't end the curve.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QDockWidget

from serpentine3d.core import geometry as g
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


def _card(win):
    return win.properties.view_card


def _select_something(win):
    obj = win.scene.add(g.make_circle((0.0, 0.0, 0.0), 2.0), name="Ring")
    win.selection.set([obj.id])
    QApplication.processEvents()
    return obj


def _top(win):
    return next(vp for vp in win.aux_viewports if vp._view_name == "top")


# -- where it lives and when it opens --

def test_the_card_is_part_of_properties_not_a_dock_of_its_own(win):
    card = _card(win)
    assert win.properties.isAncestorOf(card)
    assert not any(d.windowTitle() in ("View", "Display")
                   for d in win.findChildren(QDockWidget)
                   if win.dockWidgetArea(d) != 0)


def test_it_starts_open(win):
    assert _card(win).is_open()
    _select_something(win)
    assert _card(win).is_open()


def test_folded_it_stays_folded_when_the_selection_changes(win):
    card = _card(win)
    _select_something(win)
    card.toggle()
    win.selection.clear()
    QApplication.processEvents()
    assert not card.is_open()
    _select_something(win)
    assert not card.is_open()


def test_opened_it_stays_open_when_the_selection_changes(win):
    card = _card(win)
    card.toggle()
    card.toggle()
    _select_something(win)
    win.selection.clear()
    QApplication.processEvents()
    assert card.is_open()


def test_the_pane_menu_no_longer_opens_a_display_window(win):
    menu = win._viewport_menu(win.viewport)
    texts = [a.text().replace("&", "") for a in menu.actions()]
    assert not any(t.startswith("Display settings") for t in texts)


def test_the_folded_line_says_what_the_pane_is_set_to(win):
    _select_something(win)
    win.viewport.set_display_mode("wireframe")
    text = _card(win).summary_text()
    assert "Perspective" in text and "Wireframe" in text


def test_the_greyed_out_fields_make_room_while_nothing_is_selected(win):
    props = win.properties
    assert not props.name_edit.isVisibleTo(props)
    _select_something(win)
    assert props.name_edit.isVisibleTo(props)


# -- the few you change, and More for the rest --

def test_the_shaders_and_the_key_settings_show_without_more(win):
    card = _card(win)
    for w in (*[card.mode_buttons[m] for m in ("shaded", "wireframe")],
              card.view_combo):
        assert w.isVisibleTo(card), w


def test_the_lens_waits_behind_more(win):
    # Only Perspective has one, and its title already says it.
    card = _card(win)
    assert not card.lens_box.isVisibleTo(card)
    card.toggle_more()
    assert card.lens_box.isVisibleTo(card)


def test_stereo_is_one_of_the_rarer_settings(win):
    card = _card(win)
    assert not card.stereo_box.isVisibleTo(card)
    card.toggle_more()
    assert card.stereo_box.isVisibleTo(card)


# -- where the camera is and what it looks at --

def test_more_says_where_the_camera_is_and_what_it_looks_at(win):
    card = _card(win)
    card.toggle_more()
    cam = win.viewport.camera
    assert card.eye() == pytest.approx(list(cam.position), abs=0.01)
    assert card.target() == pytest.approx(list(cam.target), abs=0.01)
    assert all(b.isVisibleTo(card) for b in (*card.eye_boxes,
                                             *card.target_boxes))


def test_the_position_follows_the_camera_as_it_moves(win):
    card = _card(win)
    vp = win.viewport
    vp.camera.azimuth += 0.4
    vp.camera.distance *= 2
    vp.note_view_change()
    assert card.eye() == pytest.approx(list(vp.camera.position), abs=0.01)


def test_typing_where_the_camera_is_moves_it(win):
    card = _card(win)
    card.place_camera((30.0, -40.0, 20.0), (0.0, 0.0, 0.0))
    cam = win.viewport.camera
    assert list(cam.position) == pytest.approx([30.0, -40.0, 20.0], abs=1e-6)
    assert list(cam.target) == pytest.approx([0.0, 0.0, 0.0], abs=1e-6)
    assert card.echo_text() == "camera place 30,-40,20 0,0,0"


def test_the_camera_place_it_echoes_works_typed(win):
    win.processor.run("camera place 30,-40,20 0,0,0")
    assert not win.processor.busy
    pos = win.viewport.camera.position
    assert list(pos) == pytest.approx([30.0, -40.0, 20.0], abs=1e-6)


def test_a_camera_on_its_target_is_refused(win):
    card = _card(win)
    before = win.viewport.camera.state()
    card.place_camera((1.0, 2.0, 3.0), (1.0, 2.0, 3.0))
    assert win.viewport.camera.state() == before


# -- which corner an isometric view looks from --

def test_the_corner_row_is_there_only_for_isometric(win):
    card = _card(win)
    assert not card.corner_combo.isVisibleTo(card)
    card.look_from("isometric")
    win.viewport.land_flight()
    assert card.corner_combo.isVisibleTo(card)


@pytest.mark.parametrize("corner, azimuth_deg", [
    ("front right", -45), ("front left", -135),
    ("back left", 135), ("back right", 45)])
def test_an_isometric_view_can_look_from_any_corner(win, corner, azimuth_deg):
    import math
    card = _card(win)
    vp = win.viewport
    card.look_from("isometric")
    vp.land_flight()
    card.set_iso_corner(corner)
    vp.land_flight()
    assert math.degrees(vp.camera.azimuth) == pytest.approx(azimuth_deg)
    assert math.degrees(vp.camera.elevation) == pytest.approx(35.264, abs=1e-3)
    assert vp.camera.projection == "parallel"
    assert vp._view_name == "isometric"


@pytest.mark.parametrize("typed, azimuth_deg", [
    ("isometric backleft", 135), ("iso frontleft", -135),
    ("iso BackRight", 45), ("iso fr", -45)])
def test_a_corner_can_be_typed_after_isometric(win, typed, azimuth_deg):
    import math
    vp = win.viewport
    win.processor.run(typed)
    assert not win.processor.busy
    vp.land_flight()
    assert vp._view_name == "isometric"
    assert math.degrees(vp.camera.azimuth) == pytest.approx(azimuth_deg)


def test_a_corner_it_does_not_know_still_turns_and_says_why(win):
    said = []
    win.processor.ctx.add_echo_listener(said.append)
    win.processor.run("iso sideways")
    win.viewport.land_flight()
    assert win.viewport._view_name == "isometric"
    assert any("sideways" in line for line in said)


def test_isometric_on_its_own_turns_without_asking(win):
    win.processor.run("iso")
    assert not win.processor.busy
    win.viewport.land_flight()
    assert win.viewport._view_name == "isometric"


def test_the_card_says_the_typed_corner(win):
    card = _card(win)
    card.look_from("isometric")
    win.viewport.land_flight()
    card.set_iso_corner("back left")
    assert card.echo_text() == "isometric backleft"


def test_the_pane_keeps_its_corner_when_it_turns_back(win):
    import math
    vp = win.viewport
    card = _card(win)
    card.look_from("isometric")
    vp.land_flight()
    card.set_iso_corner("back left")
    vp.land_flight()
    win.processor.run("top")
    vp.land_flight()
    win.processor.run("isometric")
    vp.land_flight()
    assert math.degrees(vp.camera.azimuth) == pytest.approx(135)


def test_the_nitty_gritty_waits_behind_more(win):
    card = _card(win)
    rare = (card.analysis_buttons["zebra"], card.iso_buttons[None],
            card.edges_box, card.plane_combo, card.grid_box,
            card.sensor_combo, card.frame_buttons["2.39"],
            card.echo_label)
    assert not any(w.isVisibleTo(card) for w in rare)
    card.toggle_more()
    assert all(w.isVisibleTo(card) for w in rare)


def test_more_stays_open_across_panes_and_selections(win):
    card = _card(win)
    card.toggle_more()
    win._set_active_viewport(_top(win))
    _select_something(win)
    win.selection.clear()
    QApplication.processEvents()
    assert card.more_is_open()


def test_stereo_s_separation_shows_once_stereo_is_on(win):
    card = _card(win)
    card.toggle_more()
    assert not card.sep_box.isVisibleTo(card)
    card.set_stereo(True)
    assert card.sep_box.isVisibleTo(card)


# -- at the foot, as tall as it needs, the line above it dragged --

@pytest.fixture
def shown(win):
    """The panel on its own at a size, laid out the way a screen shows it."""
    props = win.properties
    props.setParent(None)
    props.resize(300, 900)
    props.show()
    QApplication.processEvents()
    yield props
    props.hide()
    props.deleteLater()
    QApplication.processEvents()


def _settle():
    for _ in range(3):
        QApplication.processEvents()


def test_the_card_sits_at_the_foot_as_tall_as_it_needs(shown):
    card = shown.view_card
    assert card.geometry().bottom() == shown.height() - 1
    assert abs(card.height() - card.natural_height()) <= 2
    # the spare room is the page's, under "No selection"
    assert shown.pages.height() > card.height()


def _line_at(props):
    """Where the line above the card is, as moveSplitter counts it."""
    return props.view_card.y() - props.split.handleWidth()


def test_the_line_above_the_card_can_be_dragged(shown):
    card = shown.view_card
    before = card.height()
    shown.split.moveSplitter(_line_at(shown) - 150, 1)
    _settle()
    assert card.height() == pytest.approx(before + 150, abs=2)
    assert card.geometry().bottom() == shown.height() - 1


def test_a_dragged_line_stays_where_it_was_left(shown):
    card = shown.view_card
    shown.split.moveSplitter(_line_at(shown) - 120, 1)
    _settle()
    dragged = card.height()
    shown.resize(300, 800)
    _settle()
    assert card.height() == dragged


def test_more_grows_the_card_upwards(shown):
    card = shown.view_card
    before = card.height()
    card.toggle_more()
    _settle()
    assert card.height() > before + 100
    assert card.geometry().bottom() == shown.height() - 1


def test_folded_it_is_one_line_at_the_foot(shown, win):
    _select_something(win)
    shown.view_card.toggle()
    _settle()
    card = shown.view_card
    assert card.height() <= card.head.height() + 2
    assert card.geometry().bottom() == shown.height() - 1


# -- it sets the pane you last clicked --

def test_it_follows_the_pane_you_last_clicked(win):
    top = _top(win)
    win._set_active_viewport(top)
    assert _card(win).viewport() is top
    assert "Top" in _card(win).summary_text()


def test_a_display_mode_picked_on_it_changes_that_pane_only(win):
    top = _top(win)
    win._set_active_viewport(top)
    _card(win).pick_mode("ghosted")
    assert top.display_mode == "ghosted"
    assert win.viewport.display_mode != "ghosted"


def test_an_analysis_mode_picked_again_goes_back_to_shaded(win):
    card = _card(win)
    card.pick_mode("zebra")
    assert win.viewport.display_mode == "zebra"
    card.pick_mode("zebra")
    assert win.viewport.display_mode == "shaded"


def test_isocurves_can_follow_the_mode_again(win):
    card = _card(win)
    card.set_isocurves(False)
    assert not win.viewport.shows_isocurves()
    card.set_isocurves(None)
    assert win.viewport._iso_override is None


def test_it_turns_the_pane_to_a_view_and_sets_its_drawing_plane(win):
    card = _card(win)
    card.look_from("front")
    win.viewport.land_flight()
    assert win.viewport._view_name == "front"
    card.set_drawing_plane("right")
    assert win.viewport.cplane.name == "World Right"


def test_it_shows_and_hides_the_grid(win):
    _card(win).set_grid(False)
    assert not win.viewport.grid_visible


def test_a_lens_set_on_it_is_that_pane_s_and_is_kept(win, tmp_path):
    _card(win).set_lens(50)
    assert win.viewport.camera.focal_length == pytest.approx(50.0)
    saved = Config(str(tmp_path / "s.json"))
    assert saved.get("display", "camera_lens") == pytest.approx(50.0)


def test_a_sensor_picked_on_it_keeps_the_lens(win):
    card = _card(win)
    card.set_lens(35)
    card.set_sensor("FullFrame")
    assert win.viewport.camera.sensor_name == "FullFrame"
    assert win.viewport.camera.focal_length == pytest.approx(35.0)


def test_a_parallel_view_shows_no_lens_rows(win):
    card = _card(win)
    card.toggle_more()
    lens_rows = (card.lens_box, card.preset_buttons[50], card.sensor_combo)
    assert all(w.isVisibleTo(card) for w in lens_rows)
    card.look_from("top")
    win.viewport.land_flight()
    assert not any(w.isVisibleTo(card) for w in lens_rows)
    assert card.frame_buttons["2.39"].isVisibleTo(card)


def test_it_sets_the_frame_guide(win):
    _card(win).set_frame("2.39")
    assert win.viewport.frame_aspect == pytest.approx(2.39)
    _card(win).set_frame("Off")
    assert win.viewport.frame_aspect is None


def test_stereo_set_on_it_is_that_pane_s(win, tmp_path):
    card = _card(win)
    card.set_stereo(True)
    assert win.viewport.stereo
    assert not any(vp.stereo for vp in win.aux_viewports)
    card.set_separation(5)
    card.set_colours("grey")
    assert win.viewport.stereo_settings() == (pytest.approx(5.0), "grey")
    saved = Config(str(tmp_path / "s.json"))
    assert saved.get("display", "stereo_separation") == pytest.approx(5.0)


def test_it_says_what_the_same_change_is_as_a_command(win):
    card = _card(win)
    card.set_lens(50)
    assert card.echo_text() == "camera lens 50"
    card.pick_mode("wireframe")
    assert card.echo_text() == "wireframe"


def test_changing_the_mode_mid_command_does_not_end_the_command(win):
    win.processor.run("polyline")
    assert win.processor.busy
    _card(win).pick_mode("wireframe")
    _card(win).set_lens(85)
    assert win.processor.busy
    win.processor.cancel()


# -- what was typed shows on it --

def test_a_typed_lens_shows_on_the_card(win):
    win.processor.run("camera lens 85")
    assert _card(win).lens_box.value() == pytest.approx(85.0)


def test_typed_stereo_shows_on_the_card(win):
    win.processor.run("stereo toggle")
    assert _card(win).stereo_box.isChecked()


def test_a_typed_display_mode_shows_on_the_card(win):
    win.processor.run("ghosted")
    assert _card(win).checked_mode() == "ghosted"


# -- each pane's title says what it is set to --

def test_a_perspective_title_gives_its_lens(win):
    win.processor.run("camera lens 50")
    assert "50 mm" in win._viewport_title(win.viewport)


def test_a_parallel_view_s_title_has_no_lens(win):
    assert "mm" not in win._viewport_title(_top(win))


def test_the_title_says_when_a_pane_is_in_stereo(win):
    assert "Stereo" not in win._viewport_title(win.viewport)
    win.processor.run("stereo toggle")
    assert "Stereo" in win._viewport_title(win.viewport)


def test_the_title_bar_follows_a_lens_set_on_the_card(win):
    _card(win).set_lens(85)
    bar = win.viewport.parentWidget().titleBarWidget()
    assert "85 mm" in bar.button.text()
