$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PyInstaller = Join-Path $RepoRoot ".venv-desktop\Scripts\pyinstaller.exe"
$Spec = Join-Path $RepoRoot "packaging\desktop\praecursor.spec"
$DistDir = Join-Path $RepoRoot "dist\Praecursor"
$WorkDir = Join-Path $RepoRoot "build\pyinstaller"

if (-not (Test-Path $PyInstaller)) {
    throw "Missing PyInstaller inside .venv-desktop: $PyInstaller"
}

if (Test-Path $DistDir) {
    Remove-Item -Recurse -Force $DistDir
}

& $PyInstaller --noconfirm --clean --distpath (Join-Path $RepoRoot "dist") --workpath $WorkDir $Spec
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$ExePath = Join-Path $DistDir "Praecursor.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected executable not produced: $ExePath"
}

$Forbidden = Get-ChildItem -Path $DistDir -Recurse -File | Where-Object {
    $_.Name -match "WebEngine|whitelist\.lic|telegram\.json|\.db$"
}
if ($Forbidden) {
    $Names = ($Forbidden | ForEach-Object { $_.Name }) -join ", "
    throw "Forbidden artifacts found inside packaged bundle: $Names"
}

Write-Host "Built native Windows package: $ExePath"
