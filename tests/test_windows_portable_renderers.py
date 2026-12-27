import os
from pathlib import Path
import runpy
import sys

import pytest


ENTRY = Path(__file__).resolve().parents[1] / "packaging/windows/serp3d_arm64_exe_entry.py"


@pytest.mark.parametrize(("flag", "renderer", "folder"), [
    ([], "vulkan", "graphics"),
    (["--direct3d12"], "direct3d12", "graphics-direct3d"),
])
def test_standalone_restart_uses_the_newly_extracted_renderer(
        tmp_path, monkeypatch, flag, renderer, folder):
    select_renderer = runpy.run_path(str(ENTRY))["_use_portable_renderer"]
    exe = tmp_path / "serp3d.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    for key in ("QT_OPENGL_DLL", "SERP3D_EMBEDDED_RENDERER"):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))
    monkeypatch.setenv("QT_OPENGL", "")

    for extraction, args in (("_MEIinitial", flag), ("_MEIrestart", [])):
        runtime = tmp_path / extraction
        for driver_folder in ("graphics", "graphics-direct3d"):
            directory = runtime / driver_folder
            directory.mkdir(parents=True)
            (directory / "opengl32.dll").touch()
        monkeypatch.setattr(sys, "_MEIPASS", str(runtime), raising=False)
        monkeypatch.setattr(sys, "argv", [str(exe), *args])

        select_renderer()

        expected = runtime / folder / "opengl32.dll"
        assert os.environ["SERP3D_EMBEDDED_RENDERER"] == renderer
        assert os.environ["QT_OPENGL_DLL"] == str(expected)
        assert os.environ["PATH"].split(os.pathsep)[0] == str(expected.parent)
        assert sys.argv == [str(exe)]
