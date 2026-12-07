#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ESP32 绝对指针 · 虚拟桌面映射测试（仅 Windows）

固件现为 HID Digitizer Usage 0x01（外部笔），Windows 会把 0..32767
映射到整张虚拟桌面，而不是仅主屏。协议仍是 DESKTOP / MOVE / CLICK。

在识局之外的普通控制台里运行，用来判断：
  1. 按整张虚拟桌面把坐标发给 ESP32 后，光标能否落到真实物理像素，尤其是副屏；
  2. 用这块板单击时，应用宝 / JJ象棋会不会响应。

不修改、不依赖识局。请把 ESP32 左边 Type-C（原生 USB / HID）插在电脑上。

用法:
  py -3 C:\\Users\\telesoho\\prjs\\my\\esp32-s3-hid-mouse\\tools\\esp32_vdesk_test.py

可选:
  py -3 ...\\esp32_vdesk_test.py --port COM6
  py -3 ...\\esp32_vdesk_test.py --list

依赖: pip install pyserial
打开串口后需拉高 DTR（CDC 才传数据），RTS 保持拉低。
"""

from __future__ import annotations

import argparse
import sys
import time
import ctypes
from ctypes import POINTER, WINFUNCTYPE, WinDLL, Structure, byref, c_void_p, sizeof, wintypes

if sys.platform != "win32":
    sys.exit("请在 Windows 上运行此脚本。")

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("缺少 pyserial，请先运行: py -3 -m pip install pyserial")

ESP32_VID = 0x303A
ESP32_PID = 0xA55A

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
GA_ROOT = 2
MONITORINFOF_PRIMARY = 1
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = c_void_p(-4)

user32 = WinDLL("user32", use_last_error=True)
user32.SetThreadDpiAwarenessContext.restype = c_void_p
user32.SetThreadDpiAwarenessContext.argtypes = [c_void_p]
user32.GetSystemMetrics.restype = wintypes.INT
user32.GetSystemMetrics.argtypes = [wintypes.INT]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [POINTER(wintypes.POINT)]
user32.WindowFromPoint.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindowTextW.restype = wintypes.INT
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, wintypes.INT]
user32.GetClassNameW.restype = wintypes.INT
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, wintypes.INT]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.GetMonitorInfoW.restype = wintypes.BOOL


class MONITORINFO(Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


MonitorEnumProc = WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, POINTER(wintypes.RECT), wintypes.LPARAM
)


def set_thread_pm_v2() -> None:
    user32.SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)


def virtual_desktop() -> tuple[int, int, int, int]:
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return vx, vy, vw, vh


def list_monitors() -> list[dict]:
    found: list[dict] = []

    def _cb(hmon, _hdc, _lprect, _data):
        info = MONITORINFO()
        info.cbSize = sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, byref(info)):
            r = info.rcMonitor
            found.append(
                {
                    "left": r.left,
                    "top": r.top,
                    "right": r.right,
                    "bottom": r.bottom,
                    "width": r.right - r.left,
                    "height": r.bottom - r.top,
                    "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY),
                }
            )
        return True

    user32.EnumDisplayMonitors(0, None, MonitorEnumProc(_cb), 0)
    found.sort(key=lambda m: (not m["primary"], m["left"], m["top"]))
    return found


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    if not user32.GetCursorPos(byref(pt)):
        raise OSError("GetCursorPos 失败")
    return int(pt.x), int(pt.y)


def window_text(hwnd) -> str:
    if not hwnd:
        return ""
    buf = wintypes.WCHAR * 256
    title = buf()
    cls = buf()
    user32.GetWindowTextW(hwnd, title, 256)
    user32.GetClassNameW(hwnd, cls, 256)
    t, c = title.value, cls.value
    if t and c:
        return f"{c} / {t}"
    return t or c or ""


def probe_point(x: int, y: int) -> str:
    pt = wintypes.POINT(x, y)
    hit = user32.WindowFromPoint(pt)
    root = user32.GetAncestor(hit, GA_ROOT) if hit else None
    return (
        f"命中=0x{int(hit or 0):X}「{window_text(hit)}」 "
        f"根窗口=0x{int(root or 0):X}「{window_text(root)}」"
    )


def to_board(x: int, y: int, vx: int, vy: int) -> tuple[int, int]:
    return x - vx, y - vy


def list_esp32_ports() -> list[object]:
    hits = []
    for p in list_ports.comports():
        vid = p.vid if p.vid is not None else -1
        pid = p.pid if p.pid is not None else -1
        desc = p.description or ""
        if vid == ESP32_VID and (pid == ESP32_PID or "Abs Mouse" in desc):
            hits.append(p)
    if hits:
        return hits
    return [p for p in list_ports.comports() if p.vid == ESP32_VID]


def pick_port(preferred: str | None) -> str:
    if preferred:
        return preferred
    hits = list_esp32_ports()
    if not hits:
        names = []
        for p in list_ports.comports():
            vid = f"{p.vid:04X}" if p.vid is not None else "----"
            pid = f"{p.pid:04X}" if p.pid is not None else "----"
            names.append(f"  {p.device}: VID={vid} PID={pid} {p.description}")
        extra = "\n".join(names) if names else "  （没有串口）"
        raise SystemExit(
            "未找到 ESP32 鼠标串口（期望 VID=303A PID=A55A）。\n"
            "请把左边 Type-C 插在电脑上。当前串口:\n" + extra
        )
    if len(hits) > 1:
        print("找到多个候选串口，使用第一个:")
        for p in hits:
            print(f"  {p.device}: VID={p.vid:04X} PID={p.pid:04X} {p.description}")
    return hits[0].device


def open_serial(port: str) -> serial.Serial:
    """Open TinyUSB CDC so the board can send and receive.

    Native USB CDC only transfers after the host asserts DTR (data terminal
    ready). Holding DTR low after open is what made PING time out. RTS stays
    low; that line is unused on this native-USB port and is not needed to
    keep the chip out of download mode.
    """
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = 115200
    ser.timeout = 2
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
    ser.reset_output_buffer()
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
        if not text:
            continue
        # Skip unsolicited boot banners if any remain.
        if text.startswith("OK") or text.startswith("ERR"):
            return text
    raise TimeoutError(f"板子没有回应: {line}")


def pause(msg: str) -> None:
    input(msg)


def print_env(vx: int, vy: int, vw: int, vh: int) -> None:
    print(f"虚拟桌面 origin=({vx},{vy}) size={vw}x{vh}")
    print("显示器:")
    for i, m in enumerate(list_monitors(), 1):
        kind = "主屏" if m["primary"] else "副屏"
        print(
            f"  [{i}] {kind}  ({m['left']},{m['top']})-({m['right']},{m['bottom']})  "
            f"{m['width']}x{m['height']}"
        )
    fg = user32.GetForegroundWindow()
    print(f"当前前台: 0x{int(fg or 0):X}「{window_text(fg)}」")


def quantize_error(span: int) -> float:
    """Worst-case single-axis rounding from mapping span-1 pixels onto 0..32767."""
    if span < 2:
        return 0.0
    return (span - 1) / 32767.0


def report_move(
    target: tuple[int, int],
    actual: tuple[int, int],
    cmd: str,
    reply: str,
    vw: int,
    vh: int,
    tolerance: int,
) -> bool:
    tx, ty = target
    ax, ay = actual
    dx, dy = ax - tx, ay - ty
    qx = quantize_error(vw)
    qy = quantize_error(vh)
    # Digitizer→screen is discrete; allow a couple pixels plus quantization.
    soft = max(tolerance, 2) + 2
    ok = abs(dx) <= tolerance and abs(dy) <= tolerance
    loose = abs(dx) <= soft and abs(dy) <= soft
    flag = "精确" if ok else ("接近" if loose else "偏差偏大")
    print(f"命令: {cmd}")
    print(f"板子回复: {reply}")
    print(f"目标=({tx},{ty}) 实际=({ax},{ay}) 偏差=({dx},{dy})  [{flag}]")
    print(f"  量化上限约 ±{qx:.2f}px / ±{qy:.2f}px（DESKTOP {vw}x{vh} → 0..32767）")
    print("  " + probe_point(ax, ay))
    return ok or loose


def main() -> int:
    parser = argparse.ArgumentParser(description="ESP32 虚拟桌面绝对指针测试（Digitizer）")
    parser.add_argument("--port", default=None, help="串口，默认按 VID 303A / PID A55A 自动查找")
    parser.add_argument("--list", action="store_true", help="只列出串口后退出")
    parser.add_argument("--tolerance", type=int, default=2, help="视为精确的像素容差，默认 2")
    args = parser.parse_args()

    if args.list:
        for p in list_ports.comports():
            vid = f"{p.vid:04X}" if p.vid is not None else "----"
            pid = f"{p.pid:04X}" if p.pid is not None else "----"
            print(f"{p.device}: VID={vid} PID={pid} {p.description}")
        return 0

    set_thread_pm_v2()
    vx, vy, vw, vh = virtual_desktop()
    print("=== ESP32 Digitizer · 整桌绝对映射测试 ===")
    print_env(vx, vy, vw, vh)
    if vw <= 0 or vh <= 0:
        print("虚拟桌面尺寸无效。")
        return 1

    port = pick_port(args.port)
    print(f"串口: {port}")
    try:
        ser = open_serial(port)
    except serial.SerialException as exc:
        print(f"无法打开 {port}: {exc}")
        return 1

    try:
        try:
            pong = send_cmd(ser, "PING")
        except TimeoutError as exc:
            print(str(exc))
            print("若刚插上，等两秒再运行。确认左口 Type-C 仍插着，并且没有其他程序占用该串口。")
            print("刷机后若枚举异常，拔掉左边 Type-C 再插上（RESET 不够，不要按 BOOT）。")
            return 1
        print(f"PING -> {pong}")
        if "PONG" not in pong:
            print("PING 回复异常，请确认固件已在运行。")
            return 1

        desk_cmd = f"DESKTOP {vw} {vh}"
        desk_reply = send_cmd(ser, desk_cmd)
        print(f"{desk_cmd} -> {desk_reply}")
        info = send_cmd(ser, "INFO")
        print(f"INFO -> {info}")
        if "digitizer" not in info.lower():
            print(
                "警告: INFO 未包含 digitizer。当前固件可能仍是旧的绝对鼠标版，"
                "副屏仍会按主屏宽度缩放。请先刷 firmware/ 下的新固件。"
            )
        if f"{vw}x{vh}" not in desk_reply and f"{vw}x{vh}" not in info:
            print("警告: 板子回报的桌面尺寸和当前虚拟桌面不一致。")

        print()
        print("映射路径: HID Digitizer Usage 0x01（外部笔）→ Windows 虚拟桌面。")
        print("发给板子的坐标 = 屏幕物理坐标 - 虚拟桌面原点。")
        print(f"也就是 CLICK/MOVE (x-{vx}) (y-{vy})，DESKTOP 已设为 {vw}x{vh}。")
        print(
            f"量化误差约 X≤{quantize_error(vw):.2f}px Y≤{quantize_error(vh):.2f}px；"
            "副屏也应直接可达，不应再出现 ×2560/4480 那种系统性缩短。"
        )
        print()

        # --- 自动抽样：主屏与每块屏的中心 ---
        samples: list[tuple[str, int, int]] = []
        for i, m in enumerate(list_monitors(), 1):
            kind = "主屏" if m["primary"] else "副屏"
            cx = (m["left"] + m["right"]) // 2
            cy = (m["top"] + m["bottom"]) // 2
            samples.append((f"{kind}[{i}]中心", cx, cy))

        ans = input("是否先自动把光标移到每块屏幕中心，检查整桌映射？(Y/n) ").strip().lower()
        if ans in ("", "y", "yes"):
            pause("请把鼠标从目标窗口移开，按 Enter 开始自动移动（只移动，不点击）。")
            set_thread_pm_v2()
            vx, vy, vw, vh = virtual_desktop()
            send_cmd(ser, f"DESKTOP {vw} {vh}")
            failed = 0
            for name, x, y in samples:
                bx, by = to_board(x, y, vx, vy)
                cmd = f"MOVE {bx} {by}"
                reply = send_cmd(ser, cmd)
                time.sleep(0.12)
                set_thread_pm_v2()
                actual = cursor_pos()
                print(f"-- {name} --")
                if not report_move((x, y), actual, cmd, reply, vw, vh, args.tolerance):
                    failed += 1
                    # Classic primary-only failure signature for diagnosis.
                    if vw > 0:
                        primary_like = round(bx * 2560 / vw) if vw else None
                        # Prefer actual primary width when available.
                        prim = next((m for m in list_monitors() if m["primary"]), None)
                        pw = prim["width"] if prim else 2560
                        primary_like = round(bx * pw / vw) + vx
                        if abs(actual[0] - primary_like) <= 3 and abs(actual[0] - x) > 20:
                            print(
                                f"  诊断: 实际 X≈按主屏宽度缩放后的 {primary_like}，"
                                "仍像旧的绝对鼠标映射，请确认已刷 digitizer 固件并重新插拔左口。"
                            )
                time.sleep(0.35)
            if failed:
                print(
                    f"有 {failed} 个抽样点偏差偏大。若副屏仍按主屏比例缩短，"
                    "说明 digitizer 整桌映射没生效；先不要接到识局，把上面输出留下来。"
                )
            else:
                print("抽样点都落到了对应屏幕中心附近，整桌映射看起来是对的。")
            print()

        # --- 交互：记下目标点，再 MOVE，可选 CLICK ---
        print("接下来测你指定的点（适合对准应用宝里的 JJ象棋，尤其是副屏上的格子）。")
        pause("请把鼠标移到要点的位置，回到本窗口按 Enter，记下该点。")
        set_thread_pm_v2()
        target = cursor_pos()
        print(f"已记下目标 {target}  {probe_point(*target)}")
        if not (vx <= target[0] < vx + vw and vy <= target[1] < vy + vh):
            print("该点不在当前虚拟桌面范围内，请检查 DPI 或屏幕布局。")
            return 1

        pause("请把鼠标移开（例如移到本控制台或屏幕角落），按 Enter 后只移动、不点击。")
        set_thread_pm_v2()
        vx, vy, vw, vh = virtual_desktop()
        send_cmd(ser, f"DESKTOP {vw} {vh}")
        bx, by = to_board(target[0], target[1], vx, vy)
        cmd = f"MOVE {bx} {by}"
        reply = send_cmd(ser, cmd)
        time.sleep(0.12)
        set_thread_pm_v2()
        actual = cursor_pos()
        moved = report_move(target, actual, cmd, reply, vw, vh, args.tolerance)

        if not moved:
            print(
                "光标没有落到记下的点。应用宝点击测试意义不大，应先把整桌映射调准。"
                "可以把上面整段输出留下来。"
            )
            return 2

        ans = input("移动已对准。是否在该点单击一次（Digitizer Tip），看应用宝/游戏有没有反应？(y/N) ").strip().lower()
        if ans != "y":
            print("已跳过点击。")
            return 0

        pause("请把鼠标移开，按 Enter 后将移动并单击刚才记下的点。请看着游戏是否有反应。")
        set_thread_pm_v2()
        vx, vy, vw, vh = virtual_desktop()
        send_cmd(ser, f"DESKTOP {vw} {vh}")
        bx, by = to_board(target[0], target[1], vx, vy)
        cmd = f"CLICK {bx} {by}"
        reply = send_cmd(ser, cmd)
        time.sleep(0.12)
        set_thread_pm_v2()
        actual = cursor_pos()
        report_move(target, actual, cmd, reply, vw, vh, args.tolerance)
        print(
            "请看应用宝/JJ象棋：格子有没有被点中、棋子有没有选中或走开。\n"
            "说明: 点击走的是 Digitizer Tip Switch（外部笔触），不是相对鼠标左键；\n"
            "Windows 通常会合成指针按下，但若位置对而客户端仍无反应，把结果留下再改相对鼠标方案。\n"
            "若光标位置不准也同样告诉我偏差。"
        )
        return 0
    finally:
        try:
            ser.close()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已取消。")
        sys.exit(130)
