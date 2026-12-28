# Stage the pinned app-local Mesa renderers and their license notices.
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("x86_64", "arm64")]
    [string]$Architecture,
    [Parameter(Mandatory = $true)]
    [string]$Directory
)
$ErrorActionPreference = "Stop"

$version = "26.3.3"
$release = "https://github.com/mmozeiko/build-mesa/releases"
$source = "https://archive.mesa3d.org/mesa-$version.tar.xz"
$platform = @{ x86_64 = "x64"; arm64 = "arm64" }[$Architecture]
$hashes = @{
    "zink-x64" = "1c6871d0593889495bf18f7d7d4701755ada7e16af5cd5dcd4364089689c577e"
    "zink-arm64" = "069aa4d65a5dfcca7db29483b4db34c27925c49dbab0c4a41ecde2cfc44fcbf9"
    "d3d12-x64" = "9691c350b4b8ec3d697a61dfcc08d7193d317713432aa729be51b67f86ec1abc"
    "d3d12-arm64" = "8b2dd26b6121f84059f41fa284f32466f28409ea1f1721e38abfc69a3071885b"
}
$cache = (New-Item -ItemType Directory -Force $Directory).FullName

function Get-Archive([string]$Url, [string]$Hash) {
    $file = Join-Path $cache ($Url.Split("/")[-1])
    if ((Test-Path -LiteralPath $file -PathType Leaf) -and
        (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -eq $Hash) {
        return $file
    }
    # Only publish a complete, verified download. A cache left by an older
    # interrupted build is replaced on the next successful fetch.
    $partial = Join-Path $cache ([IO.Path]::GetRandomFileName())
    try {
        & curl.exe -fsSL --retry 2 -o $partial $Url
        if ($LASTEXITCODE -ne 0) { throw "Could not download $Url" }
        if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -ne $Hash) {
            throw "Unexpected SHA-256 for $Url"
        }
        Move-Item -LiteralPath $partial -Destination $file -Force
    } finally {
        Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
    }
    return $file
}

# Only archives are reusable. Packaging copies each generated directory
# recursively, so even the license tree must start empty.
function New-Stage([string]$Name) {
    $path = Join-Path $cache "$Name-$Architecture"
    if (Test-Path -LiteralPath $path) {
        Remove-Item -LiteralPath $path -Recurse -Force
    }
    return (New-Item -ItemType Directory -Path $path).FullName
}

$sourceArchive = Get-Archive $source "36d5dd6f96244ceb3ab27e93cd20da63c8c57800151d032955d4d7adc81df025"
$stage = New-Stage "notices"
& tar.exe -xf $sourceArchive -C $stage "mesa-$version/docs/license.rst" "mesa-$version/licenses"
if ($LASTEXITCODE -ne 0) { throw "Could not extract the Mesa license notices" }
$notices = Join-Path $stage "mesa-$version"

foreach ($renderer in "zink", "d3d12") {
    $hash = $hashes["$renderer-$platform"]
    $archive = Get-Archive "$release/download/$version/mesa-$renderer-$platform-$version.7z" $hash
    $destination = New-Stage $renderer
    & tar.exe -xf $archive -C $destination opengl32.dll
    if ($LASTEXITCODE -ne 0) { throw "Could not extract $archive" }
    Copy-Item -LiteralPath "$notices/docs/license.rst" -Destination $destination -Force
    Copy-Item -LiteralPath "$notices/licenses" -Destination $destination -Recurse -Force
    @"
Mesa $version ($renderer) for Windows $Architecture

Use serp3d.exe to start with Vulkan through Zink.
Use launch-with-direct3d.cmd to select Direct3D 12.

Mesa source: $source
Binary build: $release/tag/$version
SHA-256 of $([IO.Path]::GetFileName($archive)): $hash
"@ | Set-Content -LiteralPath (Join-Path $destination "README.txt") -Encoding ASCII
}
