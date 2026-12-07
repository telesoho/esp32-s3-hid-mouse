$ErrorActionPreference = 'Continue'
$fw = 'C:\Users\telesoho\prjs\my\esp32-s3-hid-mouse\firmware'
$port = 'COM3'
$deadline = (Get-Date).AddMinutes(5)
Write-Host ("Waiting for download mode on {0} until {1} (Asia/Shanghai box clock)" -f $port, $deadline.ToString('HH:mm:ss'))
$attempt = 0
while ((Get-Date) -lt $deadline) {
  $attempt++
  Write-Host ("--- attempt {0} {1} ---" -f $attempt, (Get-Date).ToString('HH:mm:ss'))
  & py -3 -m esptool --chip esp32s3 -p $port -b 460800 --before default_reset --after no_reset flash-id
  if ($LASTEXITCODE -eq 0) {
    Write-Host 'Chip detected. Flashing...'
    & py -3 -m esptool --chip esp32s3 -p $port -b 460800 --before no_reset --after hard_reset write_flash --flash_mode dio --flash_freq 80m --flash_size 16MB 0x0 "$fw\bootloader.bin" 0x8000 "$fw\partitions.bin" 0xe000 "$fw\boot_app0.bin" 0x10000 "$fw\firmware.bin"
    Write-Host ("FLASH_EXIT=$LASTEXITCODE")
    if ($LASTEXITCODE -eq 0) { Write-Host 'FLASH_OK'; exit 0 }
  }
  Start-Sleep -Seconds 2
}
Write-Host 'FLASH_TIMEOUT'
exit 2
