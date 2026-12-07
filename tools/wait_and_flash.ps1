<#
.SYNOPSIS
  等待板子进入下载模式，然后调用 tools\flash.ps1 烧录。
  （旧版硬编码 COM3 和绝对路径；现已改为相对 $PSScriptRoot，端口自动识别。）

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\wait_and_flash.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\wait_and_flash.ps1 -Port COM4 -TimeoutMinutes 3
#>
[CmdletBinding()]
param(
  [string]$Port = '',
  [string]$FirmwareDir = '',
  [int]$Baud = 460800,
  [double]$TimeoutMinutes = 5
)

. (Join-Path $PSScriptRoot 'esp32_flash_common.ps1')
Initialize-EspConsole

$wait = [int][Math]::Max(1, [Math]::Round($TimeoutMinutes * 60))
$flash = Join-Path $PSScriptRoot 'flash.ps1'
$params = @{ Baud = $Baud; WaitSeconds = $wait }
if ($Port) { $params['Port'] = $Port }
if ($FirmwareDir) { $params['FirmwareDir'] = $FirmwareDir }

Write-EspInfo "等待下载模式并烧录（最长 $TimeoutMinutes 分钟）。需要时：按住 BOOT，点一下 RESET，松开 BOOT。"
& $flash @params
exit $LASTEXITCODE
