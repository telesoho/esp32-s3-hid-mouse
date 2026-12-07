<#
.SYNOPSIS
  在 Windows 上把 firmware\ 里的 4 个 bin 烧进 ESP32-S3（途格拉斯 ESP32-S3-DevKitC-1 N16R8 兼容板）。

.DESCRIPTION
  推荐流程：
    1. 左边 Type-C 连电脑。
    2. 板子进下载模式：按住 BOOT，点一下 RESET，松开 BOOT。
    3. 运行:  powershell -ExecutionPolicy Bypass -File tools\flash.ps1
  脚本会自动找 VID 303A 的串口（优先 PID 1001 下载模式，其次 PID A55A 运行中）。
  - 已在下载模式：直接用 --before no-reset 连接并写入。
  - 固件运行中：先试一次自动复位探测（default-reset）；失败就提示 BOOT+RESET，并等待下载模式口出现
    （COM 号可能变化，例如 COM6 → COM4，脚本会自动跟上）。
  - 烧完后提示拔插【左边】Type-C。

.PARAMETER Port
  串口，如 COM4。不填则自动查找。

.PARAMETER FirmwareDir
  4 个 bin 所在目录，默认 <工程根>\firmware。

.PARAMETER AlreadyInDownloadMode
  板子已经手动进了下载模式：跳过自动复位探测，直接 --before no-reset。

.PARAMETER Baud
  烧录波特率，默认 460800。不稳定时可改 115200。

.PARAMETER WaitSeconds
  等待手动进下载模式的最长秒数，默认 180。

.PARAMETER NoWait
  自动复位探测失败后不等待，直接退出（退出码 3）。

.PARAMETER Check
  只检查依赖、固件文件和串口，不连接板子、不烧录。

.PARAMETER Interactive
  发现多个 ESP32 串口时让用户选序号。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\flash.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\flash.ps1 -Port COM4 -AlreadyInDownloadMode
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\flash.ps1 -Check
#>
[CmdletBinding()]
param(
  [string]$Port = '',
  [string]$FirmwareDir = '',
  [switch]$AlreadyInDownloadMode,
  [int]$Baud = 460800,
  [int]$WaitSeconds = 180,
  [switch]$NoWait,
  [switch]$Check,
  [switch]$Interactive
)

. (Join-Path $PSScriptRoot 'esp32_flash_common.ps1')
Initialize-EspConsole

# 退出码: 0 成功; 1 缺少依赖/固件文件; 2 没找到串口; 3 没进入下载模式/超时; 4 写入失败; 5 用户取消
function Exit-Flash([int]$Code) { exit $Code }

Write-Host '===== ESP32-S3 烧录 (tools\flash.ps1) =====' -ForegroundColor Cyan

$Py = Get-EspPython
if (-not (Test-EspPythonDeps -Py $Py -NeedEsptool)) { Exit-Flash 1 }
Write-EspInfo ("Python: " + (Format-EspPython $Py))

$FirmwareDir = Resolve-EspFirmwareDir $FirmwareDir
if (-not (Test-EspFirmwareFiles -FirmwareDir $FirmwareDir)) { Exit-Flash 1 }

$ports = Get-EspPorts -Py $Py
Write-Host ''
Write-EspInfo '当前串口（* = ESP32 相关）:'
Show-EspPorts -Ports $ports

