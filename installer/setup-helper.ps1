# Mail Cleaner installer helper. Called by Setup.exe, one step at a time:
#   -Step stop | python | ollama | model | import | network -Allow 1|0
# Exit code 0 = success. Anything else stops the install with the message printed last.
param(
    [Parameter(Mandatory = $true)][string]$Step,
    [string]$InstallDir = "$env:ProgramFiles\Mail Cleaner",
    [string]$Model = "qwen2.5:7b",
    [string]$Allow = "1"
)
# "Continue": in Windows PowerShell 5.1, "Stop" turns any stderr line from pip/winget/ollama into a fatal
# error. Native commands are checked with $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
$DataDir = Join-Path $env:ProgramData "Mail Cleaner"
$Venv = Join-Path $InstallDir ".venv"
$VenvPy = Join-Path $Venv "Scripts\python.exe"

function Say($msg) { Write-Output "  $msg" }

function Refresh-Path {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

function Find-Python {
    # Returns the path of a Python 3.11+ interpreter, or $null.
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try { $candidates += (& py -3 -c "import sys; print(sys.executable)" 2>$null) } catch {}
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        try { $candidates += (& python -c "import sys; print(sys.executable)" 2>$null) } catch {}
    }
    $candidates += Get-ChildItem "$env:ProgramFiles\Python3*\python.exe", "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }
    foreach ($c in $candidates | Where-Object { $_ -and (Test-Path $_) -and ($_ -notlike "*WindowsApps*") }) {
        $ok = & $c -c "import sys; print(1 if sys.version_info >= (3, 11) else 0)" 2>$null
        if ($ok -eq "1") { return $c }
    }
    return $null
}

function Has-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }

