# Windows stand aidi-vm-windows: OpenCode CLI and Windows-MCP registration in the project config.
# Run on the stand over SSH as tester (administrator):
#   powershell -NoProfile -ExecutionPolicy Bypass -File aidi-vm-windows-setup.ps1
# ASCII only: Windows PowerShell 5.1 reads .ps1 files as ANSI when there is no BOM.
param([string]$Archive)

$ErrorActionPreference = 'Stop'
$OpenCodeVersion = '2.6.6'
$OpenCodeDir = 'C:\opencode'
$Project = Join-Path $env:USERPROFILE 'mcp-project'

$opencode = Join-Path $OpenCodeDir 'opencode.exe'
Write-Host '== OpenCode CLI'
if (-not (Test-Path $opencode)) {
    New-Item -ItemType Directory -Force -Path $OpenCodeDir | Out-Null
    $download = -not $Archive
    try {
        if ($download) {
            $Archive = Join-Path $env:TEMP "opencode-$([guid]::NewGuid()).zip"
            $ProgressPreference = 'SilentlyContinue'
            Invoke-WebRequest -UseBasicParsing -TimeoutSec 180 -Uri "https://github.com/anomalyco/opencode/releases/download/v$OpenCodeVersion/opencode-windows-x64.zip" -OutFile $Archive
        }
        Expand-Archive -Path $Archive -DestinationPath $OpenCodeDir -Force
    } finally {
        if ($download -and (Test-Path $Archive)) { Remove-Item $Archive -Force }
    }
}
$version = & $opencode --version
if ($LASTEXITCODE -ne 0 -or $version -ne "opencode v$OpenCodeVersion") { throw "Unexpected OpenCode version: $version" }
Write-Host $version

Write-Host '== project config: MCP server windows'
$tokenFile = Join-Path $env:USERPROFILE '.config\office-mcp\windows.token'
if (-not (Test-Path $tokenFile -PathType Leaf)) { throw 'office-mcp windows.token is missing' }
New-Item -ItemType Directory -Force -Path $Project | Out-Null
$configPath = Join-Path $Project 'opencode.json'
if (Test-Path $configPath) {
    $config = Get-Content -Path $configPath -Raw | ConvertFrom-Json
} else {
    $config = [pscustomobject]@{ '$schema' = 'https://opencode.ai/config.json' }
}
if (-not $config.mcp) { $config | Add-Member -NotePropertyName mcp -NotePropertyValue ([pscustomobject]@{}) -Force }
if (-not $config.mcp.servers) { $config.mcp | Add-Member -NotePropertyName servers -NotePropertyValue ([pscustomobject]@{}) -Force }
$server = @{
    type = 'remote'
    url = 'http://127.0.0.1:8000/mcp'
    oauth = $false
    protocol = 'legacy'
    headers = @{ Authorization = 'Bearer {file:~/.config/office-mcp/windows.token}' }
}
$config.mcp.servers | Add-Member -NotePropertyName windows -NotePropertyValue $server -Force
$json = $config | ConvertTo-Json -Depth 32
[System.IO.File]::WriteAllText($configPath, $json, (New-Object System.Text.UTF8Encoding($false)))

Write-Host '== check: OpenCode connects the MCP server'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$out = Join-Path $env:USERPROFILE 'verify-opencode.json'
$proc = Start-Process -FilePath (Join-Path $env:USERPROFILE '.local\bin\uv.exe') `
    -ArgumentList 'run', '--python', '3.12', 'python', (Join-Path $env:USERPROFILE 'opencode_mcp_check.py'), `
        '--project', $Project, '--servers', 'windows', '--opencode', $opencode, '--port', '4096' `
    -RedirectStandardOutput $out -NoNewWindow -Wait -PassThru
Write-Output ("exit=" + $proc.ExitCode)
exit $proc.ExitCode
