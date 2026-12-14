"""File managers on Linux show a .serp by its thumbnail (#257).

Dolphin (KIO 6.6 and later), Nautilus and Thunar all read the same kind of
file: a `.thumbnailer` entry under $XDG_DATA_DIRS/thumbnailers naming a
command that writes a PNG for a file of a given MIME type. Registering the
.serp type is what Serpentine3D already does when it becomes the default
application, so the thumbnailer goes in beside it.
"""

import os
import shlex
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from serpentine3d.utils import file_assoc

PNG = b"\x89PNG\r\n\x1a\n" + b"not really the rest of one"
ROOT = Path(__file__).resolve().parent.parent


def _entry(text: str) -> dict:
    lines = text.strip().splitlines()
    assert lines[0] == "[Thumbnailer Entry]"
    return dict(line.split("=", 1) for line in lines[1:])


def _serp(path: Path, thumbnail: bytes | None) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("meta.json", "{}")
        z.writestr("document.json", "{}")
        if thumbnail is not None:
            z.writestr("thumbnail.png", thumbnail)
    return path


def _run_as_a_file_manager_would(src: Path, out: Path, size: int = 256):
    """Split the Exec line and fill in its field codes, then run it.

    The interpreter is this one rather than /usr/bin/python3, which a
    Windows or macOS runner may not have: what is under test is the line
    and the code it carries, not where Python lives.
    """
    exec_line = _entry(file_assoc.thumbnailer_entry())["Exec"]
    codes = {"%i": str(src), "%u": src.as_uri(), "%o": str(out),
             "%s": str(size)}
    argv = [codes.get(arg, arg) for arg in shlex.split(exec_line)]
    argv[0] = sys.executable
    return subprocess.run(argv, capture_output=True, timeout=30,
                          cwd=src.parent, check=False)


def test_the_thumbnailer_copies_out_the_embedded_picture(tmp_path):
    src = _serp(tmp_path / "model.serp", PNG)
    out = tmp_path / "thumb.png"
    done = _run_as_a_file_manager_would(src, out)
    assert done.returncode == 0, done.stderr.decode()
    assert out.read_bytes() == PNG


def test_a_file_without_a_picture_fails_and_leaves_nothing(tmp_path):
    """Files saved before #257 have none. A failure is what tells the file
    manager to fall back to the icon; an empty PNG would show as broken."""
    src = _serp(tmp_path / "old.serp", None)
    out = tmp_path / "thumb.png"
    done = _run_as_a_file_manager_would(src, out)
    assert done.returncode != 0
    assert not out.exists()


def test_a_module_beside_the_file_is_not_imported(tmp_path):
    """Dolphin runs the command from wherever it was started. Isolated
    mode keeps a zipfile.py lying in that folder from being run."""
    (tmp_path / "zipfile.py").write_text("raise SystemExit(7)\n")
    src = _serp(tmp_path / "model.serp", PNG)
    done = _run_as_a_file_manager_would(src, tmp_path / "thumb.png")
    assert done.returncode == 0, done.stderr.decode()


def test_gnome_and_kde_split_the_command_the_same_way():
    """GNOME and Thunar split Exec with g_shell_parse_argv, KDE with
    QProcess::splitCommand. The code rides in one quoted argument, so it
    must avoid everything those two read differently."""
    from PySide6.QtCore import QProcess
    exec_line = _entry(file_assoc.thumbnailer_entry())["Exec"]
    assert QProcess.splitCommand(exec_line) == shlex.split(exec_line)
    # The Desktop Entry escapes: none of these may need one.
    code = shlex.split(exec_line)[3]
    assert not set(code) & set('"`$\\%')


def test_the_entry_runs_the_system_python_on_the_serp_type():
    entry = _entry(file_assoc.thumbnailer_entry())
    assert entry["TryExec"] == "/usr/bin/python3"
    assert entry["Exec"].startswith("/usr/bin/python3 -I -c ")
    assert entry["MimeType"] == f"{file_assoc.MIME};"


# ---------------------------------------------------- putting it in place

def _linux_home(monkeypatch, tmp_path) -> Path:
    monkeypatch.setattr(file_assoc.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setattr(
        file_assoc.subprocess, "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=""))
    return tmp_path / "share"


def test_becoming_the_default_app_installs_the_thumbnailer(monkeypatch,
                                                           tmp_path):
    share = _linux_home(monkeypatch, tmp_path)
    ok, msg = file_assoc.make_default()
    assert ok, msg
    installed = share / "thumbnailers" / "serpentine3d.thumbnailer"
    assert installed.read_text() == file_assoc.thumbnailer_entry()


def test_an_earlier_registration_gets_the_thumbnailer_at_launch(
        monkeypatch, tmp_path):
    """Whoever said yes before #257 is never asked again, so the launch
    tops the registration up, and rewrites an entry left by an older one."""
    share = _linux_home(monkeypatch, tmp_path)
    installed = share / "thumbnailers" / "serpentine3d.thumbnailer"
    file_assoc.refresh_thumbnailer()
    assert not installed.exists(), "no .serp type of ours, no thumbnailer"

    (share / "mime" / "packages").mkdir(parents=True)
    (share / "mime" / "packages" / "serpentine3d.xml").write_text(
        file_assoc.mime_xml())
    file_assoc.refresh_thumbnailer()
    assert installed.read_text() == file_assoc.thumbnailer_entry()

    installed.write_text("[Thumbnailer Entry]\nExec=old\n")
    file_assoc.refresh_thumbnailer()
    assert installed.read_text() == file_assoc.thumbnailer_entry()


@pytest.mark.skipif(sys.platform == "win32", reason="a bash script")
def test_install_desktop_writes_the_same_thumbnailer(tmp_path):
    """packaging/install-desktop.sh registers the type without Python, so
    it carries its own copy of the entry. The two must not drift."""
    script = (ROOT / "packaging" / "install-desktop.sh").read_text()
    start = script.index('cat > "$THUMBNAILER_FILE" << \'EOF\'\n')
    body = script[start:].split("\n", 1)[1]
    copy = body[:body.index("\nEOF\n") + 1]
    assert copy == file_assoc.thumbnailer_entry()
    uninstall = script.split('if [ "${1:-}" = "--uninstall" ]; then', 1)[1]
    assert '"$THUMBNAILER_FILE"' in uninstall.split("\nfi\n", 1)[0]


def test_nothing_is_installed_off_linux(monkeypatch, tmp_path):
    monkeypatch.setattr(file_assoc.sys, "platform", "darwin")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    file_assoc.refresh_thumbnailer()
    assert not os.path.exists(tmp_path / "share")
