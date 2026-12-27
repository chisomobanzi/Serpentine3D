# Portable Windows ARM64 builds

Use native Windows ARM64 Python 3.12 with the project installed, alongside
native OCP, pye57, and Shapely wheels and PyInstaller. The OCP wheel needs
the upstream Open CASCADE 7.9.3 [TKBool build](occt-arm64.md).
The script uses the same pinned Mesa archives and portable ZIP packaging
as the x86-64 build.

```powershell
cd packaging/windows
powershell -ExecutionPolicy Bypass -File build-arm64-portable.ps1
```

Find `Serpentine3D-Portable-arm64.zip` and
`Serpentine3D-Portable-arm64.exe` in `packaging/windows/Output`.
Use `-Package Zip` or `-Package Exe` to build one format.

Extract the ZIP and use `serp3d.exe` for Vulkan or
`launch-with-direct3d.cmd` for Direct3D 12. The standalone EXE extracts its
runtime to a temporary directory at startup and opens with Vulkan. Pass
`--direct3d12` to select the fallback.
