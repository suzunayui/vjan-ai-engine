param(
    [string]$ToolsDir,
    [ValidatePattern('^\d+\.\d+\.\d+(\.\d+)?$')]
    [string]$Version,
    [switch]$Force
)
$ErrorActionPreference = 'Stop'
# Windows SDK command line tools (makeappx/makepri/signtool) without an administrator
# install: Microsoft.Windows.SDK.BuildTools is a plain NuGet payload.

function Resolve-MsixTools {
    param([string]$Hint)
    $candidates = @()
    if ($Hint) { $candidates += $Hint }
    if ($env:MAHJONG_MSIX_TOOLS) { $candidates += $env:MAHJONG_MSIX_TOOLS }
    $kits = 'C:\Program Files (x86)\Windows Kits\10\bin'
    if (Test-Path -LiteralPath $kits) {
        $candidates += Get-ChildItem -LiteralPath $kits -Directory | ForEach-Object { $_.FullName + '\x64' }
    }
    $cached = Join-Path $env:LOCALAPPDATA 'FourPlayerMahjong\MsixTools'
    if (Test-Path -LiteralPath $cached) {
        $candidates += Get-ChildItem -LiteralPath $cached -Directory | Sort-Object Name -Descending | ForEach-Object { $_.FullName + '\x64' }
    }
    foreach ($c in $candidates) {
        if ($c -and (Test-Path -LiteralPath (Join-Path $c 'makeappx.exe'))) { return (Resolve-Path -LiteralPath $c).Path }
    }
    return $null
}

$tools = Resolve-MsixTools -Hint $ToolsDir
if ($tools -and -not $Force) {
    Write-Output "MSIX_TOOLS_READY $tools"
    return
}

$index = 'https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.buildtools/index.json'
$versions = (Invoke-RestMethod -Uri $index).versions | Where-Object { $_ -match '^\d+\.\d+\.\d+(\.\d+)?$' }
$latest = $versions | Sort-Object { [version]$_ } -Descending | Select-Object -First 1
if (-not $latest) { throw 'No stable Microsoft.Windows.SDK.BuildTools version found on nuget.org.' }

$destination = Join-Path $env:LOCALAPPDATA "FourPlayerMahjong\MsixTools\$latest\x64"
$work = Join-Path $env:TEMP "msixtools-$latest"
New-Item -ItemType Directory -Force -Path $destination, $work | Out-Null
$nupkg = Join-Path $work 'buildtools.zip'
$url = "https://www.nuget.org/api/v2/package/Microsoft.Windows.SDK.BuildTools/$latest"
Write-Output "DOWNLOADING $url"
Invoke-WebRequest -Uri $url -OutFile $nupkg -UseBasicParsing
Expand-Archive -LiteralPath $nupkg -DestinationPath $work -Force
# The package ships arm64/x86/x64; take x64 (arm64 binaries would be unrunnable here).
$found = Get-ChildItem -LiteralPath $work -Recurse -Filter makeappx.exe |
    Where-Object { $_.Directory.Name -eq 'x64' } | Select-Object -First 1
if (-not $found) { throw 'x64 makeappx.exe missing from the downloaded package.' }
$source = $found.DirectoryName
foreach ($name in 'makeappx.exe', 'makepri.exe', 'signtool.exe') {
    if (-not (Test-Path -LiteralPath (Join-Path $source $name))) { throw "$name missing from $source" }
}
Copy-Item -Path (Join-Path $source '*') -Destination $destination -Recurse -Force
# Confirm we landed on x64 binaries (IMAGE_FILE_MACHINE_AMD64) before trusting the cache.
$probe = New-Object byte[] 4096
$stream = [IO.File]::OpenRead((Join-Path $destination 'makeappx.exe'))
[void]$stream.Read($probe, 0, 4096)
$stream.Close()
if ([BitConverter]::ToUInt16($probe, [BitConverter]::ToInt32($probe, 60) + 4) -ne 0x8664) {
    throw 'Installed makeappx.exe is not x64. Refusing to cache a package that cannot run here.'
}
Remove-Item -LiteralPath $work -Recurse -Force
$ready = Resolve-MsixTools -Hint $ToolsDir
if (-not $ready) { throw "Installed but not discoverable under $destination" }
Write-Output "MSIX_TOOLS_READY $ready"
