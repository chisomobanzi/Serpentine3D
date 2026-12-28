# Open CASCADE Patch on Windows ARM64

The MSYS2 Open CASCADE 7.9.3-3 [edge-list patch][edge-list] removes an
edge twice when the Patch command closes a boundary. This can crash the
kernel before Python receives an exception. Use `libTKBool.dll` built from
upstream Open CASCADE 7.9.3 in the CLANGARM64 OCP wheel.

Extract the [upstream source archive][upstream] into a fresh directory.
Use the same CLANGARM64 toolchain and dependencies used for the native OCP
wheel. The script checks `adm/cmake/version.cmake` and
`src/BRepFill/BRepFill_Filling.cxx` against the 7.9.3 archive. It then
adjusts the aligned allocator guards for MinGW in the extracted source
directory and builds the `TKBool` target.

```powershell
cd packaging/windows
powershell -ExecutionPolicy Bypass -File build-arm64-tkbool.ps1 `
    -SourceDirectory C:\src\OCCT-7_9_3 `
    -ClangArm64Directory C:\msys64\clangarm64 `
    -BuildDirectory C:\build\occt-arm64
```

Stage the resulting `libTKBool.dll` in the wheel's `OCP` directory and
run `tests/test_geometry.py::test_patch_surface` with native Windows ARM64
Python. The frozen application's self-test also fits the four-curve surface
before the package can ship.

[upstream]: https://github.com/Open-Cascade-SAS/OCCT/archive/refs/tags/V7_9_3.tar.gz
[edge-list]: https://github.com/msys2/MINGW-packages/blob/master/mingw-w64-opencascade/0003-BRepFill_Filling-WireFromList-We-can-t-assume-that-a.patch
