#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Automated on-screen effect checks for ESP32 digitizer+keyboard firmware.

Opens a native Win32 multiline EDIT on the primary monitor, drives the board
over CDC, then reads the edit text back with GetWindowText / WM_GETTEXT.
No Notepad, no Ctrl+C, no firmware flash.

Checks:
  1) KEY ENTER inserts a newline (TYPE abc / KEY ENTER / TYPE def)
  2) KDOWN SHIFT + KEY LEFT x3 + KUP + BACKSPACE deletes a held selection
  3) Pen DOWN/DRAG/UP selects text; BACKSPACE deletes the selection
  4) During that drag, the window must see tip-down (pointer or LBUTTON),
     not hover-only moves

Usage:
  py -3 tools\\screen_effect_test.py
  py -3 tools\\screen_effect_test.py --port COM6
  py -3 tools\\screen_effect_test.py --skip-pen

Focus is acquired automatically (foreground steal + SendInput click on the EDIT).
The script closes the IME (Chinese input method) so Enter / Shift+arrow / Backspace
are not swallowed by composition.
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import sys
import time
from ctypes import POINTER, WinDLL, byref, c_void_p, sizeof, wintypes
from pathlib import Path

if sys.platform != "win32":
    raise SystemExit("screen_effect_test.py must run on Windows")

try:
    import serial
    from serial.tools import list_ports
except ImportError as exc:
    raise SystemExit("pip install pyserial  (or: py -3 -m pip install pyserial)") from exc

ESP_VID = 0x303A
PID_RUNNING = 0xA55A
PID_DOWNLOAD = 0x1001
LOG_PATH = Path(__file__).with_name("screen_effect_test.log")

DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = c_void_p(-4)
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_VISIBLE = 0x10000000
WS_CHILD = 0x40000000
WS_BORDER = 0x00800000
WS_VSCROLL = 0x00200000
ES_LEFT = 0x0000
ES_MULTILINE = 0x0004
ES_AUTOVSCROLL = 0x0040
ES_WANTRETURN = 0x1000
ES_NOHIDESEL = 0x0100

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_SETFONT = 0x0030
WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
WM_SETTEXT = 0x000C
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_POINTERUPDATE = 0x0245
WM_POINTERDOWN = 0x0246
WM_POINTERUP = 0x0247
WM_POINTERENTER = 0x0249
WM_POINTERLEAVE = 0x024A
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
VK_RETURN = 0x0D

EM_SETSEL = 0x00B1
EM_GETSEL = 0x00B0
EM_POSFROMCHAR = 0x00D6
EM_CHARFROMPOS = 0x00D7
EM_REPLACESEL = 0x00C2

SW_SHOW = 5
SWP_NOZORDER = 0x0004
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

MK_LBUTTON = 0x0001
CW_USEDEFAULT = 0x80000000
WHITE_BRUSH = 0
TRANSPARENT = 1
FW_NORMAL = 400
DEFAULT_CHARSET = 1
OUT_DEFAULT_PRECIS = 0
CLIP_DEFAULT_PRECIS = 0
DEFAULT_QUALITY = 0
FIXED_PITCH = 1
FF_MODERN = 48

# 64-bit-safe pointer-sized Win32 types (wintypes.WPARAM/LPARAM can overflow).
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
LONG_PTR = ctypes.c_ssize_t

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

user32 = WinDLL("user32", use_last_error=True)
gdi32 = WinDLL("gdi32", use_last_error=True)
kernel32 = WinDLL("kernel32", use_last_error=True)
imm32 = WinDLL("imm32", use_last_error=True)

imm32.ImmGetContext.restype = c_void_p
imm32.ImmGetContext.argtypes = [wintypes.HWND]
imm32.ImmReleaseContext.restype = wintypes.BOOL
imm32.ImmReleaseContext.argtypes = [wintypes.HWND, c_void_p]
imm32.ImmGetOpenStatus.restype = wintypes.BOOL
imm32.ImmGetOpenStatus.argtypes = [c_void_p]
imm32.ImmSetOpenStatus.restype = wintypes.BOOL
imm32.ImmSetOpenStatus.argtypes = [c_void_p, wintypes.BOOL]

