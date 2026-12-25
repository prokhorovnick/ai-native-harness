# First-logon provisioning of the Windows test VM (<product>-vm-windows).
# Runs once as the local admin user `tester` from FirstLogonCommands (C:\OEM\provision.ps1).
# Everything is logged to C:\OEM\logs\provision.log.
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

$oem = 'C:\OEM'
$logDir = Join-Path $oem 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'provision.log'
function Log([string]$m) {
  $line = "[{0}] {1}" -f (Get-Date -Format o), $m
  try { Add-Content -Path $log -Value $line -Encoding UTF8 } catch {}
  Write-Host $line
}

function IsAdmin {
  try { return ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) } catch { return $false }
}

Log "=== provision start user=$env:USERNAME computer=$env:COMPUTERNAME admin=$(IsAdmin) ps=$($PSVersionTable.PSVersion)"
# FirstLogonCommands are asynchronous: wait for the payload file copied by WinPE.
$jsonPath = Join-Path $oem 'provision.json'
for ($i = 0; $i -lt 300; $i++) {
  if (Test-Path $jsonPath) { break }
  Start-Sleep -Seconds 2
}
$cfg = $null
try { $cfg = Get-Content -Path $jsonPath -Raw | ConvertFrom-Json } catch { Log "cannot read provision.json: $_" }
if (-not $cfg) { Log "provision.json not found after wait: $jsonPath"; exit 1 }

$testerPassword = $cfg.tester_password
$mcpKey = $cfg.mcp_auth_key
$sshPubKey = $cfg.ssh_pubkey
$officeIp = $cfg.office_ip
$idleMinutes = [int]$cfg.idle_minutes
$mcpPort = 8000
if ($cfg.mcp_port) { $mcpPort = [int]$cfg.mcp_port }

# Wait for internet (downloads below need it).
$online = $false
for ($i = 0; $i -lt 24; $i++) {
  try {
    $r = Invoke-WebRequest -UseBasicParsing -Uri 'https://astral.sh/uv/install.ps1' -TimeoutSec 10
    if ($r.StatusCode -eq 200) { $online = $true; break }
  } catch {}
  Start-Sleep -Seconds 5
}
Log "internet: $online"

# ---------------------------------------------------------------- MTU
# Сеть облака между виртуальными машинами — 1400 байт: при 1500 полные сегменты
# теряются без уведомления, и передача встаёт на первом же таком сегменте.
# Интерфейс может появиться позже первого запуска: повторяем и проверяем результат.
$mtuOk = $false
for ($i = 0; $i -lt 12 -and -not $mtuOk; $i++) {
  try {
    $if = Get-NetIPInterface -AddressFamily IPv4 | Where-Object { $_.ConnectionState -eq 'Connected' -and $_.InterfaceAlias -notmatch 'Loopback' } | Select-Object -First 1
    if ($if) {
      & netsh.exe interface ipv4 set subinterface "$($if.InterfaceAlias)" mtu=1400 store=persistent 2>&1 | ForEach-Object { Log "netsh mtu: $_" }
      $applied = Get-NetIPInterface -InterfaceIndex $if.InterfaceIndex -AddressFamily IPv4
      Log "mtu on $($if.InterfaceAlias): $($applied.NlMtu)"
      $mtuOk = ($applied.NlMtu -eq 1400)
    }
  } catch { Log "mtu setup error: $_" }
  if (-not $mtuOk) { Start-Sleep -Seconds 5 }
}
if (-not $mtuOk) { Log "mtu setup error: интерфейс не найден или MTU не применён" }

# ---------------------------------------------------------------- RDP
try {
  New-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\Terminal Server' -Name 'fDenyTSConnections' -Value 0 -PropertyType DWord -Force | Out-Null
  New-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name 'UserAuthentication' -Value 1 -PropertyType DWord -Force | Out-Null
  Enable-NetFirewallRule -DisplayGroup 'Remote Desktop' -ErrorAction SilentlyContinue | Out-Null
  Log "rdp enabled"
} catch { Log "rdp error: $_" }

