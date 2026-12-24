"""File managers on Linux show a .3dm by the preview inside it (#257).

Rhino saves a preview in every .3dm, and so does Serpentine3D now
(test_a_3dm_carries_a_preview_picture.py). A second thumbnailer entry,
beside the .serp one, copies it out as a PNG for Dolphin, Nautilus and
Thunar, with the same inline system Python and for the same reason (a
sandboxed GNOME sees only /usr).

No MIME type for a .3dm ships with Linux. Ours is model/vnd.3dm, the name
McNeel's forum settled on, and it claims *.3dm with less weight than any
other type does, so where something already owns the extension (Rhino
under Wine registers application/x-wine-extension-3dm, and double-clicking
a .3dm opens Rhino) it keeps it. The thumbnailer covers both.
"""

import os
import shlex
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from serpentine3d import fileio
from serpentine3d.core import geometry as g
from serpentine3d.core.scene import Scene
from serpentine3d.fileio import rhino_preview
from serpentine3d.utils import file_assoc

DATA = Path(__file__).resolve().parent / "data"
ROOT = DATA.parent.parent
WINE = "application/x-wine-extension-3dm"


def _entry(text: str) -> dict:
    lines = text.strip().splitlines()
    assert lines[0] == "[Thumbnailer Entry]"
    return dict(line.split("=", 1) for line in lines[1:])


def _run_as_a_file_manager_would(src: Path, out: Path, size: int = 256):
    exec_line = _entry(file_assoc.rhino_thumbnailer_entry())["Exec"]
    codes = {"%i": str(src), "%u": src.as_uri(), "%o": str(out),
             "%s": str(size)}
    argv = [codes.get(arg, arg) for arg in shlex.split(exec_line)]
    argv[0] = sys.executable          # what is under test is the line
    return subprocess.run(argv, capture_output=True, timeout=30,
                          cwd=src.parent, check=False)


def _thumbnail(path: Path):
    from PySide6.QtGui import QImage
    img = QImage(str(path))
    assert not img.isNull(), "the thumbnailer wrote no picture"
    return img


def _rgb(img, x, y) -> tuple:
    c = img.pixelColor(x, y)
    return c.red(), c.green(), c.blue()


def _dib_rgb(pic, x, y) -> tuple:
    step = pic.bit_count // 8
    stride = (pic.width * step + 3) // 4 * 4
    row = pic.height - 1 - y
    at = len(pic.bits) - stride * pic.height + row * stride + x * step
    b, g_, r = pic.bits[at:at + 3]
    return r, g_, b


@pytest.mark.parametrize("name", ["rhino_layout_page.3dm",
                                  "rhino_v5_layout_page.3dm",
                                  "rhino_hatches.3dm"])
def test_the_preview_rhino_saved_is_what_the_file_manager_shows(tmp_path,
                                                                name):
    src = DATA / name
    out = tmp_path / "thumb.png"
    done = _run_as_a_file_manager_would(src, out)
    assert done.returncode == 0, done.stderr.decode()
    assert out.read_bytes()[:8] == bytes.fromhex("89504e470d0a1a0a")
    pic = rhino_preview.read(src.read_bytes())
    img = _thumbnail(out)
    assert (img.width(), img.height()) == (pic.width, pic.height)
    for x, y in ((0, 0), (pic.width - 1, 0), (pic.width // 3,
                 pic.height // 2), (pic.width - 1, pic.height - 1)):
        assert _rgb(img, x, y) == _dib_rgb(pic, x, y)


def test_a_3dm_saved_here_shows_the_right_way_up(tmp_path):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter
    img = QImage(64, 48, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 0, 255))
    p = QPainter(img)
    p.fillRect(0, 0, 32, 24, QColor(255, 0, 0))
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    scene = Scene()
    scene.add(g.make_box((0, 0, 0), 1, 1, 1))
    src = tmp_path / "box.3dm"
    fileio.export_file(scene, str(src), thumbnail=bytes(buf.data()))
    out = tmp_path / "thumb.png"
    done = _run_as_a_file_manager_would(src, out)
    assert done.returncode == 0, done.stderr.decode()
    shown = _thumbnail(out)
    assert _rgb(shown, 2, 2) == (255, 0, 0)
    assert _rgb(shown, 60, 44) == (0, 0, 255)


@pytest.mark.parametrize("make", ["no preview", "before Rhino 5", "not 3dm"])
def test_a_file_with_no_preview_to_show_fails_and_leaves_nothing(tmp_path,
                                                                make):
    """A failure is what sends the file manager back to the icon."""
    src = tmp_path / "x.3dm"
    if make == "no preview":
        shutil.copy(DATA / "blocks.3dm", src)       # rhino3dm wrote it
    elif make == "before Rhino 5":
        src.write_bytes(b"3D Geometry File Format        4"
                        + struct.pack("<Ii", 1, 0) + bytes(64))
    else:
        src.write_bytes(b"PK\x03\x04" + bytes(100))
    out = tmp_path / "thumb.png"
    done = _run_as_a_file_manager_would(src, out)
    assert done.returncode != 0
    assert not out.exists()


def test_gnome_and_kde_split_the_command_the_same_way():
    from PySide6.QtCore import QProcess
    exec_line = _entry(file_assoc.rhino_thumbnailer_entry())["Exec"]
    assert QProcess.splitCommand(exec_line) == shlex.split(exec_line)
    code = shlex.split(exec_line)[3]
    assert not set(code) & set('"`$\\%')


def test_the_entry_covers_our_type_and_wines():
    entry = _entry(file_assoc.rhino_thumbnailer_entry())
    assert entry["TryExec"] == "/usr/bin/python3"
    assert entry["Exec"].startswith("/usr/bin/python3 -I -c ")
    assert entry["Exec"].endswith(" %i %o")
    assert entry["MimeType"] == f"{file_assoc.RHINO_MIME};{WINE};"


# ------------------------------------------- the type, and whose it is

def _resolve(tmp_path, packages: dict) -> str:
    """What Qt, as Dolphin uses it, calls a .3dm with these MIME packages
    installed and nothing else of the user's."""
    share = tmp_path / "share"
    (share / "mime" / "packages").mkdir(parents=True)
    for name, text in packages.items():
        (share / "mime" / "packages" / name).write_text(text)
    subprocess.run(["update-mime-database", str(share / "mime")],
                   capture_output=True, check=True, timeout=60)
    env = dict(os.environ, XDG_DATA_HOME=str(share),
               XDG_DATA_DIRS=f"{share}:/usr/share", QT_QPA_PLATFORM="offscreen")
    probe = ("from PySide6.QtCore import QMimeDatabase;"
             "print(QMimeDatabase().mimeTypeForFile('model.3dm',"
             "QMimeDatabase.MatchMode.MatchExtension).name())")
    done = subprocess.run([sys.executable, "-c", probe], env=env,
                          capture_output=True, text=True, timeout=60,
                          check=True)
    return done.stdout.strip()


_WINE_XML = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<mime-info xmlns="http://www.freedesktop.org/standards/'
             'shared-mime-info">\n'
             f'  <mime-type type="{WINE}">\n'
             '    <glob pattern="*.3dm"/>\n'
             '    <comment>Rhino 3-D Model</comment>\n'
             '  </mime-type>\n</mime-info>\n')

