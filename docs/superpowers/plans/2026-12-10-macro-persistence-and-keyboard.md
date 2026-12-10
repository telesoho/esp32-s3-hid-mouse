# ESP32-S3 宏、持久化与键盘按住 Implementation Plan

> **本计划只是计划（2026-12-10 12:19 Asia/Shanghai）：** 写计划时没有改固件，没有编译，没有烧录，没有 commit / push。本地 Cursor 执行本计划时再改代码。

**Goal:** 在同一块 ESP32-S3 板上，给现有数位笔和键盘串口协议加上：内联宏 `MACRO`、键盘按住 `KDOWN`/`KUP`、按下不抬的 `DRAG`、保持笔尖状态的相对移动 `RMOVE`、显式复位 `RESET`、宏内延时 `WAIT`，以及用 NVS 保存自定义宏。

**不做的事：**
- 写这份计划时不改 `src/main.cpp`、不改 `tools/keyboard_hid_test.py`。
- 不烧录，不提交，不 push。
- 不改 USB VID/PID。运行中 PID 保持 `A55A`。
- 不改分区表。NVS 用已有的 `nvs` 分区。
- 不实现笔侧键、橡皮擦、滚轮、多点触控、宏嵌套、`REPEAT`。

---

## 已确认的事实（2026-12-10）

工程：`C:\Users\telesoho\prjs\my\esp32-s3-hid-mouse`。固件源码 `src\main.cpp`。

