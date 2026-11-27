# -*- coding: utf-8 -*-
"""关键试探：把窗口插成 SHELLDLL_DefView 的子窗口，位于 SysListView32 下方。

已实测的两件事：
  · Progman 的子窗口完全不上屏（Progman 带 WS_EX_NOREDIRECTIONBITMAP）
  · DefView 的子窗口能上屏，但默认盖住图标（子窗口画在父窗口内容之上）

所以只剩一个位置没试：**DefView 里、SysListView32 之下**。
如果图标能重新出现在色块之上，且色块不透明，那这就是壁纸层的正确落点。

    .venv\\Scripts\\python.exe tools\\probe_defview_below.py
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
from petbot.desktop.window_host import (  # noqa: E402
    children_in_z_order, class_name, find_desktop_layers, screen_to_client,
)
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


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC), ("fErase", wintypes.BOOL), ("rcPaint", RECT),
        ("fRestore", wintypes.BOOL), ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
u.RegisterClassW.restype = wintypes.ATOM
u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                              wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wintypes.HWND,
                              wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
u.CreateWindowExW.restype = wintypes.HWND
u.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u.BeginPaint.restype = wintypes.HDC
u.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH]
u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
u.InvalidateRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT), wintypes.BOOL]
u.UpdateWindow.argtypes = [wintypes.HWND]
u.DestroyWindow.argtypes = [wintypes.HWND]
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
g.DeleteObject.argtypes = [wintypes.HGDIOBJ]

WM_PAINT, WM_NCHITTEST = 0x000F, 0x0084
HTTRANSPARENT = -1


def make_proc():
    def proc(hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            hdc = u.BeginPaint(hwnd, ctypes.byref(ps))
            rc = RECT()
            u.GetClientRect(hwnd, ctypes.byref(rc))
            br = g.CreateSolidBrush(0x00FF00FF)      # BGR → 洋红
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


def stats() -> tuple[float, float]:
    """返回 (纯洋红占比, 粉色/淡洋红占比)。"""
    im = ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).convert("RGB")
    d = im.resize((480, 270), 1).tobytes()
    strong = weak = 0
    for i in range(0, len(d), 3):
        r, gg, b = d[i], d[i + 1], d[i + 2]
        if r > 180 and gg < 90 and b > 180:
            strong += 1
        elif r > 150 and b > 150 and gg + 20 < min(r, b):
            weak += 1
    n = 480 * 270
    return strong / n, weak / n


def main() -> int:
    set_dpi_awareness()
    targets = covering_windows(280, 200)
    for h, _z in targets:
        u.ShowWindow(h, SW_MINIMIZE)
    print(f"临时最小化 {len(targets)} 个遮挡窗口")
    time.sleep(1.2)

    layers = find_desktop_layers()
    print(f"DefView 子窗口 Z 序：")
    for i, h in enumerate(children_in_z_order(layers.defview)):
        print(f"  [{i}] {class_name(h)!r} hwnd=0x{h:X}")

    hinst = k.GetModuleHandleW(None)
    proc = make_proc()
    globals()["_keep"] = proc
    cls = WNDCLASSW()
    cls.lpfnWndProc = proc
    cls.hInstance = hinst
    cls.lpszClassName = "SeaPetBelowProbe"
    print(f"RegisterClass atom={u.RegisterClassW(ctypes.byref(cls))}")

    x, y = screen_to_client(layers.defview, 0, 0)
    hwnd = u.CreateWindowExW(0, "SeaPetBelowProbe", "below", WS_CHILD | WS_VISIBLE,
                             x, y, 1920, 1080, layers.defview, None, hinst, None)
    print(f"CreateWindowEx hwnd=0x{(hwnd or 0):X} err={ctypes.get_last_error()}")
    if not hwnd:
        return 1

    # 关键：insertAfter = SysListView32 → 我们排在它下面，图标重新压在上面
    ok = u.SetWindowPos(hwnd, layers.listview, x, y, 1920, 1080,
                        SWP_NOACTIVATE | SWP_SHOWWINDOW)
    print(f"SetWindowPos(insertAfter=ListView) ok={int(bool(ok))}")
    u.InvalidateRect(hwnd, None, True)
    u.UpdateWindow(hwnd)
    pump(1.2)

    print("DefView 子窗口 Z 序（插入后）：")
    for i, h in enumerate(children_in_z_order(layers.defview)):
        tag = " ← 我们的" if h == hwnd else ""
        print(f"  [{i}] {class_name(h)!r} hwnd=0x{h:X}{tag}")

    strong, weak = stats()
    print(f"纯洋红={strong:.4f}  淡洋红={weak:.4f}")
    ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).save("preview/_defview_below.png")

    u.DestroyWindow(hwnd)
    pump(0.4)
    for h, zoomed in targets:
        u.ShowWindow(h, SW_MAXIMIZE if zoomed else SW_RESTORE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