# ---------------------------------------------------------------- OpenSSH Server
try {
  if (-not (Get-Service -Name sshd -ErrorAction SilentlyContinue)) {
    $rel = Invoke-RestMethod -UseBasicParsing -Uri 'https://api.github.com/repos/PowerShell/Win32-OpenSSH/releases/latest' -Headers @{ 'User-Agent' = 'manage-windows' } -TimeoutSec 30
    $asset = $rel.assets | Where-Object { $_.name -match '^OpenSSH-Win64-.*\.msi$' } | Select-Object -First 1
    if ($asset) {
      $msi = Join-Path $oem 'OpenSSH-Win64.msi'
      Invoke-WebRequest -UseBasicParsing -Uri $asset.browser_download_url -OutFile $msi -TimeoutSec 180
      $p = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/i', $msi, '/qn', '/norestart') -Wait -PassThru
      Log "openssh installed from $($asset.name) exit=$($p.ExitCode)"
    } else { Log "openssh: asset not found" }
  } else { Log "openssh: already installed" }
} catch { Log "openssh install error: $_" }
try {
  if (Get-Service -Name sshd -ErrorAction SilentlyContinue) {
    Set-Service -Name sshd -StartupType Automatic
    Start-Service sshd
    New-NetFirewallRule -DisplayName 'OpenSSH-Server' -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow -ErrorAction SilentlyContinue | Out-Null
    $ak = 'C:\ProgramData\ssh\administrators_authorized_keys'
    New-Item -ItemType Directory -Force -Path (Split-Path $ak) | Out-Null
    Set-Content -Path $ak -Value $sshPubKey -Encoding ASCII
    & icacls.exe $ak /inheritance:r /grant 'Administrators:F' /grant 'SYSTEM:F' | Out-Null
    $sc = 'C:\ProgramData\ssh\sshd_config'
    if (Test-Path $sc) {
      $c = Get-Content -Path $sc -Raw
      if ($c -match '(?m)^\s*#?\s*PasswordAuthentication\s+.*$') { $c = [regex]::Replace($c, '(?m)^\s*#?\s*PasswordAuthentication\s+.*$', 'PasswordAuthentication no') } else { $c += "`nPasswordAuthentication no`n" }
      if ($c -match '(?m)^\s*#?\s*PubkeyAuthentication\s+.*$') { $c = [regex]::Replace($c, '(?m)^\s*#?\s*PubkeyAuthentication\s+.*$', 'PubkeyAuthentication yes') } else { $c += "`nPubkeyAuthentication yes`n" }
      Set-Content -Path $sc -Value $c -Encoding ASCII
      Restart-Service sshd -ErrorAction SilentlyContinue
    }
    Log "sshd running=$((Get-Service sshd).Status)"
  }
} catch { Log "sshd config error: $_" }