user32.SetThreadDpiAwarenessContext.restype = c_void_p
user32.SetThreadDpiAwarenessContext.argtypes = [c_void_p]
user32.EnableMouseInPointer.restype = wintypes.BOOL
user32.EnableMouseInPointer.argtypes = [wintypes.BOOL]
user32.GetSystemMetrics.restype = wintypes.INT
user32.GetSystemMetrics.argtypes = [wintypes.INT]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.CallWindowProcW.restype = LRESULT
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.SetWindowLongPtrW.restype = LONG_PTR
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, LONG_PTR]
user32.GetWindowLongPtrW.restype = LONG_PTR
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SendMessageW.restype = LRESULT
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.GetMessageW.restype = wintypes.BOOL
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.restype = LRESULT
user32.ShowWindow.restype = wintypes.BOOL
user32.UpdateWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.SetFocus.restype = wintypes.HWND
user32.SetWindowPos.restype = wintypes.BOOL
user32.DestroyWindow.restype = wintypes.BOOL
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UpdateWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetFocus.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetFocus.restype = wintypes.HWND
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, POINTER(wintypes.DWORD)]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetCurrentProcessId.restype = wintypes.DWORD
user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t]
user32.AllowSetForegroundWindow.restype = wintypes.BOOL
user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
user32.SystemParametersInfoW.restype = wintypes.BOOL
user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
user32.GetClientRect.restype = wintypes.BOOL
user32.ClientToScreen.restype = wintypes.BOOL
user32.ClientToScreen.argtypes = [wintypes.HWND, POINTER(wintypes.POINT)]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.restype = ctypes.c_int
user32.SetWindowTextW.restype = wintypes.BOOL
user32.IsWindow.restype = wintypes.BOOL
user32.LoadCursorW.restype = wintypes.HCURSOR
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_size_t]
user32.UnregisterClassW.restype = wintypes.BOOL
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]

gdi32.CreateFontW.restype = wintypes.HFONT
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.GetStockObject.restype = wintypes.HGDIOBJ

