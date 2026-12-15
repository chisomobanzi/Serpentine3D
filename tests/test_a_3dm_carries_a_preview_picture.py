"""A .3dm saved here carries a preview picture, as Rhino's own do (#257).

Rhino shows it in its Open dialog, and Windows Explorer and Finder show
it as the file's thumbnail wherever Rhino is installed. rhino3dm has no
way to set it, so serpentine3d.fileio.rhino_preview writes the chunk
itself into the file rhino3dm wrote. The test that the chunk is exactly
what openNURBS writes is the one the Sub-D archive is held to: three
files Rhino saved are stripped of their preview and given it back from
its own pixels, and must come out byte for byte as Rhino wrote them.
"""

import struct
import zlib
from pathlib import Path

import pytest
import rhino3dm as r3

from serpentine3d import fileio
from serpentine3d.core import geometry as g
from serpentine3d.core.scene import Scene
from serpentine3d.fileio import rhino_preview

DATA = Path(__file__).resolve().parent / "data"
RHINO_SAVED = ["rhino_layout_page.3dm",     # Rhino 7, 200 x 133
               "rhino_v5_layout_page.3dm",  # Rhino 5
               "rhino_hatches.3dm"]         # Rhino 7, 1024 x 642

PROPERTIES, PREVIEW, END_OF_FILE = 0x10000014, 0x20008025, 0x00007FFF


def _chunks(data: bytes, pos: int, end: int):
    while pos < end:
        tc, value = struct.unpack_from("<Iq", data, pos)
        nxt = pos + 12 + (0 if tc & 0x80000000 else value)
        yield pos, tc, nxt
        pos = nxt


def _strip(data: bytes) -> bytes:
    """The file as Rhino would have written it with no preview: the chunk
    cut out of the properties table, and the table's length and the
    file's (kept in its last eight bytes) told so."""
    table = next(c for c in _chunks(data, 32, len(data)) if c[1] == PROPERTIES)
    pos, _, end = table
    body = b"".join(data[p:n] for p, tc, n in _chunks(data, pos + 12, end)
                    if tc != PREVIEW)
    out = data[:pos] + struct.pack("<Iq", PROPERTIES, len(body)) + body \
        + data[end:-8]
    return out + struct.pack("<q", len(out) + 8)


def _consistent(data: bytes):
    *_, last = _chunks(data, 32, len(data))
    pos, tc, nxt = last
    assert tc == END_OF_FILE and nxt == len(data)
    assert struct.unpack_from("<q", data, pos + 12)[0] == len(data)


def _png(width=64, height=48) -> bytes:
    """Red in the top left quarter, blue elsewhere: enough to tell a picture
    upside down or with its red and blue swapped."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter
    img = QImage(width, height, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 0, 255))
    p = QPainter(img)
    p.fillRect(0, 0, width // 2, height // 2, QColor(255, 0, 0))
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _pixel(preview, x: int, y: int) -> tuple:
    """(r, g, b) at x, y counted from the top left, from a bottom-up DIB."""
    stride = (preview.width * 3 + 3) // 4 * 4
    row = preview.height - 1 - y
    b, g_, r = preview.bits[row * stride + x * 3:row * stride + x * 3 + 3]
    return r, g_, b


@pytest.mark.parametrize("name", RHINO_SAVED)
def test_the_preview_is_written_as_rhino_writes_it(name):
    original = (DATA / name).read_bytes()
    stripped = _strip(original)
    _consistent(stripped)
    assert rhino_preview.read(stripped) is None
    pic = rhino_preview.read(original)
    assert pic.bit_count == 24
    made = rhino_preview.splice(stripped,
                                rhino_preview.chunk(pic.width, pic.height,
                                                    pic.bits))
    _consistent(made)
    again = rhino_preview.read(made)
    assert (again.width, again.height, again.bits) == \
        (pic.width, pic.height, pic.bits)
    # The deflate stream is zlib's at its best compression, as openNURBS
    # asks for. A Python whose zlib compresses differently (zlib-ng) makes
    # an equally valid stream with other bytes, and only that may differ.
    co = zlib.compressobj(9)
    if co.compress(pic.bits) + co.flush() not in original:
        pytest.skip("this zlib deflates differently from Rhino's")
    assert made == original


def test_an_exported_3dm_carries_the_picture_the_right_way_up(tmp_path):
    scene = Scene()
    scene.add(g.make_box((0, 0, 0), 10, 10, 10), name="Box")
    path = str(tmp_path / "box.3dm")
    note = fileio.export_file(scene, path, thumbnail=_png())
    assert not note
    data = Path(path).read_bytes()
    _consistent(data)
    pic = rhino_preview.read(data)
    assert (pic.width, pic.height, pic.bit_count) == (64, 48, 24)
    assert _pixel(pic, 2, 2) == (255, 0, 0)
    assert _pixel(pic, 60, 44) == (0, 0, 255)
    model = r3.File3dm.Read(path)
    assert len(model.Objects) == 1


@pytest.mark.parametrize("version", [5, 6, 7, 8])
def test_every_rhino_version_takes_the_picture(tmp_path, version):
    scene = Scene()
    scene.add(g.make_box((0, 0, 0), 10, 10, 10), name="Box")
    path = str(tmp_path / f"v{version}.3dm")
    fileio.export_file(scene, path, thumbnail=_png(), rhino_version=version)
    assert rhino_preview.read(Path(path).read_bytes()) is not None
    assert r3.File3dm.ReadArchiveVersion(path) == version * 10
    assert len(r3.File3dm.Read(path).Objects) == 1


def test_without_a_picture_the_file_is_as_rhino3dm_wrote_it(tmp_path):
    scene = Scene()
    scene.add(g.make_box((0, 0, 0), 10, 10, 10), name="Box")
    path = str(tmp_path / "box.3dm")
    fileio.export_file(scene, path)
    assert rhino_preview.read(Path(path).read_bytes()) is None


def test_a_file_laid_out_unexpectedly_is_left_alone(tmp_path):
    """A preview is never worth a .3dm: anything not laid out as expected
    is refused before a byte is written."""
    good = (DATA / "blocks.3dm").read_bytes()
    path = tmp_path / "cut.3dm"
    path.write_bytes(good[:-5])
    with pytest.raises(ValueError):
        rhino_preview.add(str(path), _png())
    assert path.read_bytes() == good[:-5]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cut.3dm"]


def test_a_preview_that_fails_still_saves_the_model(tmp_path, monkeypatch):
    def broken(*a, **kw):
        raise ValueError("no")
    monkeypatch.setattr(rhino_preview, "splice_file", broken)
    scene = Scene()
    scene.add(g.make_box((0, 0, 0), 10, 10, 10), name="Box")
    path = str(tmp_path / "box.3dm")
    note = fileio.export_file(scene, path, thumbnail=_png())
    assert note and "preview" in note
    assert len(r3.File3dm.Read(path).Objects) == 1
    assert rhino_preview.read(Path(path).read_bytes()) is None