# ---------- 选口 ----------
$target = $null
if ($Port) {
  $Port = $Port.Trim().ToUpper()
  $target = Find-EspPort -Ports $ports -Device $Port
  if (-not $target) {
    Write-EspWarn "指定的 $Port 当前不在串口列表里。"
    if ($Check) { Exit-Flash 2 }
    if ($NoWait) { Exit-Flash 2 }
    Write-EspInfo "等待 $Port 或下载模式口（PID 1001）出现，最长 $WaitSeconds 秒..."
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while ((Get-Date) -lt $deadline) {
      Start-Sleep -Seconds 2
      $ports = Get-EspPorts -Py $Py
      $target = Find-EspPort -Ports $ports -Device $Port
      if (-not $target) { $target = Select-EspDownloadPort -Ports $ports }
      if ($target) {
        if ($target.Device -ne $Port) { Write-EspWarn "注意: $Port 不在，改用下载模式口 $($target.Device)。" }
        break
      }
    }
    if (-not $target) { Write-EspError "超时: 没等到 $Port。"; Exit-Flash 2 }
  }
} else {
  if ($Interactive) { $target = Resolve-EspPortInteractive -Ports $ports }
  if (-not $target) { $target = Select-EspPortFromList -Ports $ports }
  if (-not $target -and $Check) {
    Write-EspWarn '没找到 ESP32 串口（VID 303A）。板子没插，或插的不是左边 Type-C。'
    Write-Host ''
    Write-EspOk 'CHECK_OK（依赖和 4 个固件文件都正常；只检查，没有连接板子、没有烧录）'
    Exit-Flash 0
  }
  if (-not $target -and -not $NoWait) {
    Write-EspWarn "暂时没找到 ESP32 原生 USB（VID 303A）串口。请把【左边】Type-C 插到电脑上；等待最长 $WaitSeconds 秒（-NoWait 可不等待）..."
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while ((Get-Date) -lt $deadline) {
      Start-Sleep -Seconds 2
      $ports = Get-EspPorts -Py $Py
      $target = Select-EspPortFromList -Ports $ports
      if ($target) {
        Write-Host ''
        Show-EspPorts -Ports $ports
        break
      }
    }
  }
  if (-not $target) {
    $uart = @($ports | Where-Object { $_.State -eq 'uart' })
    if ($uart.Count -gt 0) {
      Write-EspWarn ("没找到原生 USB（VID 303A）口，只看到 CH343 UART: " + (($uart | ForEach-Object { $_.Device }) -join ', '))
      Write-EspWarn "左边 Type-C 才是原生 USB。若确实要用右边 UART 烧录，请显式指定: -Port $($uart[0].Device)"
    } else {
      Write-EspError '没找到 ESP32 串口（VID 303A）。请把【左边】Type-C 插到电脑上。'
    }
    Exit-Flash 2
  }
}

Write-Host ''
Write-EspInfo ("使用串口: {0}  VID={1} PID={2}  {3}" -f $target.Device, $target.Vid, $target.Pid, (Get-EspStateLabel $target.State))
if ($target.State -eq 'uart') {
  Write-EspWarn '这是右边 Type-C 的 CH343 UART 口，不是原生 USB。可以烧录，但日常通信/验证请用左边 Type-C。'
}

if ($Check) {
  Write-Host ''
  Write-EspOk 'CHECK_OK（只检查，没有连接板子、没有烧录）'
  Exit-Flash 0
}

# ---------- 判断是否已在下载模式 ----------
$inDownload = $false
if ($AlreadyInDownloadMode) {
  Write-EspInfo '已指定 -AlreadyInDownloadMode：跳过自动复位，直接用 --before no-reset 连接。'
  $inDownload = $true
} elseif ($target.State -eq 'download') {
  Write-EspInfo '检测到 PID 1001：板子已在下载模式，直接用 --before no-reset 连接。'
  $inDownload = $true
}

if (-not $inDownload) {
  if ($target.State -eq 'running') {
    Write-EspInfo '板子固件正在运行（PID A55A）。先试一次自动复位探测（default-reset）...'
    Write-EspInfo '（对 TinyUSB CDC 口自动复位经常失败，报 WinError 31 / 设备没有发挥作用，属正常现象。）'
  } else {
    Write-EspInfo '先试一次自动复位探测（default-reset）...'
  }
  $code = Invoke-Esptool -Py $Py -Port $target.Device -Baud $Baud -Before 'default-reset' -After 'no-reset' -Command @('flash-id')
  if ($code -eq 0) {
    Write-EspOk '自动复位探测成功，芯片已在下载模式。'
    $inDownload = $true
  } else {
    Write-EspWarn "自动复位探测失败（esptool 退出码 $code）。"
  }
}

