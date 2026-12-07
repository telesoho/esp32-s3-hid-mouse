# ESP32-S3 Absolute USB HID Pointer (Digitizer → virtual desktop)

> **中文完整说明（编译 / 拷贝固件 / 进下载模式 / 烧录 / 拔插左边 Type-C / 验证 / 常见坑）：**
> **[`docs/编译与烧录.md`](docs/编译与烧录.md)**

## 最短用法 · Quick start

```bash
# 编译（Linux / box）：产出汇总到 firmware/ 的 4 个 bin
./tools/build.sh
```

```powershell
# 烧录（Windows，工程根目录）。先让板子进下载模式：按住 BOOT，点一下 RESET，松开 BOOT
powershell -ExecutionPolicy Bypass -File tools\flash.ps1

# 烧完：拔掉【左边】Type-C，等 1~2 秒再插回，然后验证
powershell -ExecutionPolicy Bypass -File tools\wait_a55a.ps1
py -3 tools\hid_cmd.py INFO        # 回复里应含 digitizer-vdesk
```

| 脚本 | 用途 |
| --- | --- |
| `tools/build.sh` | 编译并汇总 `firmware/`（bootloader / partitions / boot_app0 / firmware） |
| `tools/flash.ps1` | Windows 主烧录脚本（自动找 VID 303A 口，优先 PID 1001 下载模式） |
| `tools/flash_com3.ps1` | 旧入口，现为 `flash.ps1` 的包装 |
| `tools/wait_and_flash.ps1` | 等待下载模式后烧录（调用 `flash.ps1`） |
| `tools/list_esp32_ports.ps1` | 列出串口并标注下载模式 / 运行中（只读） |
| `tools/wait_a55a.ps1` | 等 PID A55A 出现后 PING / INFO 验证 |
| `tools/hid_cmd.py` | 发送单条命令（PING / INFO / DESKTOP / MOVE / CLICK ...） |
| `tools/esp32_vdesk_test.py` | 虚拟桌面定位与点击测试 |

---

Absolute-coordinate USB HID pointer for ESP32-S3 DevKitC-1 N16R8.

Windows maps a generic absolute **mouse** to the **primary monitor only**
(`mouhid.sys` does not set `MOUSE_VIRTUAL_DESKTOP`). This firmware therefore
exposes an **external Digitizer** (Usage Page `0x0D`, Usage `0x01`), which
Windows maps onto the full virtual desktop, while keeping the same CDC
ASCII protocol as `pi4-hid-mouse`.

## Hardware
- **Left** Type-C: native USB OTG (this firmware: CDC + HID). Use this port for flashing and commands.
  - Firmware running: VID `303A` PID `A55A` ("ESP32-S3 Abs Mouse")
  - Download mode (BOOT+RESET): VID `303A` PID `1001` (USB-Serial/JTAG), COM number may change
- **Right** Type-C: CH343 UART (optional)

## Build (Linux / box)
```bash
./tools/build.sh          # = pio run -d /workspace/esp32-s3-hid-mouse + copy bins to firmware/
```

## Flash (Windows)
Hold BOOT, tap RESET, release BOOT, then:

```powershell
powershell -ExecutionPolicy Bypass -File tools\flash.ps1
```

Or with esptool directly (example download-mode port COM4):

```powershell
py -3 -m esptool --chip esp32s3 -p COM4 -b 460800 --before no-reset --after no-reset flash-id
py -3 -m esptool --chip esp32s3 -p COM4 -b 460800 --before no-reset --after hard-reset write-flash --flash-mode dio --flash-freq 80m --flash-size 16MB 0x0 firmware\bootloader.bin 0x8000 firmware\partitions.bin 0xe000 firmware\boot_app0.bin 0x10000 firmware\firmware.bin
```

After flash, unplug/replug the **left** Type-C (RESET is not enough) so TinyUSB re-enumerates as PID `A55A`.

## Commands (newline-terminated)
```
PING
INFO
DESKTOP 4480 1440
MOVE 100 100
CLICK 100 100
DOWN x y
UP x y
BUTTONS x y mask
HELP
```

`INFO` should contain `digitizer-vdesk`. Coordinates are pixels relative to the
virtual-desktop origin after `DESKTOP W H`. Changing resolution only needs a new
`DESKTOP w h`; no reflash.

CDC note: open the port with **DTR=True, RTS=False**, otherwise PING times out.

## Standalone test (not 识局)
```powershell
py -3 tools\esp32_vdesk_test.py
```
