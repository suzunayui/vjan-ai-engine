$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path "$PSScriptRoot/../..").Path
$work = Join-Path $repoRoot '.validation/Mortal'
$destination = Join-Path $repoRoot 'Release/MortalLocal'
$pythonBase = & "$work/venv/Scripts/python.exe" -c 'import sys; print(sys.base_prefix)'
New-Item -ItemType Directory -Force $destination,"$destination/vendor","$destination/native","$destination/models","$destination/licenses" | Out-Null
Copy-Item "$PSScriptRoot/app.py","$PSScriptRoot/backend.py","$PSScriptRoot/README.md" $destination
Copy-Item "$work/upstream/mortal/model.py","$work/upstream/mortal/engine.py","$work/upstream/mortal/libriichi.pyd" "$destination/vendor"
Copy-Item "$work/upstream/LICENSE" "$destination/licenses/Mortal-LICENSE"
Copy-Item "$work/models/298k-LICENSE","$work/models/582500-LICENSE","$work/models/298k-README.md","$work/models/582500-README.md" "$destination/licenses"
Copy-Item "$work/toolchain/mingw64/bin/libgcc_s_seh-1.dll","$work/toolchain/mingw64/bin/libwinpthread-1.dll" "$destination/native"
$entries = @{}
foreach ($name in @('298k','582500')) {
    $file = "mortal_${name}_inference.pth"
    Copy-Item "$work/models/$file" "$destination/models/$file"
    $entries[$name] = @{file=$file; sha256=(Get-FileHash "$destination/models/$file").Hash.ToLowerInvariant()}
}
$entries | ConvertTo-Json | Set-Content "$destination/models/manifest.json" -Encoding utf8
& "$work/toolchain/mingw64/bin/gcc.exe" "$PSScriptRoot/launcher.c" -o "$destination/MortalLocal.exe" -municode -mwindows -O2 -Wall
if ($LASTEXITCODE -ne 0) { throw 'Launcher build failed' }
& robocopy $pythonBase "$destination/python" /E /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw 'Python runtime copy failed' }
& robocopy "$work/venv/Lib/site-packages" "$destination/python/Lib/site-packages" /E /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw 'Python packages copy failed' }
# Launch from any working directory, without a console window.
$launcher = @'
Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
folder = fs.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = folder
shell.Run Chr(34) & folder & "\python\pythonw.exe" & Chr(34) & " " & Chr(34) & folder & "\app.py" & Chr(34), 0, False
'@
$launcher | Set-Content "$destination/Start-Mortal.vbs" -Encoding ascii
Write-Output "Built: $destination"
