# -*- coding: utf-8 -*-
"""补测「真·分层子窗口」：创建时就带 parent + WS_CHILD + WS_EX_LAYERED。

之前所有 WS_CHILD 的用例都踩了同一个坑 —— `CreateWindowExW` 传 parent=None
会直接返回 0（错误 1406 ERROR_CANNOT_MAKE），相当于这一格从来没测过。
而 Deskland 用的正是「Progman 的分层子窗口」，Wallpaper Engine 的二进制里
也只有 SetParent / SetLayeredWindowAttributes / UpdateLayeredWindow。

本脚本把这一格补齐，两种绘制方式各试一次：

  paint  WM_PAINT 走 GDI 填色（= QWidget/QPainter 的情形）
  ulw    UpdateLayeredWindow 上传 32bpp 位图

    .venv\\Scripts\\python.exe tools\\probe_layered_child.py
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


def decl(lib, name, args, restype):
    fn = getattr(lib, name)
    fn.argtypes = args
    fn.restype = restype
    return fn


decl(u, "RegisterClassW", [ctypes.POINTER(WNDCLASSW)], wintypes.ATOM)
decl(u, "CreateWindowExW", [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                            wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                            ctypes.c_int, ctypes.c_int, wintypes.HWND,
                            wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID],
     wintypes.HWND)
decl(u, "SetWindowPos", [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, ctypes.c_int, wintypes.UINT], wintypes.BOOL)
decl(u, "BeginPaint", [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)], wintypes.HDC)
decl(u, "EndPaint", [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)], wintypes.BOOL)
decl(u, "GetClientRect", [wintypes.HWND, ctypes.POINTER(RECT)], wintypes.BOOL)
decl(u, "FillRect", [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH], ctypes.c_int)
decl(u, "GetDC", [wintypes.HWND], wintypes.HDC)
decl(u, "ReleaseDC", [wintypes.HWND, wintypes.HDC], ctypes.c_int)
decl(u, "DestroyWindow", [wintypes.HWND], wintypes.BOOL)
decl(u, "SetLayeredWindowAttributes", [wintypes.HWND, wintypes.COLORREF,
                                       ctypes.c_ubyte, wintypes.DWORD], wintypes.BOOL)
decl(u, "UpdateLayeredWindow", [wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT),
                                ctypes.POINTER(SIZE), wintypes.HDC, ctypes.POINTER(POINT),
                                wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION),
                                wintypes.DWORD], wintypes.BOOL)
decl(u, "InvalidateRect", [wintypes.HWND, ctypes.POINTER(RECT), wintypes.BOOL], wintypes.BOOL)
decl(u, "UpdateWindow", [wintypes.HWND], wintypes.BOOL)
decl(u, "DefWindowProcW", [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM],
     ctypes.c_ssize_t)
decl(u, "PeekMessageW", [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                         wintypes.UINT, wintypes.UINT, wintypes.UINT], wintypes.BOOL)
decl(u, "TranslateMessage", [ctypes.POINTER(wintypes.MSG)], wintypes.BOOL)
decl(u, "DispatchMessageW", [ctypes.POINTER(wintypes.MSG)], ctypes.c_ssize_t)
decl(g, "CreateSolidBrush", [wintypes.COLORREF], wintypes.HBRUSH)
decl(g, "DeleteObject", [wintypes.HGDIOBJ], wintypes.BOOL)
decl(g, "CreateCompatibleDC", [wintypes.HDC], wintypes.HDC)
decl(g, "DeleteDC", [wintypes.HDC], wintypes.BOOL)
decl(g, "CreateDIBSection", [wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
                             ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD],
     wintypes.HBITMAP)
decl(g, "SelectObject", [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ)

WM_PAINT, WM_NCHITTEST, WM_ERASEBKGND = 0x000F, 0x0084, 0x0014
HTTRANSPARENT = -1
LWA_ALPHA = 0x02
WS_EX_LAYERED = 0x00080000
W, H = 1920, 1080


def make_proc():
    def proc(hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            hdc = u.BeginPaint(hwnd, ctypes.byref(ps))
            rc = RECT()
            u.GetClientRect(hwnd, ctypes.byref(rc))
            br = g.CreateSolidBrush(0x00FF00FF)
            u.FillRect(hdc, ctypes.byref(rc), br)
            g.DeleteObject(br)
            u.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT
        if msg == WM_ERASEBKGND:
            return 1
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)

    return WNDPROC(proc)


def pump(seconds: float) -> None:
    msg = wintypes.MSG()
    end = time.time() + seconds
    while time.time() < end:
        while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.005)


def magenta_ratio() -> float:
    im = ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).convert("RGB")
    d = im.resize((320, 180), 1).tobytes()
    hit = 0
    for i in range(0, len(d), 3):
        if d[i] > 180 and d[i + 1] < 90 and d[i + 2] > 180:
            hit += 1
    return hit / (320 * 180)


def layered_surface(screen_dc):
    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = W
    bi.biHeight = -H
    bi.biPlanes = 1
    bi.biBitCount = 32
    bits = ctypes.c_void_p()
    bmp = g.CreateDIBSection(screen_dc, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    if not bmp or not bits:
        raise RuntimeError("CreateDIBSection 失败")
    ctypes.memmove(bits, b"\xff\x00\xff\xff" * (W * H), W * H * 4)
    mem = g.CreateCompatibleDC(screen_dc)
    g.SelectObject(mem, bmp)
    return mem, bmp


def run(label, parent, insert_after, mode, parent_name):
    hinst = k.GetModuleHandleW(None)
    x, y = screen_to_client(parent, 0, 0)

    # 关键在于：**创建时就带 parent + WS_CHILD + WS_EX_LAYERED**
    hwnd = u.CreateWindowExW(
        WS_EX_LAYERED, "SeaPetLayeredChild", label,
        WS_CHILD | WS_VISIBLE, x, y, W, H, parent, None, hinst, None,
    )
    if not hwnd:
        return f"{label:26s} 建窗失败 err={ctypes.get_last_error()}"

    u.SetWindowPos(hwnd, insert_after, x, y, W, H, SWP_NOACTIVATE | SWP_SHOWWINDOW)

    if mode == "paint":
        u.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
        u.InvalidateRect(hwnd, None, True)
        u.UpdateWindow(hwnd)
    else:
        screen_dc = u.GetDC(None)
        mem, bmp = layered_surface(screen_dc)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        size = SIZE(W, H)
        src = POINT(0, 0)
        for _ in range(30):                     # 连发多帧，排除首帧被丢
            u.UpdateLayeredWindow(hwnd, screen_dc, None, ctypes.byref(size),
                                  mem, ctypes.byref(src), 0, ctypes.byref(blend), 2)
            pump(0.016)
        g.DeleteObject(bmp)
        g.DeleteDC(mem)
        u.ReleaseDC(None, screen_dc)

    pump(0.6)
    ratio = magenta_ratio()
    u.DestroyWindow(hwnd)
    pump(0.2)
    return (f"{label:26s} 父={parent_name:8s} 画法={mode:5s} 洋红={ratio:.4f} "
            f"{'★ 上屏' if ratio > 0.05 else '没上屏'}")


def main() -> int:
    set_dpi_awareness()
    targets = covering_windows(280, 200)
    for h, _z in targets:
        u.ShowWindow(h, SW_MINIMIZE)
    print(f"临时最小化 {len(targets)} 个遮挡窗口")
    time.sleep(1.2)

    layers = find_desktop_layers()
    print(f"宿主 {layers.describe()}\n")

    globals()["_keep"] = make_proc()
    cls = WNDCLASSW()
    cls.lpfnWndProc = globals()["_keep"]
    cls.hInstance = k.GetModuleHandleW(None)
    cls.lpszClassName = "SeaPetLayeredChild"
    print(f"RegisterClass atom={u.RegisterClassW(ctypes.byref(cls))}\n")

    for parent, pname, after in ((layers.progman, "Progman", layers.defview),
                                 (layers.wallpaper, "WorkerW", 0),
                                 (layers.defview, "DefView", layers.listview)):
        if not parent:
            continue
        for mode in ("paint", "ulw"):
            label = f"{pname}-{mode}"
            try:
                print(run(label, parent, after, mode, pname))
            except Exception as exc:
                print(f"{label:26s} 异常 {type(exc).__name__}: {exc}")

    for h, zoomed in targets:
        u.ShowWindow(h, SW_MAXIMIZE if zoomed else SW_RESTORE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