- USB 复合设备：CDC 串口，加上同一个 HID 接口里的两份报告。键盘 Report ID `1`，数位笔 Report ID `2`。
- 一行正文最多 200 个字符。`loop()` 在追加下一个字符前检查 `lineBuf.length() < 200`。第 201 个正文字符到来时清空这一行，立刻回复 `ERR line too long`。正常一行在换行时交给 `handleLine`。
- 底层 USB CDC 接收队列默认 256 字节。固件没有调用 `setRxBufferSize`。这不是一行长度上限。
- 非 `TYPE` 命令按空格切段，最多 5 段，含命令名。`TYPE` 取第一个空格之后的整段。
- `MOVE` 调用 `sendPointer(x, y, 0)`：In Range 置位，Tip 清零。它不调用 `liftPointer`。
- `DOWN` 调用 `sendPointer(x, y, 0x01)`。`BUTTONS x y 1` 也能按着笔尖移动。
- `LIFT` 在最后的 HID 坐标发 flags=0，Tip 和 In Range 都清零。
- 固件只保存 `lastHidX`、`lastHidY`，没有保存像素坐标，也没有单独保存 Tip / In Range 状态。`RMOVE` 和 `RESET` 需要补这两份状态。
- 键盘现在只有点按：`HidKeyboardDevice::tap` 按下约 20 ms，`releaseAll`，再等约 15 ms。`sendReport` 一次只放一个普通键。没有按住状态。
- `lookupNamedKey` 认识字母、数字、`ENTER`、`ESC`、`TAB`、`SPACE`、`BACKSPACE`、方向键。没有 `F1` 到 `F12`，没有修饰键名。
- 固件没有 `#include <Preferences.h>`，没有 NVS，没有 `MACRO`。
- 分区表 `default_16MB.csv`：`nvs` 在 `0x9000`，大小 `0x5000`（20KB）；`spiffs` 约 3.4MB。本计划只用 `nvs`。
- NVS 键名最多 15 个字符（`NVS_KEY_NAME_MAX_SIZE` 为 16，含结尾空字符）。宏名字允许到 32 个字符，所以宏名字不能直接当 NVS 键。
- 当前 Windows 工程 `firmware\` 里的键盘固件文件名不是 `flash.ps1` 要的四个标准名，并且缺 `boot_app0.bin`。引导程序和分区表若与现有版本相同，可以只烧应用固件到 `0x10000`。

协议设计以聊天里的《ESP32-S3 HID 数位笔与键盘串口协议》第 5、6、7、10、13 节为准。

---

## Task 1: 键盘按住状态，实现 `KDOWN` / `KUP`，扩展 `KEY`

- [ ] **Step 1:** 在 `HidKeyboardDevice` 增加一份按住状态：1 字节修饰键，最多 6 个普通键位。增加 `sendHeld()`，把这份状态作为 Report ID 1 发出去。`releaseAll` 清掉这份状态再发空报告。
- [ ] **Step 2:** `tap` 仍是点按。点按前如果已有按住的键，点按结束后要恢复按住状态，不能把之前按住的键一起松开。若这次点按会让普通键超过 6 个，整条 `KEY` 失败，回复 `ERR too many keys`。
- [ ] **Step 3:** 在 `lookupNamedKey` 增加：
  - `F1` 到 `F12`
  - `CTRL`、`SHIFT`、`ALT`、`WIN`，默认左修饰键
  - `LCTRL`、`RCTRL`、`LSHIFT`、`RSHIFT`、`LALT`、`RALT`、`LWIN`、`RWIN`
- [ ] **Step 4:** 新增 `KDOWN key [key ...]`：把列出的键加入按住状态并发送。再次发送时累加。普通键超过 6 个则整条失败，不悄悄丢掉多出来的键。
- [ ] **Step 5:** 新增 `KUP key [key ...]`：只松开列出的键。无参数的 `KUP` 松开全部键盘键。
- [ ] **Step 6:** 当前切段最多 5 段。`KDOWN` 若要一次带超过 4 个键名，把 `maxParts` 提到至少 8，或者对 `KDOWN`/`KUP` 单独解析剩余键名。
- [ ] **Step 7:** 单独一行的 `UP`、`DOWN` 仍是笔。`KEY UP`、`KDOWN UP` 才是方向键。
- [ ] **Step 8:** 更新 `HELP`，加入 `KDOWN`、`KUP`。

成功回复建议：`OK KDOWN`、`OK KUP`。

**编译验证：** 编译通过。此时还不烧录也可以，但要上板验证就必须烧录，见 Task 9。

---

## Task 2: 新增 `DRAG x y`

- [ ] **Step 1:** 在 `handleLine` 的 `MOVE` 分支旁边加 `DRAG`。调用现有 `sendPointer(x, y, 0x01)`。不要改 `sendPointer` 对 `buttons == 0` 的含义，否则会改变 `MOVE`。
- [ ] **Step 2:** 成功回复 `OK DRAG`。参数个数不是 2 个坐标时回复 `ERR bad args`。
- [ ] **Step 3:** `HELP` 加入 `DRAG x y`。

`DRAG` 是绝对坐标，并且 Tip 按下、In Range 置位。它和 `BUTTONS x y 1` 效果相同，名字更明确。

---

## Task 3: 记下笔尖状态，实现 `RMOVE dx dy`

- [ ] **Step 1:** 增加像素坐标 `lastPixelX`、`lastPixelY`，以及 `lastTip`、`lastInRange`。在 `sendPointer` 和 `liftPointer` 里一起更新。现在 `lastHidX`/`lastHidY` 是 HID 坐标 0 到 32767，不能直接拿来做像素相对位移。
- [ ] **Step 2:** 新增 `RMOVE dx dy`。新像素 = 最后像素 + 相对位移，再按桌面宽高夹紧，规则与 `toHid` 相同。
- [ ] **Step 3:** `RMOVE` 保持当前 Tip 和 In Range。笔尖正按下则移动后仍按下；悬停则仍悬停；`LIFT` 之后 Tip 和 In Range 都是 0，`RMOVE` 不要自动把笔放回 In Range。
- [ ] **Step 4:** `dx`、`dy` 可为负，十进制或 `0x` 十六进制，沿用 `strtol`。
- [ ] **Step 5:** 成功回复 `OK RMOVE`。本计划不做 `RDRAG`，只在文档里保留这个预留名。

---

## Task 4: 新增 `RESET`

- [ ] **Step 1:** `RESET` 无参数。松开全部键盘按住状态，并在笔的最后坐标发 flags=0，相当于键盘全松开加 `LIFT`。
- [ ] **Step 2:** 成功回复 `OK RESET`。
- [ ] **Step 3:** 默认不设自动超时。主机停止发送、但 USB 仍连接时，按住的键和笔尖保持。拔掉 USB 后由主机释放设备。不要在本计划里加空闲超时。

---

## Task 5: 内联宏 `MACRO`

- [ ] **Step 1:** 语法：`MACRO action [, action ...]`。一行一条。动作之间用英文逗号。
- [ ] **Step 2:** 整行，包括逗号和空格，计入现有 200 字符上限。超长仍走现有 `ERR line too long`。
- [ ] **Step 3:** 先检查，再执行。任何一个动作名字不认识，或参数不合法，一个动作都不执行。
- [ ] **Step 4:** 回复一行只回一次：
  - 全部成功：`OK MACRO <动作个数>`
  - 检查失败：`ERR MACRO step <i>: unknown action` 或 `ERR MACRO step <i>: bad args`
  - 执行中 HID 发送失败：停止后面的动作，已发出的按住状态保持，回复 `ERR MACRO step <i>: send failed`
- [ ] **Step 5:** `<i>` 从 1 开始。
- [ ] **Step 6:** 宏执行完不自动 `KUP`，不自动 `LIFT`。
- [ ] **Step 7:** 把单条命令的解析和执行拆成可复用函数，让 `MACRO` 的每个动作走同一套检查，避免两套命令表不一致。
- [ ] **Step 8:** 动作文本不要含逗号。当前没有引号规则。

示例：

```text
MACRO KDOWN SHIFT, DOWN 800 400, DRAG 1200 400, UP 1200 400, KUP
```

---

## Task 6: 宏内延时 `WAIT ms`

- [ ] **Step 1:** `WAIT ms` 只能作为 `MACRO` 里的动作。单独一行的 `WAIT` 回复 `ERR unknown command`，除非以后决定开放。本计划按「仅宏内」做。
- [ ] **Step 2:** `ms` 为 0 到 60000。超出或不是整数：该动作检查失败，整行宏不执行。
- [ ] **Step 3:** `WAIT` 期间不读下一条串口命令也可以，因为当前 `loop` 是收完一行再处理。若 `WAIT` 很长，这段时间不处理新命令。计划里接受这一点，并在测试里用短延时。
- [ ] **Step 4:** `WAIT` 不算 HID 报告。它用于键盘和笔之间的时序。

---

## Task 7: 宏持久化

用 Arduino `Preferences` 写已有 `nvs` 分区。不改分区表。

### 短编号

- [ ] **Step 1:** 用户可见的宏名字：字母、数字、下划线，1 到 32 个字符，区分大小写。
- [ ] **Step 2:** NVS 键用短编号，例如 `m00` 到 `m99`。值里保存宏名字和正文。另用一个键保存已用编号或名字索引，例如 `idx`。
- [ ] **Step 3:** 上电在 `setup()` 打开 Preferences，把已存宏读进内存缓存。之后调用和列出都先看内存。
- [ ] **Step 4:** 写 NVS 失败时不要只改缓存，回复 `ERR nvs`。

### 命令

| 命令 | 语法 | 作用 |
| --- | --- | --- |
| `SAVE_MACRO` | `SAVE_MACRO name body` | 写入 NVS 并更新缓存。同名覆盖。只保存，不执行。 |
| `LOAD_MACRO` | `LOAD_MACRO name` | 取出正文并执行。 |
| `LIST_MACROS` | `LIST_MACROS` | 列出已存宏名。 |
| `DELETE_MACRO` | `DELETE_MACRO name` | 从 NVS 和缓存删除。 |

- [ ] **Step 5:** `SAVE_MACRO` 的正文是名字后面的整段，可以有空格和逗号。解析方式与 `TYPE` 相同，不要按 5 段切开。
- [ ] **Step 6:** 串口一行总共最多 200 字符。命令、空格、名字、正文都算在内。单条正文设计上限 200，但经串口一次写入时一定更短。名字 32 字符时，正文大约最多 157 字符。
- [ ] **Step 7:** 总条数受 20KB `nvs` 限制，大约几十条。空间不够回复 `ERR macro storage full`。不要把条数写成固定数字。

### 用 `MACRO` 调用已存宏

- [ ] **Step 8:** 这一行含英文逗号：内联动作列表。
- [ ] **Step 9:** 这一行在 `MACRO` 后只有一个词：先按已存宏名查找。找到就执行。没找到但这个词是已知动作：按内联的单个动作执行。两处都不是：`ERR macro not found`。
- [ ] **Step 10:** `MACRO name` 与 `LOAD_MACRO name` 做同一件事。不再实现 `MCALL`。
- [ ] **Step 11:** 已存宏的正文按第 5 节的内联宏规则执行：先检查，再执行，只回一次。已存宏正文里不要再调用另一个已存宏。调用深度最多 1 层。

建议回复：

- `OK SAVE_MACRO <name>`
- `OK DELETE_MACRO <name>`
- `OK LIST_MACROS <个数>`
- `ERR macro name`
- `ERR macro not found`
- `ERR macro storage full`
- `ERR nvs`

---

## Task 8: 扩展主机测试 `tools/keyboard_hid_test.py`

脚本不烧录。它假定板上已经是包含新命令的固件。

- [ ] **Step 1:** `HELP` 检查增加 `KDOWN`、`KUP`、`DRAG`、`RMOVE`、`RESET`、`MACRO`、`SAVE_MACRO`、`LOAD_MACRO`、`LIST_MACROS`、`DELETE_MACRO`。
- [ ] **Step 2:** 键盘：`KDOWN SHIFT`，再发一个字母键，再 `KUP`。日志记录每条回复。需要人工看记事本是否出现大写或组合键结果时，保留现有倒计时。
- [ ] **Step 3:** 笔：`DOWN` 后 `DRAG`，确认回复 `OK DRAG`。再 `RMOVE`，确认回复 `OK RMOVE`。最后 `RESET`。
- [ ] **Step 4:** 内联宏：

  ```text
  MACRO KDOWN SHIFT, DOWN 800 400, DRAG 1200 400, UP 1200 400, KUP
  ```

  期望 `OK MACRO 5`。
- [ ] **Step 5:** 坏动作：

  ```text
  MACRO KDOWN SHIFT, NOPE 1, UP 1200 400
  ```

  期望整行不执行，回复 `ERR MACRO step 2: unknown action`。
- [ ] **Step 6:** 持久化：`SAVE_MACRO`、`LIST_MACROS`、`LOAD_MACRO`、`MACRO <name>`、`DELETE_MACRO`。再断电重上电后 `LIST_MACROS`，确认宏还在。这一步要人工拔插或复位，脚本只提示。
- [ ] **Step 7:** `WAIT`：`MACRO DOWN 200 200, WAIT 30, UP 200 200`，期望一次 `OK MACRO 3`。
- [ ] **Step 8:** 日志仍写在 `tools/keyboard_hid_test.log`。

---

## Task 9: 编译验证和烧录注意点

每一次固件源码改动，要在板上看到新命令，都必须重新烧录一次。只改测试脚本、不改固件，不需要烧录。

建议顺序，每完成一个 Task 就编译一次，不要等全部写完才编译：

1. Task 1 键盘按住
2. Task 2 `DRAG`
3. Task 3 `RMOVE`
4. Task 4 `RESET`
5. Task 5 内联 `MACRO`
6. Task 6 `WAIT`
7. Task 7 持久化
8. Task 8 测试脚本。测试脚本本身不需要烧录，但它测的固件需要已经烧录。

- [ ] **Step 1:** 在能编译的环境用 PlatformIO，环境名 `esp32-s3-devkitc-1-n16r8`。工程里的 `tools/build.sh` 是 bash。Windows PowerShell 不支持 `&&`。
- [ ] **Step 2:** 编译成功后确认产物。若 `firmware\` 里仍是改名文件，不要直接指望 `flash.ps1` 能找到标准名。
- [ ] **Step 3:** 引导程序和分区表没变时，可以只写应用固件：

  ```powershell
  py -3 -m esptool --chip esp32s3 --baud 460800 --before no-reset --after hard-reset write-flash 0x10000 firmware\esp32-s3-digitizer-keyboard.bin
  ```

  文件名以这次编译实际产物为准。
- [ ] **Step 4:** 四个标准文件都在时，再用：

  ```powershell
  powershell -ExecutionPolicy Bypass -File tools\flash.ps1
  ```

- [ ] **Step 5:** 烧录用左边 Type-C。运行中 PID `A55A`。下载模式 PID `1001`：按住 BOOT，点 RESET。烧完后拔掉左边 Type-C，等 1 到 2 秒再插回。
- [ ] **Step 6:** 上电后应看到 `OK READY ESP32-S3 digitizer+keyboard-vdesk`。再用 `HELP` 确认新命令已经出现。
- [ ] **Step 7:** 持久化验证要再做一次断电重上电，确认 NVS 里的宏还在。这次重上电不是重新烧录。

---

## 完成标准

- 内联 `MACRO` 能按逗号执行，坏动作整行不执行，一行只回一次。
- `KDOWN` 能累加按住，`KUP` 能松开指定键或全部键，`F1` 到 `F12` 和修饰键名可用。
- `DRAG x y` 移动且 Tip 保持按下。
- `RMOVE dx dy` 按像素相对移动，并保持原来的 Tip 和 In Range。
- `RESET` 清掉键盘按住和笔尖、In Range。
- `SAVE_MACRO` / `LOAD_MACRO` / `LIST_MACROS` / `DELETE_MACRO` 可用，断电后宏仍在。
- `MACRO` 后只有一个已存名字时，执行已存宏。
- `WAIT ms` 可作为宏内动作，范围 0 到 60000。
- 测试脚本覆盖上述回复。
- 本计划本身不改代码、不编译、不烧录、不提交。
