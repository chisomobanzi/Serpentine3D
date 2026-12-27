# Builds a Windows installer, portable ZIP, or both from the same PyInstaller bundle.
# Run from this directory in a venv that has serpentine3d installed:
#   powershell -ExecutionPolicy Bypass -File build-installer.ps1
param(
    [string]$Python = "python",
    [ValidateSet("Installer", "Portable", "Both")]
    [string]$Package = "Installer",
    [string]$OpenGLDirectory,
    [string]$Direct3DDirectory
)
$ErrorActionPreference = "Stop"

$platform = & $Python -c "import sysconfig; print(sysconfig.get_platform())"
if ($LASTEXITCODE -ne 0 -or $platform -notin @("win-amd64", "win-arm64")) {
    throw "Use x86-64 or ARM64 Windows Python to build Serpentine3D."
}
if ($Package -ne "Portable" -and $platform -ne "win-amd64") {
    throw "Use x86-64 Python for the Inno Setup installer, or select -Package Portable."
}
if ($Package -ne "Installer") {
    $architecture = @{ "win-amd64" = "x86_64"; "win-arm64" = "arm64" }[$platform]
    if (-not ($OpenGLDirectory -or $Direct3DDirectory)) {
        $renderers = Join-Path $env:TEMP "Serpentine3D-Renderers"
        & (Join-Path $PSScriptRoot "fetch-portable-renderers.ps1") -Architecture $architecture -Directory $renderers
        $OpenGLDirectory = Join-Path $renderers "zink-$architecture"
        $Direct3DDirectory = Join-Path $renderers "d3d12-$architecture"
    }
}

& $Python -c "import PyInstaller"
if ($LASTEXITCODE -ne 0) {
    & $Python -m pip install --quiet pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "Could not install PyInstaller" }
}
# setuptools stages the package into the repo's build/ and never takes
# anything out again, so a rename leaves the old tree there to be installed
# alongside the new one. The Remove-Item below clears PyInstaller's workspace
# in this directory, which is a different build\ entirely.
Remove-Item ..\..\build -Recurse -Force -ErrorAction SilentlyContinue
# PyInstaller cannot trace PEP 660 editable installs - make sure the
# package is present as real files in site-packages
& $Python -m pip install --quiet --force-reinstall --no-deps ..\..
if ($LASTEXITCODE -ne 0) { throw "Could not install Serpentine3D into the build environment" }
# a failed run leaves a poisoned Analysis-00.toc that later runs reuse;
# always start from a clean workspace
Remove-Item build, dist -Recurse -Force -ErrorAction SilentlyContinue
& $Python -m PyInstaller --clean -y serp3d.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Write-Host "=== bundle selftest ==="
& (Join-Path $PSScriptRoot "selftest.ps1") -Exe ".\dist\serp3d\serp3d.exe"

if ($Package -ne "Installer") {
    & (Join-Path $PSScriptRoot "package-portable.ps1") -Architecture $architecture `
        -OpenGLDirectory $OpenGLDirectory -Direct3DDirectory $Direct3DDirectory
    if ($Package -eq "Portable") { return }
}

$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { $iscc = "$env:ProgramFiles\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $iscc)) { throw "Inno Setup 6 not found - install from jrsoftware.org" }
& $iscc installer.iss
if ($LASTEXITCODE -ne 0) { throw "ISCC failed" }

# ISCC leaves Inno's 60-space placeholders after every version string, and
# SignPath compares ProductName and the rest exactly (see trim_version_info.py)
& $Python trim_version_info.py ".\Output\Serpentine3D-Setup-x86_64.exe"
if ($LASTEXITCODE -ne 0) { throw "Could not trim the installer's version strings" }

# Read them back the way Windows does, so a wrong name fails here rather
# than as a rejected signing request
$version = & $Python make_version_info.py --version
if ($LASTEXITCODE -ne 0 -or -not $version) { throw "Could not read the version" }
$info = (Get-Item ".\Output\Serpentine3D-Setup-x86_64.exe").VersionInfo
if ($info.ProductName -cne 'Serpentine3D' -or
    $info.CompanyName -cne 'Chisomo Banzi' -or
    $info.ProductVersion -cne $version) {
    throw ("Installer version info is not exact: ProductName='{0}' CompanyName='{1}' ProductVersion='{2}' (expected '{3}')" -f
        $info.ProductName, $info.CompanyName, $info.ProductVersion, $version)
}

$out = Get-Item ".\Output\Serpentine3D-Setup-x86_64.exe"
Write-Host ("INSTALLER OK: {0} ({1:N0} MB)" -f $out.FullName, ($out.Length / 1MB))
