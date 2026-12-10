<#
.SYNOPSIS
  在 Windows 上用 PlatformIO 编译固件，并把 4 个烧录用 bin 汇总到 firmware\。

.DESCRIPTION
  行为与 tools/build.sh 一致：
    bootloader.bin  0x0
    partitions.bin  0x8000
    boot_app0.bin   0xe000
    firmware.bin    0x10000

.PARAMETER Clean
  先执行 pio run -t clean，再编译。

.PARAMETER NoBuild
  不编译，仅把 .pio\build 里已有产物汇总到 firmware\。

.PARAMETER Env
  PlatformIO 环境名；也可用环境变量 PIO_ENV。默认 esp32-s3-devkitc-1-n16r8。

.PARAMETER Help
  显示简要用法。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\build.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\build.ps1 -Clean
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\build.ps1 -NoBuild
#>
[CmdletBinding()]
param(
  [switch]$Clean,
  [switch]$NoBuild,
  [string]$Env = '',
  [switch]$Help
)

$ErrorActionPreference = 'Stop'

if ($Help) {
  Get-Help $MyInvocation.MyCommand.Path -Full | Out-String | Write-Host
  exit 0
}

$Root = Split-Path $PSScriptRoot -Parent
if (-not $Env) {
  $Env = if ($env:PIO_ENV) { $env:PIO_ENV } else { 'esp32-s3-devkitc-1-n16r8' }
}
$OutDir = Join-Path $Root 'firmware'

function Invoke-PlatformIo {
  param([Parameter(Mandatory)][string[]]$Arguments)
  if (Get-Command pio -ErrorAction SilentlyContinue) {
    & pio @Arguments
  } else {
    & py -3 -m platformio @Arguments
  }
  if ($LASTEXITCODE -ne 0) {
    throw "PlatformIO 退出码 $LASTEXITCODE"
  }
}

function Find-BootApp0 {
  param([string]$BuildDir, [string]$FirmwareDir)
  $inBuild = Join-Path $BuildDir 'boot_app0.bin'
  if (Test-Path -LiteralPath $inBuild) {
    return (Resolve-Path -LiteralPath $inBuild).Path
  }
  $core = if ($env:PLATFORMIO_CORE_DIR) { $env:PLATFORMIO_CORE_DIR } else { Join-Path $env:USERPROFILE '.platformio' }
  $pkg = Join-Path $core 'packages'
  if (Test-Path -LiteralPath $pkg) {
    $found = Get-ChildItem -Path $pkg -Filter 'boot_app0.bin' -Recurse -ErrorAction SilentlyContinue |
      Where-Object { $_.FullName -match 'framework-arduinoespressif32' } |
      Select-Object -First 1
    if ($found) { return $found.FullName }
  }
  $inFirmware = Join-Path $FirmwareDir 'boot_app0.bin'
  if (Test-Path -LiteralPath $inFirmware) {
    return (Resolve-Path -LiteralPath $inFirmware).Path
  }
  return $null
}

Push-Location $Root
try {
  Write-Host "== 工程: $Root"
  Write-Host "== 环境: $Env"
  try {
    Invoke-PlatformIo -Arguments @('--version')
  } catch {
    throw '找不到 PlatformIO。安装: py -3 -m pip install "platformio==6.2.0"'
  }

  if (-not $NoBuild) {
    if ($Clean) {
      Invoke-PlatformIo -Arguments @('run', '-d', $Root, '-e', $Env, '-t', 'clean')
    }
    Invoke-PlatformIo -Arguments @('run', '-d', $Root, '-e', $Env)
  } else {
    Write-Host '== 跳过编译（-NoBuild）'
  }

  $BuildDir = Join-Path $Root ".pio\build\$Env"
  if (-not (Test-Path -LiteralPath (Join-Path $BuildDir 'firmware.bin'))) {
    $BuildDir = $null
    $pioBuild = Join-Path $Root '.pio\build'
    if (Test-Path -LiteralPath $pioBuild) {
      foreach ($d in Get-ChildItem -LiteralPath $pioBuild -Directory) {
        if (Test-Path -LiteralPath (Join-Path $d.FullName 'firmware.bin')) {
          $BuildDir = $d.FullName
          break
        }
      }
    }
  }
  if (-not $BuildDir) {
    throw "在 $Root\.pio\build 下找不到 firmware.bin，请先编译。"
  }
  Write-Host "== 构建目录: $BuildDir"

  foreach ($f in @('bootloader.bin', 'partitions.bin', 'firmware.bin')) {
    $p = Join-Path $BuildDir $f
    if (-not (Test-Path -LiteralPath $p)) {
      throw "缺少 $p"
    }
  }

  $bootApp0 = Find-BootApp0 -BuildDir $BuildDir -FirmwareDir $OutDir
  if (-not $bootApp0) {
    throw '找不到 boot_app0.bin（应在 Arduino 框架包 tools\partitions\ 下）。'
  }

  New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
  foreach ($f in @('bootloader.bin', 'partitions.bin', 'firmware.bin')) {
    $src = Join-Path $BuildDir $f
    $dst = Join-Path $OutDir $f
    if ((Test-Path -LiteralPath $dst) -and ((Get-FileHash $src).Hash -ne (Get-FileHash $dst).Hash)) {
      Write-Host "   更新 $f"
    }
    Copy-Item -LiteralPath $src -Destination $dst -Force
  }
  $bootDst = Join-Path $OutDir 'boot_app0.bin'
  $bootSrc = (Resolve-Path -LiteralPath $bootApp0).Path
  $bootDstFull = [System.IO.Path]::GetFullPath($bootDst)
  if ($bootSrc -ine $bootDstFull) {
    Copy-Item -LiteralPath $bootSrc -Destination $bootDst -Force
  }
  Write-Host "== boot_app0.bin 来源: $bootSrc"

  Write-Host ''
  Write-Host '== 烧录用固件（firmware\）'
  $rows = @(
    @{ Name = 'bootloader.bin'; Addr = '0x0' },
    @{ Name = 'partitions.bin'; Addr = '0x8000' },
    @{ Name = 'boot_app0.bin'; Addr = '0xe000' },
    @{ Name = 'firmware.bin'; Addr = '0x10000' }
  )
  '{0,-16} {1,-9} {2,10}  {3}' -f '文件', '烧录地址', '大小(字节)', 'SHA256' | Write-Host
  foreach ($row in $rows) {
    $path = Join-Path $OutDir $row.Name
    $size = (Get-Item -LiteralPath $path).Length
    $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    '{0,-16} {1,-9} {2,10}  {3}' -f $row.Name, $row.Addr, $size, $hash | Write-Host
  }

  Write-Host ''
  Write-Host '== 下一步（烧录）'
  Write-Host '   1. 板子进下载模式：按住 BOOT，点一下 RESET，松开 BOOT'
  Write-Host '   2. powershell -ExecutionPolicy Bypass -File tools\flash.ps1'
  Write-Host '   详见 docs\编译与烧录.md'
} finally {
  Pop-Location
}