# ---------------------------------------------------------------- Windows-MCP
try {
  $uv = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
  if (-not (Test-Path $uv)) {
    $inst = Join-Path $oem 'uv-install.ps1'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://astral.sh/uv/install.ps1' -OutFile $inst -TimeoutSec 60
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $inst 2>&1 | ForEach-Object { Log "uv-install: $_" }
  }
  if (-not (Test-Path $uv)) {
    $cmd = Get-Command uv.exe -ErrorAction SilentlyContinue
    if ($cmd) { $uv = $cmd.Source }
  }
  Log "uv: $uv exists=$(Test-Path $uv)"
  if (Test-Path $uv) {
    & $uv tool install windows-mcp 2>&1 | ForEach-Object { Log "uv-tool: $_" }
    $wm = Join-Path $env:USERPROFILE '.local\bin\windows-mcp.exe'
    Log "windows-mcp: $wm exists=$(Test-Path $wm)"
    if (-not (Test-Path $wm)) {
      & $uv tool install --python 3.15 windows-mcp 2>&1 | ForEach-Object { Log "uv-tool-315: $_" }
    }
    if (Test-Path $wm) {
      $wmDir = Join-Path $env:USERPROFILE '.windows-mcp'
      New-Item -ItemType Directory -Force -Path $wmDir | Out-Null
      $toml = @"
[server]
transport = "streamable-http"
host = "0.0.0.0"
port = $mcpPort
auth_key = "$mcpKey"
language = "en"

[security]
ip_allowlist = ["$officeIp/32", "127.0.0.1/32"]

[control]
enabled = true
policy = "relaxed"
idle_timeout_seconds = 10.0
consent_countdown_seconds = 0
"@
      Set-Content -Path (Join-Path $wmDir 'config.toml') -Value $toml -Encoding ASCII
      $wrapper = @"
@echo off
set WINDOWS_MCP_STATELESS_HTTP=1
set ANONYMIZED_TELEMETRY=false
set WINDOWS_MCP_SCREENSHOT_BACKEND=mss
set WINDOWS_MCP_DISABLE_FLASH=1
cd /d "$env:USERPROFILE"
"$wm" serve --transport streamable-http --host 0.0.0.0 --port $mcpPort >> "$env:USERPROFILE\.windows-mcp\server.log" 2>&1
"@
      $wpath = Join-Path $wmDir 'start-server.cmd'
      Set-Content -Path $wpath -Value $wrapper -Encoding ASCII
      try {
        $usr = "$env:COMPUTERNAME\$env:USERNAME"
        $act = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument ('/c "' + $wpath + '"') -WorkingDirectory $env:USERPROFILE
        $trg = New-ScheduledTaskTrigger -AtLogOn -User $usr
        $prn = New-ScheduledTaskPrincipal -UserId $usr -LogonType Interactive -RunLevel Limited
        $st = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
        Register-ScheduledTask -TaskName 'windows-mcp-server' -Action $act -Trigger $trg -Principal $prn -Settings $st -Force | Out-Null
        Start-ScheduledTask -TaskName 'windows-mcp-server'
        Log "windows-mcp task registered and started"
      } catch { Log "windows-mcp task error: $_" }
    }
  }
} catch { Log "windows-mcp error: $_" }

# ---------------------------------------------------------------- firewall for MCP port
try {
  New-NetFirewallRule -DisplayName 'Windows-MCP' -Direction Inbound -Protocol TCP -LocalPort $mcpPort -RemoteAddress $officeIp -Action Allow -ErrorAction SilentlyContinue | Out-Null
  Log "firewall rule for $mcpPort -> $officeIp added"
} catch { Log "firewall error: $_" }

# ---------------------------------------------------------------- account + autologon
try {
  Set-LocalUser -Name $env:USERNAME -PasswordNeverExpires $true -ErrorAction SilentlyContinue
  $wl = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
  New-ItemProperty -Path $wl -Name 'AutoAdminLogon' -Value '1' -PropertyType String -Force | Out-Null
  New-ItemProperty -Path $wl -Name 'DefaultUserName' -Value $env:USERNAME -PropertyType String -Force | Out-Null
  New-ItemProperty -Path $wl -Name 'DefaultDomainName' -Value $env:COMPUTERNAME -PropertyType String -Force | Out-Null
  New-ItemProperty -Path $wl -Name 'DefaultPassword' -Value $testerPassword -PropertyType String -Force | Out-Null
  New-ItemProperty -Path $wl -Name 'ForceAutoLogon' -Value '1' -PropertyType String -Force | Out-Null
  New-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' -Name 'InactivityTimeoutSecs' -Value 0 -PropertyType DWord -Force | Out-Null
  $desk = 'HKCU:\Control Panel\Desktop'
  New-Item -Path $desk -Force | Out-Null
  New-ItemProperty -Path $desk -Name 'ScreenSaveActive' -Value '0' -PropertyType String -Force | Out-Null
  $pol = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Policies\System'
  New-Item -Path $pol -Force | Out-Null
  New-ItemProperty -Path $pol -Name 'DisableLockWorkstation' -Value 1 -PropertyType DWord -Force | Out-Null
  New-ItemProperty -Path $pol -Name 'InactivityTimeoutSecs' -Value 0 -PropertyType DWord -Force | Out-Null
  Log "autologon and screen lock disabled configured"
} catch { Log "autologon error: $_" }

