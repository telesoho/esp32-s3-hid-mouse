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
  实验 3：和实验 1 一样点击，然后收尾改成让笔在原位做一次带笔尖接触的点击：
          ESP32 MOVE 原位 -> 20ms -> ESP32 CLICK 原位 -> LIFT。
          不调用 SetCursorPos，不用 SendInput，单独看笔在原位的点击能不能把起点改回原位。
  实验 4：和实验 3 一样，只是在笔回到原位点一下之前，先在原位上方盖一个橙色半透明的小挡板窗口
          （置顶、不抢焦点、不穿透点击）。笔在原位的点击落在挡板上，看两件事：
          挡板能不能挡住这一下（下面的识局有没有被点到），以及挡板在的时候起点还能不能回到原位。
          点完、抬笔之后撤掉挡板。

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

# SendInput 兜底，照识局 input.rs 的 jump_cursor_absolute：
# MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK，坐标归一化到 0..65535。
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.restype = ctypes.c_uint32
user32.SendInput.argtypes = [ctypes.c_uint32, POINTER(INPUT), ctypes.c_int]
kernel32 = WinDLL("kernel32", use_last_error=True)
kernel32.SetLastError.argtypes = [ctypes.c_uint32]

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


def err_text(code: int) -> str:
    try:
        msg = ctypes.FormatError(code).strip()
    except Exception:
        msg = ""
    return f"GetLastError={code} (0x{code & 0xFFFFFFFF:08X}) {msg}".rstrip()


def to_absolute_vdesk(x: int, y: int, vw: int, vh: int) -> tuple[int, int]:
    nx = (x - VX) / max(vw - 1, 1) * 65535.0
    ny = (y - VY) / max(vh - 1, 1) * 65535.0
    return int(round(nx)), int(round(ny))


def sendinput_absolute(x: int, y: int) -> tuple[int, int]:
    vw = user32.GetSystemMetrics(78)
    vh = user32.GetSystemMetrics(79)
    ax, ay = to_absolute_vdesk(x, y, vw, vh)
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi = MOUSEINPUT(ax, ay, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, 0)
    kernel32.SetLastError(0)
    n = user32.SendInput(1, byref(inp), ctypes.sizeof(INPUT))
    return int(n), ctypes.get_last_error()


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


# ---------------------------------------------------------------------------
# 实验 4 的挡板：原位上方一个小的置顶窗口。
#   WS_EX_TOPMOST     置顶
#   WS_EX_NOACTIVATE  不抢焦点（配合 WM_MOUSEACTIVATE 返回 MA_NOACTIVATE）
#   WS_EX_TOOLWINDOW  不出现在任务栏
#   WS_EX_LAYERED     半透明，能看见它盖在哪
#   不加 WS_EX_TRANSPARENT，所以点击不会穿透到下面的窗口。
# ---------------------------------------------------------------------------
SHIELD_SIZE = 96
SHIELD_ALPHA = 150

WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = -1
LWA_ALPHA = 0x02
PM_REMOVE = 0x0001
MA_NOACTIVATE = 3
WM_MOUSEACTIVATE = 0x0021
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_POINTERDOWN = 0x0246
WM_POINTERUP = 0x0247

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


gdi32 = WinDLL("gdi32", use_last_error=True)
gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
gdi32.CreateSolidBrush.argtypes = [wintypes.DWORD]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.RegisterClassExW.argtypes = [POINTER(WNDCLASSEXW)]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.ShowWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowPos.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.DestroyWindow.restype = wintypes.BOOL
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD]
user32.PeekMessageW.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.DispatchMessageW.argtypes = [POINTER(wintypes.MSG)]
user32.WindowFromPoint.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

GA_ROOT = 2
SHIELD_CLASS = "CursorRestoreTestShield"


