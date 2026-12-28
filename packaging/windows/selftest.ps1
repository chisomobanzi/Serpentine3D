# Runs a Serpentine3D bundle's --selftest and fails unless it passed:
#   powershell -ExecutionPolicy Bypass -File selftest.ps1 -Exe <serp3d.exe>
# serp3d.exe is a windowed program, and PowerShell does not wait for one
# run with `&`: the build read the report before it was written and went
# on to compile the installer whatever the self-test said (#261).
# Start-Process -Wait waits, and the report has to say SELFTEST OK.
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [switch]$CheckRenderer,
    [switch]$Direct3D
)
$ErrorActionPreference = "Stop"

$Exe = (Resolve-Path $Exe).Path
$report = Join-Path $env:TEMP "serp3d-selftest.txt"
# a run that dies before writing its report must not pass on the last one
Remove-Item $report -ErrorAction SilentlyContinue
$arguments = @("--selftest")
if ($Direct3D) { $arguments += "--direct3d12" }
$run = Start-Process -FilePath $Exe -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
Get-Content $report -ErrorAction SilentlyContinue
if ($run.ExitCode -ne 0) { throw "selftest of $Exe exited $($run.ExitCode)" }
if (-not (Test-Path $report) -or
    -not (Select-String -Path $report -Pattern "SELFTEST OK" -SimpleMatch -Quiet)) {
    throw "selftest of $Exe failed"
}

if ($CheckRenderer) {
    $folder = if ($Direct3D) { "graphics-direct3d" } else { "graphics" }
    if ((Get-Content -LiteralPath $report) -notcontains "renderer: $folder") {
        throw "The self-test did not load $folder/opengl32.dll"
    }
}
