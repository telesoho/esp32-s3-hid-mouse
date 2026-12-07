# 旧入口，保留以兼容旧命令。实际逻辑已移到 tools\flash.ps1。
# 与旧版的区别：
#   - 不再默认 COM3；不写 -Port 时自动找 VID 303A 的口（优先 PID 1001 下载模式，其次 A55A）。
#   - 自动复位失败后不再直接报错退出，而是提示 BOOT+RESET 并等待下载模式口出现。
# 例: powershell -ExecutionPolicy Bypass -File tools\flash_com3.ps1
#     powershell -ExecutionPolicy Bypass -File tools\flash_com3.ps1 -Port COM4
[CmdletBinding()]
param(
  [string]$Port = '',
  [string]$FirmwareDir = '',
  [switch]$AlreadyInDownloadMode,
  [int]$Baud = 460800,
  [switch]$Check,
  [switch]$NoWait,
  [int]$WaitSeconds = 180
)

Write-Host '提示: flash_com3.ps1 现在只是 tools\flash.ps1 的包装，推荐直接用 tools\flash.ps1。' -ForegroundColor Yellow
$params = @{ Baud = $Baud }
if ($Port) { $params['Port'] = $Port }
if ($FirmwareDir) { $params['FirmwareDir'] = $FirmwareDir }
if ($AlreadyInDownloadMode) { $params['AlreadyInDownloadMode'] = $true }
if ($Check) { $params['Check'] = $true }
if ($NoWait) { $params['NoWait'] = $true }
if ($PSBoundParameters.ContainsKey('WaitSeconds')) { $params['WaitSeconds'] = $WaitSeconds }
& (Join-Path $PSScriptRoot 'flash.ps1') @params
exit $LASTEXITCODE
