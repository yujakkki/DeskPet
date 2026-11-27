# -*- coding: utf-8 -*-
"""扒“能工作的壁纸程序”到底怎么挂进桌面。

Wallpaper Engine / 小黑盒这类程序在本机能正常把画面画到图标下面，而我们的
GDI 窗口不行 —— 差别一定在窗口的创建方式上。本脚本把桌面树里所有非 Explorer
的窗口连同样式一起打出来，重点看三个标志：

  WS_EX_LAYERED            0x00080000   走 DWM 分层合成
  WS_EX_NOREDIRECTIONBITMAP 0x00200000  自己带 DComp/DXGI 表面，不要 GDI 后备位图
  WS_EX_TRANSPARENT        0x00000020   不吃鼠标

    .venv\\Scripts\\python.exe tools\\probe_wallpaper_app.py
    .venv\\Scripts\\python.exe tools\\probe_wallpaper_app.py --watch 8
"""
from __future__ import annotations

import argparse
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from petbot.desktop.win32defs import (  # noqa: E402
    GWL_EXSTYLE, GWL_STYLE, RECT, WNDENUMPROC, kernel32, set_dpi_awareness, user32,
)
from petbot.desktop.window_host import (  # noqa: E402
    children_in_z_order, class_name, window_rect,
)

u = ctypes.WinDLL("user32", use_last_error=True)
u.GetWindowTextW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
u.GetWindowTextW.restype = ctypes.c_int
u.GetParent.argtypes = [wintypes.HWND]
u.GetParent.restype = wintypes.HWND
u.IsWindowVisible.argtypes = [wintypes.HWND]
u.IsWindowVisible.restype = wintypes.BOOL

FLAGS = {
    "LAYERED": 0x00080000,
    "NOREDIR": 0x00200000,
    "TRANSPARENT": 0x00000020,
    "NOACTIVATE": 0x08000000,
    "TOOLWIN": 0x00000080,
    "CHILD": 0x40000000,
    "POPUP": 0x80000000,
    "CLIPCHILDREN": 0x02000000,
    "COMPOSITED": 0x02000000,
}


def proc_names() -> dict[int, str]:
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, encoding="gbk",
                         errors="replace").stdout
    names = {}
    for line in out.splitlines():
        parts = [x.strip('"') for x in line.split('","')]
        if len(parts) >= 2 and parts[1].isdigit():
            names[int(parts[1])] = parts[0]
    return names


def pid_of(h) -> int:
    p = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def title_of(h) -> str:
    b = ctypes.create_unicode_buffer(256)
    u.GetWindowTextW(h, b, 256)
    return b.value


def flag_text(style: int, ex: int) -> str:
    bits = []
    if style & 0x40000000:
        bits.append("WS_CHILD")
    if style & 0x80000000:
        bits.append("WS_POPUP")
    if style & 0x10000000:
        bits.append("WS_VISIBLE")
    if style & 0x02000000:
        bits.append("WS_CLIPCHILDREN")
    for name, bit in FLAGS.items():
        if name in ("CHILD", "POPUP", "CLIPCHILDREN", "COMPOSITED"):
            continue
        if ex & bit:
            bits.append(name)
    return "|".join(bits)


def dump(h, names, depth=0, max_depth=2, indent=""):
    style = int(user32.GetWindowLongPtrW(h, GWL_STYLE))
    ex = int(user32.GetWindowLongPtrW(h, GWL_EXSTYLE))
    pid = pid_of(h)
    print(f"{indent}{class_name(h)!r:34s} hwnd=0x{h:X} pid={pid}({names.get(pid, '?')}) "
          f"vis={int(bool(u.IsWindowVisible(h)))} rect={window_rect(h)}"
          + (f" title={title_of(h)!r}" if title_of(h) else ""))
    print(f"{indent}    style=0x{style & 0xFFFFFFFF:08X} ex=0x{ex & 0xFFFFFFFF:08X}  [{flag_text(style, ex)}]")
    if depth >= max_depth:
        return
    for c in children_in_z_order(h):
        dump(c, names, depth + 1, max_depth, indent + "    ")


def report() -> None:
    names = proc_names()
    progman = user32.FindWindowW("Progman", None)
    print(f"=== {time.strftime('%H:%M:%S')} Progman=0x{progman:X} ===")
    print("Progman 子窗口（0 = 最上）：")
    for i, h in enumerate(children_in_z_order(progman)):
        print(f"  [{i}] ", end="")
        dump(h, names, 0, 1, indent="")
        print()

    print("顶层 WorkerW / 壁纸宿主：")
    rows = []

    @WNDENUMPROC
    def top(h, _l):
        c = class_name(h)
        if c in ("WorkerW", "Progman") or any(k in c for k in ("Wallpaper", "Surface", "Stream")):
            rows.append(h)
        return True

    user32.EnumWindows(top, 0)
    for h in rows:
        pid = pid_of(h)
        if pid == pid_of(progman) and class_name(h) == "WorkerW" and not u.IsWindowVisible(h):
            continue
        print("  ", end="")
        dump(h, names, 0, 2, indent="")
        print()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", type=int, default=0, help="持续多少秒，检测到新窗口就打印")
    args = ap.parse_args()
    set_dpi_awareness()
    if not args.watch:
        report()
        return 0

    end = time.time() + args.watch
    seen: set[int] = set()
    print(f"监视 {args.watch} 秒，等壁纸程序起窗口…")
    while time.time() < end:
        progman = user32.FindWindowW("Progman", None)
        names = proc_names()
        for h in children_in_z_order(progman):
            if h not in seen:
                seen.add(h)
                print(f"\n[{time.strftime('%H:%M:%S')}] 新窗口出现在 Progman 下：")
                dump(h, names, 0, 2, indent="")
        for h in children_in_z_order(user32.FindWindowW("WorkerW", None)):
            if h not in seen:
                seen.add(h)
                print(f"\n[{time.strftime('%H:%M:%S')}] 新窗口出现在 WorkerW 下：")
                dump(h, names, 0, 2, indent="")
        time.sleep(0.4)
    print("监视结束")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
