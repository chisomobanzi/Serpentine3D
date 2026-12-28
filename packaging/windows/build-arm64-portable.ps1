# Build the native Windows ARM64 portable ZIP and standalone executable.
param(
    [string]$Python = "python",
    [ValidateSet("Zip", "Exe", "Both")]
    [string]$Package = "Both",
    [string]$RendererCache = (Join-Path $env:TEMP "Serpentine3D-Renderers")
)
$ErrorActionPreference = "Stop"
$platform = & $Python -c "import sysconfig; print(sysconfig.get_platform())"
if ($LASTEXITCODE -ne 0 -or $platform -ne "win-arm64") {
    throw "Use native Windows ARM64 Python."
}

$renderers = (New-Item -ItemType Directory -Force $RendererCache).FullName
& (Join-Path $PSScriptRoot "fetch-portable-renderers.ps1") -Architecture arm64 -Directory $renderers
$vulkan = Join-Path $renderers "zink-arm64"
$direct3d = Join-Path $renderers "d3d12-arm64"
$work = New-Item -ItemType Directory (Join-Path $env:TEMP ([IO.Path]::GetRandomFileName()))

Push-Location $PSScriptRoot
try {
    # Freeze this checkout without replacing the native ARM64 dependencies.
    if (Test-Path -LiteralPath ..\..\build) {
        Remove-Item -LiteralPath ..\..\build -Recurse -Force
    }
    & $Python -m pip install --quiet --force-reinstall --no-deps ..\..
    if ($LASTEXITCODE -ne 0) { throw "Could not install Serpentine3D from this checkout" }

    if ($Package -in @("Zip", "Both")) {
        & $Python -m PyInstaller -y --workpath "$work\zip-build" --distpath "$work\zip-dist" serp3d.spec
        if ($LASTEXITCODE -ne 0) { throw "Could not freeze the ARM64 bundle" }
        & .\package-portable.ps1 -Architecture arm64 -BundleDirectory "$work\zip-dist\serp3d" `
            -OpenGLDirectory $vulkan -Direct3DDirectory $direct3d
    }

    if ($Package -in @("Exe", "Both")) {
        & $Python -m PyInstaller -y --workpath "$work\exe-build" --distpath "$work\exe-dist" `
            serp3d.spec -- --embedded-renderers $vulkan $direct3d
        if ($LASTEXITCODE -ne 0) { throw "Could not freeze the standalone ARM64 EXE" }
        $exe = Join-Path $work.FullName "exe-dist\Serpentine3D-Portable-arm64.exe"
        & .\selftest.ps1 -Exe $exe -CheckRenderer
        & .\selftest.ps1 -Exe $exe -CheckRenderer -Direct3D
        $out = New-Item -ItemType Directory -Force (Join-Path $PSScriptRoot "Output")
        Move-Item -LiteralPath $exe -Destination $out.FullName -Force
    }
} finally {
    Pop-Location
    $workPath = (Resolve-Path -LiteralPath $work.FullName).Path
    if ([IO.Path]::GetDirectoryName($workPath) -eq (Resolve-Path -LiteralPath $env:TEMP).Path) {
        Remove-Item -LiteralPath $workPath -Recurse -Force -ErrorAction SilentlyContinue
    }
}
