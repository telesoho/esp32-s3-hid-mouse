#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
对比测试：笔尖点击（CLICK）会不会改掉实体鼠标接着算位置的起点？
非托管收尾（MOVE 回原位 x2 -> LIFT -> SetCursorPos）能不能把这个起点改回来？

背景：
  小测试 cursor_pos_source_test.py 只发了 ESP32 MOVE（笔悬停）。屏幕光标到了落点，
  再动实体鼠标时，光标从实体鼠标原来停的地方冒出来。
  但在代弈非托管模式下，识局在 JJ 上点击走棋、收尾之后，再动实体鼠标，光标从 JJ 里冒出来。
  非托管比小测试多了：带笔尖接触的 CLICK（起点、终点各一次），以及收尾
  （切回识局前台、ESP32 MOVE 回原位两次、LIFT、SetCursorPos 原位）。

两组实验：
  实验 1：照识局的一次点击 —— MOVE 落点 -> 20ms -> CLICK 落点，
          400ms 后再来一次（模拟起点、终点两次点击，这里两次都在同一个落点）。
          不发 LIFT，不调用 SetCursorPos。
  实验 2：和实验 1 一样点击，然后照非托管收尾：
          ESP32 MOVE 原位 -> 20ms -> ESP32 MOVE 原位 -> LIFT -> SetCursorPos(原位)。
          不切前台窗口（切前台不移动光标）。

  每组结束后，你看一眼屏幕上的光标在哪，轻轻动一下实体鼠标，看光标从哪里冒出来，
  再按提示输入你看到的结果，这个观察会写进日志。

注意：CLICK 会在落点真的按一下。请把落点选在空白处，别选在按钮或棋子上。

用法：
  py -3 tools\\cursor_click_restore_test.py
  py -3 tools\\cursor_click_restore_test.py --target 4330,150
  py -3 tools\\cursor_click_restore_test.py --only 1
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
user32.SetCursorPos.restype = wintypes.BOOL
user32.SetCursorPos.argtypes = [wintypes.INT, wintypes.INT]
user32.GetSystemMetrics.restype = wintypes.INT
user32.GetSystemMetrics.argtypes = [wintypes.INT]

LOG: list[str] = []
T0 = time.perf_counter()
VX = VY = 0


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
    log(f"    {label:<24} GetCursorPos={a} {tag(a, mouse_pos, target)}   "
        f"GetPhysicalCursorPos={b} {tag(b, mouse_pos, target)}")


def sample(mouse_pos, target, offsets=(0, 30, 80, 150, 300, 600, 1000)) -> None:
    start = time.perf_counter()
    for off in offsets:
        wait = start + off / 1000 - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        read_both(f"+{off}ms", mouse_pos, target)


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


def esp(ser, cmd: str, p=None) -> None:
    if p is None:
        line = cmd
    else:
        line = f"{cmd} {p[0] - VX} {p[1] - VY}"
    log(f"    ESP32 {line} -> {send_cmd(ser, line)}")


def siju_click(ser, target, label: str) -> None:
    """识局 inject_click_at_esp32 -> click_at：MOVE，20ms，CLICK。"""
    log(f"  {label}")
    esp(ser, "MOVE", target)
    time.sleep(0.02)
    esp(ser, "CLICK", target)


def two_clicks(ser, target) -> None:
    siju_click(ser, target, "点击 1（模拟起点）")
    time.sleep(0.4)
    siju_click(ser, target, "点击 2（模拟终点），距上一次 400ms")


def ask_place_mouse(step: str):
    print()
    input(f"{step} 把实体鼠标放到一个位置（例如识局棋盘里），停住，回到这里按回车。")
    pos = get_pos(user32.GetCursorPos)
    log(f"  实体鼠标位置={pos}")
    return pos


def ask_observation(exp: str) -> None:
    print()
    print(f"{exp} 看一眼屏幕上的光标在哪。然后轻轻动一下实体鼠标，看光标从哪里冒出来。")
    ans = input("    光标从哪里冒出来？ 1=实体鼠标原来的位置  2=落点  3=别处   输入数字后回车：").strip()
    seen = {"1": "实体鼠标原来的位置", "2": "落点", "3": "别处"}.get(ans, f"未选择（输入={ans!r}）")
    log(f"  【你的观察】{exp} 动实体鼠标后，光标从「{seen}」冒出来")


