<#
  Восстановление автологина пользователя стенда Windows.

  Windows сбрасывает AutoAdminLogon в 0 и удаляет DefaultPassword после неудачной попытки автологина
  (например, после прерванного выключения или смены пароля). Мост MCP и проверки экрана работают
  только в интерактивной сессии, поэтому автологин восстанавливается до перезагрузки.

  Пароль передаётся через стандартный ввод и не печатается:
    ssh tester@<стенд> "powershell -NoProfile -ExecutionPolicy Bypass -File restore-autologon.ps1" < <файл с паролем>
#>
param(
  [string]$User = $env:USERNAME,
  [string]$Domain = $env:COMPUTERNAME
)

$ErrorActionPreference = 'Stop'
$password = [Console]::In.ReadLine()
if ([string]::IsNullOrEmpty($password)) { throw 'пароль не передан через стандартный ввод' }

$key = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
New-ItemProperty -Path $key -Name 'AutoAdminLogon' -Value '1' -PropertyType String -Force | Out-Null
New-ItemProperty -Path $key -Name 'DefaultUserName' -Value $User -PropertyType String -Force | Out-Null
New-ItemProperty -Path $key -Name 'DefaultDomainName' -Value $Domain -PropertyType String -Force | Out-Null
New-ItemProperty -Path $key -Name 'DefaultPassword' -Value $password -PropertyType String -Force | Out-Null
New-ItemProperty -Path $key -Name 'ForceAutoLogon' -Value '1' -PropertyType String -Force | Out-Null
Write-Output "autologon: AutoAdminLogon=1, DefaultUserName=$User, DefaultDomainName=$Domain, ForceAutoLogon=1, пароль установлен"
Write-Output 'для применения перезагрузите стенд'
