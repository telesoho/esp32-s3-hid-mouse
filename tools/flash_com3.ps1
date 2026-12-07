param(
  [string]$Port = 'COM3',
  [string]$FirmwareDir = ''
)
$ErrorActionPreference = 'Stop'
if (-not $FirmwareDir) { $FirmwareDir = Join-Path $PSScriptRoot '..\firmware' }
$FirmwareDir = [System.IO.Path]::GetFullPath($FirmwareDir)
Write-Host "FirmwareDir=$FirmwareDir Port=$Port"
py -3 -m esptool --chip esp32s3 -p $Port -b 460800 --before default_reset --after no_reset flash-id
if ($LASTEXITCODE -ne 0) { throw "Probe failed. Hold BOOT, tap RESET, release BOOT, then rerun." }
py -3 -m esptool --chip esp32s3 -p $Port -b 460800 --before no_reset --after hard_reset write_flash --flash_mode dio --flash_freq 80m --flash_size 16MB 0x0 (Join-Path $FirmwareDir 'bootloader.bin') 0x8000 (Join-Path $FirmwareDir 'partitions.bin') 0xe000 (Join-Path $FirmwareDir 'boot_app0.bin') 0x10000 (Join-Path $FirmwareDir 'firmware.bin')
if ($LASTEXITCODE -ne 0) { throw "Flash failed" }
Write-Host 'FLASH_OK'