function Stop-MailCleaner {
    # Stop v2 (tray) and v1 (run.ps1 / scheduled task) copies so files can be replaced and the port is free.
    $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -match "mailcleaner" -and $_.ProcessId -ne $PID -and $_.Name -match "python" }
    foreach ($p in $procs) {
        Say "Stopping running Mail Cleaner (process $($p.ProcessId))"
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    $task = Get-ScheduledTask -TaskName "Mail Cleaner" -ErrorAction SilentlyContinue
    if ($task) { Stop-ScheduledTask -TaskName "Mail Cleaner" -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1
}

switch ($Step) {
    "stop" {
        Stop-MailCleaner
        exit 0
    }

    "python" {
        $py = Find-Python
        if (-not $py) {
            if (-not (Has-Winget)) {
                Write-Output "Python 3.11 or newer is needed, and winget isn't available to install it. Install Python from python.org (tick 'Add python.exe to PATH'), then run Setup again."
                exit 2
            }
            Say "Installing Python 3.12 with winget (a few minutes)..."
            & winget install -e --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements | Out-Null
            Refresh-Path
            $py = Find-Python
            if (-not $py) { Write-Output "Python was installed but can't be found yet. Restart the server and run Setup again."; exit 3 }
        }
        Say "Using Python: $py"

        if ((Test-Path $VenvPy)) {
            $ok = & $VenvPy -c "print(1)" 2>$null
            if ($ok -ne "1") { Say "Rebuilding the Python environment"; Remove-Item -Recurse -Force $Venv }
        }
        if (-not (Test-Path $VenvPy)) {
            Say "Creating the Python environment"
            & $py -m venv $Venv
            if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPy)) { Write-Output "Couldn't create the Python environment."; exit 4 }
        }
        Say "Downloading Mail Cleaner's packages (needs internet)..."
        & $VenvPy -m pip install --upgrade --disable-pip-version-check --quiet pip 2>&1 | Out-Null
        & $VenvPy -m pip install --upgrade --disable-pip-version-check --quiet --no-warn-script-location (Join-Path $InstallDir "app") 2>&1 | ForEach-Object { "  $_" }
        if ($LASTEXITCODE -ne 0) { Write-Output "Installing packages failed. Check the internet connection and run Setup again."; exit 5 }

        Say "Preparing the data folder: $DataDir"
        New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
        if (-not (Test-Path $DataDir)) { Write-Output "Couldn't create $DataDir."; exit 6 }
        $who = "$env:USERDOMAIN\$env:USERNAME"
        & icacls $DataDir /grant "${who}:(OI)(CI)M" /T /Q | Out-Null
        if ($LASTEXITCODE -ne 0) { Say "Note: couldn't adjust permissions on the data folder (icacls code $LASTEXITCODE)." }

        exit 0
    }

    "network" {
        # 2.3: the installer's "Phone and other computers on my network" checkbox.
        # The choice is handed to the app (it listens on all addresses or only on this computer) and the
        # firewall rule is added or removed to match.
        New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
        [IO.File]::WriteAllText((Join-Path $DataDir "allow_network.txt"), $Allow)  # no BOM
        Get-NetFirewallRule -DisplayName "Mail Cleaner dashboard" -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue
        if ($Allow -ne "1") { Say "Only this computer can open the dashboard (http://localhost:8765)"; exit 0 }
        Say "Allowing your phone and other computers on your network to open the dashboard (port 8765)"
        # Private address ranges only (home network and other VLANs); never the internet. Private and
        # Domain network profiles only, so it stays closed on public Wi-Fi.
        try {
            New-NetFirewallRule -DisplayName "Mail Cleaner dashboard" -Direction Inbound -Protocol TCP -LocalPort 8765 `
                -RemoteAddress @("LocalSubnet", "192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12") `
                -Profile @("Private", "Domain") -Action Allow -ErrorAction Stop | Out-Null
        } catch {
            try {
                New-NetFirewallRule -DisplayName "Mail Cleaner dashboard" -Direction Inbound -Protocol TCP -LocalPort 8765 `
                    -RemoteAddress LocalSubnet -Action Allow -ErrorAction Stop | Out-Null
            } catch { Say "Note: couldn't add the firewall rule: $($_.Exception.Message)" }
        }
        $profiles = Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq "Public" }
        if ($profiles) {
            Say "Note: Windows treats your network as Public, so the firewall still blocks other devices."
            Say "      Settings > Network & internet > your connection > Network profile type > Private fixes this."
        }
        $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)' } | Select-Object -ExpandProperty IPAddress
        foreach ($ip in $ips) { Say "On your phone or another computer, open:  http://${ip}:8765" }
        exit 0
    }

    "ollama" {
        Refresh-Path
        $have = (Get-Command ollama -ErrorAction SilentlyContinue) -or (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")
        if ($have) { Say "Ollama is already installed"; exit 0 }
        if (-not (Has-Winget)) { Say "winget isn't available. Install Ollama from ollama.com yourself; Mail Cleaner will wait for it."; exit 0 }
        Say "Installing Ollama with winget..."
        & winget install -e --id Ollama.Ollama --silent --accept-package-agreements --accept-source-agreements | Out-Null
        Refresh-Path
        exit 0
    }

    "model" {
        Refresh-Path
        $ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
        if (-not $ollama -and (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")) { $ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" }
        if (-not $ollama) { Say "Ollama isn't installed, so the model wasn't downloaded."; exit 0 }
        try { Invoke-RestMethod "http://localhost:11434/api/tags" -TimeoutSec 3 -ErrorAction Stop | Out-Null }
        catch {
            Start-Process -FilePath $ollama -ArgumentList "serve" -WindowStyle Hidden
            for ($i = 0; $i -lt 30; $i++) { Start-Sleep 2; try { Invoke-RestMethod "http://localhost:11434/api/tags" -TimeoutSec 3 -ErrorAction Stop | Out-Null; break } catch {} }
        }
        $list = & $ollama list 2>$null | Out-String
        if ($list -match [regex]::Escape($Model)) { Say "The AI model $Model is already downloaded"; exit 0 }
        Say "Downloading the AI model $Model (about 4.7 GB, this can take a while)..."
        & $ollama pull $Model
        if ($LASTEXITCODE -ne 0) { Say "The model download didn't finish. Mail Cleaner will retry until it's there, or run: ollama pull $Model" }
        exit 0
    }

    "import" {
        # 2.3: only on the first install. Updates already have their own database; importing again is pointless.
        if (Test-Path (Join-Path $DataDir "mailcleaner.db")) { Say "Already set up, keeping your current settings"; exit 0 }
        foreach ($folder in @("C:\mail-cleaner\mail-cleaner", "C:\mail-cleaner")) {
            if (Test-Path (Join-Path $folder "config.toml")) {
                New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
                [IO.File]::WriteAllText((Join-Path $DataDir "import_from.txt"), $folder)  # no BOM
                Say "Your existing setup in $folder will be imported when Mail Cleaner starts"
                $task = Get-ScheduledTask -TaskName "Mail Cleaner" -ErrorAction SilentlyContinue
                if ($task) {
                    Unregister-ScheduledTask -TaskName "Mail Cleaner" -Confirm:$false
                    Say "Removed the old v1 startup task"
                }
                exit 0
            }
        }
        Say "No earlier Mail Cleaner setup found"
        exit 0
    }

    default { Write-Output "Unknown step $Step"; exit 9 }
}
