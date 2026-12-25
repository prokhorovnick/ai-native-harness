# Idle shutdown watchdog for a test Windows VM.
# Runs every minute in the interactive user session (scheduled task IdleShutdown).
# Shuts the machine down when for `idle_minutes` there was no activity:
#   - keyboard/mouse input (GetLastInputInfo, includes synthetic input from Windows-MCP)
#   - an RDP client connected (TCP 3389 established)
#   - an MCP client connected (TCP 8000 established: the agent is calling a tool)
#   - CPU load above cpu_threshold percent
#   - keepalive_file modified recently
# Config: C:\ProgramData\manage-windows\idle-shutdown.json
$ErrorActionPreference = 'SilentlyContinue'
$base = 'C:\ProgramData\manage-windows'
$cfgPath = Join-Path $base 'idle-shutdown.json'
if (-not (Test-Path $cfgPath)) { exit 0 }
$cfg = Get-Content -Path $cfgPath -Raw | ConvertFrom-Json
$idleMinutes = [double]$cfg.idle_minutes
if ($idleMinutes -le 0) { exit 0 }
$log = $cfg.log_file
$marker = $cfg.state_file
$keepalive = $cfg.keepalive_file
if (-not $log) { $log = Join-Path $base 'idle-shutdown.log' }
if (-not $marker) { $marker = Join-Path $base 'shutdown-pending.txt' }

function Log([string]$m) {
  try { Add-Content -Path $log -Value ("[{0}] {1}" -f (Get-Date -Format o), $m) -Encoding UTF8 } catch {}
}

if (-not ('IdleInfo' -as [type])) {
  Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class IdleInfo {
  [StructLayout(LayoutKind.Sequential)]
  private struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }
  [DllImport("user32.dll")] private static extern bool GetLastInputInfo(ref LASTINPUTINFO plii);
  public static uint IdleMilliseconds() {
    LASTINPUTINFO lii = new LASTINPUTINFO();
    lii.cbSize = (uint)Marshal.SizeOf(typeof(LASTINPUTINFO));
    if (!GetLastInputInfo(ref lii)) { return 0; }
    uint tick = (uint)Environment.TickCount;
    return tick - lii.dwTime;
  }
}
"@
}

$now = Get-Date
$idleMs = [double][IdleInfo]::IdleMilliseconds()
$activity = $now.AddMilliseconds(-1 * $idleMs)

# RDP client connected?
$rdp = $false
try { $rdp = @(Get-NetTCPConnection -LocalPort 3389 -State Established -ErrorAction SilentlyContinue).Count -gt 0 } catch {}
if ($rdp) { $activity = $now }

# MCP client connected (agent is working)?
$mcp = $false
try { $mcp = @(Get-NetTCPConnection -LocalPort 8000 -State Established -ErrorAction SilentlyContinue).Count -gt 0 } catch {}
if ($mcp) { $activity = $now }

# CPU busy?
$cpu = 0.0
try { $cpu = [double](Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average } catch {}
$cpuThreshold = 15.0
if ($cfg.cpu_threshold) { $cpuThreshold = [double]$cfg.cpu_threshold }
if ($cpu -ge $cpuThreshold) { $activity = $now }

# keepalive file touched by the agent for long operations
if ($keepalive -and (Test-Path $keepalive)) {
  $ka = (Get-Item $keepalive).LastWriteTime
  if ($ka -gt $activity) { $activity = $ka }
}

$idle = ($now - $activity).TotalMinutes

# shutdown already scheduled by a previous run?
$pending = $false
if (Test-Path $marker) {
  $raw = (Get-Content -Path $marker -Raw).Trim()
  $ts = [datetime]::MinValue
  if ([datetime]::TryParse($raw, [ref]$ts)) {
    if (($now - $ts).TotalSeconds -lt 120) { $pending = $true } else { Remove-Item -Path $marker -Force }
  } else { Remove-Item -Path $marker -Force }
}

if ($idle -lt $idleMinutes) {
  if ($pending) {
    & shutdown.exe /a 2>$null
    Remove-Item -Path $marker -Force -ErrorAction SilentlyContinue
    Log ("activity resumed (idle={0:N1}m input={1:N1}m cpu={2}% rdp={3} mcp={4}); shutdown cancelled" -f $idle, ($idleMs / 60000.0), $cpu, $rdp, $mcp)
  }
  exit 0
}

if (-not $pending) {
  Set-Content -Path $marker -Value ($now.ToString('o')) -Encoding ASCII
  Log ("idle {0:N1} min >= {1} min (input={2:N1}m cpu={3}% rdp={4} mcp={5}); scheduling shutdown in 60s" -f $idle, $idleMinutes, ($idleMs / 60000.0), $cpu, $rdp, $mcp)
  & shutdown.exe /s /f /t 60 /c "Auto shutdown: idle for $idleMinutes minutes" 2>$null
}
exit 0
