# -*- coding: utf-8 -*-
"""判定 WorkerW 子窗口能否真正上屏（Win11 24H2+ 壁纸层的经典做法）。

Progman 带 WS_EX_NOREDIRECTIONBITMAP，任何子窗口都没有可画的表面 —— 这条已经
被 `probe_carrier.py` 否定了。本脚本专测 WorkerW：

  · 窗口自己有没有内容（PrintWindow 读回来是不是洋红）
  · 屏幕上有没有出现（整屏统计）
  · 可见性/矩形/样式是不是正常

    .venv\\Scripts\\python.exe tools\\probe_workerw.py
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
from petbot.desktop.window_host import find_desktop_layers, screen_to_client, window_rect  # noqa: E402
from tools.shot_desktop import SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, covering_windows  # noqa: E402

u = ctypes.WinDLL("user32", use_last_error=True)
g = ctypes.WinDLL("gdi32", use_last_error=True)
k = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


for name, args, restype in (
    ("RegisterClassW", [ctypes.POINTER(WNDCLASSW)], wintypes.ATOM),
    ("CreateWindowExW", [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                         ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID],
     wintypes.HWND),
    ("ShowWindow", [wintypes.HWND, ctypes.c_int], wintypes.BOOL),
    ("IsWindowVisible", [wintypes.HWND], wintypes.BOOL),
    ("GetDC", [wintypes.HWND], wintypes.HDC),
    ("ReleaseDC", [wintypes.HWND, wintypes.HDC], ctypes.c_int),
    ("PrintWindow", [wintypes.HWND, wintypes.HDC, wintypes.UINT], wintypes.BOOL),
    ("GetClientRect", [wintypes.HWND, ctypes.POINTER(RECT)], wintypes.BOOL),
    ("InvalidateRect", [wintypes.HWND, ctypes.POINTER(RECT), wintypes.BOOL], wintypes.BOOL),
    ("UpdateWindow", [wintypes.HWND], wintypes.BOOL),
    ("DestroyWindow", [wintypes.HWND], wintypes.BOOL),
):
    fn = getattr(u, name)
    fn.argtypes = args
    fn.restype = restype

u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.DefWindowProcW.restype = ctypes.c_ssize_t
u.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                           wintypes.UINT, wintypes.UINT, wintypes.UINT]
u.PeekMessageW.restype = wintypes.BOOL
u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
u.DispatchMessageW.restype = ctypes.c_ssize_t
g.CreateSolidBrush.argtypes = [wintypes.COLORREF]
g.CreateSolidBrush.restype = wintypes.HBRUSH
g.CreateCompatibleDC.argtypes = [wintypes.HDC]
g.CreateCompatibleDC.restype = wintypes.HDC
g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
g.SelectObject.restype = wintypes.HGDIOBJ
g.DeleteDC.argtypes = [wintypes.HDC]
g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
g.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
g.GetPixel.restype = wintypes.COLORREF

WM_PAINT, WM_ERASEBKGND, WM_NCHITTEST = 0x000F, 0x0014, 0x0084
HTTRANSPARENT = -1


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC), ("fErase", wintypes.BOOL), ("rcPaint", RECT),
        ("fRestore", wintypes.BOOL), ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


u.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u.BeginPaint.restype = wintypes.HDC
u.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH]


def make_proc(brush_ref: int):
    def proc(hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            hdc = u.BeginPaint(hwnd, ctypes.byref(ps))
            rc = RECT()
            u.GetClientRect(hwnd, ctypes.byref(rc))
            br = g.CreateSolidBrush(brush_ref)
            u.FillRect(hdc, ctypes.byref(rc), br)
            g.DeleteObject(br)
            u.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)

    return WNDPROC(proc)


def pump(seconds: float) -> None:
    msg = wintypes.MSG()
    end = time.time() + seconds
    while time.time() < end:
        while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.01)


def surface_pixel(hwnd: int) -> tuple[int, int, int]:
    """窗口自己的表面（PW_RENDERFULLCONTENT），判断“有没有画”。"""
    hdc_win = u.GetDC(hwnd)
    mem = g.CreateCompatibleDC(hdc_win)
    bmp = g.CreateCompatibleBitmap(hdc_win, 16, 16)
    g.SelectObject(mem, bmp)
    ok = u.PrintWindow(hwnd, mem, 2)
    px = g.GetPixel(mem, 8, 8) if ok else -1
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(hwnd, hdc_win)
    if px < 0:
        return (-1, -1, -1)
    return (px & 0xFF, (px >> 8) & 0xFF, (px >> 16) & 0xFF)


def magenta_ratio() -> float:
    im = ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).convert("RGB")
    small = im.resize((480, 270), 1)
    hits = 0
    data = small.tobytes()
    for i in range(0, len(data), 3):
        if data[i] > 180 and data[i + 1] < 90 and data[i + 2] > 180:
            hits += 1
    return hits / (480 * 270)


def main() -> int:
    set_dpi_awareness()
    targets = covering_windows(280, 200)
    print(f"临时最小化 {len(targets)} 个遮挡窗口")
    for h, _z in targets:
        u.ShowWindow(h, SW_MINIMIZE)
    time.sleep(1.2)

    layers = find_desktop_layers()
    print(f"宿主 {layers.describe()}\n")
    hinst = k.GetModuleHandleW(None)

    brush = g.CreateSolidBrush(0x00FF00FF)      # COLORREF BGR → 洋红
    proc = make_proc(0x00FF00FF)
    globals()["_keep"] = proc
    cls = WNDCLASSW()
    cls.lpfnWndProc = proc
    cls.hInstance = hinst
    cls.hbrBackground = brush
    cls.lpszClassName = "SeaPetWorkerProbe"
    atom = u.RegisterClassW(ctypes.byref(cls))
    print(f"RegisterClass atom={atom}")

    for label, parent in (("WorkerW", layers.wallpaper), ("DefView", layers.defview)):
        if not parent:
            print(f"{label}: 不存在，跳过")
            continue
        x, y = screen_to_client(parent, 0, 0)
        hwnd = u.CreateWindowExW(0, "SeaPetWorkerProbe", label,
                                 WS_CHILD | WS_VISIBLE, x, y, 1920, 1080,
                                 parent, None, hinst, None)
        if not hwnd:
            print(f"{label}: CreateWindowEx 失败 err={ctypes.get_last_error()}")
            continue
        u.ShowWindow(hwnd, 5)                  # SW_SHOW
        u.SetWindowPos(hwnd, 0, x, y, 1920, 1080, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        u.InvalidateRect(hwnd, None, True)
        u.UpdateWindow(hwnd)
        pump(1.0)

        px = surface_pixel(hwnd)
        ratio = magenta_ratio()
        print(f"{label}: hwnd=0x{hwnd:X} vis={u.IsWindowVisible(hwnd)} "
              f"rect={window_rect(hwnd)} 本地=({x},{y})")
        print(f"  窗口表面={px} {'有内容' if px[0] > 180 and px[1] < 90 else '空'}   "
              f"屏幕洋红占比={ratio:.4f} {'上屏了' if ratio > 0.05 else '没上屏'}")
        ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).save(f"preview/_worker_{label}.png")
        u.DestroyWindow(hwnd)
        pump(0.4)

    for h, zoomed in targets:
        u.ShowWindow(h, SW_MAXIMIZE if zoomed else SW_RESTORE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
