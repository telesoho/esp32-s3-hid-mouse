#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
托管收尾调查：ESP32 笔在 JJ 落点抬起（LIFT）之后，系统 SetCursorPos 能不能把光标放回原处，
放回去之后会不会又被 digitizer 拉回落点。

只发 MOVE（悬停，In Range，不按下）和 LIFT，不发 CLICK，所以不会在 JJ 象棋里点出一步棋。
不修改识局，也不依赖识局。运行前请先退出识局，否则串口可能被识局占用。

复现识局托管收尾的顺序：
  实验 A：MOVE 到落点 -> LIFT -> 立刻 SetCursorPos(原位)          （识局现在的做法）
  实验 B：MOVE 到落点 -> LIFT -> 等 150/400/1000ms -> SetCursorPos(原位)
  实验 C：MOVE 到落点 -> ESP32 MOVE 回原位 -> LIFT -> SetCursorPos(原位)  （非托管的做法）
每个实验之后连续采样光标约 3 秒，看它停在原位还是回到落点。

用法（普通控制台）：
  py -3 cursor_restore_probe.py
  py -3 cursor_restore_probe.py --port COM6
  py -3 cursor_restore_probe.py --target 3000,700     指定落点（屏幕物理像素）

依赖: pip install pyserial
"""

from __future__ import annotations

import argparse
import ctypes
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

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
GA_ROOT = 2
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = c_void_p(-4)

user32 = WinDLL("user32", use_last_error=True)
user32.SetThreadDpiAwarenessContext.restype = c_void_p
user32.SetThreadDpiAwarenessContext.argtypes = [c_void_p]
user32.GetSystemMetrics.restype = wintypes.INT
user32.GetSystemMetrics.argtypes = [wintypes.INT]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [POINTER(wintypes.POINT)]
user32.SetCursorPos.restype = wintypes.BOOL
user32.SetCursorPos.argtypes = [wintypes.INT, wintypes.INT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindowTextW.restype = wintypes.INT
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, wintypes.INT]

LOG_LINES: list[str] = []
T0 = time.perf_counter()


def log(msg: str = "") -> None:
    line = f"[{(time.perf_counter() - T0) * 1000:9.1f}ms] {msg}" if msg else ""
    print(line)
    LOG_LINES.append(line)


def virtual_desktop() -> tuple[int, int, int, int]:
    return (
        user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    if not user32.GetCursorPos(byref(pt)):
        raise OSError("GetCursorPos 失败")
    return int(pt.x), int(pt.y)


def set_cursor(x: int, y: int) -> bool:
    ctypes.set_last_error(0)
    ok = bool(user32.SetCursorPos(int(x), int(y)))
    if not ok:
        log(f"    SetCursorPos({x},{y}) 失败 GetLastError={ctypes.get_last_error()}")
    return ok


def root_title_at(x: int, y: int) -> str:
    hit = user32.WindowFromPoint(wintypes.POINT(x, y))
    root = user32.GetAncestor(hit, GA_ROOT) if hit else None
    if not root:
        return ""
    buf = wintypes.WCHAR * 256
    title = buf()
    user32.GetWindowTextW(root, title, 256)
    return title.value


def dist(a: tuple[int, int], b: tuple[int, int]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def where(p: tuple[int, int], orig: tuple[int, int], target: tuple[int, int]) -> str:
    d_orig = dist(p, orig)
    d_target = dist(p, target)
    if d_orig <= 5:
        tag = "在原位"
    elif d_target <= 5:
        tag = "在落点"
    else:
        tag = "在别处"
    return f"({p[0]},{p[1]}) {tag} 距原位={d_orig:.0f} 距落点={d_target:.0f} 窗口「{root_title_at(*p)}」"


def sample(label: str, orig, target, offsets_ms=(0, 30, 80, 150, 300, 600, 1000, 1500, 2000, 3000)) -> list[tuple[int, tuple[int, int]]]:
    start = time.perf_counter()
    out = []
    for off in offsets_ms:
        wait = start + off / 1000 - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        p = cursor_pos()
        out.append((off, p))
        log(f"    {label} +{off:4d}ms  {where(p, orig, target)}")
    return out


def find_port(preferred: str | None) -> str:
    if preferred:
        return preferred
    hits = [p.device for p in list_ports.comports() if p.vid == ESP32_VID and p.pid == ESP32_PID]
    if not hits:
        raise SystemExit("未找到 ESP32 串口（VID 303A / PID A55A）。可用 --port COMx 指定。")
    return hits[0]


def open_serial(port: str) -> serial.Serial:
    # 与 esp32_vdesk_test.py 相同：打开后拉高 DTR，CDC 才传数据；RTS 保持低。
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
    try:
        ser.dtr = True
        ser.rts = False
    except Exception:
        pass
    time.sleep(0.25)
    ser.reset_input_buffer()
    return ser


def send_cmd(ser: serial.Serial, line: str, timeout: float = 2.0) -> str:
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


def esp(ser, line: str) -> None:
    reply = send_cmd(ser, line)
    log(f"  ESP32 {line} -> {reply}")


def pick_target(orig, vx, vy, vw, vh) -> tuple[int, int]:
    inset = 150
    corners = [
        (vx + inset, vy + inset),
        (vx + vw - inset, vy + inset),
        (vx + inset, vy + vh - inset),
        (vx + vw - inset, vy + vh - inset),
    ]
    return max(corners, key=lambda c: dist(c, orig))


def to_board(p, vx, vy) -> tuple[int, int]:
    return p[0] - vx, p[1] - vy


def experiment_a(ser, orig, target, vx, vy) -> None:
    log("")
    log("=== 实验 A：MOVE 到落点 -> LIFT -> 立刻 SetCursorPos(原位)（识局托管现在的收尾）===")
    esp(ser, "MOVE {} {}".format(*to_board(target, vx, vy)))
    time.sleep(0.1)
    log(f"  MOVE 后光标  {where(cursor_pos(), orig, target)}")
    esp(ser, "LIFT")
    set_cursor(*orig)
    log(f"  SetCursorPos(原位) 已调用，原位=({orig[0]},{orig[1]})")
    sample("A", orig, target)


def experiment_b(ser, orig, target, vx, vy, delay_ms: int) -> None:
    log("")
    log(f"=== 实验 B：MOVE 到落点 -> LIFT -> 等 {delay_ms}ms -> SetCursorPos(原位) ===")
    esp(ser, "MOVE {} {}".format(*to_board(target, vx, vy)))
    time.sleep(0.1)
    log(f"  MOVE 后光标  {where(cursor_pos(), orig, target)}")
    esp(ser, "LIFT")
    log(f"  LIFT 后、等待前  {where(cursor_pos(), orig, target)}")
    time.sleep(delay_ms / 1000)
    log(f"  等了 {delay_ms}ms 后  {where(cursor_pos(), orig, target)}")
    set_cursor(*orig)
    log("  SetCursorPos(原位) 已调用")
    sample(f"B{delay_ms}", orig, target)


def experiment_c(ser, orig, target, vx, vy) -> None:
    log("")
    log("=== 实验 C：MOVE 到落点 -> ESP32 MOVE 回原位 -> LIFT -> SetCursorPos(原位)（非托管的做法）===")
    esp(ser, "MOVE {} {}".format(*to_board(target, vx, vy)))
    time.sleep(0.1)
    log(f"  MOVE 后光标  {where(cursor_pos(), orig, target)}")
    esp(ser, "MOVE {} {}".format(*to_board(orig, vx, vy)))
    time.sleep(0.02)
    esp(ser, "MOVE {} {}".format(*to_board(orig, vx, vy)))
    esp(ser, "LIFT")
    log(f"  回到原位并 LIFT 后  {where(cursor_pos(), orig, target)}")
    set_cursor(*orig)
    log("  SetCursorPos(原位) 已调用")
    sample("C", orig, target)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None)
    ap.add_argument("--target", default=None, help="落点 x,y（屏幕物理像素），默认取离原位最远的桌面角")
    args = ap.parse_args()

    user32.SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    vx, vy, vw, vh = virtual_desktop()
    log(f"虚拟桌面 origin=({vx},{vy}) size={vw}x{vh}")

    port = find_port(args.port)
    try:
        ser = open_serial(port)
    except Exception as e:
        raise SystemExit(f"打开 {port} 失败：{e}\n如果识局正在运行，请先退出识局再试。")
    log(f"串口 {port} 已打开")
    try:
        log(f"  PING -> {send_cmd(ser, 'PING')}")
    except TimeoutError as e:
        log(str(e))
    esp(ser, f"DESKTOP {vw} {vh}")

    print()
    print("请把实体鼠标的光标放到你平时操作其他软件的位置（不要放在 JJ 棋盘上），")
    input("然后回到这个控制台按回车。按下回车时光标所在位置记为「原位」。")
    orig = cursor_pos()

    if args.target:
        tx, ty = (int(v) for v in args.target.split(","))
        target = (tx, ty)
    else:
        target = pick_target(orig, vx, vy, vw, vh)
    log(f"原位=({orig[0]},{orig[1]}) 窗口「{root_title_at(*orig)}」")
    log(f"落点=({target[0]},{target[1]}) 窗口「{root_title_at(*target)}」")
    print("接下来光标会被 ESP32 移到落点几次。请不要碰实体鼠标，直到脚本结束。")
    time.sleep(1.0)

    try:
        experiment_a(ser, orig, target, vx, vy)
        for d in (150, 400, 1000):
            experiment_b(ser, orig, target, vx, vy, d)
        experiment_c(ser, orig, target, vx, vy)
        esp(ser, "LIFT")
    finally:
        ser.close()

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cursor_restore_probe.log")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(LOG_LINES) + "\n")
    print()
    print(f"日志已保存：{out}")
    print("怎么看：")
    print("  A 里 SetCursorPos 之后马上在原位，随后跳回落点  -> digitizer 的 LIFT 报告晚到，把光标拉回落点。")
    print("  A 里 SetCursorPos 之后一直停在落点              -> SetCursorPos 没生效，或原位记录本身就在落点。")
    print("  A 回落点，B 等待后不再回落点                    -> 只是时序问题，LIFT 后等一会儿再放回即可。")
    print("  C 能停在原位而 A 不能                            -> 让笔先回到原位再抬起才能解决。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
