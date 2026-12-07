<#
.SYNOPSIS
  烧录后等待板子重新枚举为 VID_303A PID_A55A（固件运行中），然后发 PING 和 INFO 验证。
  （旧版硬编码绝对路径；现已改为相对 $PSScriptRoot，端口可参数化。）

.DESCRIPTION
  烧完后请拔掉【左边】Type-C 再插回去，本脚本会等到 PID A55A 出现。
  INFO 回复里应含 digitizer-vdesk。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\wait_a55a.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\wait_a55a.ps1 -Port COM6 -TimeoutMinutes 2
#>
[CmdletBinding()]
param(
  [string]$Port = '',
  [double]$TimeoutMinutes = 3
)

. (Join-Path $PSScriptRoot 'esp32_flash_common.ps1')
Initialize-EspConsole

$Py = Get-EspPython
if (-not (Test-EspPythonDeps -Py $Py)) { exit 1 }

$deadline = (Get-Date).AddSeconds([Math]::Max(1, $TimeoutMinutes * 60))
Write-EspInfo ("等待 VID_303A PID_A55A（固件运行中），直到 {0}。若一直是 PID 1001，请拔插【左边】Type-C。" -f $deadline.ToString('HH:mm:ss'))

$found = $null
$lastSig = ''
while ((Get-Date) -lt $deadline) {
  $ports = Get-EspPorts -Py $Py
  $sig = ((@($ports | Where-Object { $_.State -ne 'other' } | ForEach-Object { "$($_.Device)/$($_.Pid)" })) -join ' ')
  if ($sig -ne $lastSig) {
    Write-Host ("  [{0}] ESP32 串口: {1}" -f (Get-Date).ToString('HH:mm:ss'), $(if ($sig) { $sig } else { '（无）' })) -ForegroundColor DarkGray
    $lastSig = $sig
  }
  $run = @($ports | Where-Object { $_.State -eq 'running' })
  if ($Port) {
    $run = @($run | Where-Object { $_.Device -eq $Port.Trim().ToUpper() })
  }
  if ($run.Count -gt 0) { $found = $run[0]; break }
  Start-Sleep -Seconds 2
}

if (-not $found) {
  Write-EspError 'WAIT_TIMEOUT：没等到 PID A55A。'
  Write-EspWarn '请拔掉【左边】Type-C，等 1~2 秒再插回去（按 RESET 往往不够）。'
  exit 2
}

Write-EspOk ("FOUND_A55A: {0}" -f $found.Device)
Start-Sleep -Seconds 2

try {
  Get-PnpDevice -PresentOnly -Class HIDClass -ErrorAction SilentlyContinue |
    Where-Object { $_.InstanceId -match 'VID_303A&PID_A55A' } |
    Select-Object Status, FriendlyName, InstanceId | Format-Table -AutoSize | Out-String -Width 200 | Write-Host
} catch {}

$hid = Join-Path $PSScriptRoot 'hid_cmd.py'
$okAll = $true
foreach ($cmd in @('PING', 'INFO')) {
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    $out = & $Py.Exe @($Py.Pre) $hid --port $found.Device $cmd 2>&1
    $code = $LASTEXITCODE
  } finally { $ErrorActionPreference = $prev }
  $lines = @($out | ForEach-Object { "$_" } | Where-Object { $_.Trim() -ne '' })
  if ($lines.Count -gt 0 -and @($lines | Where-Object { $_ -match 'Traceback|Error|Exception' }).Count -gt 0) {
    # 只保留最后一行错误，避免整段 Traceback
    $text = $lines[-1].Trim()
  } else {
    $text = ($lines -join ' ').Trim()
  }
  Write-Host ("  {0,-4} → {1}" -f $cmd, $text)
  if ($code -ne 0 -or $text -notmatch '^OK') { $okAll = $false }
  if ($cmd -eq 'INFO' -and $text -notmatch 'digitizer-vdesk') { $okAll = $false }
}

if ($okAll) {
  Write-EspOk 'VERIFY_OK：PING/INFO 正常，INFO 含 digitizer-vdesk。'
  exit 0
}
Write-EspError 'VERIFY_FAIL：没有得到预期回复。'
Write-EspWarn '若提示串口被占用：识局或串口监视器可能正连着这个口，先关掉再试。'
Write-EspWarn '若 PING 超时：确认程序打开串口时 DTR=True、RTS=False（hid_cmd.py 已这样处理）。'
exit 3
