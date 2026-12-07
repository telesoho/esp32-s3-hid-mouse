# 公共函数：被 flash.ps1 / list_esp32_ports.ps1 / wait_and_flash.ps1 / wait_a55a.ps1 通过 dot-source 引入。
# 依赖同目录下的 esp32_ports.py（只读枚举串口）。

$script:EspToolsDir = $PSScriptRoot
$script:EspProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))

function Initialize-EspConsole {
  # 让中文提示在控制台正常显示（输出为 UTF-8；Windows PowerShell 5.1 读脚本本身靠 BOM 识别 UTF-8）
  try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
}

function Write-EspInfo([string]$Message)  { Write-Host $Message }
function Write-EspOk([string]$Message)    { Write-Host $Message -ForegroundColor Green }
function Write-EspWarn([string]$Message)  { Write-Host $Message -ForegroundColor Yellow }
function Write-EspError([string]$Message) { Write-Host $Message -ForegroundColor Red }

function Get-EspPython {
  # 返回 @{ Exe = '...'; Pre = @('-3') }，优先 py -3
  if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -c "import sys" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { return @{ Exe = 'py'; Pre = @('-3') } }
  }
  foreach ($name in @('python', 'python3')) {
    if (Get-Command $name -ErrorAction SilentlyContinue) {
      & $name -c "import sys" 2>$null | Out-Null
      if ($LASTEXITCODE -eq 0) { return @{ Exe = $name; Pre = @() } }
    }
  }
  return $null
}

function Format-EspPython([hashtable]$Py) {
  if ($Py.Pre.Count -gt 0) { return "$($Py.Exe) $($Py.Pre -join ' ')" }
  return $Py.Exe
}

function Invoke-EspPython {
  param([hashtable]$Py, [string[]]$Arguments)
  $all = @()
  $all += $Py.Pre
  $all += $Arguments
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    $global:LASTEXITCODE = 0
    # Out-Host：让 esptool 输出直接显示，而不是混进函数的返回值
    & $Py.Exe @all | Out-Host
    $code = $LASTEXITCODE
    if ($null -eq $code) { $code = 0 }
    return [int]$code
  } finally {
    $ErrorActionPreference = $prev
  }
}

function Invoke-Esptool {
  param(
    [hashtable]$Py,
    [string]$Port,
    [int]$Baud = 460800,
    [string]$Before = 'no-reset',
    [string]$After = 'no-reset',
    [string[]]$Command
  )
  $a = @('-m', 'esptool', '--chip', 'esp32s3', '--port', $Port, '--baud', "$Baud", '--before', $Before, '--after', $After)
  $a += $Command
  Write-Host ("> " + (Format-EspPython $Py) + " " + ($a -join ' ')) -ForegroundColor DarkGray
  return (Invoke-EspPython -Py $Py -Arguments $a)
}

function Test-EspPythonDeps {
  param([hashtable]$Py, [switch]$NeedEsptool)
  if (-not $Py) {
    Write-EspError '错误: 找不到 Python。请安装 Python 3（安装时勾选 py launcher）: https://www.python.org/downloads/'
    return $false
  }
  $ok = $true
  $code = Invoke-EspPython -Py $Py -Arguments @('-c', 'import serial')
  if ($code -ne 0) {
    Write-EspError ("错误: 缺少 pyserial。请运行: " + (Format-EspPython $Py) + " -m pip install pyserial")
    $ok = $false
  }
  if ($NeedEsptool) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $null = & $Py.Exe @($Py.Pre) -m esptool version 2>&1; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $prev }
    if ($code -ne 0) {
      Write-EspError ("错误: 缺少 esptool。请运行: " + (Format-EspPython $Py) + " -m pip install esptool")
      $ok = $false
    }
  }
  return $ok
}

function Get-EspPorts {
  # 调 esp32_ports.py，返回对象数组: Index, Device, Vid, Pid, State, Description
  param([hashtable]$Py)
  $helper = Join-Path $script:EspToolsDir 'esp32_ports.py'
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    $lines = & $Py.Exe @($Py.Pre) $helper 2>&1
  } finally {
    $ErrorActionPreference = $prev
  }
  $result = @()
  foreach ($line in $lines) {
    $text = "$line"
    $parts = $text -split "`t"
    if ($parts.Count -lt 6) { continue }
    $result += [pscustomobject]@{
      Index       = $parts[0]
      Device      = $parts[1].ToUpper()
      Vid         = $parts[2].ToUpper()
      Pid         = $parts[3].ToUpper()
      State       = $parts[4]
      Description = $parts[5]
    }
  }
  return ,$result
}

function Get-EspStateLabel([string]$State) {
  switch ($State) {
    'download'  { return '下载模式 (USB-Serial/JTAG)' }
    'running'   { return '固件运行中 (CDC + HID Digitizer)' }
    'esp-other' { return 'ESP32 其它模式' }
    'uart'      { return 'CH343 UART (右边 Type-C)' }
    default     { return '其它串口' }
  }
}

function Show-EspPorts {
  param([object[]]$Ports)
  if (-not $Ports -or $Ports.Count -eq 0) {
    Write-EspWarn '  （系统里没有任何串口）'
    return
  }
  foreach ($p in $Ports) {
    $mark = '  '
    if ($p.State -in @('download', 'running', 'esp-other', 'uart')) { $mark = '* ' }
    Write-Host ("  {0}[{1}] {2,-6} VID={3} PID={4}  {5,-32} {6}" -f $mark, $p.Index, $p.Device, $p.Vid, $p.Pid, (Get-EspStateLabel $p.State), $p.Description)
  }
}

function Find-EspPort {
  param([object[]]$Ports, [string]$Device)
  $want = $Device.ToUpper()
  foreach ($p in $Ports) { if ($p.Device -eq $want) { return $p } }
  return $null
}