needs_mime_tools = pytest.mark.skipif(
    shutil.which("update-mime-database") is None,
    reason="no shared-mime-info here")


@needs_mime_tools
def test_with_nothing_else_claiming_it_a_3dm_is_ours(tmp_path):
    assert _resolve(tmp_path, {file_assoc.RHINO_MIME_FILE:
                               file_assoc.rhino_mime_xml()}) == \
        file_assoc.RHINO_MIME


@needs_mime_tools
def test_rhino_under_wine_keeps_its_files(tmp_path):
    """Rhino in Wine owns *.3dm, and double-clicking one opens Rhino; ours
    claims less, so that stays as it was."""
    assert _resolve(tmp_path, {
        "x-wine-extension-3dm.xml": _WINE_XML,
        file_assoc.RHINO_MIME_FILE: file_assoc.rhino_mime_xml()}) == WINE


# ------------------------------------------------- putting it in place

def _linux_home(monkeypatch, tmp_path) -> Path:
    monkeypatch.setattr(file_assoc.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    ran = []
    monkeypatch.setattr(
        file_assoc.subprocess, "run",
        lambda cmd, **kw: ran.append(cmd) or subprocess.CompletedProcess(
            cmd, 0, stdout=""))
    return tmp_path / "share", ran


def test_becoming_the_default_app_registers_the_3dm_type_and_preview(
        monkeypatch, tmp_path):
    (share, ran) = _linux_home(monkeypatch, tmp_path)
    ok, msg = file_assoc.make_default()
    assert ok, msg
    assert (share / "mime" / "packages" / file_assoc.RHINO_MIME_FILE
            ).read_text() == file_assoc.rhino_mime_xml()
    assert (share / "thumbnailers" / file_assoc.RHINO_THUMBNAILER_ID
            ).read_text() == file_assoc.rhino_thumbnailer_entry()
    # .3dm is registered, never made ours to open
    assert not any(cmd[:2] == ["xdg-mime", "default"]
                   and file_assoc.RHINO_MIME in cmd for cmd in ran)


def test_an_earlier_registration_gets_them_at_launch(monkeypatch, tmp_path):
    (share, ran) = _linux_home(monkeypatch, tmp_path)
    packages = share / "mime" / "packages"
    thumb = share / "thumbnailers" / file_assoc.RHINO_THUMBNAILER_ID
    file_assoc.refresh_thumbnailer()
    assert not thumb.exists(), "no .serp type of ours, nothing of ours"

    packages.mkdir(parents=True)
    (packages / "serpentine3d.xml").write_text(file_assoc.mime_xml())
    file_assoc.refresh_thumbnailer()
    assert thumb.read_text() == file_assoc.rhino_thumbnailer_entry()
    assert (packages / file_assoc.RHINO_MIME_FILE).read_text() == \
        file_assoc.rhino_mime_xml()
    assert ["update-mime-database", str(share / "mime")] in ran

    ran.clear()
    file_assoc.refresh_thumbnailer()
    assert ran == [], "a launch with nothing new to say runs nothing"


@pytest.mark.skipif(sys.platform == "win32", reason="a bash script")
def test_install_desktop_writes_the_same_type_and_entry():
    script = (ROOT / "packaging" / "install-desktop.sh").read_text()

    def heredoc(target: str) -> str:
        start = script.index(f'cat > "{target}" << \'EOF\'\n')
        body = script[start:].split("\n", 1)[1]
        return body[:body.index("\nEOF\n") + 1]
    assert heredoc("$RHINO_THUMBNAILER_FILE") == \
        file_assoc.rhino_thumbnailer_entry()
    assert heredoc(f"$MIME_DIR/packages/{file_assoc.RHINO_MIME_FILE}") == \
        file_assoc.rhino_mime_xml()
    uninstall = script.split('if [ "${1:-}" = "--uninstall" ]; then', 1)[1]
    uninstall = uninstall.split("\nfi\n", 1)[0]
    assert '"$RHINO_THUMBNAILER_FILE"' in uninstall
    assert f"packages/{file_assoc.RHINO_MIME_FILE}" in uninstall
