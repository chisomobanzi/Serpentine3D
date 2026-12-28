"""Run the standalone entry point through the shared Windows launcher."""

import os
import runpy
import sys
from pathlib import Path

import pytest

from serpentine3d import launcher

WINDOWS = Path(__file__).resolve().parents[1] / "packaging/windows"
ENTRY = WINDOWS / "serp3d_arm64_exe_entry.py"


@pytest.fixture
def standalone(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(WINDOWS))
    exe = tmp_path / "serp3d.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(launcher, "main", lambda: 0)
    for key in ("QT_OPENGL_DLL", "SERP3D_EMBEDDED_RENDERER"):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))
    monkeypatch.setenv("QT_OPENGL", "")

    def run(extraction, *args):
        runtime = tmp_path / extraction
        for folder in ("graphics", "graphics-direct3d"):
            directory = runtime / folder
            directory.mkdir(parents=True)
            (directory / "opengl32.dll").touch()
        monkeypatch.setattr(sys, "_MEIPASS", str(runtime), raising=False)
        monkeypatch.setattr(sys, "argv", [str(exe), *args])
        with pytest.raises(SystemExit) as exited:
            runpy.run_path(str(ENTRY), run_name="__main__")
        assert exited.value.code == 0
        assert "--direct3d12" not in sys.argv
        return runtime

    return run


@pytest.mark.parametrize(("flag", "renderer", "folder"), [
    ([], "vulkan", "graphics"),
    (["--direct3d12"], "direct3d12", "graphics-direct3d"),
])
def test_standalone_restart_uses_the_newly_extracted_renderer(
        standalone, flag, renderer, folder):
    for extraction, args in (("_MEIinitial", flag), ("_MEIrestart", [])):
        runtime = standalone(extraction, *args)
        expected = runtime / folder / "opengl32.dll"
        assert os.environ["SERP3D_EMBEDDED_RENDERER"] == renderer
        assert os.environ["QT_OPENGL_DLL"] == str(expected)
        assert os.environ["PATH"].split(os.pathsep)[0] == str(expected.parent)
    assert "_MEIinitial" not in os.environ["PATH"]


def test_embedded_graphics_test_ignores_the_zip_beside_it(
        standalone, tmp_path, monkeypatch):
    import graphics_selftest

    # The ZIP's default renderer must not override the EXE's selected driver.
    (tmp_path / "graphics").mkdir()
    (tmp_path / "graphics/opengl32.dll").touch()
    seen = []

    def capture(scene, output):
        seen.append(os.environ["QT_OPENGL_DLL"])
        return 0

    monkeypatch.setattr(graphics_selftest, "capture", capture)
    runtime = standalone("_MEI", "--direct3d12", "--selftest-graphics", "scene", "out")
    assert seen == [str(runtime / "graphics-direct3d/opengl32.dll")]


def test_explicit_driver_survives_restart(standalone, monkeypatch):
    monkeypatch.setenv("QT_OPENGL_DLL", "custom.dll")
    standalone("_MEIinitial")
    standalone("_MEIrestart")
    assert os.environ["SERP3D_EMBEDDED_RENDERER"] == "external"
    assert os.environ["QT_OPENGL_DLL"] == "custom.dll"
