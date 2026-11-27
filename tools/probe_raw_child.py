# -*- coding: utf-8 -*-
"""判定“Progman 子窗口能不能画”的最小实验：完全绕开 Qt。

用 RegisterClassW + CreateWindowExW 建一个原生 WS_CHILD 窗口挂到 Progman 下，
WM_PAINT 里填一块洋红，然后真实抓屏读中心像素。

  · 屏幕出现洋红 → Progman 子窗口能画，问题在 Qt 那一侧
  · 屏幕仍是原样 → Progman 子窗口这条路的绘制被系统挡掉，得换渲染载体

    .venv\\Scripts\\python.exe tools\\probe_raw_child.py
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import ImageGrab  # noqa: E402

from petbot.desktop.win32defs import (  # noqa: E402
    RECT, SWP_NOACTIVATE, SWP_SHOWWINDOW, WS_CHILD, WS_VISIBLE,
    set_dpi_awareness, user32,
)
from petbot.desktop.window_host import find_desktop_layers, screen_to_client  # noqa: E402
from tools.shot_desktop import SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, covering_windows  # noqa: E402

u = ctypes.WinDLL("user32", use_last_error=True)
g = ctypes.WinDLL("gdi32", use_last_error=True)
k = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)

WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1

class WNDCLASSW(ctypes.Structure):
    _fields_ = [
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
    ]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


MSG_STRUCT = wintypes.MSG

u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
u.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
u.CreateWindowExW.restype = wintypes.HWND
u.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u.BeginPaint.restype = wintypes.HDC
u.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
g.CreateSolidBrush.argtypes = [wintypes.COLORREF]
g.CreateSolidBrush.restype = wintypes.HBRUSH
u.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH]
u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.DefWindowProcW.restype = ctypes.c_ssize_t
u.PeekMessageW.argtypes = [ctypes.POINTER(MSG_STRUCT), wintypes.HWND,
                           wintypes.UINT, wintypes.UINT, wintypes.UINT]
u.PeekMessageW.restype = wintypes.BOOL
u.TranslateMessage.argtypes = [ctypes.POINTER(MSG_STRUCT)]
u.DispatchMessageW.argtypes = [ctypes.POINTER(MSG_STRUCT)]
u.DispatchMessageW.restype = ctypes.c_ssize_t
u.InvalidateRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT), wintypes.BOOL]
u.UpdateWindow.argtypes = [wintypes.HWND]
u.DestroyWindow.argtypes = [wintypes.HWND]

CX, CY = 960, 540


def make_wndproc(color_ref: int):
    def proc(hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            hdc = u.BeginPaint(hwnd, ctypes.byref(ps))
            rc = RECT()
            u.GetClientRect(hwnd, ctypes.byref(rc))
            brush = g.CreateSolidBrush(color_ref)
            u.FillRect(hdc, ctypes.byref(rc), brush)
            g.DeleteObject(brush)
            u.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_ERASEBKGND:
            return 1
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT          # 不参与命中测试，鼠标照常落到图标层
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)

    return WNDPROC(proc)


def pump(seconds: float) -> None:
    msg = MSG_STRUCT()
    end = time.time() + seconds
    while time.time() < end:
        while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):  # PM_REMOVE
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.01)


def center_pixel() -> tuple[int, int, int]:
    im = ImageGrab.grab(bbox=(CX - 2, CY - 2, CX + 2, CY + 2), all_screens=True).convert("RGB")
    return im.getpixel((2, 2))


def main() -> int:
    set_dpi_awareness()
    # 先把挡住桌面的大窗口让开，否则抓到的是它们的像素
    targets = covering_windows(280, 200)
    print(f"临时最小化 {len(targets)} 个遮挡窗口")
    for h, _z in targets:
        u.ShowWindow(h, SW_MINIMIZE)
    time.sleep(1.2)

    layers = find_desktop_layers()
    print(f"宿主 {layers.describe()}")

    hinst = k.GetModuleHandleW(None)
    wndproc = make_wndproc(0x00FF00FF)          # COLORREF 是 BGR：洋红
    cls = WNDCLASSW()
    cls.lpfnWndProc = wndproc
    cls.hInstance = hinst
    cls.lpszClassName = "SeaPetRawProbe"
    cls.hCursor = None
    cls.hbrBackground = None
    atom = u.RegisterClassW(ctypes.byref(cls))
    print(f"RegisterClass atom={atom} err={ctypes.get_last_error()}")

    x, y = screen_to_client(layers.host, 0, 0)
    style = WS_CHILD | WS_VISIBLE | 0x02000000  # WS_CLIPCHILDREN 无意义，仅放大位
    hwnd = u.CreateWindowExW(
        0, "SeaPetRawProbe", "raw", style,
        x, y, 1920, 1080, layers.host, None, hinst, None,
    )
    print(f"CreateWindowEx hwnd=0x{(hwnd or 0):X} err={ctypes.get_last_error()}")
    if not hwnd:
        return 1

    ok = u.SetWindowPos(hwnd, layers.defview, x, y, 1920, 1080,
                        SWP_NOACTIVATE | SWP_SHOWWINDOW)
    print(f"SetWindowPos ok={int(bool(ok))}")
    pump(1.5)

    before = center_pixel()
    u.InvalidateRect(hwnd, None, True)
    u.UpdateWindow(hwnd)
    pump(1.0)
    after = center_pixel()

    rc = RECT()
    u.GetWindowRect(hwnd, ctypes.byref(rc))
    print(f"窗口 rect=({rc.left},{rc.top},{rc.right},{rc.bottom}) 可见={u.IsWindowVisible(hwnd)}")
    print(f"中心像素 前={before} 后={after} -> {'画出来了' if after[0] > 200 and after[1] < 60 else '没画出来'}")

    ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).save("preview/_raw_child.png")
    u.DestroyWindow(hwnd)
    for h, zoomed in targets:
        u.ShowWindow(h, SW_MAXIMIZE if zoomed else SW_RESTORE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
