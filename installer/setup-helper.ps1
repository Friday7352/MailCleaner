# Mail Cleaner installer helper. Called by Setup.exe, one step at a time:
#   -Step detect | stop | python | ollama | model -Model NAME | setmodel -Model NAME | import | network -Allow 1|0
#         | updater | removeupdater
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

    "detect" {
        # Looks at this PC so the installer's "AI model" page can suggest a model that fits. Writes an INI file
        # (UTF-16, which the installer reads natively) and never fails: anything it can't find is left blank.
        $out = Join-Path $env:TEMP "mailcleaner-detect.ini"
        Refresh-Path

        # GPU and its memory. nvidia-smi gives exact numbers for NVIDIA; for AMD the display driver's 64-bit
        # registry value is used (the WMI AdapterRAM field tops out at 4 GB). Ollama runs on NVIDIA and AMD
        # Radeon cards; other graphics (Intel) count as "no GPU" for the AI.
        $gpu = ""; $vram = 0.0
        $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
        $smiPath = if ($smi) { $smi.Source } elseif (Test-Path "$env:WINDIR\System32\nvidia-smi.exe") { "$env:WINDIR\System32\nvidia-smi.exe" } else { $null }
        if ($smiPath) {
            $line = & $smiPath --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1
            if ($line -match '^(.+?),\s*(\d+)') { $gpu = $Matches[1].Trim(); $vram = [math]::Round([double]$Matches[2] / 1024, 1) }
        }
        if (-not $gpu) {
            $cls = "HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            Get-ChildItem $cls -ErrorAction SilentlyContinue | ForEach-Object {
                $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
                if (-not $p) { return }
                $name = $p.DriverDesc
                $mem = $p."HardwareInformation.qwMemorySize"
                if ($mem -is [byte[]]) { $mem = [BitConverter]::ToUInt64($mem, 0) }
                if ($name -and $mem -and $name -match 'NVIDIA|GeForce|RTX|Quadro|Radeon') {
                    $gb = [math]::Round([double]$mem / 1GB, 1)
                    if ($gb -gt $vram) { $gpu = $name; $vram = $gb }
                }
            }
        }
        $usable = ($vram -ge 2) -and ($gpu -match 'NVIDIA|GeForce|RTX|Quadro|Radeon')
        if (-not $gpu) {
            $vc = Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($vc) { $gpu = "$($vc.Name) (not used by the AI)" }
        }

        $ram = 0
        try { $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem -ErrorAction Stop).TotalPhysicalMemory / 1GB) } catch {}

        # Where Ollama keeps models, and the free space on that drive.
        $dir = [Environment]::GetEnvironmentVariable("OLLAMA_MODELS", "User")
        if (-not $dir) { $dir = [Environment]::GetEnvironmentVariable("OLLAMA_MODELS", "Machine") }
        if (-not $dir) { $dir = Join-Path $env:USERPROFILE ".ollama\models" }
        $free = 0.0; $drive = ""
        try { $root = [IO.Path]::GetPathRoot($dir); $drive = $root.TrimEnd('\'); $free = [math]::Round((New-Object IO.DriveInfo $root).AvailableFreeSpace / 1GB, 1) } catch {}

        $ollamaInstalled = [bool]((Get-Command ollama -ErrorAction SilentlyContinue) -or (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"))

        # Models already downloaded: read Ollama's manifests directly, so Ollama doesn't need to be running.
        $have = @{}
        $lib = Join-Path $dir "manifests\registry.ollama.ai"
        if (Test-Path $lib) {
            Get-ChildItem $lib -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object {
                $rel = $_.FullName.Substring($lib.Length + 1).Split('\')
                if ($rel.Count -lt 3) { return }
                $name = if ($rel[0] -eq "library") { $rel[1] } else { "$($rel[0])/$($rel[1])" }
                $size = 0
                try { $j = Get-Content $_.FullName -Raw | ConvertFrom-Json; foreach ($l in $j.layers) { $size += [double]$l.size } } catch {}
                $have["${name}:$($rel[2])"] = [math]::Round($size / 1GB, 1)
            }
        }

        # The model Mail Cleaner uses now, when updating.
        $current = ""
        $db = Join-Path $DataDir "mailcleaner.db"
        if ((Test-Path $VenvPy) -and (Test-Path $db)) {
            $code = 'import sqlite3,sys; r=sqlite3.connect(sys.argv[1]).execute("select value from settings where key=?",("model",)).fetchone(); print(r[0] if r else str())'
            $tmp = Join-Path $env:TEMP "mailcleaner-model.py"
            [IO.File]::WriteAllText($tmp, $code)
            $current = & $VenvPy $tmp $db 2>$null | Select-Object -First 1
            Remove-Item $tmp -ErrorAction SilentlyContinue
            if ($current) { $current = "$current".Trim() } else { $current = "" }
        }

        # The choices. Sizes are Ollama's download sizes.
        $catalog = @(
            @{ n = "qwen2.5:1.5b"; gb = 1.0; what = "Fastest. Least accurate." },
            @{ n = "qwen2.5:3b";   gb = 1.9; what = "Fast. Good without a gaming GPU." },
            @{ n = "qwen2.5:7b";   gb = 4.7; what = "Very good. The default." },
            @{ n = "qwen2.5:14b";  gb = 9.0; what = "Most accurate. Wants a 12 GB GPU." }
        )
        if ($usable) {
            $rec = if ($vram -ge 11) { "qwen2.5:14b" } elseif ($vram -ge 6) { "qwen2.5:7b" } else { "qwen2.5:3b" }
        } else {
            $rec = if ($ram -ge 8) { "qwen2.5:3b" } else { "qwen2.5:1.5b" }
        }

        # Each row: name and size on the radio button, description and tags beside it.
        $opts = @()
        foreach ($c in $catalog) {
            $tags = @()
            $isHave = $have.ContainsKey($c.n)
            if ($c.n -eq $rec) { $tags += "Recommended" }
            if ($c.n -eq $current) { $tags += "In use now" }
            if ($isHave) { $tags += "Downloaded" }
            $fits = $isHave -or ($free -le 0) -or ($free -ge $c.gb + 1)
            if (-not $fits) { $tags += "Not enough space" }
            $desc = if ($tags.Count) { "$($tags -join ', '). $($c.what)" } else { $c.what }
            $opts += @{ n = $c.n; title = "$($c.n)  ($($c.gb) GB)"; desc = $desc; fits = $fits }
        }
        # Up to two other models you already have (any family), so nothing needs downloading.
        $names = @($catalog | ForEach-Object { $_.n })
        $others = @($have.Keys | Where-Object { $names -notcontains $_ } | Sort-Object | Select-Object -First 2)
        foreach ($o in $others) {
            $tags = @("Downloaded"); if ($o -eq $current) { $tags = @("In use now", "Downloaded") }
            $opts += @{ n = $o; title = "$o  ($($have[$o]) GB)"; desc = "$($tags -join ', '). Not tested with Mail Cleaner."; fits = $true }
        }
        $default = if ($current -and (($names -contains $current) -or $have.ContainsKey($current))) { $current } else { $rec }

        $gpuText = if ($usable) { "$gpu ($vram GB)" } elseif ($gpu) { $gpu } else { "none found" }
        $summary = "Graphics: $gpuText.   Memory: $ram GB.   Free space: $free GB on drive $drive"
        if ($usable) { $summary += "   Recommended fits your graphics card." } else { $summary += "   No supported graphics card, so the AI runs on the CPU: smaller models are quicker." }
        if (-not $ollamaInstalled) { $summary += "   Ollama will be installed." }
        $lines = @("[system]", "summary=$summary", "ollama=$([int]$ollamaInstalled)", "default=$default", "current=$current", "count=$($opts.Count)")
        for ($i = 0; $i -lt $opts.Count; $i++) {
            $lines += "[m$($i + 1)]"; $lines += "name=$($opts[$i].n)"; $lines += "title=$($opts[$i].title)"
            $lines += "desc=$($opts[$i].desc)"; $lines += "fits=$([int]$opts[$i].fits)"
        }
        [IO.File]::WriteAllText($out, ($lines -join "`r`n") + "`r`n", [Text.Encoding]::Unicode)
        exit 0
    }

    "setmodel" {
        # Hands the model chosen in the installer to the app (read at its next start, then deleted).
        New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
        [IO.File]::WriteAllText((Join-Path $DataDir "model.txt"), $Model)  # no BOM
        exit 0
    }

    "updater" {
        # The "Mail Cleaner Updater" task: runs updater.ps1 with this account's administrator rights, without a
        # UAC prompt, when the app starts it (schtasks /Run). Only while this user is signed in. It has no schedule.
        $script = Join-Path $InstallDir "updater.ps1"
        $who = "$env:USERDOMAIN\$env:USERNAME"
        try {
            Unregister-ScheduledTask -TaskName "Mail Cleaner Updater" -Confirm:$false -ErrorAction SilentlyContinue
            $action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" `
                -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
            $principal = New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Highest
            $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)
            Register-ScheduledTask -TaskName "Mail Cleaner Updater" -Action $action -Principal $principal -Settings $settings `
                -Description "Installs Mail Cleaner updates started from its dashboard." -ErrorAction Stop | Out-Null
            Say "Set up in-app updates"
        } catch {
            Say "Note: couldn't set up in-app updates ($($_.Exception.Message)). Updates can still be installed by running the new installer."
        }
        exit 0
    }

    "removeupdater" {
        Unregister-ScheduledTask -TaskName "Mail Cleaner Updater" -Confirm:$false -ErrorAction SilentlyContinue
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
