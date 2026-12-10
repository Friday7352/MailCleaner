# Mail Cleaner updater. Run by the "Mail Cleaner Updater" scheduled task, which the installer creates to run
# with administrator rights without a UAC prompt, so an update can be started from the dashboard (even from
# a phone). The app downloads and verifies the new installer, writes update\pending.json, then starts the task.
#
# This script checks the installer again (same file, same SHA-256, inside the data folder), runs it silently
# (it stops Mail Cleaner and keeps every setting and earlier installer choice), then starts Mail Cleaner again
# as the signed-in user, not as administrator.
$ErrorActionPreference = "Continue"
$DataDir = Join-Path $env:ProgramData "Mail Cleaner"
$UpdateDir = Join-Path $DataDir "update"
$Pending = Join-Path $UpdateDir "pending.json"
$LogDir = Join-Path $DataDir "logs"
$Log = Join-Path $LogDir "updater.log"

function Log($msg) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    Add-Content -Path $Log -Value ("{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg)
}

function Start-App {
    # Through Explorer, so the app runs as the normal signed-in user rather than elevated.
    $lnk = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\Mail Cleaner.lnk"
    if (Test-Path $lnk) { Start-Process explorer.exe -ArgumentList "`"$lnk`""; return }
    $pyw = Join-Path $env:ProgramFiles "Mail Cleaner\.venv\Scripts\pythonw.exe"
    if (Test-Path $pyw) { Start-Process $pyw -ArgumentList "-m mailcleaner tray" }
}

if (-not (Test-Path $Pending)) { Log "Nothing to do: no pending update."; exit 0 }
try {
    $job = Get-Content $Pending -Raw | ConvertFrom-Json
} catch {
    Log "pending.json is unreadable: $($_.Exception.Message)"
    Remove-Item $Pending -Force -ErrorAction SilentlyContinue
    exit 1
}

$installer = [IO.Path]::GetFullPath([string]$job.installer)
$root = [IO.Path]::GetFullPath($UpdateDir) + "\"
if (-not $installer.StartsWith($root, [StringComparison]::OrdinalIgnoreCase) -or $installer -notmatch '\.exe$') {
    Log "Refused: the installer path isn't in the update folder: $installer"
    Remove-Item $Pending -Force -ErrorAction SilentlyContinue
    exit 1
}
if (-not (Test-Path $installer)) { Log "Refused: $installer is missing."; Remove-Item $Pending -Force; exit 1 }
$hash = (Get-FileHash -Algorithm SHA256 -Path $installer).Hash.ToLower()
if ($hash -ne ([string]$job.sha256).ToLower()) {
    Log "Refused: checksum mismatch for $installer"
    Remove-Item $Pending, $installer -Force -ErrorAction SilentlyContinue
    exit 1
}

Remove-Item $Pending -Force -ErrorAction SilentlyContinue   # never run the same update twice
Log "Installing Mail Cleaner $($job.version) (from $($job.from))"
$p = Start-Process -FilePath $installer -ArgumentList "/S" -Wait -PassThru
Log "Installer finished with exit code $($p.ExitCode)"
Remove-Item $installer -Force -ErrorAction SilentlyContinue
Get-ChildItem $UpdateDir -Filter "*.part" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Start-App
Log "Mail Cleaner started again"
exit 0
