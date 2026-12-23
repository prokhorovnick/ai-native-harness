# Локальный доступ к Windows-MCP на стенде: добавить 127.0.0.1/32 в список разрешённых адресов,
# перезапустить задачу и выполнить `office-mcp verify windows` с выводом в файл.
# Запуск на стенде по SSH от tester: powershell -NoProfile -ExecutionPolicy Bypass -File aidi-vm-windows-local-mcp.ps1
$ErrorActionPreference = 'Stop'
$config = Join-Path $env:USERPROFILE '.windows-mcp\config.toml'
$text = Get-Content $config -Raw
if ($text -notmatch '127\.0\.0\.1') {
    $text = $text -replace 'ip_allowlist = \["([^"]+)"\]', 'ip_allowlist = ["$1", "127.0.0.1/32"]'
    Set-Content -Path $config -Value $text -Encoding ASCII
}
(Select-String -Path $config -Pattern 'ip_allowlist').Line
Stop-ScheduledTask -TaskName 'windows-mcp-server' -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
Start-ScheduledTask -TaskName 'windows-mcp-server'
# Сервер поднимается не сразу: ждём порт, иначе первый сеанс проверки получит отказ.
$deadline = (Get-Date).AddSeconds(90)
while (-not (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)) {
    if ((Get-Date) -ge $deadline) { throw 'Windows-MCP did not start listening on port 8000' }
    Start-Sleep -Seconds 2
}
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$out = Join-Path $env:USERPROFILE 'verify-windows.json'
$proc = Start-Process -FilePath (Join-Path $env:USERPROFILE '.local\bin\uv.exe') `
    -ArgumentList 'run', '--python', '3.12', 'python', 'C:\office\bin\office-mcp', 'verify', 'windows' `
    -RedirectStandardOutput $out -NoNewWindow -Wait -PassThru
Write-Output ("exit=" + $proc.ExitCode)
exit $proc.ExitCode
