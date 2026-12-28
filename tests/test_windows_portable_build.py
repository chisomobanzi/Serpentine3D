"""The portable ZIP must contain and select the requested OpenGL driver."""

import ctypes
import hashlib
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from serpentine3d import launcher

WINDOWS = Path(__file__).resolve().parents[1] / "packaging" / "windows"
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")


@pytest.mark.skipif(not POWERSHELL, reason="needs PowerShell")
def test_renderer_cache_only_reuses_verified_archives(tmp_path):
    # Exercise the build script offline with small downloads and its real
    # checksum and staging code. Only the fixture's archive hashes differ.
    script = (WINDOWS / "fetch-portable-renderers.ps1").read_text()
    digest = hashlib.sha256(b"valid").hexdigest()
    (tmp_path / "fetch.ps1").write_text(re.sub(r"[0-9a-f]{64}", digest, script))
    runner = tmp_path / "run.ps1"
    runner.write_text(r"""
param([string]$Mode)
$ErrorActionPreference = 'Stop'
function curl.exe {
    $out = $args[[array]::IndexOf($args, '-o') + 1]
    if ($Mode -eq 'offline') { throw 'Should have used the cache' }
    $content = if ($Mode -eq 'ok') { 'valid' } else { 'partial' }
    [IO.File]::WriteAllText($out, $content)
    $global:LASTEXITCODE = [int]($Mode -eq 'interrupted')
}
function tar.exe {
    $out = $args[3]
    if ($args[4] -eq 'opengl32.dll') {
        Set-Content (Join-Path $out 'opengl32.dll') 'renderer'
    } else {
        $source = Join-Path $out ($args[4].Split('/')[0])
        New-Item -ItemType Directory -Force "$source/docs", "$source/licenses" | Out-Null
        Set-Content "$source/docs/license.rst" 'notice'
        Set-Content "$source/licenses/MIT" 'license'
    }
    $global:LASTEXITCODE = 0
}
& "$PSScriptRoot/fetch.ps1" -Architecture x86_64 -Directory "$PSScriptRoot/cache"
""")

    def fetch(mode):
        return subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy",
                               "Bypass", "-File", str(runner), mode],
                              capture_output=True, text=True, timeout=30, check=False)

    cache = tmp_path / "cache"
    for failure in ("interrupted", "bad-hash"):
        assert fetch(failure).returncode != 0
        assert not list(cache.iterdir())

    first = fetch("ok")
    assert first.returncode == 0, first.stderr
    archive = next(cache.glob("*.tar.xz"))
    archive.write_bytes(b"truncated by a previous build")
    retry = fetch("ok")
    assert retry.returncode == 0, retry.stderr
    assert archive.read_bytes() == b"valid"

    # Leave stale files in each driver and the extracted license tree.
    for directory in cache.rglob("licenses"):
        (directory / "old.txt").touch()
    for driver in cache.glob("*/opengl32.dll"):
        driver.with_name("leftover.dll").touch()
    repeat = fetch("offline")
    assert repeat.returncode == 0, repeat.stderr
    for folder in ("zink-x86_64", "d3d12-x86_64"):
        root = cache / folder
        assert (root / "opengl32.dll").is_file()
        assert (root / "licenses/MIT").is_file()
        assert not (root / "leftover.dll").exists()
        assert not (root / "licenses/old.txt").exists()


@pytest.mark.parametrize("direct3d", [False, True])
@pytest.mark.parametrize("embedded", [False, True], ids=["zip", "onefile"])
def test_portable_selftest_loads_the_selected_wgl_driver(
        tmp_path, monkeypatch, direct3d, embedded):
    monkeypatch.syspath_prepend(str(WINDOWS))
    entry = "serp3d_arm64_exe_entry.py" if embedded else "serp3d_entry.py"
    root = tmp_path / "_MEItest" if embedded else tmp_path
    if embedded:
        monkeypatch.setattr(sys, "_MEIPASS", str(root), raising=False)
        monkeypatch.setenv("SERP3D_EMBEDDED_RENDERER", "external")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    report = tmp_path / "serp3d-selftest.txt"

    def geometry_test():
        report.write_text("SELFTEST OK\n")
        return 0

    monkeypatch.setattr(launcher, "main", geometry_test)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "serp3d.exe"))
    monkeypatch.setenv("PATH", os.environ["PATH"])
    monkeypatch.setenv("QT_OPENGL", "")
    monkeypatch.setenv("QT_OPENGL_DLL", "inherited.dll")
    folder = "graphics-direct3d" if direct3d else "graphics"
    for name in ("graphics", "graphics-direct3d"):
        (root / name).mkdir(parents=True)
        (root / name / "opengl32.dll").touch()

    def run(library):
        def load(path):
            assert Path(path) == root / folder / "opengl32.dll"
            return library

        monkeypatch.setattr(ctypes, "WinDLL", load, raising=False)
        args = ["serp3d.exe", "--selftest"]
        if direct3d:
            args.append("--direct3d12")
        monkeypatch.setattr(sys, "argv", args)
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(str(WINDOWS / entry), run_name="__main__")
        return exit_info.value.code

    assert run(SimpleNamespace()) == 1  # loads, but has no WGL exports
    assert "SELFTEST FAILED" in report.read_text()
    assert run(SimpleNamespace(wglCreateContext=1, wglMakeCurrent=1,
                               wglGetProcAddress=1, glGetString=1)) == 0
    assert f"renderer: {folder}" in report.read_text()


def test_graphics_selftest_returns_an_error_without_a_dialog(tmp_path):
    model = tmp_path / "bad.serp"
    model.write_text("not a model")
    result = subprocess.run(
        [sys.executable, str(WINDOWS / "serp3d_entry.py"), "--selftest-graphics",
         str(model), str(tmp_path)],
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen",
                 PYTHONPATH=str(WINDOWS.parents[1])),
        capture_output=True, timeout=30, check=False)
    assert result.returncode == 1
    assert (tmp_path / "error.txt").read_text(encoding="utf-8").strip()
    assert not (tmp_path / "renderer.txt").exists()
