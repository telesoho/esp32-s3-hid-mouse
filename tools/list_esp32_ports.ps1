<#
.SYNOPSIS
  列出当前串口，并标注 ESP32-S3 处于「下载模式」还是「固件运行中」。只读，不打开串口。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\list_esp32_ports.ps1
#>
[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot 'esp32_flash_common.ps1')
Initialize-EspConsole

$Py = Get-EspPython
if (-not (Test-EspPythonDeps -Py $Py)) { exit 1 }

$ports = Get-EspPorts -Py $Py
Write-EspInfo '当前串口（* = ESP32 相关）:'
Show-EspPorts -Ports $ports

$dl  = @($ports | Where-Object { $_.State -eq 'download' })
$run = @($ports | Where-Object { $_.State -eq 'running' })
$uart = @($ports | Where-Object { $_.State -eq 'uart' })
Write-Host ''
if ($dl.Count -gt 0) {
  Write-EspOk   ("下载模式 (PID 1001): " + (($dl | ForEach-Object { $_.Device }) -join ', ') + "  → 可直接烧录: tools\flash.ps1")
}
if ($run.Count -gt 0) {
  Write-EspOk   ("固件运行中 (PID A55A): " + (($run | ForEach-Object { $_.Device }) -join ', ') + "  → 可验证: py -3 tools\hid_cmd.py INFO")
}
if ($uart.Count -gt 0) {
  Write-EspInfo ("CH343 UART 右边 Type-C: " + (($uart | ForEach-Object { $_.Device }) -join ', '))
}
if ($dl.Count -eq 0 -and $run.Count -eq 0) {
  Write-EspWarn '没有看到原生 USB（VID 303A）口。请把【左边】Type-C 插到电脑上。'
  exit 2
}
exit 0
