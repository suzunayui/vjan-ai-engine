param(
    [Parameter(Mandatory=$true)][string]$Sdk,
    [string]$Runtime,
    [string]$Version = '1.0.1.0',
    [string]$PackageName = 'Example.VjanAI',
    [string]$Publisher = 'CN=VjanAI-Development',
    [string]$CertificateThumbprint
)
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
if (!$Runtime) { $Runtime = Join-Path $root 'build/runtime' }
$out = Join-Path $root ('dist/' + $Version + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$layout = Join-Path $out 'layout'
New-Item -ItemType Directory -Force "$layout/Assets","$layout/AppData/licenses" | Out-Null
& robocopy $Runtime "$layout/AppData" /E /XD __pycache__ /XF '*.pyc' '*.pdb' /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw 'Runtime copy failed' }
# Neutral replacement artwork: original distribution branding is not required to rebuild.
Add-Type -AssemblyName System.Drawing
foreach ($item in @(@('Square44x44Logo',44),@('Square150x150Logo',150),@('StoreLogo',50))) {
    $bitmap = New-Object Drawing.Bitmap $item[1],$item[1]
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.Clear([Drawing.Color]::FromArgb(20,40,60))
        $graphics.FillEllipse([Drawing.Brushes]::Gold, $item[1]*0.2, $item[1]*0.2, $item[1]*0.6, $item[1]*0.6)
        $bitmap.Save("$layout/Assets/$($item[0]).png",[Drawing.Imaging.ImageFormat]::Png)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
}
Copy-Item "$layout/Assets/Square150x150Logo.png" "$layout/AppData/app-icon.png"
& git -C $root archive --format=zip --output="$layout/AppData/licenses/vjan-ai-engine-source.zip" HEAD
if ($LASTEXITCODE -ne 0) { throw 'Commit the source tree before packaging' }
[xml]$manifest = Get-Content "$root/packaging/AppxManifest.xml" -Raw -Encoding UTF8
$manifest.Package.Identity.Name = $PackageName
$manifest.Package.Identity.Publisher = $Publisher
$manifest.Package.Identity.Version = $Version
$manifest.Save("$layout/AppxManifest.xml")
& "$Sdk/makepri.exe" createconfig /cf "$out/priconfig.xml" /dq ja-JP /pv 10.0.0 /o | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'PRI config failed' }
& "$Sdk/makepri.exe" new /pr $layout /cf "$out/priconfig.xml" /mn "$layout/AppxManifest.xml" /of "$layout/resources.pri" /in ($PackageName.Replace('.','')) /o | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'PRI build failed' }
$msix = Join-Path $out "${PackageName}_${Version}_x64.msix"
& "$Sdk/makeappx.exe" pack /d $layout /p $msix /o | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'MSIX pack failed' }
if ($CertificateThumbprint) {
    & "$Sdk/signtool.exe" sign /fd SHA256 /sha1 $CertificateThumbprint $msix | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Signing failed' }
}
Write-Output "MSIX_READY $msix"