if (-not $inDownload) {
  Show-EspDownloadModeHelp
  if ($NoWait) {
    Write-EspError '已指定 -NoWait，退出。进下载模式后重新运行，或加 -AlreadyInDownloadMode。'
    Exit-Flash 3
  }
  Write-Host ''
  Write-EspInfo "等待下载模式口（PID 1001）出现，最长 $WaitSeconds 秒..."
  $deadline = (Get-Date).AddSeconds($WaitSeconds)
  $dl = $null
  while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    $ports = Get-EspPorts -Py $Py
    $dl = Select-EspDownloadPort -Ports $ports -PreferDevice $target.Device
    if ($dl) { break }
    $left = [Math]::Max(0, [int][Math]::Ceiling(($deadline - (Get-Date)).TotalSeconds))
    Write-Host ("  ... 等待中（剩余约 {0} 秒）  当前串口: {1}" -f $left, ((@($ports | ForEach-Object { "$($_.Device)/$($_.Pid)" })) -join ' ')) -ForegroundColor DarkGray
  }
  if (-not $dl) {
    Write-EspError '超时: 没看到下载模式口（PID 1001）。'
    Write-EspInfo '可以再试：拔插左边 Type-C 后重新 BOOT+RESET；或确认数据线支持数据传输（不是只能充电的线）。'
    Exit-Flash 3
  }
  if ($dl.Device -ne $target.Device) {
    Write-EspWarn "串口已变化: $($target.Device) → $($dl.Device)（下载模式）"
  }
  $target = $dl
  Start-Sleep -Seconds 1
}

# ---------- 连接确认（no-reset） ----------
$code = Invoke-Esptool -Py $Py -Port $target.Device -Baud $Baud -Before 'no-reset' -After 'no-reset' -Command @('flash-id')
if ($code -ne 0 -and -not $NoWait) {
  Write-EspWarn "无法以 no-reset 连接 $($target.Device)（esptool 退出码 $code）。板子可能不在下载模式。"
  Show-EspDownloadModeHelp
  Write-Host ''
  Write-EspInfo "等待下载模式口（PID 1001）出现，最长 $WaitSeconds 秒..."
  $deadline = (Get-Date).AddSeconds($WaitSeconds)
  $dl = $null
  while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    $ports = Get-EspPorts -Py $Py
    $dl = Select-EspDownloadPort -Ports $ports -PreferDevice $target.Device
    if ($dl) { break }
  }
  if ($dl) {
    if ($dl.Device -ne $target.Device) { Write-EspWarn "串口已变化: $($target.Device) → $($dl.Device)（下载模式）" }
    $target = $dl
    Start-Sleep -Seconds 1
    $code = Invoke-Esptool -Py $Py -Port $target.Device -Baud $Baud -Before 'no-reset' -After 'no-reset' -Command @('flash-id')
  }
}
if ($code -ne 0) {
  Write-EspError "无法连接 $($target.Device) 进入下载模式（esptool 退出码 $code）。"
  Write-EspInfo '请重新 BOOT+RESET 后再运行本脚本；若串口被其它程序（如识局、串口监视器）占用，先关掉它。'
  Exit-Flash 3
}

# ---------- 写入 ----------
Write-Host ''
Write-EspInfo "开始写入 $($target.Device) ..."
$writeArgs = @('write-flash', '--flash-mode', 'dio', '--flash-freq', '80m', '--flash-size', '16MB') + (Get-EspFirmwareArgs -FirmwareDir $FirmwareDir)
$code = Invoke-Esptool -Py $Py -Port $target.Device -Baud $Baud -Before 'no-reset' -After 'hard-reset' -Command $writeArgs
if ($code -ne 0) {
  Write-EspError "写入失败（esptool 退出码 $code）。"
  Write-EspInfo '可尝试: 重新 BOOT+RESET 后加 -AlreadyInDownloadMode 再跑；或降低波特率 -Baud 115200。'
  Exit-Flash 4
}

Show-EspAfterFlashHelp -Py $Py
Exit-Flash 0
