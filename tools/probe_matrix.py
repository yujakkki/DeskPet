# -*- coding: utf-8 -*-
"""把 UpdateLayeredWindow 的各种参数组合一次性试完，找出能上屏的那一种。

背景：Wallpaper Engine 的二进制里只有 SetParent + SetLayeredWindowAttributes +
UpdateLayeredWindow，没有任何 DComposition 调用，但它在 24H2 上能正常显示。
说明这条路是通的，之前单发一次 ULW 失败只是参数或时序不对。

矩阵：
  父窗口   Progman / WorkerW
  样式     WS_POPUP（保持弹窗样式，只 SetParent）/ WS_CHILD（改成子窗口）
  目标 DC  传屏幕 DC / 传 NULL
  时序     只调一次 / 连调 60 次（模拟逐帧）

    .venv\\Scripts\\python.exe tools\\probe_matrix.py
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
    find_desktop_layers, screen_to_client,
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
decl(u, "SetParent", [wintypes.HWND, wintypes.HWND], wintypes.HWND)
decl(u, "GetParent", [wintypes.HWND], wintypes.HWND)
decl(u, "GetWindowLongPtrW", [wintypes.HWND, ctypes.c_int], ctypes.c_ssize_t)
decl(u, "SetWindowLongPtrW", [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t], ctypes.c_ssize_t)
decl(u, "IsWindowVisible", [wintypes.HWND], wintypes.BOOL)
decl(u, "ShowWindow", [wintypes.HWND, ctypes.c_int], wintypes.BOOL)
decl(u, "DestroyWindow", [wintypes.HWND], wintypes.BOOL)
decl(u, "GetDC", [wintypes.HWND], wintypes.HDC)
decl(u, "ReleaseDC", [wintypes.HWND, wintypes.HDC], ctypes.c_int)
decl(u, "UpdateLayeredWindow", [wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT),
                                ctypes.POINTER(SIZE), wintypes.HDC, ctypes.POINTER(POINT),
                                wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION),
                                wintypes.DWORD], wintypes.BOOL)
decl(u, "SetLayeredWindowAttributes", [wintypes.HWND, wintypes.COLORREF,
                                       ctypes.c_ubyte, wintypes.DWORD], wintypes.BOOL)
decl(u, "DefWindowProcW", [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM],
     ctypes.c_ssize_t)
decl(g, "CreateSolidBrush", [wintypes.COLORREF], wintypes.HBRUSH)
decl(g, "DeleteObject", [wintypes.HGDIOBJ], wintypes.BOOL)
decl(g, "CreateCompatibleDC", [wintypes.HDC], wintypes.HDC)
decl(g, "DeleteDC", [wintypes.HDC], wintypes.BOOL)
decl(g, "CreateDIBSection", [wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
                             ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD],
     wintypes.HBITMAP)
decl(g, "SelectObject", [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ)

WM_PAINT, WM_NCHITTEST = 0x000F, 0x0084
WM_ERASEBKGND = 0x0014
HTTRANSPARENT = -1
LWA_ALPHA = 0x02
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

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


decl(u, "BeginPaint", [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)], wintypes.HDC)
decl(u, "EndPaint", [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)], wintypes.BOOL)
decl(u, "GetClientRect", [wintypes.HWND, ctypes.POINTER(RECT)], wintypes.BOOL)
decl(u, "FillRect", [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH], ctypes.c_int)
decl(u, "PeekMessageW", [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                         wintypes.UINT, wintypes.UINT, wintypes.UINT], wintypes.BOOL)
decl(u, "TranslateMessage", [ctypes.POINTER(wintypes.MSG)], wintypes.BOOL)
decl(u, "DispatchMessageW", [ctypes.POINTER(wintypes.MSG)], ctypes.c_ssize_t)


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


def make_surface(screen_dc):
    """洋红 32bpp 预乘 DIB，返回 (mem_dc, bmp, bits)。"""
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
    return mem, bmp, bits


def run_case(label, parent, parent_name, as_child, hdc_null, repeat, insert_after=0):
    hinst = k.GetModuleHandleW(None)
    style = (WS_CHILD if as_child else WS_POPUP) | WS_VISIBLE
    ex = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    hwnd = u.CreateWindowExW(ex, "SeaPetMatrix", label, style, 0, 0, W, H,
                             None, None, hinst, None)
    if not hwnd:
        return f"{label:32s} 建窗失败 err={ctypes.get_last_error()}"

    u.SetParent(hwnd, parent)
    x, y = screen_to_client(parent, 0, 0)
    u.SetWindowPos(hwnd, insert_after, x, y, W, H, SWP_NOACTIVATE | SWP_SHOWWINDOW)
    u.ShowWindow(hwnd, 5)
    pump(0.3)

    screen_dc = u.GetDC(None)
    mem, bmp, bits = make_surface(screen_dc)
    blend = BLENDFUNCTION(0, 0, 255, 1)
    size = SIZE(W, H)
    src = POINT(0, 0)
    dst = POINT(x, y)

    def once():
        return u.UpdateLayeredWindow(
            hwnd, None if hdc_null else screen_dc,
            ctypes.byref(dst) if as_child else None,
            ctypes.byref(size), mem, ctypes.byref(src), 0,
            ctypes.byref(blend), 2,
        )

    ok = once()
    if repeat:
        end = time.time() + 1.0
        while time.time() < end:
            once()
            pump(0.016)

    pump(0.4)
    ratio = magenta_ratio()

    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(None, screen_dc)
    u.DestroyWindow(hwnd)
    pump(0.15)

    return (f"{label:32s} 父={parent_name:8s} child={int(as_child)} hdcNull={int(hdc_null)} "
            f"repeat={int(repeat)} ULW={int(bool(ok))} 洋红={ratio:.4f} "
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
    cls.lpszClassName = "SeaPetMatrix"
    print(f"RegisterClass atom={u.RegisterClassW(ctypes.byref(cls))}\n")

    cases = []
    for parent, pname, after in ((layers.progman, "Progman", layers.defview),
                                 (layers.wallpaper, "WorkerW", 0)):
        if not parent:
            continue
        for as_child in (False, True):
            for hdc_null in (True, False):
                for repeat in (False, True):
                    label = f"{pname}-child{int(as_child)}-hdcnull{int(hdc_null)}-rep{int(repeat)}"
                    try:
                        print(run_case(label, parent, pname, as_child, hdc_null, repeat, after))
                    except Exception as exc:
                        print(f"{label:32s} 异常 {type(exc).__name__}: {exc}")

    for h, zoomed in targets:
        u.ShowWindow(h, SW_MAXIMIZE if zoomed else SW_RESTORE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
