"""A .serp or .3dm saved from the window carries a picture of the model
(#257).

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
from serpentine3d.fileio import native, rhino_preview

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


def test_a_rhino_file_carries_the_picture_as_its_preview(window, grabs,
                                                        tmp_path):
    """A .3dm keeps one too, where Rhino keeps the preview it shows in
    its Open dialog."""
    path = tmp_path / "doc.3dm"
    window.ctx.current_path = str(path)
    window._file_save()
    assert grabs
    pic = rhino_preview.read(path.read_bytes())
    assert (pic.width, pic.height) == (256, 192)   # the grab, scaled


def test_a_file_with_no_place_for_a_picture_is_saved_without_one(
        window, grabs, tmp_path, monkeypatch):
    """Only a .serp and a .3dm keep the picture, so only they pay for
    reading the framebuffer back."""
    path = str(tmp_path / "out.obj")
    monkeypatch.setattr(window, "_pick_file", lambda **kw: path)
    window._file_export()
    assert grabs == []


def test_exporting_to_serp_carries_a_picture_too(window, grabs, tmp_path,
                                                 monkeypatch):
    path = str(tmp_path / "out.serp")
    monkeypatch.setattr(window, "_pick_file", lambda **kw: path)
    window._file_export()
    thumb = native.read_thumbnail(path)
    assert thumb is not None and thumb.startswith(PNG)
