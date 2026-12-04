$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$exePath = Join-Path $repoRoot 'dist\Praecursor\Praecursor.exe'
$iconPath = Join-Path $repoRoot 'src\praecursor\desktop\resources\praecursor.ico'

if (-not (Test-Path -LiteralPath $exePath)) {
    throw "Packaged desktop executable not found at $exePath. Run .\tools\build_desktop.ps1 first."
}

$workDir = Join-Path $env:LOCALAPPDATA 'Praecursor'
$settingsDir = Join-Path $workDir 'settings'
if (-not (Test-Path -LiteralPath $settingsDir)) {
    New-Item -ItemType Directory -Path $settingsDir -Force | Out-Null
}
# Validate existing repository device license against this workstation before migrating
$repoLicense = Join-Path $repoRoot 'data\whitelist.lic'
$userLicense = Join-Path $settingsDir 'whitelist.lic'
if ((Test-Path -LiteralPath $repoLicense) -and (-not (Test-Path -LiteralPath $userLicense))) {
    $venvPython = Join-Path $repoRoot '.venv-desktop\Scripts\python.exe'
    if (Test-Path -LiteralPath $venvPython) {
        $validLic = & $venvPython -c "import sys; from pathlib import Path; from praecursor.security.access_gate import is_machine_whitelisted; print('VALID' if is_machine_whitelisted(Path(sys.argv[1])) else 'INVALID')" $repoLicense
        if ($validLic -eq 'VALID') {
            Copy-Item -LiteralPath $repoLicense -Destination $userLicense -Force
            Write-Output "Validated and migrated workstation license to $userLicense"
        } else {
            Write-Warning "Existing repository whitelist.lic is not valid for this workstation; skipping migration."
        }
    }
}

$desktopPath = [Environment]::GetFolderPath('Desktop')
$startMenuPath = Join-Path ([Environment]::GetFolderPath('Programs')) 'Praecursor'
if (-not (Test-Path -LiteralPath $startMenuPath)) {
    New-Item -ItemType Directory -Path $startMenuPath -Force | Out-Null
}

$shell = New-Object -ComObject WScript.Shell
$targets = @(
    (Join-Path $desktopPath 'Praecursor EGX.lnk'),
    (Join-Path $startMenuPath 'Praecursor.lnk')
)

foreach ($lnkPath in $targets) {
    $shortcut = $shell.CreateShortcut($lnkPath)
    $shortcut.TargetPath = $exePath
    $shortcut.Arguments = ''
    $shortcut.WorkingDirectory = $workDir
    $shortcut.Description = 'Open Praecursor EGX native desktop workspace'
    if (Test-Path -LiteralPath $iconPath) {
        $shortcut.IconLocation = "$iconPath,0"
    } else {
        $shortcut.IconLocation = "$exePath,0"
    }
    $shortcut.WindowStyle = 1
    $shortcut.Save()
    Write-Output "Installed shortcut: $lnkPath -> $exePath"
}
