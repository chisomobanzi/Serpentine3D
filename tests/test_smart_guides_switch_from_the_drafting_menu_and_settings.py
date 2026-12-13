"""Where smart guides are switched: the Drafting menu, a typed command, and
Settings › Object Snaps. The bar's Guides button has a file of its own.
"""

import json

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from serpentine3d.core.scene import Scene
from serpentine3d.core.selection import SelectionManager
from serpentine3d.utils.config import Config


@pytest.fixture
def window(tmp_path, monkeypatch):
    from serpentine3d import app as app_module
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({}), encoding="utf-8")
    monkeypatch.setenv("SERP3D_CONFIG", str(path))
    win = app_module.MainWindow()
    win.set_view_layout("single")
    yield win
    win.processor.cancel()
    win.mark_saved()
    win.close()
    QApplication.processEvents()


def test_smart_guides_are_on_for_a_new_install(window):
    assert window.viewport.snaps.guides.enabled
    assert window.viewport.snaps.guides.rest
    assert window.viewport.snaps.guides.angle_step == 0


def test_the_command_turns_them_off_and_on_and_is_remembered(window):
    sg = window.viewport.snaps.guides
    window.run_command("smarttrack")
    assert not sg.enabled
    assert window.cfg.get("smart_guides", "enabled") is False
    window.run_command("smarttrack")
    assert sg.enabled
    assert window.cfg.get("smart_guides", "enabled") is True


def test_guides_is_another_name_for_it(window):
    from serpentine3d.commands import resolve
    assert resolve("guides").name == "smarttrack"


def test_turning_them_off_mid_pick_keeps_the_pick_and_drops_the_points(window):
    sg = window.viewport.snaps.guides
    window.run_command("polyline")
    sg.track((1.0, 2.0, 0.0))
    window.run_command("smarttrack")
    assert window.processor.busy, "the pick under way was cancelled"
    assert window.processor.active.name == "polyline"
    assert sg.tracked == []


def test_the_drafting_menu_has_the_switch(window):
    draft = [a for a in window.menuBar().actions()
             if a.text().replace("&", "") == "Drafting"][0].menu()
    names = [a.text() for a in draft.actions()]
    assert "Toggle Smart Guides" in names


class _Window(QWidget):
    """Just enough window for the dialog to build its pages against."""

    def __init__(self, cfg):
        super().__init__()
        from serpentine3d.ui import viewport as vp_mod
        self.cfg = cfg
        scene = Scene()
        self.viewport = vp_mod.Viewport(scene, SelectionManager(scene),
                                        config=cfg)
        self.osnap_bar = type("_Bar", (), {"refresh": lambda self: None})()

    def apply_user_shortcuts(self):
        pass

    def apply_user_aliases(self):
        pass


@pytest.fixture
def dialog(tmp_path):
    QApplication.instance() or QApplication([])
    from serpentine3d.ui.settings_dialog import SettingsDialog
    cfg = Config(path=str(tmp_path / "settings.json"))
    win = _Window(cfg)
    return SettingsDialog(win), win, cfg


def test_settings_carry_every_smart_guide_option(dialog):
    d, win, cfg = dialog
    sg = win.viewport.snaps.guides
    d.sg_boxes["rest"].setChecked(False)
    assert sg.rest is False and cfg.get("smart_guides", "rest") is False
    d.sg_boxes["parallels"].setChecked(False)
    assert sg.parallels is False
    d.sg_rest_ms.setValue(600)
    assert sg.rest_ms == 600 and cfg.get("smart_guides", "rest_ms") == 600
    d.sg_angle.setCurrentIndex(d.sg_angle.findData(15))
    assert sg.angle_step == 15
    d.sg_points.setValue(3)
    assert sg.max_points == 3
    d.sg_master.setChecked(False)
    assert not sg.enabled
    assert all(not box.isEnabled() for box in d.sg_boxes.values())


def test_a_saved_setting_comes_back_next_launch(tmp_path):
    from serpentine3d.core.guides import SmartGuides
    cfg = Config(path=str(tmp_path / "settings.json"))
    cfg.set("smart_guides", "rest_ms", 700)
    cfg.set("smart_guides", "angle_step", 45)
    sg = SmartGuides(cfg)
    assert sg.rest_ms == 700 and sg.angle_step == 45 and sg.enabled


# -- a command's own guide takes stops too ---------------------------------

def test_a_commands_guide_line_stops_level_with_a_tracked_point(monkeypatch):
    """Move's tangent line, while a blend's point is moved, now stops level
    with a tracked point like any held line."""
    monkeypatch.setattr(QApplication, "queryKeyboardModifiers",
                        staticmethod(lambda: Qt.KeyboardModifier.NoModifier))
    QApplication.instance() or QApplication([])
    from serpentine3d.ui.viewport import Viewport
    scene = Scene()
    vp = Viewport(scene, SelectionManager(scene))
    vp.resize(800, 600)
    vp.camera.set_standard_view("top")
    vp.camera.distance = 100.0
    vp.camera.target = np.zeros(3)
    vp.set_point_mode(True)
    d = np.array([0.6, 0.8, 0.0])
    vp.point_guides = [((0.0, 0.0, 0.0), tuple(d))]
    vp.snaps.guides.track((40.0, 16.0, 0.0), "end")
    stop = d * 20.0                     # level with y = 16
    scr = vp.camera.project(stop[None], vp.width(), vp.height())[0]
    pt = vp.world_point_at(float(scr[0]) + 2, float(scr[1]) + 2)
    assert pt == pytest.approx(tuple(stop))
    assert vp.pick_name() == "Level with End"