class Shield:
    """实验 4：盖在原位上的挡板窗口。"""

    def __init__(self) -> None:
        self.hwnd = None
        self.events: list[str] = []
        self._proc = WNDPROC(self._wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.hbrBackground = gdi32.CreateSolidBrush(0x00008CFF)  # 橙色 (R=255,G=140,B=0)
        wc.lpszClassName = SHIELD_CLASS
        if not user32.RegisterClassExW(byref(wc)):
            err = ctypes.get_last_error()
            if err != 1410:  # ERROR_CLASS_ALREADY_EXISTS
                raise OSError(f"注册挡板窗口类失败 {err_text(err)}")
        self._hinst = hinst

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        names = {
            WM_LBUTTONDOWN: "鼠标左键按下",
            WM_LBUTTONUP: "鼠标左键抬起",
            WM_LBUTTONDBLCLK: "鼠标左键双击",
            WM_RBUTTONDOWN: "鼠标右键按下",
            WM_POINTERDOWN: "指针按下(WM_POINTERDOWN)",
            WM_POINTERUP: "指针抬起(WM_POINTERUP)",
        }
        if msg in names:
            lp = int(lparam or 0)
            if msg in (WM_POINTERDOWN, WM_POINTERUP):
                # WM_POINTER* 的 lParam 低 32 位是屏幕坐标
                where = "屏幕坐标"
            else:
                where = "窗口内坐标"
            x = ctypes.c_short(lp & 0xFFFF).value
            y = ctypes.c_short((lp >> 16) & 0xFFFF).value
            self.events.append(f"{names[msg]} {where}=({x},{y})")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def show(self, center) -> None:
        half = SHIELD_SIZE // 2
        ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE
        self.hwnd = user32.CreateWindowExW(
            ex, SHIELD_CLASS, "挡板", WS_POPUP,
            int(center[0]) - half, int(center[1]) - half, SHIELD_SIZE, SHIELD_SIZE,
            None, None, self._hinst, None,
        )
        if not self.hwnd:
            raise OSError(f"创建挡板失败 {err_text(ctypes.get_last_error())}")
        user32.SetLayeredWindowAttributes(self.hwnd, 0, SHIELD_ALPHA, LWA_ALPHA)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        user32.SetWindowPos(self.hwnd, wintypes.HWND(HWND_TOPMOST), 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        pump(0.15)

    def close(self) -> None:
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
            pump(0.05)


def pump(seconds: float = 0.05) -> None:
    msg = wintypes.MSG()
    end = time.perf_counter() + seconds
    while True:
        while user32.PeekMessageW(byref(msg), None, 0, 0, PM_REMOVE):
            user32.TranslateMessage(byref(msg))
            user32.DispatchMessageW(byref(msg))
        if time.perf_counter() >= end:
            return
        time.sleep(0.005)


def window_desc(hwnd) -> str:
    if not hwnd:
        return "无"
    title = ctypes.create_unicode_buffer(256)
    cls = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, title, 256)
    user32.GetClassNameW(hwnd, cls, 256)
    return f"hwnd=0x{int(hwnd):X} 类={cls.value!r} 标题={title.value!r}"


def window_at(p) -> str:
    pt = wintypes.POINT(int(p[0]), int(p[1]))
    hwnd = user32.WindowFromPoint(pt)
    root = user32.GetAncestor(hwnd, GA_ROOT) if hwnd else None
    if root and root != hwnd:
        return f"{window_desc(hwnd)} 顶层：{window_desc(root)}"
    return window_desc(hwnd)


def foreground_desc() -> str:
    return window_desc(user32.GetForegroundWindow())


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
    kernel32.SetLastError(0)
    ok = bool(user32.SetCursorPos(int(mouse_pos[0]), int(mouse_pos[1])))
    if ok:
        log(f"    SetCursorPos{mouse_pos} 成功")
    else:
        log(f"    SetCursorPos{mouse_pos} 失败 {err_text(ctypes.get_last_error())}")
        log("    识局兜底：SendInput 绝对移动到原位")
        n, err = sendinput_absolute(int(mouse_pos[0]), int(mouse_pos[1]))
        if n == 1:
            log(f"    SendInput{mouse_pos} 已插入 1 个事件")
        else:
            log(f"    SendInput{mouse_pos} 未插入事件，返回 {n} {err_text(err)}")
        read_both("SendInput 兜底后", mouse_pos, target)
    log("  收尾之后：")
    sample(mouse_pos, target)
    ask_observation("实验 2")
    read_both("动实体鼠标后", mouse_pos, target)


def experiment_3(ser, target) -> None:
    log("")
    log("=== 实验 3：MOVE+CLICK 落点 x2 -> 收尾：笔在原位 MOVE -> CLICK -> LIFT（不调用 SetCursorPos）===")
    mouse_pos = ask_place_mouse("实验 3：")
    if mouse_pos is None:
        raise SystemExit("读不到光标位置。")
    log(f"  落点={target}")
    log(f"  原位＝实体鼠标位置={mouse_pos}")
    print("  接下来 ESP32 会在落点点击两次，然后笔回到原位并在原位点一下。请不要动实体鼠标。")
    print(f"  注意：笔会在原位 {mouse_pos} 真的按一下，请把原位放在空白处。")
    time.sleep(1.0)
    two_clicks(ser, target)
    log("  两次点击之后：")
    sample(mouse_pos, target, offsets=(0, 100))

    log("  收尾：笔在原位点一下")
    time.sleep(0.06)
    esp(ser, "MOVE", mouse_pos)
    time.sleep(0.02)
    esp(ser, "CLICK", mouse_pos)
    esp(ser, "LIFT")
    log("  收尾之后：")
    sample(mouse_pos, target)
    ask_observation("实验 3")
    read_both("动实体鼠标后", mouse_pos, target)


def ask_shield_observation() -> None:
    print()
    ans = input("    原位下面的界面有没有被点到（比如选中棋子、点开按钮）？ 1=没有  2=有   输入数字后回车：").strip()
    seen = {"1": "没有被点到", "2": "被点到了"}.get(ans, f"未选择（输入={ans!r}）")
    log(f"  【你的观察】实验 4 原位下面的界面：{seen}")


def experiment_4(ser, target) -> None:
    log("")
    log("=== 实验 4：MOVE+CLICK 落点 x2 -> 原位盖挡板 -> 收尾：笔在原位 MOVE -> CLICK -> LIFT -> 撤掉挡板 ===")
    mouse_pos = ask_place_mouse("实验 4：")
    if mouse_pos is None:
        raise SystemExit("读不到光标位置。")
    log(f"  落点={target}")
    log(f"  原位＝实体鼠标位置={mouse_pos}")
    log(f"  原位下面的窗口：{window_at(mouse_pos)}")
    print("  接下来 ESP32 会在落点点击两次，然后在原位盖一个橙色半透明小方块（挡板），")
    print("  笔回到原位并在原位的挡板上点一下，再撤掉挡板。请不要动实体鼠标。")
    print("  想看出有没有误点：可以把原位放在识局棋盘的一个棋子上。")
    time.sleep(1.0)
    two_clicks(ser, target)
    log("  两次点击之后：")
    sample(mouse_pos, target, offsets=(0, 100))

    shield = Shield()
    try:
        log("  盖挡板：")
        log(f"    盖之前 前台窗口：{foreground_desc()}")
        shield.show(mouse_pos)
        log(f"    挡板 {SHIELD_SIZE}x{SHIELD_SIZE}，中心={mouse_pos}，{window_desc(shield.hwnd)}")
        log(f"    盖之后 原位处最上面的窗口：{window_at(mouse_pos)}")
        log(f"    盖之后 前台窗口：{foreground_desc()}")
        read_both("盖挡板后", mouse_pos, target)

        log("  收尾：笔在原位（挡板上）点一下")
        time.sleep(0.06)
        esp(ser, "MOVE", mouse_pos)
        time.sleep(0.02)
        esp(ser, "CLICK", mouse_pos)
        pump(0.1)
        esp(ser, "LIFT")
        pump(0.2)
        if shield.events:
            for e in shield.events:
                log(f"    挡板收到：{e}")
        else:
            log("    挡板没有收到任何按下/抬起消息")
        log(f"    点击后 前台窗口：{foreground_desc()}")
        read_both("挡板还在时", mouse_pos, target)
    finally:
        shield.close()
        log("  已撤掉挡板")
    log("  收尾之后（挡板已撤）：")
    sample(mouse_pos, target)
    log(f"  撤掉挡板后 原位处最上面的窗口：{window_at(mouse_pos)}")
    ask_observation("实验 4")
    ask_shield_observation()
    read_both("动实体鼠标后", mouse_pos, target)


def main() -> int:
    global VX, VY
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None)
    ap.add_argument("--target", default="150,1290", help="落点 x,y（屏幕物理像素），默认 150,1290")
    ap.add_argument("--only", choices=["1", "2", "3", "4"], default=None, help="只跑其中一组")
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
        if args.only in (None, "3"):
            experiment_3(ser, target)
        if args.only == "4":
            experiment_4(ser, target)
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
    print("  实验 2 若 SetCursorPos 失败：看它后面的错误码，以及 SendInput 兜底后 GetCursorPos 是否回到原位。")
    print("  实验 3 从实体鼠标原来的位置冒出来 -> 笔在原位的点击能把起点改回原位。")
    print("  实验 3 从落点冒出来              -> 笔在原位的点击也改不回起点。")
    print("  实验 4 只在 --only 4 时运行。")
    print("  实验 4 从实体鼠标原来的位置冒出来，且原位下面没被点到 -> 挡板挡住了误点，起点也回到了原位。")
    print("  实验 4 从实体鼠标原来的位置冒出来，但原位下面被点到了   -> 起点回来了，但挡板没挡住点击。")
    print("  实验 4 从落点冒出来              -> 挡板在的时候，笔在原位的点击没能把起点改回来。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