# ---------------------------------------------------------------- power + updates
try {
  & powercfg.exe /change standby-timeout-ac 0
  & powercfg.exe /change hibernate-timeout-ac 0
  & powercfg.exe /change monitor-timeout-ac 0
  & powercfg.exe /hibernate off
  $wu = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
  New-Item -Path $wu -Force | Out-Null
  New-ItemProperty -Path $wu -Name 'NoAutoUpdate' -Value 1 -PropertyType DWord -Force | Out-Null
  Log "power and update policy configured"
} catch { Log "power/update error: $_" }

# ---------------------------------------------------------------- idle shutdown watchdog
try {
  $mw = 'C:\ProgramData\manage-windows'
  New-Item -ItemType Directory -Force -Path $mw | Out-Null
  Copy-Item -Path (Join-Path $oem 'idle-shutdown.ps1') -Destination (Join-Path $mw 'idle-shutdown.ps1') -Force
  $idleCfg = @{
    idle_minutes   = $idleMinutes
    cpu_threshold  = 15
    keepalive_file = 'C:\ProgramData\manage-windows\keepalive'
    log_file       = 'C:\ProgramData\manage-windows\idle-shutdown.log'
    state_file     = 'C:\ProgramData\manage-windows\shutdown-pending.txt'
  } | ConvertTo-Json
  Set-Content -Path (Join-Path $mw 'idle-shutdown.json') -Value $idleCfg -Encoding ASCII
  $ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
  $idleScript = Join-Path $mw 'idle-shutdown.ps1'
  $tr = '"{0}" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{1}"' -f $ps, $idleScript
  & schtasks.exe /Create /TN 'IdleShutdown' /TR $tr /SC MINUTE /MO 1 /RU $env:USERNAME /IT /RL HIGHEST /F 2>&1 | ForEach-Object { Log "schtasks: $_" }
  $task = Get-ScheduledTask -TaskName 'IdleShutdown' -ErrorAction SilentlyContinue
  if (-not $task) {
    $usr = "$env:COMPUTERNAME\$env:USERNAME"
    $act = New-ScheduledTaskAction -Execute $ps -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $idleScript + '"')
    $t1 = New-ScheduledTaskTrigger -AtLogOn -User $usr
    $t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 30)
    $prn = New-ScheduledTaskPrincipal -UserId $usr -LogonType Interactive -RunLevel Highest
    $st = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew -StartWhenAvailable
    Register-ScheduledTask -TaskName 'IdleShutdown' -Action $act -Trigger @($t1, $t2) -Principal $prn -Settings $st -Force | Out-Null
    Log "IdleShutdown task registered via Register-ScheduledTask"
  } else {
    Log "IdleShutdown task registered via schtasks"
  }
} catch { Log "idle-shutdown setup error: $_" }

try {
  $summary = @(
    "provision done: $(Get-Date -Format o)"
    "computer: $env:COMPUTERNAME"
    "user: $env:USERNAME"
    "admin: $(IsAdmin)"
    "os: $((Get-CimInstance Win32_OperatingSystem).Caption) build $((Get-CimInstance Win32_OperatingSystem).BuildNumber)"
    "mcp_task: $((Get-ScheduledTask -TaskName 'windows-mcp-server' -ErrorAction SilentlyContinue).State)"
    "idle_task: $((Get-ScheduledTask -TaskName 'IdleShutdown' -ErrorAction SilentlyContinue).State)"
  ) -join "`n"
  Set-Content -Path (Join-Path $oem 'PROVISION_DONE.txt') -Value $summary -Encoding UTF8
  Log "=== provision done"
} catch { Log "summary error: $_" }
