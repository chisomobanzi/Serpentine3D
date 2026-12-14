"""A .serp saved from the window carries a picture of the model (#257).

The container has had room for a thumbnail.png since version 2, but only
the typed `save` command put one there. File → Save, Save As and the save
offered on closing all go through the window's own save, which never asked
the viewport for a picture, so most files had none and a file manager had
nothing to show for them.

The viewport is never drawn here: an offscreen test that reaches GL can
crash the run, so the grab is stood in for with a plain image.
"""

import pytest
from PySide6.QtGui import QColor, QImage

from serpentine3d.core import geometry as g
from serpentine3d.fileio import native

PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def window():
    from serpentine3d.app import MainWindow
    w = MainWindow()
    w.scene.add(g.make_box((0, 0, 0), 1, 1, 1))
    yield w
    w.mark_saved()
    w.close()


@pytest.fixture
def grabs(window, monkeypatch):
    """Every time the viewport is asked for a picture of itself."""
    asked = []

    def grab():
        asked.append(True)
        img = QImage(64, 48, QImage.Format.Format_RGB32)
        img.fill(QColor(200, 60, 40))
        return img
    monkeypatch.setattr(window.viewport, "isVisible", lambda: True)
    monkeypatch.setattr(window.viewport, "grabFramebuffer", grab)
    return asked


def test_save_puts_a_picture_of_the_model_in_the_file(window, grabs,
                                                      tmp_path):
    path = str(tmp_path / "doc.serp")
    window.ctx.current_path = path
    window._file_save()
    thumb = native.read_thumbnail(path)
    assert thumb is not None, "File → Save left the thumbnail out"
    assert thumb.startswith(PNG)


def test_a_rhino_file_is_saved_without_grabbing_the_viewport(
        window, grabs, tmp_path):
    """Only a .serp keeps the picture, so only a .serp pays for reading
    the framebuffer back."""
    window.ctx.current_path = str(tmp_path / "doc.3dm")
    window._file_save()
    assert grabs == []


def test_exporting_to_serp_carries_a_picture_too(window, grabs, tmp_path,
                                                 monkeypatch):
    path = str(tmp_path / "out.serp")
    monkeypatch.setattr(window, "_pick_file", lambda **kw: path)
    window._file_export()
    thumb = native.read_thumbnail(path)
    assert thumb is not None and thumb.startswith(PNG)
