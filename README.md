# ESP32-S3 USB HID 数位笔与键盘

ESP32-S3 DevKitC-1 N16R8。左边 Type-C 是一个 USB 复合设备：CDC 串口，加上同一个 HID 接口里的两份报告。数位笔是外部数位笔（Usage Page `0x0D`，Usage `0x01`），Windows 会把它映射到整个虚拟桌面。键盘是标准键盘报告，和数位笔用不同的 Report ID，接口协议保持 NONE。

**版本文件：** `VERSION` 为 [v0.8.0](https://github.com/telesoho/esp32-s3-hid-mouse/releases/tag/v0.8.0) · **License:** [MIT](LICENSE)

本地 `src/main.cpp` 已经包含键盘、`DRAG`、`RMOVE`、`RESET`、`MACRO` 和 NVS 宏持久化。发布页上的 v0.8.0 不一定就是这份源码，以 `HELP` 和 `INFO` 的实际回复为准。

## 文档

| 文档 | 内容 |
| --- | --- |
| [`docs/编译与烧录.md`](docs/编译与烧录.md) | 获取固件、编译、进下载模式、烧录、拔插左边 Type-C、验证、常见问题 |
| [`docs/串口协议接口.md`](docs/串口协议接口.md) | 串口命令、一行长度、宏、持久化、参数范围 |

## 最短用法

仓库不保存预编译 bin（`firmware/` 已被忽略）。固件从 [GitHub Releases](https://github.com/telesoho/esp32-s3-hid-mouse/releases) 下载：发布 release 时，GitHub Action 编译并把 `esp32-s3-hid-mouse-<tag>.zip` 挂到该 release。解压后 `firmware\` 和 `tools\` 并排，在解压目录烧录。

改过本地源码时，先用下面的编译脚本生成 bin，再烧录。

```powershell
# 烧录（Windows）。先让板子进下载模式：按住 BOOT，点一下 RESET，松开 BOOT
powershell -ExecutionPolicy Bypass -File tools\flash.ps1

# 烧完：拔掉【左边】Type-C，等 1~2 秒再插回，然后验证
powershell -ExecutionPolicy Bypass -File tools\wait_a55a.ps1
py -3 tools\hid_cmd.py INFO
```

当前源码的 `INFO` 应类似：

```text
OK ESP32-S3 digitizer+keyboard-vdesk desktop=4480x1440
```

## 硬件

- **左边** Type-C：原生 USB OTG。本固件在这里提供 CDC 和 HID。烧录和发命令都用这个口。
  - 固件运行中：VID `303A` PID `A55A`（“ESP32-S3 Abs Mouse”）
  - 下载模式（按住 BOOT，点 RESET）：VID `303A` PID `1001`。COM 号可能变化
- **右边** Type-C：CH343 UART，可选

Windows 会把普通绝对鼠标限制在主屏。本固件改用外部数位笔，所以坐标可以落到整个虚拟桌面。

## 编译

只在改了源码之后需要重新编译。

Linux / box：

```bash
./tools/build.sh
```

Windows：

```powershell
powershell -ExecutionPolicy Bypass -File tools\build.ps1
```

两者都把 4 个烧录用 bin 汇总到 `firmware/`：

| 文件 | 地址 |
| --- | --- |
| `bootloader.bin` | `0x0` |
| `partitions.bin` | `0x8000` |
| `boot_app0.bin` | `0xe000` |
| `firmware.bin` | `0x10000` |

烧录细节见 [`docs/编译与烧录.md`](docs/编译与烧录.md)。

## 串口命令

一行一条，以换行结束。一行正文最多 200 个字符。命令名不区分大小写。完整语法、宏和持久化见 [`docs/串口协议接口.md`](docs/串口协议接口.md)。

当前源码 `HELP` 列出的命令：

| 类别 | 命令 |
| --- | --- |
| 数位笔 | `MOVE x y`、`CLICK x y`、`DOWN x y`、`UP x y`、`DRAG x y`、`RMOVE dx dy`、`BUTTONS x y mask`、`LIFT` |
| 键盘 | `KEY name`、`TYPE text`、`KDOWN key [key ...]`、`KUP [key ...]` |
| 复位 | `RESET` |
| 宏 | `MACRO actions`、`SAVE_MACRO name body`、`LOAD_MACRO name`、`LIST_MACROS`、`DELETE_MACRO name` |
| 桌面与查询 | `DESKTOP w h`、`PING`、`HELP`、`INFO` |

`MOVE` 是悬停，会清掉 Tip。按着笔尖移动用 `DRAG x y`，或 `BUTTONS x y 1`。

坐标是虚拟桌面的物理像素。改分辨率只需要再发 `DESKTOP w h`，不用重新烧录。

CDC 打开串口时用 **DTR=True, RTS=False**，否则 `PING` 会超时。

## 脚本

| 脚本 | 用途 |
| --- | --- |
| `tools/build.sh` | Linux / box 编译，并汇总 `firmware/` |
| `tools/build.ps1` | Windows 编译，并汇总 `firmware\` |
| `tools/flash.ps1` | Windows 主烧录脚本。自动找 VID 303A 的口，优先 PID 1001 下载模式 |
| `tools/flash_com3.ps1` | 旧入口，现在调用 `flash.ps1` |
| `tools/wait_and_flash.ps1` | 等待下载模式后再烧录 |
| `tools/list_esp32_ports.ps1` | 列出串口，标注下载模式或运行中 |
| `tools/wait_a55a.ps1` | 等 PID A55A 出现后做 `PING` / `INFO` |
| `tools/hid_cmd.py` | 发送单条串口命令 |
| `tools/esp32_vdesk_test.py` | 虚拟桌面定位与点击测试 |
| `tools/keyboard_hid_test.py` | 键盘、宏和 NVS 宏的串口测试 |

## 独立测试（不是识局）

```powershell
py -3 tools\esp32_vdesk_test.py
py -3 tools\keyboard_hid_test.py
```
