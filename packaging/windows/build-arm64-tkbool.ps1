# Build the unpatched Open CASCADE 7.9.3 TKBool for a CLANGARM64 OCP wheel.
param(
    [Parameter(Mandatory = $true)][string]$SourceDirectory,
    [Parameter(Mandatory = $true)][string]$ClangArm64Directory,
    [Parameter(Mandatory = $true)][string]$BuildDirectory
)
$ErrorActionPreference = "Stop"
$source = (Resolve-Path -LiteralPath $SourceDirectory).Path
$toolchain = (Resolve-Path -LiteralPath $ClangArm64Directory).Path
$build = (New-Item -ItemType Directory -Force $BuildDirectory).FullName

# BRepFill_Filling.cxx is identical across several 7.9 releases.
$versionFile = Join-Path $source "adm/cmake/version.cmake"
$versionHash = "4ba0a252e976cb19d342baa80166bf24c17329c3c565bf337d85399e4aa99eea"
if (!(Test-Path -LiteralPath $versionFile -PathType Leaf) -or
    (Get-FileHash -LiteralPath $versionFile).Hash -ne $versionHash) {
    throw "Expected adm/cmake/version.cmake from the upstream Open CASCADE 7.9.3 (V7_9_3) source archive."
}
$filling = Join-Path $source "src/BRepFill/BRepFill_Filling.cxx"
$upstreamHash = "2219157cad723a4bd2d052303aace0c1636958aa0da23cad4911d01c978a4eb7"
if ((Get-FileHash -LiteralPath $filling).Hash -ne $upstreamHash) {
    throw "Use the upstream Open CASCADE V7_9_3 source archive."
}

# MinGW needs the Windows allocation and free functions, too. Apply the
# same platform guard to the header and both aligned allocation functions.
$standard = Join-Path $source "src/Standard/Standard.cxx"
$original = [IO.File]::ReadAllText($standard)
$updated = $original.Replace(
    '#if defined(_MSC_VER) || defined(__ANDROID__) || defined(__QNX__)',
    '#if defined(_WIN32) || defined(__ANDROID__) || defined(__QNX__)'
)
$updated = [regex]::Replace($updated,
    '#if defined\(_MSC_VER\)(?=\r?\n  (?:return _aligned_malloc|_aligned_free))',
    '#if defined(_WIN32)')
if ($updated -ne $original) {
    [IO.File]::WriteAllText($standard, $updated)
}

$bin = Join-Path $toolchain "bin"
$previousPath = $env:PATH
$env:PATH = "$bin;$previousPath"
try {
    & cmake.exe -S $source -B $build -G Ninja `
        "-DCMAKE_C_COMPILER=$bin/clang.exe" "-DCMAKE_CXX_COMPILER=$bin/clang++.exe" `
        "-DCMAKE_PREFIX_PATH=$toolchain" "-DCMAKE_BUILD_TYPE=Release" "-DINSTALL_DIR_LAYOUT=Unix" `
        "-DCMAKE_CXX_FLAGS_RELEASE=-O2 -DNDEBUG" "-DCMAKE_EXPORT_NO_PACKAGE_REGISTRY=ON" `
        "-DBUILD_MODULE_Draw=OFF" "-DBUILD_MODULE_DETools=ON" "-DUSE_D3D=ON" `
        "-DUSE_VTK=OFF" "-DUSE_FREEIMAGE=OFF" "-DUSE_FFMPEG=OFF" "-DUSE_OPENVR=OFF" `
        "-DUSE_TBB=OFF" "-DUSE_FREETYPE=ON" "-DUSE_RAPIDJSON=ON"
    if ($LASTEXITCODE -ne 0) { throw "Could not configure Open CASCADE" }
    & cmake.exe --build $build --target TKBool --config Release --parallel
    if ($LASTEXITCODE -ne 0) { throw "Could not build TKBool" }
    $dll = (Resolve-Path -LiteralPath "$build/win64/clang/bin/libTKBool.dll").Path
    Write-Output $dll
} finally {
    $env:PATH = $previousPath
}
