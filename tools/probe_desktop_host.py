# -*- coding: utf-8 -*-
"""阶段 A 审计探针：打印桌面窗口树、Z 序、壁纸宿主、屏幕几何。

    .venv\\Scripts\\python.exe tools\\probe_desktop_host.py
    .venv\\Scripts\\python.exe tools\\probe_desktop_host.py --watch 30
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

from petbot.desktop.win32defs import RECT, WNDENUMPROC, set_dpi_awareness, user32  # noqa: E402

u = ctypes.WinDLL("user32", use_last_error=True)
u.GetClassNameW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
u.GetClassNameW.restype = ctypes.c_int
u.GetWindowTextW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
u.GetWindowTextW.restype = ctypes.c_int
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
u.GetWindowRect.restype = wintypes.BOOL
u.GetParent.argtypes = [wintypes.HWND]
u.GetParent.restype = wintypes.HWND
u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
u.IsWindowVisible.argtypes = [wintypes.HWND]
u.IsWindowVisible.restype = wintypes.BOOL
u.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, ctypes.c_ssize_t]
u.EnumChildWindows.restype = wintypes.BOOL
u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
u.GetWindow.restype = wintypes.HWND


def cls(h) -> str:
    b = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(h, b, 256)
    return b.value


def title(h) -> str:
    b = ctypes.create_unicode_buffer(256)
    u.GetWindowTextW(h, b, 256)
    return b.value


def pid_of(h) -> int:
    p = wintypes.DWORD()
    u.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def proc_names() -> dict[int, str]:
    out = subprocess.run(
        ["tasklist", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, encoding="gbk", errors="replace",
    ).stdout
    names: dict[int, str] = {}
    for line in out.splitlines():
        parts = [x.strip('"') for x in line.split('","')]
        if len(parts) >= 2 and parts[1].isdigit():
            names[int(parts[1])] = parts[0]
    return names


def rect_of(h) -> tuple[int, int, int, int]:
    r = RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def children(h) -> list[int]:
    kids: list[int] = []

    @WNDENUMPROC
    def cb(c, _l):
        kids.append(c)
        return True

    u.EnumChildWindows(h, cb, 0)
    return kids


def dump(h, names, depth: int = 0, max_depth: int = 3) -> None:
    st = u.GetWindowLongPtrW(h, -16)
    ex = u.GetWindowLongPtrW(h, -20)
    r = rect_of(h)
    t = title(h)
    print(
        "  " * depth
        + f"{cls(h)!r:26s} hwnd=0x{h:X} pid={pid_of(h)}({names.get(pid_of(h), '?')}) "
        f"vis={int(bool(u.IsWindowVisible(h)))} rect={r} "
        f"style=0x{st & 0xFFFFFFFF:08X} ex=0x{ex & 0xFFFFFFFF:08X}"
        + (f" title={t!r}" if t else "")
    )
    if depth >= max_depth:
        return
    for c in children(h):
        dump(c, names, depth + 1, max_depth)


def z_order_of(h) -> int | None:
    """h 在它兄弟里的 Z 序位置（0 = 最上）。"""
    parent = u.GetParent(h)
    sib = u.GetWindow(parent, 5) if parent else u.GetWindow(h, 5)  # GW_CHILD / GW_HWNDFIRST
    if parent:
        sib = u.GetWindow(parent, 5)
    i = 0
    while sib:
        if sib == h:
            return i
        sib = u.GetWindow(sib, 2)  # GW_HWNDNEXT
        i += 1
        if i > 200:
            break
    return None


def report() -> None:
    print(f"=== {time.strftime('%H:%M:%S')} ===")
    names = proc_names()
    progman = user32.FindWindowW("Progman", None)
    print(f"Progman = 0x{progman:X}")
    dump(progman, names, 0, 3)

    print("\n--- 顶层里的桌面/壁纸宿主 ---")
    rows = []

    @WNDENUMPROC
    def top(h, _l):
        c = cls(h)
        if c in ("WorkerW", "Progman") or any(k in c for k in ("Wallpaper", "Heybox", "Lively")):
            rows.append(h)
        return True

    user32.EnumWindows(top, 0)
    for h in rows:
        r = rect_of(h)
        print(f"  {cls(h)!r:30s} hwnd=0x{h:X} pid={pid_of(h)}({names.get(pid_of(h),'?')}) "
              f"vis={int(bool(u.IsWindowVisible(h)))} rect={r} parent=0x{(u.GetParent(h) or 0):X}")

    print("\n--- 壁纸相关进程 ---")
    hits = [(k, v) for k, v in names.items()
            if any(s in v.lower() for s in ("heybox", "wallpaper", "lively", "deskland"))]
    print("  " + ("\n  ".join(f"pid={k} {v}" for k, v in hits) if hits else "（无）"))

    print("\n--- 屏幕 ---")
    print(f"  primary={u.GetSystemMetrics(0)}x{u.GetSystemMetrics(1)}  "
          f"virtual={u.GetSystemMetrics(78)}x{u.GetSystemMetrics(79)}  "
          f"virtual_origin=({u.GetSystemMetrics(76)},{u.GetSystemMetrics(77)})")


def watch(seconds: int) -> None:
    end = time.time() + seconds
    last = None
    while time.time() < end:
        progman = user32.FindWindowW("Progman", None)
        st = (
            progman,
            tuple(children(progman)),
            tuple(u.GetWindowLongPtrW(h, -8) for h in children(progman)),
        )
        if st != last:
            print(f"[{time.strftime('%H:%M:%S')}] 结构变化")
            report()
            last = st
        time.sleep(0.5)
    print("watch 结束")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", type=int, default=0, help="持续监视多少秒")
    args = ap.parse_args()
    set_dpi_awareness()
    if args.watch:
        watch(args.watch)
    else:
        report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