GWLP_WNDPROC = -4
GA_ROOT = 2
PM_REMOVE = 0x0001

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
ULONG_PTR = ctypes.c_size_t


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HCURSOR),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", WPARAM),
        ("lParam", LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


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


user32.PeekMessageW.argtypes = [
    POINTER(MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
    wintypes.UINT,
]
user32.TranslateMessage.argtypes = [POINTER(MSG)]
user32.DispatchMessageW.argtypes = [POINTER(MSG)]
user32.GetClientRect.argtypes = [wintypes.HWND, POINTER(RECT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [POINTER(wintypes.POINT)]
user32.SetCursorPos.restype = wintypes.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetActiveWindow.restype = wintypes.HWND
user32.SetActiveWindow.argtypes = [wintypes.HWND]
user32.SwitchToThisWindow.restype = None
user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
user32.SendInput.restype = ctypes.c_uint32
user32.SendInput.argtypes = [ctypes.c_uint32, POINTER(INPUT), ctypes.c_int]


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Logger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.fp = path.open("w", encoding="utf-8", newline="\n")
        self.log(f"=== screen_effect_test start {now()} Asia/Shanghai ===")

    def log(self, msg: str) -> None:
        line = f"[{now()}] {msg}"
        print(line)
        self.fp.write(line + "\n")
        self.fp.flush()

    def close(self) -> None:
        self.log(f"=== screen_effect_test end {now()} Asia/Shanghai ===")
        self.fp.close()


def find_port(preferred: str | None = None) -> str | None:
    if preferred:
        return preferred
    preferred_pids = {PID_RUNNING, PID_DOWNLOAD}
    for p in list_ports.comports():
        if p.vid == ESP_VID and p.pid in preferred_pids:
            return p.device
    for p in list_ports.comports():
        if p.vid == ESP_VID:
            return p.device
    return None


def open_cdc(port: str):
    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.timeout = 2
    s.write_timeout = 2
    s.dsrdtr = False
    s.rtscts = False
    s.dtr = False
    s.rts = False
    s.open()
    time.sleep(0.05)
    s.dtr = True
    s.rts = False
    time.sleep(0.2)
    return s


def send_cmd(ser, line: str, log: Logger, expect_prefix: str | None = None) -> str:
    ser.reset_input_buffer()
    ser.write((line + "\n").encode())
    ser.flush()
    raw = ser.readline().decode("utf-8", "replace").strip()
    log.log(f"TX {line!r} -> RX {raw!r}")
    if expect_prefix is not None and not raw.startswith(expect_prefix):
        raise RuntimeError(f"expected reply starting with {expect_prefix!r}, got {raw!r}")
    return raw


def lo_word(v: int) -> int:
    return int(v) & 0xFFFF


def hi_word(v: int) -> int:
    return (int(v) >> 16) & 0xFFFF


def signed_short(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


class TestHarness:
    """Native top-level window + multiline EDIT that records pointer/mouse tip events."""

    def __init__(self, log: Logger) -> None:
        self.log = log
        self.hwnd = None
        self.edit = None
        self.font = None
        self._class_atom = 0
        self._old_edit_proc = 0
        self._alive = True
        self.events: list[tuple[str, int, int, str]] = []
        self.focus_wait_s = 6.0
        self._ime_prev_open: bool | None = None
        self._topmost_locked = False
        self._wndproc_ref = WNDPROC(self._wnd_proc)
        self._editproc_ref = WNDPROC(self._edit_proc)
        self.class_name = f"Esp32ScreenEffectTest_{id(self)}"

    def create(self) -> None:
        user32.SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
        try:
            user32.EnableMouseInPointer(True)
        except Exception as exc:  # noqa: BLE001
            self.log.log(f"EnableMouseInPointer failed: {exc}")

        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(None, 32512)  # IDC_ARROW (MAKEINTRESOURCE)
        wc.hbrBackground = gdi32.GetStockObject(WHITE_BRUSH)
        wc.lpszClassName = self.class_name
        atom = user32.RegisterClassW(byref(wc))
        if not atom:
            raise OSError(f"RegisterClassW failed: {ctypes.get_last_error()}")
        self._class_atom = atom

        # Primary monitor, large enough for big monospace text.
        width, height = 900, 420
        self.hwnd = user32.CreateWindowExW(
            0,
            self.class_name,
            "ESP32 screen effect test (automated)",
            WS_OVERLAPPEDWINDOW | WS_VISIBLE,
            80,
            80,
            width,
            height,
            None,
            None,
            hinst,
            None,
        )
        if not self.hwnd:
            raise OSError(f"CreateWindowExW frame failed: {ctypes.get_last_error()}")

        self.edit = user32.CreateWindowExW(
            0,
            "EDIT",
            "",
            WS_CHILD
            | WS_VISIBLE
            | WS_BORDER
            | WS_VSCROLL
            | ES_LEFT
            | ES_MULTILINE
            | ES_AUTOVSCROLL
            | ES_WANTRETURN
            | ES_NOHIDESEL,
            16,
            16,
            width - 50,
            height - 80,
            self.hwnd,
            1001,
            hinst,
            None,
        )
        if not self.edit:
            raise OSError(f"CreateWindowExW EDIT failed: {ctypes.get_last_error()}")

        self.font = gdi32.CreateFontW(
            -48,  # ~48px tall, Consolas monospace
            0,
            0,
            0,
            FW_NORMAL,
            0,
            0,
            0,
            DEFAULT_CHARSET,
            OUT_DEFAULT_PRECIS,
            CLIP_DEFAULT_PRECIS,
            DEFAULT_QUALITY,
            FIXED_PITCH | FF_MODERN,
            "Consolas",
        )
        if self.font:
            user32.SendMessageW(self.edit, WM_SETFONT, self.font, 1)

        new_proc = ctypes.cast(self._editproc_ref, ctypes.c_void_p).value
        self._old_edit_proc = user32.SetWindowLongPtrW(self.edit, GWLP_WNDPROC, new_proc)
        user32.ShowWindow(self.hwnd, SW_SHOW)
        user32.UpdateWindow(self.hwnd)
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOZORDER | 0x0001 | 0x0002)
        user32.SetForegroundWindow(self.hwnd)
        user32.SetFocus(self.edit)
        self.pump(0.3)
        # Drop topmost after focus so it doesn't cover everything forever.
        user32.SetWindowPos(self.hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOZORDER | 0x0001 | 0x0002)
        self.close_ime()
        self.log.log(f"window hwnd=0x{int(self.hwnd):X} edit=0x{int(self.edit):X}")

    def set_topmost_lock(self, on: bool) -> None:
        if not self.hwnd:
            return
        self._topmost_locked = on
        ins = HWND_TOPMOST if on else HWND_NOTOPMOST
        user32.SetWindowPos(self.hwnd, ins, 0, 0, 0, 0, 0x0001 | 0x0002)
        if on:
            self.force_focus()

    def close_ime(self) -> None:
        """Close IME on the test EDIT so HID keys are not intercepted."""
        if not self.edit:
            return
        himc = imm32.ImmGetContext(self.edit)
        if not himc:
            return
        try:
            if self._ime_prev_open is None:
                self._ime_prev_open = bool(imm32.ImmGetOpenStatus(himc))
            if imm32.ImmSetOpenStatus(himc, False):
                self.log.log(f"IME closed for test EDIT (was_open={self._ime_prev_open})")
        finally:
            imm32.ImmReleaseContext(self.edit, himc)

    def restore_ime(self) -> None:
        if self._ime_prev_open is None or not self.edit:
            return
        himc = imm32.ImmGetContext(self.edit)
        if not himc:
            self._ime_prev_open = None
            return
        try:
            imm32.ImmSetOpenStatus(himc, self._ime_prev_open)
            self.log.log(f"IME restored (open={self._ime_prev_open})")
        finally:
            imm32.ImmReleaseContext(self.edit, himc)
        self._ime_prev_open = None

    def _record(self, kind: str, x: int, y: int, source: str) -> None:
        self.events.append((kind, x, y, source))
        self.log.log(f"EVT {source} {kind} screen=({x},{y})")

    def _screen_from_client(self, hwnd, client_x: int, client_y: int) -> tuple[int, int]:
        pt = wintypes.POINT(client_x, client_y)
        user32.ClientToScreen(hwnd, byref(pt))
        return int(pt.x), int(pt.y)

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            self._alive = False
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _edit_proc(self, hwnd, msg, wparam, lparam):
        if msg in (WM_POINTERDOWN, WM_POINTERUPDATE, WM_POINTERUP, WM_POINTERENTER, WM_POINTERLEAVE):
            x = signed_short(lo_word(lparam))
            y = signed_short(hi_word(lparam))
            sx, sy = self._screen_from_client(hwnd, x, y)
            kind = {
                WM_POINTERDOWN: "down",
                WM_POINTERUPDATE: "update",
                WM_POINTERUP: "up",
                WM_POINTERENTER: "enter",
                WM_POINTERLEAVE: "leave",
            }[msg]
            self._record(kind, sx, sy, "pointer")
        elif msg == WM_LBUTTONDOWN:
            x = signed_short(lo_word(lparam))
            y = signed_short(hi_word(lparam))
            sx, sy = self._screen_from_client(hwnd, x, y)
            self._record("down", sx, sy, "mouse")
        elif msg == WM_LBUTTONUP:
            x = signed_short(lo_word(lparam))
            y = signed_short(hi_word(lparam))
            sx, sy = self._screen_from_client(hwnd, x, y)
            self._record("up", sx, sy, "mouse")
        elif msg == WM_MOUSEMOVE and (int(wparam) & MK_LBUTTON):
            x = signed_short(lo_word(lparam))
            y = signed_short(hi_word(lparam))
            sx, sy = self._screen_from_client(hwnd, x, y)
            self._record("update", sx, sy, "mouse")
        elif msg == WM_KEYDOWN:
            vk = int(wparam) & 0xFFFFFFFF
            self.log.log(f"EVT key WM_KEYDOWN vk=0x{vk:02X}")
        elif msg == WM_CHAR:
            ch = int(wparam) & 0xFFFF
            if ch >= 32:
                self.log.log(f"EVT key WM_CHAR {ch!r}/{chr(ch)!r}")
            else:
                self.log.log(f"EVT key WM_CHAR code={ch}")
        return user32.CallWindowProcW(self._old_edit_proc, hwnd, msg, wparam, lparam)

    def pump(self, seconds: float) -> None:
        deadline = time.perf_counter() + seconds
        msg = MSG()
        while time.perf_counter() < deadline and self._alive:
            while user32.PeekMessageW(byref(msg), None, 0, 0, PM_REMOVE):
                user32.TranslateMessage(byref(msg))
                user32.DispatchMessageW(byref(msg))
            time.sleep(0.01)

    def _hwnd_int(self, hwnd) -> int:
        return int(hwnd) if hwnd else 0

    def _focus_ok(self) -> bool:
        """HID keyboard follows the foreground top-level window, not a stale GetFocus()."""
        if not self.hwnd or not self.edit:
            return False
        if self._hwnd_int(user32.GetForegroundWindow()) != self._hwnd_int(self.hwnd):
            return False
        focus = user32.GetFocus()
        return self._hwnd_int(focus) == self._hwnd_int(self.edit)

    def _norm_abs_mouse(self, screen_x: int, screen_y: int) -> tuple[int, int, int, int]:
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if vw < 1 or vh < 1:
            raise RuntimeError("virtual screen size unavailable")
        ax = int(screen_x - vx) * 65535 // max(vw - 1, 1)
        ay = int(screen_y - vy) * 65535 // max(vh - 1, 1)
        return ax, ay, vw, vh

    def _send_mouse_input(self, flags: int, screen_x: int = 0, screen_y: int = 0) -> None:
        ax, ay, _, _ = self._norm_abs_mouse(screen_x, screen_y)
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.mi.dx = ax
        inp.mi.dy = ay
        inp.mi.dwFlags = flags | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        n = user32.SendInput(1, byref(inp), sizeof(INPUT))
        if n != 1:
            raise OSError(f"SendInput failed: {ctypes.get_last_error()}")

    def click_edit_for_focus(self) -> bool:
        """Synthetic click on the EDIT (counts as user input for focus rules)."""
        if not self.edit:
            return False
        rect = RECT()
        if not user32.GetClientRect(self.edit, byref(rect)):
            return False
        cx = (rect.left + rect.right) // 2
        cy = (rect.top + rect.bottom) // 2
        pt = wintypes.POINT(cx, cy)
        user32.ClientToScreen(self.edit, byref(pt))
        sx, sy = int(pt.x), int(pt.y)
        saved = wintypes.POINT()
        had_pos = bool(user32.GetCursorPos(byref(saved)))
        try:
            user32.ShowWindow(self.hwnd, SW_SHOW)
            try:
                user32.SwitchToThisWindow(self.hwnd, True)
            except Exception:
                pass
            user32.SetActiveWindow(self.hwnd)
            self._send_mouse_input(MOUSEEVENTF_MOVE, sx, sy)
            time.sleep(0.01)
            self._send_mouse_input(MOUSEEVENTF_LEFTDOWN, sx, sy)
            time.sleep(0.02)
            self._send_mouse_input(MOUSEEVENTF_LEFTUP, sx, sy)
            self.pump(0.08)
            user32.SetFocus(self.edit)
            self.close_ime()
        finally:
            if had_pos:
                user32.SetCursorPos(saved.x, saved.y)
        ok = self._focus_ok()
        self.log.log(f"click_edit_for_focus screen=({sx},{sy}) ok={ok}")
        return ok

    def force_focus(self) -> bool:
        """Best-effort foreground + EDIT focus (needed for HID keyboard)."""
        if not self.hwnd or not self.edit:
            return False
        try:
            user32.AllowSetForegroundWindow(0xFFFFFFFF)
        except Exception:
            pass
        # Temporarily relax foreground lock timeout.
        try:
            timeout = wintypes.DWORD(0)
            user32.SystemParametersInfoW(0x2001, 0, byref(timeout), 0)  # SPI_SETFOREGROUNDLOCKTIMEOUT
        except Exception:
            pass
        # ALT tap unlocks SetForegroundWindow in many sessions.
        try:
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
        except Exception:
            pass

        user32.ShowWindow(self.hwnd, SW_SHOW)
        user32.BringWindowToTop(self.hwnd)
        user32.SetWindowPos(
            self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOZORDER | 0x0001 | 0x0002
        )
        user32.SetForegroundWindow(self.hwnd)
        user32.SetActiveWindow(self.hwnd)
        user32.SetFocus(self.edit)
        self.pump(0.05)
        user32.SetWindowPos(
            self.hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOZORDER | 0x0001 | 0x0002
        )
        user32.SetFocus(self.edit)
        self.close_ime()

        fg2 = user32.GetForegroundWindow()
        focus = user32.GetFocus()
        ok = self._focus_ok()
        self.log.log(
            f"focus fg=0x{self._hwnd_int(fg2):X} focus=0x{self._hwnd_int(focus):X} "
            f"want_frame=0x{self._hwnd_int(self.hwnd):X} want_edit=0x{self._hwnd_int(self.edit):X} ok={ok}"
        )
        return ok

    def focus(self, *, click: bool = True) -> None:
        if not self.hwnd or not self.edit:
            return
        try:
            user32.AllowSetForegroundWindow(kernel32.GetCurrentProcessId())
        except Exception:
            pass
        if not self._topmost_locked:
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002)
        deadline = time.perf_counter() + self.focus_wait_s
        attempt = 0
        try:
            while time.perf_counter() < deadline:
                attempt += 1
                if self.force_focus() and self._focus_ok():
                    self.pump(0.1)
                    return
                if click and self.click_edit_for_focus() and self._focus_ok():
                    self.pump(0.1)
                    return
                if attempt % 5 == 0:
                    self.log.log(f"focus retry {attempt} fg=0x{self._hwnd_int(user32.GetForegroundWindow()):X}")
                self.pump(0.08)
        finally:
            if not self._topmost_locked:
                user32.SetWindowPos(self.hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002)
        fg = user32.GetForegroundWindow()
        focus = user32.GetFocus()
        raise RuntimeError(
            f"could not acquire focus on test EDIT after {attempt} attempts "
            f"(fg=0x{self._hwnd_int(fg):X} focus=0x{self._hwnd_int(focus):X}); "
            "close modal dialogs or stop apps that block foreground"
        )

    def focus_hid(self) -> None:
        """Keep foreground for HID without clicking the EDIT (preserves selection)."""
        if self._focus_ok():
            self.close_ime()
            return
        self.focus(click=False)

    def clear_events(self) -> None:
        self.events.clear()

    def set_text(self, text: str) -> None:
        buf = ctypes.create_unicode_buffer(text)
        user32.SendMessageW(self.edit, WM_SETTEXT, 0, ctypes.addressof(buf))
        # Caret at end without activating another window.
        user32.SendMessageW(self.edit, EM_SETSEL, len(text), len(text))
        self.pump(0.05)

    def get_text(self) -> str:
        n = user32.GetWindowTextLengthW(self.edit)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(self.edit, buf, n + 1)
        return buf.value

    def get_sel(self) -> tuple[int, int]:
        start = wintypes.DWORD()
        end = wintypes.DWORD()
        user32.SendMessageW(
            self.edit,
            EM_GETSEL,
            ctypes.cast(byref(start), ctypes.c_void_p).value or 0,
            ctypes.cast(byref(end), ctypes.c_void_p).value or 0,
        )
        return int(start.value), int(end.value)

    def char_screen_pos(self, index: int) -> tuple[int, int]:
        """Return approximate screen pixel center of character at index."""
        raw = user32.SendMessageW(self.edit, EM_POSFROMCHAR, index, 0)
        if raw < 0:
            raise RuntimeError(f"EM_POSFROMCHAR({index}) failed: {raw}")
        x = signed_short(lo_word(raw))
        y = signed_short(hi_word(raw))
        # Estimate half-width from next char or previous span.
        raw2 = user32.SendMessageW(self.edit, EM_POSFROMCHAR, index + 1, 0)
        if raw2 >= 0:
            x2 = signed_short(lo_word(raw2))
            mid_x = x + max((x2 - x) // 2, 8)
        else:
            mid_x = x + 12
        mid_y = y + 20
        return self._screen_from_client(self.edit, mid_x, mid_y)

    def destroy(self) -> None:
        try:
            self.restore_ime()
        except Exception as exc:  # noqa: BLE001
            self.log.log(f"restore IME: {exc}")
        try:
            if self.edit and self._old_edit_proc:
                user32.SetWindowLongPtrW(self.edit, GWLP_WNDPROC, LONG_PTR(self._old_edit_proc).value)
        except Exception as exc:  # noqa: BLE001
            self.log.log(f"restore edit proc: {exc}")
        try:
            if self.hwnd:
                user32.DestroyWindow(self.hwnd)
        except Exception as exc:  # noqa: BLE001
            self.log.log(f"DestroyWindow: {exc}")
        self.hwnd = None
        self.edit = None
        try:
            self.pump(0.05)
        except Exception:
            pass
        if self.font:
            try:
                gdi32.DeleteObject(self.font & 0xFFFFFFFF)
            except Exception as exc:  # noqa: BLE001
                self.log.log(f"DeleteObject font: {exc}")
            self.font = None
        if self._class_atom:
            try:
                user32.UnregisterClassW(self.class_name, kernel32.GetModuleHandleW(None))
            except Exception as exc:  # noqa: BLE001
                self.log.log(f"UnregisterClassW: {exc}")
            self._class_atom = 0


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def tip_contact_ok(events: list[tuple[str, int, int, str]]) -> tuple[bool, str]:
    """Pass if we saw a tip-down and at least one tip-held update before up."""
    downs = [e for e in events if e[0] == "down"]
    ups = [e for e in events if e[0] == "up"]
    updates = [e for e in events if e[0] == "update"]
    if not downs:
        return False, f"no tip-down events (events={len(events)})"
    if not updates and not ups:
        return False, "saw down but no update/up while tip should stay pressed"
    # Prefer evidence of motion while pressed (update after first down).
    first_down_i = next(i for i, e in enumerate(events) if e[0] == "down")
    after = events[first_down_i + 1 :]
    held_updates = [e for e in after if e[0] == "update"]
    if not held_updates:
        # Some stacks may coalesce; accept down+up without update, but warn.
        if ups:
            return True, "down+up seen, no intermediate update (weak tip evidence)"
        return False, "down seen but neither update nor up afterward"
    return True, f"down={len(downs)} update={len(held_updates)} up={len(ups)}"


def parse_desktop(info_rx: str) -> tuple[int, int] | None:
    # OK ESP32-S3 digitizer+keyboard-vdesk desktop=4480x1440
    key = "desktop="
    i = info_rx.lower().find(key)
    if i < 0:
        return None
    rest = info_rx[i + len(key) :]
    dims = rest.split()[0]
    if "x" not in dims.lower():
        return None
    w_s, h_s = dims.lower().split("x", 1)
    return int(w_s), int(h_s)


def screen_to_firmware(x: int, y: int, vx: int, vy: int) -> tuple[int, int]:
    return x - vx, y - vy


def run_enter_test(ser, harness: TestHarness, log: Logger) -> None:
    log.log("--- check 1: KEY ENTER newline ---")
    harness.focus(click=True)
    harness.set_text("")
    harness.focus_hid()
    send_cmd(ser, "TYPE abc", log, expect_prefix="OK TYPE")
    harness.pump(0.35)
    log.log(f"after TYPE abc: {harness.get_text()!r}")
    harness.focus_hid()
    send_cmd(ser, "KEY ENTER", log, expect_prefix="OK KEY")
    harness.pump(0.35)
    log.log(f"after KEY ENTER: {harness.get_text()!r}")
    send_cmd(ser, "KUP", log, expect_prefix="OK KUP")
    harness.focus_hid()
    send_cmd(ser, "TYPE def", log, expect_prefix="OK TYPE")
    harness.pump(0.45)
    text = harness.get_text()
    norm = normalize_newlines(text)
    log.log(f"edit text after ENTER: {text!r} normalized={norm!r}")
    if norm != "abc\ndef":
        raise RuntimeError(f"ENTER check failed: expected 'abc\\ndef', got {norm!r}")
    log.log("PASS check 1: ENTER inserted newline")


def run_shift_select_test(ser, harness: TestHarness, log: Logger) -> None:
    log.log("--- check 2: SHIFT+LEFT select then BACKSPACE ---")
    harness.focus(click=True)
    harness.set_text("")
    harness.focus_hid()
    send_cmd(ser, "TYPE abcdef", log, expect_prefix="OK TYPE")
    harness.pump(0.35)
    text0 = harness.get_text()
    log.log(f"prefill text={text0!r} sel={harness.get_sel()}")
    if text0.replace("\r\n", "\n") != "abcdef":
        raise RuntimeError(f"prefill failed: {text0!r}")
    harness.focus_hid()
    send_cmd(ser, "KDOWN SHIFT", log, expect_prefix="OK KDOWN")
    harness.pump(0.05)
    for _ in range(3):
        send_cmd(ser, "KEY LEFT", log, expect_prefix="OK KEY")
        harness.pump(0.08)
    send_cmd(ser, "KUP", log, expect_prefix="OK KUP")
    harness.pump(0.15)
    sel = harness.get_sel()
    log.log(f"selection after SHIFT+LEFT x3: {sel}")
    harness.focus_hid()
    send_cmd(ser, "KEY BACKSPACE", log, expect_prefix="OK KEY")
    harness.pump(0.35)
    text = harness.get_text()
    norm = normalize_newlines(text)
    log.log(f"edit text after BACKSPACE: {norm!r}")
    if norm != "abc":
        raise RuntimeError(f"SHIFT select/delete failed: expected 'abc', got {norm!r}")
    log.log("PASS check 2: SHIFT hold selected then deleted")


def run_pen_drag_tests(ser, harness: TestHarness, log: Logger, vx: int, vy: int) -> None:
    log.log("--- check 3+4: pen drag select + tip contact ---")
    harness.focus(click=True)
    harness.set_text("abcdef")
    harness.focus_hid()
    harness.pump(0.2)

    # Select "def" (indices 3..5): tip down on 'd', drag through 'f', up, then BACKSPACE -> "abc"
    p_d = harness.char_screen_pos(3)
    p_f = harness.char_screen_pos(5)
    # Overshoot slightly past 'f' so the last character is included.
    p_after = (p_f[0] + 18, p_f[1])
    fx_d, fy_d = screen_to_firmware(p_d[0], p_d[1], vx, vy)
    fx_f, fy_f = screen_to_firmware(p_after[0], p_after[1], vx, vy)
    log.log(f"char 'd' screen={p_d} firmware=({fx_d},{fy_d})")
    log.log(f"char 'f' screen={p_f} firmware endpoint=({fx_f},{fy_f})")

    harness.clear_events()
    send_cmd(ser, f"MOVE {fx_d} {fy_d}", log, expect_prefix="OK MOVE")
    harness.pump(0.2)
    send_cmd(ser, f"DOWN {fx_d} {fy_d}", log, expect_prefix="OK DOWN")
    harness.pump(0.15)

    # Intermediate DRAG points keep tip down while moving.
    mid_x = (fx_d + fx_f) // 2
    mid_y = (fy_d + fy_f) // 2
    send_cmd(ser, f"DRAG {mid_x} {mid_y}", log, expect_prefix="OK DRAG")
    harness.pump(0.12)
    send_cmd(ser, f"DRAG {fx_f} {fy_f}", log, expect_prefix="OK DRAG")
    harness.pump(0.15)
    send_cmd(ser, f"UP {fx_f} {fy_f}", log, expect_prefix="OK UP")
    harness.pump(0.25)

    sel = harness.get_sel()
    text_before_del = harness.get_text()
    log.log(f"after pen drag: text={text_before_del!r} sel={sel} events={len(harness.events)}")

    ok_tip, tip_detail = tip_contact_ok(harness.events)
    log.log(f"tip-contact evidence: ok={ok_tip} ({tip_detail})")
    if not ok_tip:
        raise RuntimeError(f"check 4 tip contact FAILED: {tip_detail}")
    log.log("PASS check 4: tip stayed pressed during DRAG (pointer/mouse evidence)")

    # Delete selection via keyboard BACKSPACE (selection must exist).
    harness.focus_hid()
    send_cmd(ser, "KEY BACKSPACE", log, expect_prefix="OK KEY")
    harness.pump(0.35)
    text = normalize_newlines(harness.get_text())
    log.log(f"edit text after pen-select BACKSPACE: {text!r}")
    if text != "abc":
        raise RuntimeError(
            f"check 3 pen drag select FAILED: expected 'abc', got {text!r}; "
            f"sel_before_delete={sel}. If tip lifted mid-drag, selection would not stick."
        )
    log.log("PASS check 3: pen drag selected text then BACKSPACE deleted it")

    send_cmd(ser, "LIFT", log, expect_prefix="OK LIFT")
    harness.pump(0.1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default=None, help="CDC COMx (default: auto VID 303A)")
    ap.add_argument("--skip-pen", action="store_true", help="skip pen drag / tip-contact checks")
    ap.add_argument("--keep-window", action="store_true", help="leave the test window open 5s at end")
    ap.add_argument(
        "--focus-wait",
        type=float,
        default=12.0,
        help="seconds to retry automatic focus (SendInput click + foreground steal)",
    )
    args = ap.parse_args()

    log = Logger(LOG_PATH)
    harness: TestHarness | None = None
    failed = False
    try:
        user32.SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        log.log(f"virtual desktop origin=({vx},{vy}) size={vw}x{vh} (physical px, PM-V2)")

        for p in list_ports.comports():
            vid = f"{p.vid:04X}" if p.vid is not None else "----"
            pid = f"{p.pid:04X}" if p.pid is not None else "----"
            log.log(f"PORT {p.device} VID={vid} PID={pid} {p.description}")

        port = find_port(args.port)
        if not port:
            log.log("ERROR: no ESP32 CDC port (VID 303A)")
            return 1
        log.log(f"using CDC port {port}")

        harness = TestHarness(log)
        harness.focus_wait_s = float(args.focus_wait)
        harness.create()
        harness.set_topmost_lock(True)

        with open_cdc(port) as ser:
            info = send_cmd(ser, "INFO", log, expect_prefix="OK ")
            desk = parse_desktop(info)
            if desk:
                log.log(f"firmware desktop={desk[0]}x{desk[1]}")
                if desk != (vw, vh):
                    log.log(
                        f"NOTE: firmware desktop {desk[0]}x{desk[1]} != host virtual "
                        f"{vw}x{vh}; pen hit tests may miss. Consider DESKTOP {vw} {vh}."
                    )
            else:
                log.log("WARN: could not parse desktop= from INFO")

            # Align firmware mapping to current virtual desktop size when needed.
            if desk and desk != (vw, vh) and vw >= 2 and vh >= 2:
                send_cmd(ser, f"DESKTOP {vw} {vh}", log, expect_prefix="OK DESKTOP")

            run_enter_test(ser, harness, log)
            run_shift_select_test(ser, harness, log)
            if args.skip_pen:
                log.log("skip pen checks (--skip-pen)")
            else:
                run_pen_drag_tests(ser, harness, log, vx, vy)

        log.log(f"log file: {LOG_PATH}")
        log.log("PASS all requested screen-effect checks")
        if args.keep_window and harness is not None:
            log.log("keeping window open 5s")
            harness.pump(5.0)
        return 0
    except Exception as exc:  # noqa: BLE001
        failed = True
        log.log(f"FAIL: {exc}")
        return 1
    finally:
        if harness is not None:
            try:
                try:
                    harness.set_topmost_lock(False)
                except Exception:
                    pass
                if failed:
                    text = ""
                    try:
                        text = harness.get_text()
                    except Exception:
                        pass
                    log.log(f"final edit text={text!r} events={harness.events!r}")
                    harness.pump(0.5)
                harness.destroy()
            except Exception as exc:  # noqa: BLE001
                log.log(f"harness cleanup error: {exc}")
        log.close()


if __name__ == "__main__":
    sys.exit(main())
