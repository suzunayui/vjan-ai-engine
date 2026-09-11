param(
    [ValidatePattern('^\d+\.\d+\.\d+\.0$')][string]$Version = '1.0.1.0',
    [string]$Source,
    [string]$CertificateThumbprint = ''
)
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
if (!$Source) { $Source = Join-Path $repoRoot 'Release/MortalLocalCPU-1.0.1.0' }
$source = [IO.Path]::GetFullPath($Source)
$packageRoot = Join-Path $repoRoot 'Packaging/MortalAI'
# A fresh directory avoids stale files without deleting any existing build.
$out = Join-Path $packageRoot ('Out/' + $Version + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$layout = Join-Path $out 'layout'
New-Item -ItemType Directory -Force $layout,"$layout/Assets","$layout/AppData","$layout/AppData/licenses" | Out-Null
$sdk = & "$repoRoot/Tools/Store/Install-MsixTools.ps1" | Where-Object { $_ -like 'MSIX_TOOLS_READY *' } | Select-Object -First 1
if (!$sdk) { throw 'Windows SDK tools unavailable' }
$sdk = $sdk.Substring('MSIX_TOOLS_READY '.Length)

# Encode the approved artwork at the Windows icon sizes; keep the original untouched.
Add-Type -AssemblyName System.Drawing
$original = [Drawing.Image]::FromFile("$packageRoot/Artwork/vjan-ai-icon-v1.png")
function Save-IconPng([int]$size,[string]$destination) {
    $bitmap = New-Object Drawing.Bitmap $size,$size
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $graphics.DrawImage($original,0,0,$size,$size)
        $bitmap.Save($destination,[Drawing.Imaging.ImageFormat]::Png)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
}
try {
    Save-IconPng 44 "$layout/Assets/Square44x44Logo.png"
    Save-IconPng 150 "$layout/Assets/Square150x150Logo.png"
    Save-IconPng 50 "$layout/Assets/StoreLogo.png"
    Save-IconPng 256 "$out/icon-256.png"
    Save-IconPng 300 "$out/StoreListing-300.png"
} finally { $original.Dispose() }
$png = [IO.File]::ReadAllBytes("$out/icon-256.png")
$ico = [IO.BinaryWriter]::new([IO.File]::Create("$out/app.ico"))
try {
    $ico.Write([uint16]0); $ico.Write([uint16]1); $ico.Write([uint16]1)
    $ico.Write([byte]0); $ico.Write([byte]0); $ico.Write([byte]0); $ico.Write([byte]0)
    $ico.Write([uint16]1); $ico.Write([uint16]32); $ico.Write([uint32]$png.Length); $ico.Write([uint32]22); $ico.Write($png)
} finally { $ico.Dispose() }
& robocopy $source "$layout/AppData" /E /XD __pycache__ /XF '*.pyc' '*.pdb' /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw 'Runtime copy failed' }
Copy-Item "$PSScriptRoot/app.py","$PSScriptRoot/backend.py","$PSScriptRoot/README.md" "$layout/AppData"
Copy-Item "$layout/Assets/Square150x150Logo.png" "$layout/AppData/app-icon.png"
$windres = "$repoRoot/.validation/Mortal/toolchain/mingw64/bin/windres.exe"
$gcc = "$repoRoot/.validation/Mortal/toolchain/mingw64/bin/gcc.exe"
$icoPath = (Join-Path $out 'app.ico').Replace('\','/')
[IO.File]::WriteAllText("$out/icon.rc", '1 ICON "' + $icoPath + '"')
& $windres -i "$out/icon.rc" -o "$out/icon.o"
if ($LASTEXITCODE -ne 0) { throw 'Icon resource compilation failed' }
& $gcc "$PSScriptRoot/launcher.c" "$out/icon.o" -o "$layout/AppData/MortalLocal.exe" -municode -mwindows -O2 -Wall
if ($LASTEXITCODE -ne 0) { throw 'Launcher build failed' }

# Keep the exact engine source and our modifications alongside the executable.
& git -C "$repoRoot/.validation/Mortal/upstream" archive --format=zip --output="$layout/AppData/licenses/Mortal-upstream-source.zip" HEAD
if ($LASTEXITCODE -ne 0) { throw 'Source archive failed' }
Copy-Item "$PSScriptRoot/LICENSE" "$layout/AppData/licenses/VjanAI-AGPL-3.0.txt"
$ownSource = Join-Path $layout 'AppData/licenses/VjanAI-source'
New-Item -ItemType Directory -Force $ownSource | Out-Null
Copy-Item "$PSScriptRoot/*.py","$PSScriptRoot/*.ps1","$PSScriptRoot/*.c","$PSScriptRoot/README.md","$PSScriptRoot/LICENSE" $ownSource
Copy-Item "$repoRoot/Tools/Mortal/export_inference.py","$repoRoot/Tools/Mortal/compare.py" $ownSource
Copy-Item "$packageRoot/AppxManifest.xml" $ownSource
& "$source/python/python.exe" -c "import importlib.metadata as m,json; print(json.dumps(sorted([{'name':d.metadata['Name'],'version':d.version} for d in m.distributions()],key=lambda d:d['name'].lower())))" | Set-Content "$layout/AppData/licenses/python-packages.json" -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw 'Dependency inventory failed' }
Copy-Item "$packageRoot/RELEASE-NOTES.md" "$layout/AppData/licenses/RELEASE-NOTES.md"

[xml]$manifest = Get-Content "$packageRoot/AppxManifest.xml" -Raw -Encoding UTF8
$manifest.Package.Identity.Version = $Version
$manifest.Save("$layout/AppxManifest.xml")
& "$sdk/makepri.exe" createconfig /cf "$out/priconfig.xml" /dq ja-JP /pv 10.0.0 /o | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'PRI config failed' }
& "$sdk/makepri.exe" new /pr $layout /cf "$out/priconfig.xml" /mn "$layout/AppxManifest.xml" /of "$layout/resources.pri" /in ExampleVjanAI /o | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'PRI generation failed' }
$msix = Join-Path $out "Example.VjanAI_${Version}_x64.msix"
& "$sdk/makeappx.exe" pack /d $layout /p $msix /o > "$out/makeappx.log"
if ($LASTEXITCODE -ne 0) { throw "MSIX validation/packing failed; see $out/makeappx.log" }
& "$sdk/signtool.exe" sign /fd SHA256 /sha1 $CertificateThumbprint $msix | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'MSIX signing failed' }
Get-FileHash $msix -Algorithm SHA256 | Format-List | Out-File "$out/SHA256.txt"
Write-Output "MSIX_READY $msix"
Write-Output "MSIX_SIZE_MB $([math]::Round((Get-Item $msix).Length / 1MB,1))"
Write-Output "LAYOUT_READY $layout"
Write-Output 'Signed with the existing developer certificate; Store acceptance and license review are separate checks.'
Set-Content "$packageRoot/latest-build.txt" -Value $out -Encoding utf8
