# PyInstaller spec for the Windows build.
# Build (from this directory, in a venv with serpentine3d + pyinstaller):
#   pyinstaller --clean -y serp3d.spec
import argparse
import importlib.util
from pathlib import Path
import sys
import sysconfig

from PyInstaller.utils.hooks import collect_dynamic_libs

options = argparse.ArgumentParser()
options.add_argument("--embedded-renderers", nargs=2, metavar=("VULKAN", "DIRECT3D12"))
embedded = options.parse_args(sys.argv[1:]).embedded_renderers
renderer_data = []
if embedded:
    if sysconfig.get_platform() != "win-arm64":
        raise SystemExit("Build the standalone ARM64 EXE with native Windows ARM64 Python")
    for source, folder in zip(embedded, ("graphics", "graphics-direct3d")):
        directory = Path(source).resolve(strict=True)
        if not (directory / "opengl32.dll").is_file():
            raise SystemExit(f"No opengl32.dll in {directory}")
        renderer_data.append((str(directory), folder))
    renderer_data.append((str(Path(SPECPATH) / "../../LICENSE"), "."))

# OCP.pyd links against the VTK runtime shipped in the vtkmodules wheel;
# nothing imports vtk from Python, so collect the DLLs explicitly.
vtk_bins = (collect_dynamic_libs("vtkmodules")
            if importlib.util.find_spec("vtkmodules") else [])
# A locally built OCP wheel can carry its DLLs alongside the extension.
ocp_bins = collect_dynamic_libs("OCP")
# libE57 needs the Xerces XML runtime shipped beside its extension.
e57_bins = collect_dynamic_libs("pye57")

# ProductName/ProductVersion on the .exe, generated from the package version.
# SignPath enforces both at signing time; Windows shows them in Properties.
_mvi_path = Path(SPECPATH) / "make_version_info.py"
_mvi_spec = importlib.util.spec_from_file_location("make_version_info", _mvi_path)
make_version_info = importlib.util.module_from_spec(_mvi_spec)
_mvi_spec.loader.exec_module(make_version_info)
version_file = str(make_version_info.main())

a = Analysis(
    ["serp3d_arm64_exe_entry.py" if embedded else "serp3d_entry.py"],
    pathex=[],
    binaries=vtk_bins + ocp_bins + e57_bins,
    datas=renderer_data,
    hiddenimports=[],
    # A hook here replaces contrib's hook of the same name: hook-OpenGL.py
    # leaves out the DLLs PyOpenGL never loads on this Python.
    hookspath=[str(Path(SPECPATH) / "hooks")],
    excludes=[
        "tkinter",
        "matplotlib.backends.backend_tkagg",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuick3D",
        "PySide6.QtPdf",
        "PySide6.QtCharts",
        "PySide6.QtMultimedia",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe_options = dict(
    icon="serp3d.ico",
    version=version_file,        # ProductName/ProductVersion resource
    console=False,               # GUI app: no console window
    upx=False,                   # UPX corrupts Qt/OCCT DLLs
)
if embedded:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas,
              name="Serpentine3D-Portable-arm64", **exe_options)
else:
    exe = EXE(pyz, a.scripts, exclude_binaries=True, name="serp3d", **exe_options)
    coll = COLLECT(exe, a.binaries, a.datas, name="serp3d", upx=False)
