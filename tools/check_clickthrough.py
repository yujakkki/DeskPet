# -*- coding: utf-8 -*-
"""点击穿透机器验证：桌面上任何一点，最顶层窗口都不该是我们。

方案 §2.2 第 2 条要求「图标可单击、双击、框选、拖动，开始菜单和任务栏不受影响」。
人手测试没法自动化，但**命中测试**可以：Windows 派发鼠标事件走的就是
`WindowFromPoint` / `RealChildWindowFromPoint` 这套逻辑——只要最顶层窗口不是我们，
点击就一定落到图标层，我们连 `WM_LBUTTONDOWN` 都收不到。

    .venv\\Scripts\\python.exe tools\\check_clickthrough.py
    .venv\\Scripts\\python.exe tools\\check_clickthrough.py --grid 40
"""
from __future__ import annotations

import argparse
import ctypes
import sys
from collections import Counter
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from petbot.applog import log  # noqa: E402
from petbot.desktop.win32defs import POINT, set_dpi_awareness, user32  # noqa: E402
from petbot.desktop.window_host import (  # noqa: E402
    DesktopHostUnavailable, children_in_z_order, class_name, find_desktop_layers,
    window_rect,
)

OURS = "SeaPetWallpaperLayer"
DESKTOP_OK = {"SysListView32", "SHELLDLL_DefView", "Progman", "WorkerW"}

user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
GA_ROOT = 2


def classify(x: int, y: int) -> tuple[str, int]:
    hwnd = user32.WindowFromPoint(POINT(x, y))
    if not hwnd:
        return "<none>", 0
    name = class_name(hwnd)
    # 点到我们身上是最坏情况；点到我们的子/父也算问题，向上追溯一层根窗口
    root = user32.GetAncestor(hwnd, GA_ROOT)
    if class_name(root) == OURS:
        return f"!!{OURS}", hwnd
    return name, hwnd


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid", type=int, default=24, help="每个方向采样多少点")
    args = ap.parse_args()

    set_dpi_awareness()
    try:
        layers = find_desktop_layers()
    except DesktopHostUnavailable as exc:
        print(f"找不到桌面宿主：{exc}")
        return 1

    prog_rect = window_rect(layers.progman)
    print(f"Progman 矩形 {prog_rect}  DefView=0x{layers.defview:X}  ListView=0x{layers.listview:X}")
    kids = children_in_z_order(layers.progman)
    print("Progman 子窗口（z 从顶到底）：",
          " > ".join(f"{class_name(h)}" for h in kids))

    left, top, right, bottom = prog_rect
    hits: Counter[str] = Counter()
    bad: list[tuple[int, int, str]] = []
    for i in range(args.grid):
        for j in range(args.grid):
            x = left + int((right - left) * (i + 0.5) / args.grid)
            y = top + int((bottom - top) * (j + 0.5) / args.grid)
            name, _ = classify(x, y)
            hits[name] += 1
            if name.startswith("!!"):
                bad.append((x, y, name))

    total = args.grid * args.grid
    print(f"\n{total} 个点的最顶层窗口分布：")
    for name, n in hits.most_common():
        flag = "  ← 我们" if name.startswith("!!") else (
            "" if name in DESKTOP_OK else "  （被其它窗口挡住，与桌面无关）")
        print(f"  {n:4d}  {name}{flag}")

    if bad:
        print(f"\n失败：{len(bad)} 个点命中了壁纸层，例如 {bad[:5]}")
        log("click", f"穿透失败 {len(bad)}/{total} 点命中本层")
        return 2

    desktop_n = sum(n for k, n in hits.items() if k in DESKTOP_OK)
    print(f"\n通过：没有点命中壁纸层；其中 {desktop_n}/{total} 点直接落在桌面（图标/空白），"
          f"其余被其它窗口遮挡。")
    log("click", f"穿透通过 0/{total} 命中本层，桌面点 {desktop_n}/{total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
