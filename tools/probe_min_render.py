# -*- coding: utf-8 -*-
"""最小原生渲染验证：不要 Qt、不要 Pillow、不要现有 WallpaperLayer。

只做一件事：自建一个 **原生分层子窗口**（WS_CHILD | WS_EX_LAYERED）挂到 Progman 下、
插在 SHELLDLL_DefView 正下方，WM_PAINT 里用 GDI 填一块纯色；
然后自动按 Win+D 进桌面、取样屏幕像素、判定这块颜色是否真的上屏。

    .venv\\Scripts\\python.exe tools\\probe_min_render.py
    .venv\\Scripts\\python.exe tools\\probe_min_render.py --color "#FF00FF" --seconds 3
    .venv\\Scripts\\python.exe tools\\probe_min_render.py --no-raise   # 不按 Win+D

判据：屏幕采样点里 ≥60% 落在目标色 ±18 内 → PASS。
退出码 0=PASS / 1=FAIL。窗口树、采样值、截图都写进 logs/minrender-*.txt。
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from petbot.desktop.win32defs import POINT, RECT, set_dpi_awareness, user32  # noqa: E402
from petbot.desktop.window_host import class_name  # noqa: E402

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

GW_CHILD, GW_HWNDNEXT = 5, 2
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_VISIBLE, WS_POPUP = 0x40000000, 0x10000000, 0x80000000
WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00080000, 0x00000080, 0x08000000
SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0002, 0x0001, 0x0010, 0x0040
LWA_ALPHA = 0x02
WM_PAINT, WM_ERASEBKGND, WM_DESTROY = 0x000F, 0x0014, 0x0002
VK_LWIN, VK_D, KEYEVENTF_KEYUP = 0x5B, 0x44, 0x0002
WM_SPAWN_WORKER = 0x052C


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT), ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wt.HDC), ("fErase", wt.BOOL), ("rcPaint", RECT),
        ("fRestore", wt.BOOL), ("fIncUpdate", wt.BOOL), ("rgbReserved", ctypes.c_byte * 32),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t)

user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wt.ATOM
user32.BeginPaint.argtypes = [wt.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.BeginPaint.restype = wt.HDC
user32.EndPaint.argtypes = [wt.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.DestroyWindow.argtypes = [wt.HWND]
gdi32.CreateSolidBrush.argtypes = [wt.COLORREF]
gdi32.CreateSolidBrush.restype = wt.HBRUSH
user32.FillRect.argtypes = [wt.HDC, ctypes.POINTER(RECT), wt.HBRUSH]
user32.FillRect.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteObject.restype = wt.BOOL
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
user32.GetClientRect.restype = wt.BOOL
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]
user32.InvalidateRect.argtypes = [wt.HWND, ctypes.POINTER(RECT), wt.BOOL]
user32.UpdateWindow.argtypes = [wt.HWND]
user32.UpdateWindow.restype = wt.BOOL

PASS, FAIL = "PASS", "FAIL"
STATE = {"color": 0xFF00FF, "hwnd": 0, "paints": 0}


def wnd_proc(hwnd, msg, wparam, lparam):
    if msg == WM_PAINT:
        ps = PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        if hdc:
            rc = RECT()
            user32.GetClientRect(hwnd, ctypes.byref(rc))
            brush = gdi32.CreateSolidBrush(STATE["color"])
            user32.FillRect(hdc, ctypes.byref(rc), brush)
            gdi32.DeleteObject(brush)
            STATE["paints"] += 1
        user32.EndPaint(hwnd, ctypes.byref(ps))
        return 0
    if msg == WM_ERASEBKGND:
        return 1
    if msg == WM_DESTROY:
        return 0
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def children(hwnd):
    out, c = [], user32.GetWindow(hwnd, GW_CHILD)
    while c:
        out.append(c)
        c = user32.GetWindow(c, GW_HWNDNEXT)
    return out


def find_child(progman, cls):
    return next((h for h in children(progman) if class_name(h) == cls), 0)


def toggle_desktop():
    user32.keybd_event(VK_LWIN, 0, 0, 0)
    user32.keybd_event(VK_D, 0, 0, 0)
    user32.keybd_event(VK_D, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)


def ensure_workerw(progman, log):
    """Raised Desktop 的壁纸由 Progman 的 WorkerW 子窗口承载；没有就先让 Explorer 生成。"""
    ww = find_child(progman, "WorkerW")
    if ww:
        log(f"WorkerW 已存在 0x{ww:X}")
        return ww
    res = ctypes.c_ssize_t(0)
    ok = user32.SendMessageTimeoutW(progman, WM_SPAWN_WORKER, 0, 0, 0, 2000, ctypes.byref(res))
    log(f"0x052C(wparam=0,lparam=0) → {ok}")
    for _ in range(20):
        ww = find_child(progman, "WorkerW")
        if ww:
            log(f"WorkerW 出现 0x{ww:X}")
            return ww
        time.sleep(0.1)
    log("WorkerW 仍未出现")
    return 0


def primary_rect():
    """主屏物理矩形 (0,0,w,h)。不 import 别的探针——它们会重声明 user32 原型，
    把这里的 argtypes 覆盖成 wintypes.RECT，导致 byref 类型不匹配。"""
    return (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--color", default="#FF00FF")
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--no-raise", action="store_true", help="不按 Win+D")
    args = ap.parse_args()

    set_dpi_awareness()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    shot_dir = ROOT / ".screenshots" / f"minrender-{stamp}"
    shot_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def log(msg: str = "") -> None:
        print(msg)
        lines.append(msg)

    hexc = args.color.lstrip("#")
    r, g, b = int(hexc[0:2], 16), int(hexc[2:4], 16), int(hexc[4:6], 16)
    STATE["color"] = r | (g << 8) | (b << 16)      # COLORREF = 0x00BBGGRR

    progman = user32.FindWindowW("Progman", None)
    log(f"Progman=0x{progman:X}")
    ww = ensure_workerw(progman, log)
    dv = find_child(progman, "SHELLDLL_DefView")
    log(f"DefView=0x{dv:X}  WorkerW=0x{ww:X}")

    proc = WNDPROC(wnd_proc)
    wc = WNDCLASSW()
    wc.lpfnWndProc = ctypes.cast(proc, ctypes.c_void_p)
    wc.hInstance = kernel32.GetModuleHandleW(None)
    wc.lpszClassName = "SeaPetMinRender"
    atom = user32.RegisterClassW(ctypes.byref(wc))
    log(f"RegisterClass atom={atom} err={ctypes.get_last_error()}")

    left, top, right, bottom = primary_rect()
    w, h = right - left, bottom - top
    pt = POINT(left, top)
    user32.ScreenToClient(progman, ctypes.byref(pt))
    hwnd = user32.CreateWindowExW(
        WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, "SeaPetMinRender", "MinRender",
        WS_CHILD | WS_VISIBLE, pt.x, pt.y, w, h, progman, None,
        kernel32.GetModuleHandleW(None), None,
    )
    if not hwnd:
        log(f"FAIL CreateWindowEx err={ctypes.get_last_error()}")
        return 1
    STATE["hwnd"] = hwnd
    log(f"窗口 0x{hwnd:X} 本地矩形=({pt.x},{pt.y},{pt.x + w},{pt.y + h})")
    user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
    user32.SetWindowPos(hwnd, dv, pt.x, pt.y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
    log(f"SetWindowPos 插到 DefView 下方 → {bool(user32.IsWindowVisible(hwnd))}")
    # 没有消息循环 → `WM_PAINT` 不会被派发，必须 UpdateWindow 直接送一次
    user32.InvalidateRect(hwnd, None, False)
    user32.UpdateWindow(hwnd)
    log(f"UpdateWindow 后 WM_PAINT 次数={STATE['paints']}")

    log("\nProgman 子窗口：")
    for i, c in enumerate(children(progman)):
        log(f"  z{i} 0x{c:X} {class_name(c)}")

    if not args.no_raise:
        log("\nWin+D 进桌面…")
        toggle_desktop()
        time.sleep(1.2)
        user32.InvalidateRect(hwnd, None, False)
        user32.UpdateWindow(hwnd)
        time.sleep(0.3)

    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True)
    shot = shot_dir / "desktop.png"
    img.save(shot)
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    hit = total = 0
    samples = []
    for sy in range(top + 60, bottom - 120, 90):
        for sx in range(left + 60, right - 60, 120):
            px, py = sx - vx, sy - vy
            if 0 <= px < img.width and 0 <= py < img.height:
                rr, gg, bb = img.getpixel((px, py))[:3]
                total += 1
                if abs(rr - r) <= 18 and abs(gg - g) <= 18 and abs(bb - b) <= 18:
                    hit += 1
    ratio = hit / total if total else 0
    samples.append(f"采样 {total} 点，命中目标色 {hit} 点 = {ratio * 100:.1f}%")
    for s in samples:
        log(s)

    verdict = PASS if ratio >= 0.60 else FAIL
    log(f"\n判定：{verdict}   （WM_PAINT 次数={STATE['paints']}）")
    log(f"截图 {shot}")

    if not args.no_raise:
        toggle_desktop()
        time.sleep(0.6)

    user32.DestroyWindow(hwnd)
    log_path = ROOT / "logs" / f"minrender-{stamp}.txt"
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[已写入 {log_path}]")
    return 0 if verdict == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
