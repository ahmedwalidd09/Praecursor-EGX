$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PyInstaller = Join-Path $RepoRoot ".venv-desktop\Scripts\pyinstaller.exe"
$PythonExe = Join-Path $RepoRoot ".venv-desktop\Scripts\python.exe"
$Spec = Join-Path $RepoRoot "packaging\desktop\praecursor.spec"
$DistRoot = Join-Path $RepoRoot "dist"
$StagingRoot = Join-Path $RepoRoot "build\dist_staging"
$StagingDir = Join-Path $StagingRoot "Praecursor"
$DistDir = Join-Path $DistRoot "Praecursor"
$BackupDir = Join-Path $DistRoot "Praecursor.prev"
$WorkDir = Join-Path $RepoRoot "build\pyinstaller"

if (-not (Test-Path $PyInstaller)) {
    throw "Missing PyInstaller inside .venv-desktop: $PyInstaller"
}

if (Test-Path $StagingRoot) {
    Remove-Item -Recurse -Force $StagingRoot
}
New-Item -ItemType Directory -Path $StagingRoot -Force | Out-Null

& $PyInstaller --noconfirm --clean --distpath $StagingRoot --workpath $WorkDir $Spec
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$StagedExe = Join-Path $StagingDir "Praecursor.exe"
if (-not (Test-Path $StagedExe)) {
    throw "Expected staged executable not produced: $StagedExe"
}

$Forbidden = Get-ChildItem -Path $StagingDir -Recurse -File | Where-Object {
    $_.Name -match "WebEngine|whitelist\.lic|telegram\.json|gh_dispatch\.bin|halan_oauth\.bin|tickets\.json|scalp_shadow\.json|\.db$|\.sqlite$"
}
if ($Forbidden) {
    $Names = ($Forbidden | ForEach-Object { $_.Name }) -join ", "
    throw "Forbidden artifacts found inside staged bundle: $Names"
}

$Version = (& $PythonExe -c "from praecursor.desktop import app_version; print(app_version())").Trim()
$Sha = (git -C $RepoRoot rev-parse HEAD).Trim()
$ExeHash = (Get-FileHash -Path $StagedExe -Algorithm SHA256).Hash.ToLowerInvariant()
$BuildUtc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

$BuildInfo = @{
    app = "Praecursor"
    version = $Version
    git_sha = $Sha
    built_at_utc = $BuildUtc
    exe = "Praecursor.exe"
    exe_sha256 = $ExeHash
} | ConvertTo-Json -Depth 3
Set-Content -Path (Join-Path $StagingDir "BUILD_INFO.json") -Value $BuildInfo -Encoding UTF8
Set-Content -Path (Join-Path $StagingDir "SHA256SUMS.txt") -Value "$ExeHash  Praecursor.exe" -Encoding UTF8

# Preserve previous working package during swap
if (Test-Path $BackupDir) {
    Remove-Item -Recurse -Force $BackupDir
}
if (Test-Path $DistDir) {
    Move-Item -Path $DistDir -Destination $BackupDir
}
try {
    New-Item -ItemType Directory -Path $DistRoot -Force | Out-Null
    Move-Item -Path $StagingDir -Destination $DistDir
    if (Test-Path $BackupDir) {
        Remove-Item -Recurse -Force $BackupDir
    }
} catch {
    if ((-not (Test-Path $DistDir)) -and (Test-Path $BackupDir)) {
        Move-Item -Path $BackupDir -Destination $DistDir
    }
    throw
}

$FinalExe = Join-Path $DistDir "Praecursor.exe"
Write-Host "Built native Windows package: $FinalExe (version=$Version, sha256=$ExeHash)"
