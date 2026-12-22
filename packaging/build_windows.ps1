# Build Logger.exe, a portable .zip and an installer.  Needs 64-bit Python 3.13
# and, for the installer, Inno Setup 6 (https://jrsoftware.org/isdl.php).
#
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
function Must { if ($LASTEXITCODE) { throw "The last command failed ($LASTEXITCODE)" } }

python -m venv build\venv; Must
$py = 'build\venv\Scripts\python.exe'
& $py -m pip install -q --disable-pip-version-check -r packaging\requirements.txt; Must
& $py packaging\licenses.py; Must
Remove-Item -Recurse -Force build\pyi, dist\Logger -ErrorAction SilentlyContinue
& $py -m PyInstaller --noconfirm --log-level WARN --workpath build\pyi --distpath dist packaging\logger.spec; Must

if (Get-ChildItem dist\Logger -Recurse -Include *.db, *.sqlite*) { throw 'A database is in the build' }
$version = (Get-Item dist\Logger\Logger.exe).VersionInfo.ProductVersion
$zip = "dist\Logger-$version-Windows-x64-portable.zip"
Compress-Archive -Force -Path dist\Logger -DestinationPath $zip

$iscc = @((Get-Command iscc -ErrorAction SilentlyContinue).Source, "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
  Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if ($iscc) { & $iscc /Q "/DAppVersion=$version" packaging\logger.iss; Must }
else { Write-Warning 'Inno Setup 6 was not found, so no installer was made.' }

Get-ChildItem dist -File -Include *.zip, *.exe -Recurse -Depth 0 | ForEach-Object {
  $line = '{0}  {1}' -f (Get-FileHash $_ -Algorithm SHA256).Hash.ToLower(), $_.Name
  $line; Set-Content "$($_.FullName).sha256" $line
}
