#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
小测试：ESP32 笔把屏幕上的光标放到落点之后，GetCursorPos 读到的是哪个位置？

背景：实体鼠标停在 (100,100) 不动，ESP32 MOVE 150 1290 后，屏幕上的光标出现在 (150,1290)；
但再动实体鼠标时，光标从 (100,100) 冒出来。怀疑 GetCursorPos 读到的是实体鼠标记住的位置，
而不是笔放到的位置。之前 cursor_restore_probe.py 用 GetCursorPos 判断光标在哪，
如果怀疑成立，那几轮探测日志里「在原位」就不能说明屏幕上的光标没动。

流程：
  1. 你把实体鼠标放到一个位置，停住，回控制台按回车 -> 记为「实体鼠标位置」
  2. 脚本发 ESP32 MOVE 到落点（默认 150,1290），不发 LIFT，不调用 SetCursorPos
  3. 之后约 2 秒内连续读 GetCursorPos 和 GetPhysicalCursorPos，期间不要动实体鼠标
  4. 你看一眼屏幕上的光标在哪，然后轻轻动一下实体鼠标，回控制台按回车
  5. 脚本再读一次位置

用法：
  py -3 tools\\cursor_pos_source_test.py
  py -3 tools\\cursor_pos_source_test.py --target 4330,150
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time
from ctypes import POINTER, WinDLL, byref, c_void_p, wintypes

if sys.platform != "win32":
    sys.exit("请在 Windows 上运行此脚本。")

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("缺少 pyserial，请先运行: pip install pyserial")

ESP32_VID = 0x303A
ESP32_PID = 0xA55A
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = c_void_p(-4)

user32 = WinDLL("user32", use_last_error=True)
user32.SetThreadDpiAwarenessContext.restype = c_void_p
user32.SetThreadDpiAwarenessContext.argtypes = [c_void_p]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [POINTER(wintypes.POINT)]
user32.GetPhysicalCursorPos.restype = wintypes.BOOL
user32.GetPhysicalCursorPos.argtypes = [POINTER(wintypes.POINT)]
user32.GetSystemMetrics.restype = wintypes.INT
user32.GetSystemMetrics.argtypes = [wintypes.INT]

LOG: list[str] = []
T0 = time.perf_counter()


def log(msg: str = "") -> None:
    line = f"[{(time.perf_counter() - T0) * 1000:9.1f}ms] {msg}" if msg else ""
    print(line)
    LOG.append(line)


def get_pos(fn) -> tuple[int, int] | None:
    pt = wintypes.POINT()
    if not fn(byref(pt)):
        return None
    return int(pt.x), int(pt.y)


def dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def tag(p, mouse_pos, target) -> str:
    if p is None:
        return "读取失败"
    if dist(p, mouse_pos) <= 5:
        return "＝实体鼠标位置"
    if dist(p, target) <= 5:
        return "＝落点"
    return "在别处"


def read_both(label: str, mouse_pos, target) -> None:
    a = get_pos(user32.GetCursorPos)
    b = get_pos(user32.GetPhysicalCursorPos)
    log(f"  {label:<22} GetCursorPos={a} {tag(a, mouse_pos, target)}   "
        f"GetPhysicalCursorPos={b} {tag(b, mouse_pos, target)}")


def find_port(preferred):
    if preferred:
        return preferred
    hits = [p.device for p in list_ports.comports() if p.vid == ESP32_VID and p.pid == ESP32_PID]
    if not hits:
        raise SystemExit("未找到 ESP32 串口（VID 303A / PID A55A）。")
    return hits[0]


def open_serial(port: str) -> serial.Serial:
    # 与 hid_cmd.py 相同：DTR 拉高，RTS 保持低。
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = 115200
    ser.timeout = 0.2
    ser.write_timeout = 2
    ser.dsrdtr = False
    ser.rtscts = False
    try:
        ser.dtr = False
        ser.rts = False
    except Exception:
        pass
    ser.open()
    time.sleep(0.05)
    try:
        ser.dtr = True
        ser.rts = False
    except Exception:
        pass
    time.sleep(0.2)
    ser.reset_input_buffer()
    return ser


def send_cmd(ser, line: str, timeout: float = 2.0) -> str:
    ser.reset_input_buffer()
    ser.write((line.strip() + "\n").encode("utf-8"))
    ser.flush()
    deadline = time.time() + timeout
    while time.time() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        text = raw.decode("utf-8", "replace").strip()
        if text.startswith("OK") or text.startswith("ERR"):
            return text
    raise TimeoutError(f"板子没有回应: {line}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None)
    ap.add_argument("--target", default="150,1290", help="落点 x,y（屏幕物理像素），默认 150,1290")
    args = ap.parse_args()

    user32.SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    vx = user32.GetSystemMetrics(76)
    vy = user32.GetSystemMetrics(77)
    vw = user32.GetSystemMetrics(78)
    vh = user32.GetSystemMetrics(79)
    log(f"虚拟桌面 origin=({vx},{vy}) size={vw}x{vh}")

    target = tuple(int(v) for v in args.target.split(","))

    port = find_port(args.port)
    ser = open_serial(port)
    log(f"串口 {port} 已打开")
    log(f"  PING -> {send_cmd(ser, 'PING')}")
    log(f"  ESP32 DESKTOP {vw} {vh} -> {send_cmd(ser, f'DESKTOP {vw} {vh}')}")

    print()
    input("1) 把实体鼠标放到一个位置（例如 100,100），停住，回到这里按回车。")
    mouse_pos = get_pos(user32.GetCursorPos)
    log(f"实体鼠标位置={mouse_pos}")
    log(f"落点={target}")

    print()
    print("接下来 ESP32 会把光标放到落点。请不要动实体鼠标，只看屏幕上的光标在哪。")
    time.sleep(1.0)

    bx, by = target[0] - vx, target[1] - vy
    log("")
    log(f"2) ESP32 MOVE {bx} {by} -> {send_cmd(ser, f'MOVE {bx} {by}')}")
    start = time.perf_counter()
    for off in (0, 30, 80, 150, 300, 600, 1000, 2000):
        wait = start + off / 1000 - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        read_both(f"+{off}ms", mouse_pos, target)

    print()
    input("3) 看一眼屏幕上的光标在哪。然后轻轻动一下实体鼠标，看看光标从哪里冒出来，回到这里按回车。")
    read_both("动实体鼠标后", mouse_pos, target)

    ser.close()
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cursor_pos_source_test.log")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(LOG) + "\n")
    print()
    print(f"日志已保存：{out}")
    print("怎么看：")
    print("  MOVE 后屏幕上光标在落点，GetCursorPos 也＝落点          -> GetCursorPos 能读到笔放的位置，之前探测日志可信。")
    print("  MOVE 后屏幕上光标在落点，GetCursorPos 却＝实体鼠标位置  -> GetCursorPos 读的是实体鼠标记的位置，之前探测日志里「在原位」不能说明光标没动。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
