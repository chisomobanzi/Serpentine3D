"""The AppImage brings the X11 libraries Qt needs, for systems without them.

Found with #224: on Debian 13 without libxcb-cursor0, Qt could not load
its X11 plugin and quietly fell back to drawing offscreen, so the app ran
with no window at all. Qt 6.5 and later need libxcb-cursor and the other
xcb-util libraries, which minimal installs and containers often lack.

The AppImage carries its own copies, but only as a fallback. The copies
come from the machine that built it, which can need a newer glibc than
the AppImage promises (libxcb-cursor from Ubuntu 24.04 needs 2.38), so a
system that has the library keeps its own. Only one it is missing is
loaded from the AppImage, before Qt starts, and the dynamic linker hands
Qt that already-loaded copy when it asks for it by name.
"""

from __future__ import annotations

import inspect
import os
import subprocess
import sys

from serpentine3d import launcher
from serpentine3d.utils import fallback_libs
from serpentine3d.utils.fallback_libs import (
    FALLBACK_DIR,
    XCB_LIBS,
    load_appimage_fallbacks,
    load_missing,
)


class FakeLoader:
    """ctypes.CDLL as seen by the loader: by name it asks the system, by
    path it opens the AppImage's copy."""

    def __init__(self, system_has=(), broken=()):
        self.system_has = set(system_has)
        self.broken = set(broken)
        self.calls = []

    def __call__(self, name):
        self.calls.append(name)
        if os.sep in name:
            if os.path.basename(name) in self.broken:
                raise OSError(f"{name}: version `GLIBC_2.38' not found")
            return object()
        if name in self.system_has:
            return object()
        raise OSError(f"{name}: cannot open shared object file")


def _bundle(tmp_path):
    for name in XCB_LIBS:
        (tmp_path / name).write_bytes(b"")
    return tmp_path


def test_a_library_the_system_has_is_left_to_the_system(tmp_path):
    load = FakeLoader(system_has=XCB_LIBS)
    assert load_missing(str(_bundle(tmp_path)), load) == []
    assert not [c for c in load.calls if os.sep in c]


def test_a_missing_library_is_loaded_from_the_appimage(tmp_path):
    present = [n for n in XCB_LIBS if n != "libxcb-cursor.so.0"]
    load = FakeLoader(system_has=present)
    assert load_missing(str(_bundle(tmp_path)), load) == ["libxcb-cursor.so.0"]
    assert str(tmp_path / "libxcb-cursor.so.0") in load.calls


def test_dependencies_load_before_what_needs_them():
    # A copy opened by path finds its own dependencies by name, and only
    # one already loaded answers to that name.
    needs = {"libxcb-image.so.0": ["libxcb-util.so.1"],
             "libxcb-render-util.so.0": ["libxcb-render.so.0"],
             "libxkbcommon-x11.so.0": ["libxcb-xkb.so.1"],
             "libxcb-cursor.so.0": ["libxcb-render.so.0", "libxcb-image.so.0",
                                    "libxcb-render-util.so.0"]}
    for lib, deps in needs.items():
        for dep in deps:
            assert XCB_LIBS.index(dep) < XCB_LIBS.index(lib), (dep, lib)


def test_a_copy_that_will_not_load_is_passed_over(tmp_path):
    load = FakeLoader(broken={"libxcb-cursor.so.0"})
    got = load_missing(str(_bundle(tmp_path)), load)
    assert "libxcb-cursor.so.0" not in got
    assert got == [n for n in XCB_LIBS if n != "libxcb-cursor.so.0"]


def test_nothing_is_loaded_outside_an_appimage(monkeypatch):
    calls = []
    monkeypatch.setattr(fallback_libs, "load_missing",
                        lambda *a, **k: calls.append(a) or [])
    assert load_appimage_fallbacks({}) == []
    assert calls == []


def test_inside_an_appimage_its_folder_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(fallback_libs.sys, "platform", "linux")
    (tmp_path / FALLBACK_DIR).mkdir()
    seen = []
    monkeypatch.setattr(fallback_libs, "load_missing",
                        lambda directory, *a, **k: seen.append(directory) or [])
    load_appimage_fallbacks({"APPDIR": str(tmp_path)})
    assert seen == [str(tmp_path / FALLBACK_DIR)]


def test_the_build_bundles_the_same_list():
    # build-appimage.sh runs the module as a script to learn what to copy
    out = subprocess.run([sys.executable, fallback_libs.__file__],
                         capture_output=True, text=True, check=True).stdout
    assert out.split() == list(XCB_LIBS)


def test_the_launcher_loads_them_before_qt_starts():
    src = inspect.getsource(launcher.main)
    assert src.index("load_appimage_fallbacks(") < src.index("QApplication(")
