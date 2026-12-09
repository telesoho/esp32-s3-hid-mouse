# ESP32 模拟鼠标固件 GitHub Action 发布编译 Implementation Plan

> **本计划只是计划（2026-12-09 22:14 Asia/Shanghai）：** 写计划时没有改任何文件，没有新增 workflow，没有编译，没有 commit / push，也没有在 GitHub 上创建 release。

**Goal:** 在 `telesoho/esp32-s3-hid-mouse` 仓库加一个 GitHub Action。在 GitHub 上发布 release 时，由它自动用 PlatformIO 编译 ESP32-S3 固件，把烧录用的 4 个 bin 打成一个 zip，作为附件挂到这个 release 上。

**不做的事：**
- 不改固件源码 `src/main.cpp`、不改 `platformio.ini`。
- 不让 CI 把编译出来的 bin 提交回 `master`。仓库里 `firmware/` 的 bin 保持人工更新，CI 只往 release 挂附件。
- 不做烧录。烧录仍在 Windows 上用 `tools\flash.ps1`。
- 不 commit、不 push（由本地 Cursor 执行本计划时再做）。

---

## 已确认的事实（2026-12-09 22:14）

仓库：`https://github.com/telesoho/esp32-s3-hid-mouse.git`，默认分支 `master`。

- GitHub 上没有 `.github/` 目录，没有 workflow（workflows 数 0）。没有 release，也没有 tag。
- GitHub `master` = `cf2718c`。Windows 本地 `master` = `0db59d2`（`feat: Implement LIFT command and add cursor restore probe script`），**比 origin/master 超前 1 个提交，还没 push**。这个提交改了 `src/main.cpp`（加 `LIFT`），并新增 `tools/cursor_restore_probe.py`。
- **自定义 variant 没有进仓库。** `platformio.ini` 第 14–15 行写了：

  ```ini
  board_build.variants_dir = variants
  board_build.variant = esp32s3_abs_mouse
  ```

  但 GitHub 根目录只有 `.gitignore`、`README.md`、`docs/`、`firmware/`、`platformio.ini`、`src/`、`tools/`，没有 `variants/`。Windows 工程目录里也没有 `variants\`。这份文件只在 box 的副本里：`/workspace/esp32-s3-hid-mouse/variants/esp32s3_abs_mouse/pins_arduino.h`。
- 这份 variant 和 Arduino 框架自带的 `variants/esp32s3/pins_arduino.h` 相比，关键差别是 USB 身份：

  ```c
  #define USB_VID 0x303A
  #define USB_PID 0xA55A
  #define USB_MANUFACTURER "telesoho"
  #define USB_PRODUCT "ESP32-S3 Abs Mouse"
  #define USB_SERIAL "esp32s3-abs-mouse-001"
  ```

  框架自带的是 `USB_PID 0x1001`，没有产品名。识局和烧录脚本都按运行中 PID `A55A` 认这块板。**缺了 variant，CI 要么直接报找不到 variant 而失败，要么编出 PID 不对的固件。所以提交 variant 是做 Action 之前必须先做的一步。**
- 编译方式：`tools/build.sh`（bash）。它调用 `pio run -e esp32-s3-devkitc-1-n16r8`，再把 4 个 bin 汇总到 `firmware/`：

  | 文件 | 烧录地址 | 来源 |
  |---|---|---|
  | `bootloader.bin` | `0x0` | `.pio/build/<env>/` |
  | `partitions.bin` | `0x8000` | `.pio/build/<env>/` |
  | `boot_app0.bin` | `0xe000` | Arduino 框架包 `tools/partitions/` |
  | `firmware.bin` | `0x10000` | `.pio/build/<env>/` |

- 平台版本固定：`platform = espressif32 @ 6.9.0`。box 上 PlatformIO Core 是 6.2.0。
- `.gitignore` 只有 `__pycache__/` 和 `*.pyc`，不会挡住 `variants/` 或 workflow。
- 烧录脚本 `tools\flash.ps1` 依赖同目录的 `esp32_flash_common.ps1`，后者调用 `tools\esp32_ports.py`，固件目录默认 `<工程根>\firmware`。所以发布包要保持仓库原来的目录结构。

---

## Task 1: 把自定义 variant 放进仓库

- [ ] **Step 1:** 把 box 上的 `/workspace/esp32-s3-hid-mouse/variants/esp32s3_abs_mouse/pins_arduino.h` 复制到 Windows 工程 `C:\Users\telesoho\prjs\my\esp32-s3-hid-mouse\variants\esp32s3_abs_mouse\pins_arduino.h`。
- [ ] **Step 2:** 确认文件开头包含 `USB_PID 0xA55A` 和 `USB_PRODUCT "ESP32-S3 Abs Mouse"`。
- [ ] **Step 3:** 本地先编一次确认能过（在 box 上，或本机装了 PlatformIO 的话在本机）：

  ```bash
  ./tools/build.sh --clean
  strings firmware/firmware.bin | grep -F "ESP32-S3 Abs Mouse"
  ```

  期望：编译成功，`strings` 能找到 `ESP32-S3 Abs Mouse`。
- [ ] **Step 4:** 把 `variants/esp32s3_abs_mouse/pins_arduino.h` 加入提交。可以和本地还没 push 的 `0db59d2`（LIFT）一起 push，这样第一个 release 就能带上 `LIFT`。

---

## Task 2: 新增 workflow `.github/workflows/release-firmware.yml`

- [ ] **Step 1:** 新建文件，内容如下：

  ```yaml
  name: Release firmware

  on:
    release:
      types: [published]
    workflow_dispatch:

  permissions:
    contents: write

  jobs:
    build:
      runs-on: ubuntu-latest
      env:
        PIO_ENV: esp32-s3-devkitc-1-n16r8
      steps:
        - uses: actions/checkout@v4

        - uses: actions/setup-python@v5
          with:
            python-version: "3.12"

        - name: Install PlatformIO
          run: pip install "platformio==6.2.0"

        - name: Check custom variant is in the repo
          run: |
            test -f variants/esp32s3_abs_mouse/pins_arduino.h
            grep -q "0xA55A" variants/esp32s3_abs_mouse/pins_arduino.h

        - name: Build firmware
          run: ./tools/build.sh --clean

        - name: Verify firmware identity
          run: |
            for f in bootloader.bin partitions.bin boot_app0.bin firmware.bin; do
              test -s "firmware/$f"
            done
            strings firmware/firmware.bin | grep -F "ESP32-S3 Abs Mouse"

        - name: Package release zip
          run: |
            if [ "${{ github.event_name }}" = "release" ]; then
              NAME="${{ github.event.release.tag_name }}"
            else
              NAME="manual-${GITHUB_SHA::7}"
            fi
            PKG="dist-release/esp32-s3-hid-mouse-${NAME}"
            mkdir -p "$PKG/firmware" "$PKG/tools" "$PKG/docs"
            cp firmware/bootloader.bin firmware/partitions.bin firmware/boot_app0.bin firmware/firmware.bin "$PKG/firmware/"
            cp tools/flash.ps1 tools/esp32_flash_common.ps1 tools/esp32_ports.py "$PKG/tools/"
            cp "docs/编译与烧录.md" "$PKG/docs/"
            (cd "$PKG/firmware" && sha256sum bootloader.bin partitions.bin boot_app0.bin firmware.bin) > "$PKG/firmware/SHA256SUMS.txt"
            (cd dist-release && zip -r "esp32-s3-hid-mouse-${NAME}.zip" "esp32-s3-hid-mouse-${NAME}")
            ls -l dist-release

        - name: Upload to release
          if: github.event_name == 'release'
          env:
            GH_TOKEN: ${{ github.token }}
          run: gh release upload "${{ github.event.release.tag_name }}" dist-release/*.zip --clobber

        - name: Upload workflow artifact
          uses: actions/upload-artifact@v4
          with:
            name: esp32-s3-hid-mouse-firmware
            path: |
              dist-release/*.zip
              firmware/*.bin
  ```

  说明：
  - 触发条件：`release: published` 是老板要的发布时自动编译。另外加了 `workflow_dispatch`，可以在 Actions 页面手动跑一次，不用先发 release 就能验证，产物存在这次运行的 Artifacts 里。
  - 用 `ubuntu-latest`，因为 `tools/build.sh` 是 bash 脚本，直接复用，不另写一套编译步骤。
  - `permissions: contents: write` 是上传 release 附件所必需的。
  - 用 runner 自带的 `gh release upload`，不引入第三方 action。
  - zip 里保持仓库目录结构（`firmware\`、`tools\`、`docs\`），解压后在解压目录运行 `powershell -ExecutionPolicy Bypass -File tools\flash.ps1` 就能烧。
  - `SHA256SUMS.txt` 放在 zip 内的 `firmware/` 里，方便核对下载的 bin。

- [ ] **Step 2:** 不需要改 `tools/build.sh`。它找 `boot_app0.bin` 的顺序是构建目录、现有 `firmware/`、`~/.platformio/packages/framework-arduinoespressif32*/tools/partitions/`。CI 全新环境里前两处可能没有，第三处在 PlatformIO 装好框架后存在。如果 CI 报「找不到 boot_app0.bin」，再看是不是 `PLATFORMIO_CORE_DIR` 不在 `~/.platformio`。

---

## Task 3: 验证

- [ ] **Step 1:** 提交并 push `variants/` 和 `.github/workflows/release-firmware.yml`（连同本地未 push 的 LIFT 提交）。
- [ ] **Step 2:** 在 GitHub 仓库 Actions 页面，选 `Release firmware`，点 `Run workflow`（手动触发）。期望：绿色通过，「Verify firmware identity」一步找到 `ESP32-S3 Abs Mouse`，Artifacts 里有 zip。
- [ ] **Step 3:** 下载这个 zip，解开，在 Windows 上对比：`firmware\firmware.bin` 里 HELP 文本应该有 `LIFT`（前提是 LIFT 提交已 push）。用：

  ```powershell
  py -3 -c "import re,sys; d=open(sys.argv[1],'rb').read(); print(b'LIFT' in d, b'ESP32-S3 Abs Mouse' in d)" firmware\firmware.bin
  ```

- [ ] **Step 4:** 发布一个正式 release（例如 tag `v0.1.0`）。期望：release 页面自动出现 `esp32-s3-hid-mouse-v0.1.0.zip` 附件。
- [ ] **Step 5:** 下载 release 附件，用 `tools\flash.ps1 -Check` 检查文件齐全，再决定是否烧录。烧录仍按之前的重新编译烧录计划走，不在本计划里做。

---

## 风险和注意

- **variant 缺失是首要风险。** 没提交 `variants/` 之前，不要发 release，CI 编译不可信。
- **LIFT 还没 push。** 如果在 push `0db59d2` 之前发 release，CI 编译的是 GitHub 上的 `cf2718c`，出来的固件没有 `LIFT`。
- 发布包里的烧录脚本依赖 Windows 上的 Python 和 `esptool`、`pyserial`，和现在本地烧录一样，CI 不负责安装这些。
- 不生成单个合并 bin（`merge_bin`）。现有烧录流程用 4 个 bin，保持一致。如果以后想要一个文件烧录，再单独加。
