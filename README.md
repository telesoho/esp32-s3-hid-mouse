# ESP32-S3 Absolute USB HID Pointer (Digitizer → virtual desktop)

Absolute-coordinate USB HID pointer for ESP32-S3 DevKitC-1 N16R8.

Windows maps a generic absolute **mouse** to the **primary monitor only**
(`mouhid.sys` does not set `MOUSE_VIRTUAL_DESKTOP`). This firmware therefore
exposes an **external Digitizer** (Usage Page `0x0D`, Usage `0x01`), which
Windows maps onto the full virtual desktop, while keeping the same CDC
ASCII protocol as `pi4-hid-mouse`.

## Hardware
- Left Type-C: native USB OTG (this firmware: CDC + HID)
- Right Type-C: CH343 UART (flash / serial; not required once left-port CDC works)

## Build
```bash
pio run -d /workspace/esp32-s3-hid-mouse
```

## Flash (Windows)
Hold BOOT, tap RESET, release BOOT, then (example COM6 — use your port):

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\telesoho\prjs\my\esp32-s3-hid-mouse\tools\flash_com3.ps1 -Port COM6
```

Or with esptool directly against `firmware\`:

```powershell
py -3 -m esptool --chip esp32s3 -p COM6 -b 460800 --before default_reset --after no_reset flash-id
py -3 -m esptool --chip esp32s3 -p COM6 -b 460800 --before no_reset --after hard_reset write_flash --flash_mode dio --flash_freq 80m --flash_size 16MB 0x0 firmware\bootloader.bin 0x8000 firmware\partitions.bin 0xe000 firmware\boot_app0.bin 0x10000 firmware\firmware.bin
```

After flash, unplug/replug the **left** Type-C (RESET is not enough) so TinyUSB re-enumerates.

Windows should see a composite device with:
- USB CDC serial port (send commands here; open with DTR asserted)
- HID digitizer VID_303A&PID_A55A (product name still `ESP32-S3 Abs Mouse`)

## Commands (newline-terminated)
```
PING
DESKTOP 4480 1440
MOVE 100 100
CLICK 100 100
DOWN x y
UP x y
BUTTONS x y mask
HELP
INFO
```

`INFO` should contain `digitizer-vdesk`. Coordinates are pixels relative to the
virtual-desktop origin after `DESKTOP W H`.

## Standalone test (not 识局)
```powershell
py -3 C:\Users\telesoho\prjs\my\esp32-s3-hid-mouse\tools\esp32_vdesk_test.py
```
