# -*- coding: utf-8 -*-
"""抓桌面：先把挡住桌面的大窗口临时最小化，抓完再放回去。

`PrintWindow(Progman)` 只截得到壁纸层，截不到 SysListView32 的图标，
更截不到挂在 Progman 下的壁纸窗口 —— 所以验证层级效果只能真实抓屏，
并且必须先让开挡路的窗口。不要用 Win+D：它会把壁纸宿主的窗口一起改动。

    .venv\\Scripts\\python.exe tools\\shot_desktop.py preview/x.png
    .venv\\Scripts\\python.exe tools\\shot_desktop.py preview/x.png --rect 0,0,1920,1080
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import ImageGrab  # noqa: E402

from petbot.desktop.win32defs import RECT, WNDENUMPROC, set_dpi_awareness, user32  # noqa: E402

u = ctypes.WinDLL("user32", use_last_error=True)
u.GetClassNameW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
u.GetClassNameW.restype = ctypes.c_int
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
u.IsWindowVisible.argtypes = [wintypes.HWND]
u.IsWindowVisible.restype = wintypes.BOOL
u.IsZoomed.argtypes = [wintypes.HWND]
u.IsZoomed.restype = wintypes.BOOL
u.IsIconic.argtypes = [wintypes.HWND]
u.IsIconic.restype = wintypes.BOOL
u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]

SW_MINIMIZE = 6
SW_RESTORE = 9
SW_MAXIMIZE = 3

# 这些类是要让开的“正常应用窗口”，不含桌面/任务栏/壁纸宿主
SKIP = ("Shell_TrayWnd", "Progman", "WorkerW", "SHELLDLL_DefView", "SysListView32",
        "Windows.UI.Core.CoreWindow", "Shell_SecondaryTrayWnd")


def class_of(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(hwnd, buf, 256)
    return buf.value


def covering_windows(min_w: int, min_h: int) -> list[tuple[int, bool]]:
    """返回要临时最小化的窗口 [(hwnd, 原本是否最大化)]。"""
    out: list[tuple[int, bool]] = []

    @WNDENUMPROC
    def cb(hwnd, _lparam):
        if not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
            return True
        name = class_of(hwnd)
        if name in SKIP or name.startswith("Windows.UI"):
            return True
        rc = RECT()
        u.GetWindowRect(hwnd, ctypes.byref(rc))
        if (rc.right - rc.left) >= min_w and (rc.bottom - rc.top) >= min_h:
            out.append((hwnd, bool(u.IsZoomed(hwnd))))
        return True

    user32.EnumWindows(cb, 0)
    return out


def grab(path: Path, rect: tuple[int, int, int, int], settle: float = 1.2) -> None:
    targets = covering_windows(280, 200)
    print(f"临时最小化 {len(targets)} 个窗口")
    for hwnd, _z in targets:
        u.ShowWindow(hwnd, SW_MINIMIZE)
    time.sleep(settle)
    im = ImageGrab.grab(bbox=rect, all_screens=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    for hwnd, zoomed in targets:
        u.ShowWindow(hwnd, SW_MAXIMIZE if zoomed else SW_RESTORE)
    print(f"已保存 {path}  {im.size}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("output", nargs="?", default="preview/desktop-shot.png")
    ap.add_argument("--rect", default="0,0,1920,1080")
    ap.add_argument("--keep", action="store_true", help="不最小化任何窗口")
    args = ap.parse_args()
    set_dpi_awareness()
    rect = tuple(int(v) for v in args.rect.split(","))
    if args.keep:
        im = ImageGrab.grab(bbox=rect, all_screens=True)
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        im.save(out)
        print(f"已保存 {out}  {im.size}")
    else:
        grab(Path(args.output), rect)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
