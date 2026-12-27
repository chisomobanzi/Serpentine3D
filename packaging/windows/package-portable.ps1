# Package and self-test the existing PyInstaller onedir bundle.
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("x86_64", "arm64")]
    [string]$Architecture,
    [string]$OpenGLDirectory,
    [string]$Direct3DDirectory,
    [string]$BundleDirectory = (Join-Path $PSScriptRoot "dist\serp3d")
)
$ErrorActionPreference = "Stop"

$bundle = (Resolve-Path -LiteralPath $BundleDirectory).Path
function Assert-PeArchitecture([string]$Path) {
    $expectedMachine = @{ x86_64 = 0x8664; arm64 = 0xAA64 }[$Architecture]
    $binary = New-Object System.IO.BinaryReader ([System.IO.File]::OpenRead($Path))
    try {
        if ($binary.ReadUInt16() -ne 0x5A4D) { throw "$Path is not a Windows binary" }
        $binary.BaseStream.Position = 0x3C
        $binary.BaseStream.Position = $binary.ReadUInt32()
        if ($binary.ReadUInt32() -ne 0x4550 -or $binary.ReadUInt16() -ne $expectedMachine) {
            throw "$Path does not target $Architecture"
        }
    } finally {
        $binary.Dispose()
    }
}

Assert-PeArchitecture (Join-Path $bundle "serp3d.exe")
foreach ($extension in Get-ChildItem -LiteralPath $bundle -Recurse -Filter "*.pyd" -File) {
    Assert-PeArchitecture $extension.FullName
}
if ($OpenGLDirectory) {
    $OpenGLDirectory = (Resolve-Path -LiteralPath $OpenGLDirectory).Path
    Assert-PeArchitecture (Join-Path $OpenGLDirectory "opengl32.dll")
}
if ($Direct3DDirectory) {
    $Direct3DDirectory = (Resolve-Path -LiteralPath $Direct3DDirectory).Path
    Assert-PeArchitecture (Join-Path $Direct3DDirectory "opengl32.dll")
}

$out = New-Item -ItemType Directory -Force (Join-Path $PSScriptRoot "Output")
# Keep the staging path short for Windows PowerShell's path length limit.
$stage = New-Item -ItemType Directory (Join-Path $out.FullName ([System.IO.Path]::GetRandomFileName()))
$name = "Serpentine3D-Portable-$Architecture.zip"
try {
    $app = Join-Path $stage.FullName "Serpentine3D"
    Copy-Item -LiteralPath $bundle -Destination $app -Recurse
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "..\..\LICENSE") -Destination $app
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "portable-readme.txt") -Destination (Join-Path $app "README.txt")
    if ($OpenGLDirectory) {
        Copy-Item -LiteralPath $OpenGLDirectory -Destination (Join-Path $app "graphics") -Recurse
    }
    if ($Direct3DDirectory) {
        Copy-Item -LiteralPath $Direct3DDirectory -Destination (Join-Path $app "graphics-direct3d") -Recurse
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot "launch-with-direct3d.cmd") -Destination $app
    }

    $zip = Join-Path $stage.FullName $name
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory($app, $zip, "Optimal", $true)
    $extracted = Join-Path $stage.FullName "check"
    [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $extracted)
    $exe = Join-Path $extracted "Serpentine3D\serp3d.exe"
    & (Join-Path $PSScriptRoot "selftest.ps1") -Exe $exe
    if ($Direct3DDirectory) {
        & (Join-Path $PSScriptRoot "selftest.ps1") -Exe $exe -Direct3D
    }

    $destination = Join-Path $out.FullName $name
    Move-Item -LiteralPath $zip -Destination $destination -Force
    Write-Host "PORTABLE ZIP OK: $destination"
} finally {
    $stagePath = (Resolve-Path -LiteralPath $stage.FullName).Path
    if ([System.IO.Path]::GetDirectoryName($stagePath) -eq $out.FullName) {
        # Windows can hold DLLs open briefly after the extracted app exits.
        for ($attempt = 0; $attempt -lt 3; $attempt++) {
            try {
                Remove-Item -LiteralPath $stagePath -Recurse -Force
                break
            } catch {
                if ($attempt -eq 2) {
                    Write-Warning "Could not remove the portable build's temporary files in $stagePath"
                    break
                }
                Start-Sleep -Seconds 1
            }
        }
    }
}