def experiment_1(ser, target) -> None:
    log("")
    log("=== 实验 1：MOVE+CLICK 落点 x2（识局的点击），不收尾 ===")
    mouse_pos = ask_place_mouse("实验 1：")
    if mouse_pos is None:
        raise SystemExit("读不到光标位置。")
    log(f"  落点={target}")
    print("  接下来 ESP32 会在落点点击两次。请不要动实体鼠标。")
    time.sleep(1.0)
    two_clicks(ser, target)
    log("  两次点击之后：")
    sample(mouse_pos, target)
    ask_observation("实验 1")
    read_both("动实体鼠标后", mouse_pos, target)


def experiment_2(ser, target) -> None:
    log("")
    log("=== 实验 2：MOVE+CLICK 落点 x2 -> 非托管收尾（ESP32 MOVE 原位 x2 -> LIFT -> SetCursorPos 原位）===")
    mouse_pos = ask_place_mouse("实验 2：")
    if mouse_pos is None:
        raise SystemExit("读不到光标位置。")
    log(f"  落点={target}")
    log(f"  原位＝实体鼠标位置={mouse_pos}（识局的 orig_pos 也是用 GetCursorPos 记的）")
    print("  接下来 ESP32 会在落点点击两次，然后按非托管收尾回到原位。请不要动实体鼠标。")
    time.sleep(1.0)
    two_clicks(ser, target)
    log("  两次点击之后：")
    sample(mouse_pos, target, offsets=(0, 100))

    log("  非托管收尾：")
    time.sleep(0.06)
    esp(ser, "MOVE", mouse_pos)
    time.sleep(0.02)
    esp(ser, "MOVE", mouse_pos)
    esp(ser, "LIFT")
    ok = bool(user32.SetCursorPos(int(mouse_pos[0]), int(mouse_pos[1])))
    log(f"    SetCursorPos{mouse_pos} {'已调用' if ok else '失败'}")
    log("  收尾之后：")
    sample(mouse_pos, target)
    ask_observation("实验 2")
    read_both("动实体鼠标后", mouse_pos, target)


def main() -> int:
    global VX, VY
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None)
    ap.add_argument("--target", default="150,1290", help="落点 x,y（屏幕物理像素），默认 150,1290")
    ap.add_argument("--only", choices=["1", "2"], default=None, help="只跑其中一组")
    args = ap.parse_args()

    user32.SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    VX = user32.GetSystemMetrics(76)
    VY = user32.GetSystemMetrics(77)
    vw = user32.GetSystemMetrics(78)
    vh = user32.GetSystemMetrics(79)
    log(f"虚拟桌面 origin=({VX},{VY}) size={vw}x{vh}")

    target = tuple(int(v) for v in args.target.split(","))

    port = find_port(args.port)
    ser = open_serial(port)
    log(f"串口 {port} 已打开")
    log(f"  PING -> {send_cmd(ser, 'PING')}")
    log(f"  ESP32 DESKTOP {vw} {vh} -> {send_cmd(ser, f'DESKTOP {vw} {vh}')}")
    print()
    print(f"注意：CLICK 会在落点 {target} 真的按一下。请确认那里是空白处。")

    try:
        if args.only in (None, "1"):
            experiment_1(ser, target)
        if args.only in (None, "2"):
            experiment_2(ser, target)
    finally:
        ser.close()

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cursor_click_restore_test.log")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(LOG) + "\n")
    print()
    print(f"日志已保存：{out}")
    print("怎么看（以你输入的观察为准，GetCursorPos 读的是实体鼠标记的位置）：")
    print("  实验 1 从落点冒出来              -> 笔尖点击会改掉实体鼠标接着算位置的起点。")
    print("  实验 1 从实体鼠标原来的位置冒出来 -> 点击和悬停一样，不改这个起点，要另找原因。")
    print("  实验 2 从实体鼠标原来的位置冒出来 -> 非托管收尾能把起点改回来。")
    print("  实验 2 从落点冒出来              -> 非托管收尾改不回这个起点，和你在识局里看到的一致。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