function Select-EspPortFromList {
  # 未指定端口时的自动选择：优先下载模式(PID 1001)，其次运行中(PID A55A)，再次其它 303A
  param([object[]]$Ports)
  foreach ($state in @('download', 'running', 'esp-other')) {
    $hits = @($Ports | Where-Object { $_.State -eq $state })
    if ($hits.Count -gt 0) { return $hits[0] }
  }
  return $null
}

function Select-EspDownloadPort {
  # 等待期间找下载模式口：优先之前用的同一个口，否则任一 PID 1001
  param([object[]]$Ports, [string]$PreferDevice = '')
  $dl = @($Ports | Where-Object { $_.State -eq 'download' })
  if ($PreferDevice) {
    foreach ($p in $dl) { if ($p.Device -eq $PreferDevice.ToUpper()) { return $p } }
  }
  if ($dl.Count -gt 0) { return $dl[0] }
  return $null
}

function Read-EspChoice {
  param([string]$Prompt)
  try { return (Read-Host $Prompt) } catch { return $null }
}

function Resolve-EspPortInteractive {
  # -Interactive 且有多个 ESP32 串口时让用户选
  param([object[]]$Ports)
  $cands = @($Ports | Where-Object { $_.State -in @('download', 'running', 'esp-other', 'uart') })
  if ($cands.Count -le 1) { return $null }
  Write-EspInfo '发现多个 ESP32 相关串口：'
  Show-EspPorts -Ports $Ports
  $ans = Read-EspChoice '请输入要使用的序号（直接回车 = 自动选择）'
  if ($ans) {
    foreach ($p in $Ports) { if ("$($p.Index)" -eq $ans.Trim()) { return $p } }
    Write-EspWarn "序号 $ans 无效，改为自动选择。"
  }
  return $null
}

function Resolve-EspFirmwareDir {
  param([string]$FirmwareDir)
  if (-not $FirmwareDir) { $FirmwareDir = Join-Path $script:EspProjectRoot 'firmware' }
  return [System.IO.Path]::GetFullPath($FirmwareDir)
}

function Test-EspFirmwareFiles {
  # 检查 4 个 bin，打印大小和 MD5；全部存在返回 $true
  param([string]$FirmwareDir, [switch]$Quiet)
  $items = @(
    @{ Name = 'bootloader.bin'; Addr = '0x0' },
    @{ Name = 'partitions.bin'; Addr = '0x8000' },
    @{ Name = 'boot_app0.bin';  Addr = '0xe000' },
    @{ Name = 'firmware.bin';   Addr = '0x10000' }
  )
  $ok = $true
  if (-not $Quiet) { Write-EspInfo "固件目录: $FirmwareDir" }
  foreach ($it in $items) {
    $path = Join-Path $FirmwareDir $it.Name
    if (Test-Path -LiteralPath $path -PathType Leaf) {
      if (-not $Quiet) {
        $f = Get-Item -LiteralPath $path
        $md5 = (Get-FileHash -LiteralPath $path -Algorithm MD5).Hash.ToLower()
        Write-Host ("  OK   {0,-16} {1,-8} {2,10} 字节  MD5 {3}  {4}" -f $it.Name, $it.Addr, $f.Length, $md5, $f.LastWriteTime.ToString('yyyy-MM-dd HH:mm'))
      }
    } else {
      Write-EspError ("  缺少 {0,-16} {1}" -f $it.Name, $path)
      $ok = $false
    }
  }
  if (-not $ok) {
    Write-EspError '请先编译（Linux/box: ./tools/build.sh），再把 4 个 bin 放到上面的 firmware 目录。'
  }
  return $ok
}

function Get-EspFirmwareArgs {
  param([string]$FirmwareDir)
  return @(
    '0x0',     (Join-Path $FirmwareDir 'bootloader.bin'),
    '0x8000',  (Join-Path $FirmwareDir 'partitions.bin'),
    '0xe000',  (Join-Path $FirmwareDir 'boot_app0.bin'),
    '0x10000', (Join-Path $FirmwareDir 'firmware.bin')
  )
}

function Show-EspDownloadModeHelp {
  Write-Host ''
  Write-EspWarn '请让板子进入下载模式（用左边 Type-C 连接电脑）：'
  Write-EspWarn '  1. 按住 BOOT 键不放'
  Write-EspWarn '  2. 点一下 RESET 键，然后松开'
  Write-EspWarn '  3. 松开 BOOT 键'
  Write-EspWarn '进入下载模式后，串口通常会变成 VID_303A PID_1001（USB-Serial/JTAG），COM 号可能变化（例如 COM6 → COM4）。'
}

function Show-EspAfterFlashHelp {
  param([hashtable]$Py)
  $pycmd = Format-EspPython $Py
  Write-Host ''
  Write-EspOk '==================== 烧录完成 FLASH_OK ===================='
  Write-EspWarn '下一步：拔掉【左边】Type-C，等 1~2 秒再插回去。'
  Write-EspWarn '（烧完后按 RESET 或 esptool 的 hard-reset 往往不够，板子可能仍停在 PID 1001 下载模式；'
  Write-EspWarn '  必须拔插左边 Type-C，TinyUSB 才会重新枚举成 PID A55A "ESP32-S3 Abs Mouse"。）'
  Write-Host ''
  Write-EspInfo '重新插好后验证（任选其一）：'
  Write-EspInfo '  powershell -ExecutionPolicy Bypass -File tools\wait_a55a.ps1'
  Write-EspInfo "  $pycmd tools\hid_cmd.py INFO        # 回复里应含 digitizer-vdesk"
  Write-EspInfo "  $pycmd tools\esp32_vdesk_test.py    # 虚拟桌面定位测试（会移动光标）"
}
