# -*- coding: utf-8 -*-
"""找出“画得出来”的载体：Progman 子窗口 vs WorkerW 子窗口 vs 分层窗口。

三种都不改项目代码，只测系统行为：

  A  Progman  + WS_CHILD  + WM_PAINT            （已知失败，留作对照）
  B  WorkerW  + WS_CHILD  + WM_PAINT            （经典壁纸引擎做法）
  C  顶层      + WS_EX_LAYERED + UpdateLayeredWindow （按像素合成，走 DWM）

    .venv\\Scripts\\python.exe tools\\probe_carrier.py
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


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


for name, args, restype in (
    ("RegisterClassW", [ctypes.POINTER(WNDCLASSW)], wintypes.ATOM),
    ("CreateWindowExW", [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                         ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID],
     wintypes.HWND),
    ("BeginPaint", [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)], wintypes.HDC),
    ("EndPaint", [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)], wintypes.BOOL),
    ("GetClientRect", [wintypes.HWND, ctypes.POINTER(RECT)], wintypes.BOOL),
    ("FillRect", [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH], ctypes.c_int),
    ("InvalidateRect", [wintypes.HWND, ctypes.POINTER(RECT), wintypes.BOOL], wintypes.BOOL),
    ("UpdateWindow", [wintypes.HWND], wintypes.BOOL),
    ("DestroyWindow", [wintypes.HWND], wintypes.BOOL),
    ("GetDC", [wintypes.HWND], wintypes.HDC),
    ("ReleaseDC", [wintypes.HWND, wintypes.HDC], ctypes.c_int),
    ("UpdateLayeredWindow", [wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT),
                             ctypes.POINTER(SIZE), wintypes.HDC, ctypes.POINTER(POINT),
                             wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD],
     wintypes.BOOL),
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
g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                               ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
g.CreateDIBSection.restype = wintypes.HBITMAP
g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
g.SelectObject.restype = wintypes.HGDIOBJ
g.DeleteObject.argtypes = [wintypes.HGDIOBJ]

CX, CY = 960, 540
WM_PAINT, WM_ERASEBKGND, WM_NCHITTEST = 0x000F, 0x0014, 0x0084
HTTRANSPARENT = -1


def make_proc(colorref: int):
    def proc(hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            hdc = u.BeginPaint(hwnd, ctypes.byref(ps))
            rc = RECT()
            u.GetClientRect(hwnd, ctypes.byref(rc))
            br = g.CreateSolidBrush(colorref)
            u.FillRect(hdc, ctypes.byref(rc), br)
            g.DeleteObject(br)
            u.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_ERASEBKGND:
            return 1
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


def magenta_ratio(tag: str = "") -> tuple[float, tuple[int, int, int]]:
    """整屏统计洋红占比。中心点常落在图标上，单点取样会骗人。"""
    im = ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).convert("RGB")
    small = im.resize((480, 270), 1)          # BOX 下采样，成本可控
    data = small.tobytes()
    hits = sum(1 for i in range(0, len(data), 3)
               if data[i] > 180 and data[i + 1] < 90 and data[i + 2] > 180)
    total = 480 * 270
    if tag:
        im.save(f"preview/_carrier_{tag}.png")
    return hits / total, im.getpixel((5, 5))


def register(hinst) -> None:
    proc = make_proc(0x00FF00FF)
    cls = WNDCLASSW()
    cls.lpfnWndProc = proc
    cls.hInstance = hinst
    cls.lpszClassName = "SeaPetCarrierProbe"
    u.RegisterClassW(ctypes.byref(cls))
    globals()["_proc_keepalive"] = proc


def gdi_child(hinst, parent: int, name: str) -> tuple[int, int, int, int, int]:
    x, y = screen_to_client(parent, 0, 0)
    hwnd = u.CreateWindowExW(0, "SeaPetCarrierProbe", name,
                             WS_CHILD | WS_VISIBLE, x, y, 1920, 1080,
                             parent, None, hinst, None)
    if not hwnd:
        return 0, 0, 0, 0, 0
    u.SetWindowPos(hwnd, 0, x, y, 1920, 1080, SWP_NOACTIVATE | SWP_SHOWWINDOW)
    pump(0.8)
    before, _px = magenta_ratio()
    u.InvalidateRect(hwnd, None, True)
    u.UpdateWindow(hwnd)
    pump(0.8)
    after, px = magenta_ratio()
    return hwnd, before, after, x, y


def layered(hinst, layers) -> tuple[int, tuple, tuple]:
    """顶层分层窗口 + UpdateLayeredWindow（不走 WM_PAINT）。"""
    hwnd = u.CreateWindowExW(0x00080000, "SeaPetCarrierProbe", "layered",
                             WS_VISIBLE | 0x80000000, 0, 0, 1920, 1080,
                             None, None, hinst, None)
    if not hwnd:
        print(f"  layered CreateWindowEx 失败 err={ctypes.get_last_error()}")
        return 0, (-1, -1, -1), (-1, -1, -1)

    # 32bpp DIB：洋红，alpha 255（预乘）
    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = 1920
    bi.biHeight = -1080          # 负值 = 自上而下
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0         # BI_RGB
    bits = ctypes.c_void_p()
    screen_dc = u.GetDC(None)
    mem_dc = g.CreateCompatibleDC(screen_dc)
    bmp = g.CreateDIBSection(screen_dc, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    if not bmp or not bits:
        print(f"  CreateDIBSection 失败 bmp={bmp} bits={bits} err={ctypes.get_last_error()}")
        return 0, (-1.0, (0, 0, 0)), (-1.0, (0, 0, 0))
    g.SelectObject(mem_dc, bmp)
    # BGRA 预乘：B=255 G=0 R=255 A=255 —— 必须是逐字节 255,0,255,255，
    # 之前用 0xFFFFFFFF 填出来的是白色，整个实验白跑。
    pixel = b"\xff\x00\xff\xff"
    ctypes.memmove(bits, pixel * (1920 * 1080), 1920 * 1080 * 4)

    u.SetWindowPos(hwnd, layers.defview, 0, 0, 1920, 1080,
                   SWP_NOACTIVATE | SWP_SHOWWINDOW)
    # 挂到 Progman，位置取父客户区
    u.SetParent(hwnd, layers.progman)
    x, y = screen_to_client(layers.progman, 0, 0)
    u.SetWindowPos(hwnd, layers.defview, x, y, 1920, 1080,
                   SWP_NOACTIVATE | SWP_SHOWWINDOW)

    blend = BLENDFUNCTION(0, 0, 255, 1)
    size = SIZE(1920, 1080)
    src = POINT(0, 0)
    ok = u.UpdateLayeredWindow(hwnd, screen_dc, None, ctypes.byref(size),
                               mem_dc, ctypes.byref(src), 0, ctypes.byref(blend), 2)
    print(f"  UpdateLayeredWindow ok={int(bool(ok))} err={ctypes.get_last_error()}")
    pump(1.0)
    ratio, _px = magenta_ratio("C")
    return hwnd, (-1.0, (0, 0, 0)), (ratio, _px)


def main() -> int:
    set_dpi_awareness()
    targets = covering_windows(280, 200)
    print(f"临时最小化 {len(targets)} 个遮挡窗口")
    for h, _z in targets:
        u.ShowWindow(h, SW_MINIMIZE)
    time.sleep(1.2)

    layers = find_desktop_layers()
    print(f"宿主 {layers.describe()}")
    hinst = k.GetModuleHandleW(None)
    register(hinst)

    print("\nA  Progman 子窗口 + WM_PAINT")
    hwnd, before, after, _x, _y = gdi_child(hinst, layers.progman, "A")
    print(f"  hwnd=0x{hwnd:X} 洋红占比 前={before:.4f} 后={after:.4f} -> "
          f"{'画出来' if after > 0.05 else '没画出来'}")
    if hwnd:
        u.DestroyWindow(hwnd)
    pump(0.3)

    print("\nB  WorkerW 子窗口 + WM_PAINT")
    if layers.wallpaper:
        hwnd, before, after, _x, _y = gdi_child(hinst, layers.wallpaper, "B")
        print(f"  hwnd=0x{hwnd:X} 洋红占比 前={before:.4f} 后={after:.4f} -> "
              f"{'画出来' if after > 0.05 else '没画出来'}")
        if hwnd:
            u.DestroyWindow(hwnd)
    else:
        print("  没有 WorkerW，跳过")
    pump(0.3)

    print("\nC  分层窗口 + UpdateLayeredWindow（挂 Progman）")
    hwnd, _b, after = layered(hinst, layers)
    ratio = after[0]
    print(f"  hwnd=0x{hwnd:X} 洋红占比={ratio:.4f} -> {'画出来' if ratio > 0.05 else '没画出来'}")
    if hwnd:
        u.DestroyWindow(hwnd)

    for h, zoomed in targets:
        u.ShowWindow(h, SW_MAXIMIZE if zoomed else SW_RESTORE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
