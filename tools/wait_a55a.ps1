$deadline = (Get-Date).AddMinutes(3)
Write-Host ("Waiting for VID_303A&PID_A55A until {0}" -f $deadline.ToString('HH:mm:ss'))
while ((Get-Date) -lt $deadline) {
  $found = $false
  py -3 -c "from serial.tools import list_ports
import sys
ports=list(list_ports.comports())
for p in ports:
    vid=f'{p.vid:04X}' if p.vid else '????'
    pid=f'{p.pid:04X}' if p.pid else '????'
    print(f'{p.device}: VID_{vid}&PID_{pid} {p.description}')
sys.exit(0 if any(p.vid==0x303A and p.pid==0xA55A for p in ports) else 1)"
  if ($LASTEXITCODE -eq 0) {
    Write-Host 'FOUND_A55A'
    Start-Sleep -Seconds 2
    Get-PnpDevice -Class Mouse -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match '303A|A55A' } | Format-List Status, FriendlyName, InstanceId
    py -3 'C:\Users\telesoho\prjs\my\esp32-s3-hid-mouse\tools\hid_cmd.py' PING
    Write-Host 'VERIFY_DONE'
    exit 0
  }
  Start-Sleep -Seconds 2
}
Write-Host 'WAIT_TIMEOUT'
exit 2
