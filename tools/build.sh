#!/usr/bin/env bash
# 编译 ESP32-S3 固件（PlatformIO），并把烧录所需的 4 个 bin 汇总到 firmware/。
#
# 用法:
#   ./tools/build.sh            # 增量编译 + 汇总 firmware/
#   ./tools/build.sh --clean    # 先 pio run -t clean 再编译
#   ./tools/build.sh --no-build # 不编译，只把 .pio/build 里已有产物汇总到 firmware/
#
# 环境变量:
#   PIO_ENV   PlatformIO 环境名，默认 esp32-s3-devkitc-1-n16r8
#
# 汇总到 firmware/ 的文件（地址）:
#   bootloader.bin  0x0
#   partitions.bin  0x8000
#   boot_app0.bin   0xe000   （PlatformIO 不生成，取自 Arduino 框架自带的 boot_app0.bin）
#   firmware.bin    0x10000
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_NAME="${PIO_ENV:-esp32-s3-devkitc-1-n16r8}"
OUT_DIR="$ROOT/firmware"

DO_BUILD=1
DO_CLEAN=0
for arg in "$@"; do
  case "$arg" in
    --clean) DO_CLEAN=1 ;;
    --no-build) DO_BUILD=0 ;;
    -h|--help)
      sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) echo "未知参数: $arg（可用 --clean / --no-build / --help）" >&2; exit 2 ;;
  esac
done

# 找 pio：PATH 优先，其次常见安装位置
PIO=""
if command -v pio >/dev/null 2>&1; then
  PIO="$(command -v pio)"
elif [ -x "$HOME/.platformio/penv/bin/pio" ]; then
  PIO="$HOME/.platformio/penv/bin/pio"
elif [ -x "$HOME/design-tools/bin/pio" ]; then
  PIO="$HOME/design-tools/bin/pio"
else
  echo "错误: 找不到 pio（PlatformIO Core）。请先安装: pip install platformio" >&2
  exit 1
fi

cd "$ROOT"
echo "== 工程: $ROOT"
echo "== 环境: $ENV_NAME"
echo "== $("$PIO" --version 2>/dev/null || echo pio)"

if [ "$DO_BUILD" = 1 ]; then
  if [ "$DO_CLEAN" = 1 ]; then
    "$PIO" run -d "$ROOT" -e "$ENV_NAME" -t clean
  fi
  "$PIO" run -d "$ROOT" -e "$ENV_NAME"
else
  echo "== 跳过编译（--no-build）"
fi

# 定位构建目录：优先按环境名，否则在 .pio/build 下找含 firmware.bin 的目录
BUILD_DIR="$ROOT/.pio/build/$ENV_NAME"
if [ ! -f "$BUILD_DIR/firmware.bin" ]; then
  BUILD_DIR=""
  for d in "$ROOT"/.pio/build/*/; do
    if [ -f "$d/firmware.bin" ]; then BUILD_DIR="${d%/}"; break; fi
  done
fi
if [ -z "$BUILD_DIR" ]; then
  echo "错误: 在 $ROOT/.pio/build 下找不到 firmware.bin，请先编译。" >&2
  exit 1
fi
echo "== 构建目录: $BUILD_DIR"

for f in bootloader.bin partitions.bin firmware.bin; do
  if [ ! -f "$BUILD_DIR/$f" ]; then
    echo "错误: 缺少 $BUILD_DIR/$f" >&2
    exit 1
  fi
done

# boot_app0.bin：构建目录 > 现有 firmware/ > Arduino 框架包
BOOT_APP0=""
if [ -f "$BUILD_DIR/boot_app0.bin" ]; then
  BOOT_APP0="$BUILD_DIR/boot_app0.bin"
elif [ -f "$OUT_DIR/boot_app0.bin" ]; then
  BOOT_APP0="$OUT_DIR/boot_app0.bin"
else
  PIO_CORE="${PLATFORMIO_CORE_DIR:-$HOME/.platformio}"
  for f in "$PIO_CORE"/packages/framework-arduinoespressif32*/tools/partitions/boot_app0.bin; do
    if [ -f "$f" ]; then BOOT_APP0="$f"; break; fi
  done
fi
if [ -z "$BOOT_APP0" ]; then
  echo "错误: 找不到 boot_app0.bin（应在 Arduino 框架包 tools/partitions/ 下）。" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
for f in bootloader.bin partitions.bin firmware.bin; do
  if [ -f "$OUT_DIR/$f" ] && ! cmp -s "$BUILD_DIR/$f" "$OUT_DIR/$f"; then
    echo "   更新 $f"
  fi
  cp -f "$BUILD_DIR/$f" "$OUT_DIR/$f"
done
if [ "$BOOT_APP0" != "$OUT_DIR/boot_app0.bin" ]; then
  cp -f "$BOOT_APP0" "$OUT_DIR/boot_app0.bin"
fi
echo "== boot_app0.bin 来源: $BOOT_APP0"

echo
echo "== 烧录用固件（firmware/）"
printf '   %-16s %-9s %10s  %s\n' "文件" "烧录地址" "大小(字节)" "MD5"
print_row() { # name addr path
  local size md5
  size="$(stat -c %s "$3")"
  md5="$(md5sum "$3" | cut -d' ' -f1)"
  printf '   %-16s %-9s %10s  %s\n' "$1" "$2" "$size" "$md5"
}
print_row bootloader.bin 0x0     "$OUT_DIR/bootloader.bin"
print_row partitions.bin 0x8000  "$OUT_DIR/partitions.bin"
print_row boot_app0.bin  0xe000  "$OUT_DIR/boot_app0.bin"
print_row firmware.bin   0x10000 "$OUT_DIR/firmware.bin"

echo
echo "== 下一步（Windows 烧录）"
echo "   1. 把上面 4 个 bin 拷到 Windows 工程的 firmware\\ 目录"
echo "   2. 板子进下载模式：按住 BOOT，点一下 RESET，松开 BOOT"
printf "%s\n" "   3. 在 Windows 工程根目录: powershell -ExecutionPolicy Bypass -File tools\flash.ps1"
echo "   详见 docs/编译与烧录.md"
