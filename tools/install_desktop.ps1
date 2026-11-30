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
# Preserve existing authorized device license when migrating from legacy repo launcher
$repoLicense = Join-Path $repoRoot 'data\whitelist.lic'
$userLicense = Join-Path $settingsDir 'whitelist.lic'
if ((Test-Path -LiteralPath $repoLicense) -and (-not (Test-Path -LiteralPath $userLicense))) {
    Copy-Item -LiteralPath $repoLicense -Destination $userLicense -Force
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
