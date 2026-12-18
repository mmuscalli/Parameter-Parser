# Builds the Windows app and its installer (run from the repository root, in PowerShell):
#
#   packaging\build_windows.ps1                       -> dist\RUMMAGED\ and dist\RUMMAGED-<version>-windows-x64-setup.exe
#   packaging\build_windows.ps1 -Python C:\venv\Scripts\python.exe
#
# Needs: Python 3.12 (x64) with the package installed: pip install -c packaging\constraints-x86_64.txt -e ".[gui,build]"
# (the same versions as the macOS builds; the macOS-only packages are skipped by their markers), and Inno Setup 6
# (ISCC.exe; https://jrsoftware.org/isinfo.php, or: choco install innosetup).
#
# Steps: PyInstaller (packaging\parameter_extractor.spec) -> the app's self-check through rummaged-cli.exe, with a time
# limit (a build that hangs or fails never becomes an installer) -> Inno Setup (packaging\windows_installer.iss).
# Signing (Authenticode) is not set up yet: both the exes and the installer are unsigned.
param(
    [string]$Python = "",
    [int]$CheckSeconds = 300
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not $Python) {
    $Python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
}
$version = & $Python -c "import parameter_extractor; print(parameter_extractor.__version__)"
if ($LASTEXITCODE -ne 0) { throw "the package isn't installed for $Python" }
$bits = & $Python -c "import struct; print(struct.calcsize('P') * 8)"
if ($bits -ne "64") { throw "$Python is a $bits-bit Python: the build needs 64-bit" }
Write-Host "Building RUMMAGED $version for Windows with $Python"

# 1. the app folder
& $Python -m PyInstaller --noconfirm --clean packaging\parameter_extractor.spec --distpath dist --workpath build\windows
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$app = "dist\RUMMAGED"
foreach ($exe in "RUMMAGED.exe", "rummaged-cli.exe") {
    if (-not (Test-Path "$app\$exe")) { throw "$app\$exe is missing" }
}

# 2. the self-check, with a time limit
$log = "build\windows\self_check.txt"
$env:PARAMETER_EXTRACTOR_NO_KEYCHAIN = "1"
$proc = Start-Process -FilePath "$app\rummaged-cli.exe" -ArgumentList "--self-check" -NoNewWindow -PassThru `
    -RedirectStandardOutput $log -RedirectStandardError "$log.err"
if (-not $proc.WaitForExit($CheckSeconds * 1000)) {
    $proc.Kill()
    throw "the self-check didn't finish in $CheckSeconds s"
}
Get-Content $log, "$log.err" | Write-Host
if ($proc.ExitCode -ne 0) { throw "the self-check failed (exit $($proc.ExitCode))" }
Remove-Item Env:PARAMETER_EXTRACTOR_NO_KEYCHAIN

# 3. the installer
$iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
              "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found" }
# the testers' note shown before installing: the version filled in, saved with a UTF-8 byte-order mark (Inno Setup
# reads a text file without one in the legacy code page)
New-Item -ItemType Directory -Force build\windows | Out-Null
$note = [IO.File]::ReadAllText((Resolve-Path "packaging\TESTER_NOTE_WINDOWS.txt")).Replace("<version>", $version)
[IO.File]::WriteAllText((Join-Path (Get-Location) "build\windows\TESTER_NOTE.txt"), $note, (New-Object Text.UTF8Encoding $true))
& $iscc "/DAppVersion=$version" "/DSourceDir=..\$app" "/DOutputDir=..\dist" "/DInfoFile=..\build\windows\TESTER_NOTE.txt" `
    packaging\windows_installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
$setup = "dist\RUMMAGED-$version-windows-x64-setup.exe"
$hash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
Write-Host "`n$setup  ($([math]::Round((Get-Item $setup).Length / 1MB)) MB)`nSHA-256 $hash"
