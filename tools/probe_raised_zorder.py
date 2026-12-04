# -*- coding: utf-8 -*-
"""阶段一/二取证：调整「壁纸层窗口」在 Progman 内的 Z 序，并取样屏幕像素判断可见性。

    .venv\\Scripts\\python.exe tools\\probe_raised_zorder.py                 # 只报告
    .venv\\Scripts\\python.exe tools\\probe_raised_zorder.py --below defview # 插到 DefView 正下方
    .venv\\Scripts\\python.exe tools\\probe_raised_zorder.py --below workerw
    .venv\\Scripts\\python.exe tools\\probe_raised_zorder.py --probe        # 报告 + 取样 + 存 PNG

取样点避开图标与任务栏；同时把整屏截图存到 .screenshots/zorder-<动作>-<时间>.png。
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

from petbot.desktop.win32defs import RECT, set_dpi_awareness, user32  # noqa: E402
from petbot.desktop.window_host import class_name, window_rect  # noqa: E402

GWL_EXSTYLE = -20
GW_CHILD, GW_HWNDNEXT = 5, 2
SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW = 0x0010, 0x0002, 0x0001, 0x0040

LAYER_CLASS = "SeaPetWallpaperLayer"

# 双屏取样点（屏幕坐标）：远离图标列、避开任务栏 y>=1032
SAMPLES = [
    (760, 300), (1100, 620), (1500, 880),
    (-1500, 300), (-1100, 620), (-700, 200),
]


def children(hwnd: int) -> list[int]:
    out, child = [], user32.GetWindow(hwnd, GW_CHILD)
    while child:
        out.append(child)
        child = user32.GetWindow(child, GW_HWNDNEXT)
    return out


def find_layer(progman: int) -> int:
    for h in children(progman):
        if class_name(h) == LAYER_CLASS:
            return h
    return 0


def report(progman: int, layer: int) -> list[str]:
    lines = []
    kids = children(progman)
    lines.append("Progman 子窗口（上 → 下）：")
    for i, h in enumerate(kids):
        tag = ""
        if class_name(h) == "SHELLDLL_DefView":
            tag = "  ← 图标层"
        elif class_name(h) == "WorkerW":
            tag = "  ← 系统壁纸层"
        elif h == layer:
            tag = "  ← 我们的壁纸层"
        lines.append(f"  z{i} 0x{h:X} {class_name(h):<24s} rect={window_rect(h)}{tag}")
    idx = {h: i for i, h in enumerate(kids)}
    dv = next((h for h in kids if class_name(h) == "SHELLDLL_DefView"), 0)
    ww = next((h for h in kids if class_name(h) == "WorkerW"), 0)
    lines.append(
        f"关系：DefView z={idx.get(dv, -1)}  WorkerW z={idx.get(ww, -1) if ww else '不存在'}  "
        f"我们的层 z={idx.get(layer, -1) if layer else '不存在'}"
    )
    if layer and ww:
        if idx.get(layer, 99) < idx.get(ww, 99):
            lines.append("  >>> 我们在 WorkerW 之上（能盖住系统壁纸）")
        else:
            lines.append("  >>> 我们在 WorkerW 之下（会被系统壁纸盖死）")
    return lines


def sample(tag: str) -> list[str]:
    from PIL import ImageGrab

    stamp = datetime.now().strftime("%H%M%S")
    shot_dir = ROOT / ".screenshots"
    shot_dir.mkdir(exist_ok=True)
    img = ImageGrab.grab(all_screens=True)
    # all_screens=True 时原点是虚拟桌面左上角，需要平移
    vx = user32.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
    vy = user32.GetSystemMetrics(77)
    path = shot_dir / f"zorder-{tag}-{stamp}.png"
    img.save(path)

    lines = [f"取样（{tag}）→ {path.name}"]
    for sx, sy in SAMPLES:
        px = int(sx - vx)
        py = int(sy - vy)
        if 0 <= px < img.width and 0 <= py < img.height:
            rgb = img.getpixel((px, py))[:3]
            lines.append(f"  ({sx},{sy}) = {rgb}")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--below", choices=["defview", "workerw", "top", "none"], default="none")
    ap.add_argument("--probe", action="store_true", help="取样屏幕像素并保存截图")
    ap.add_argument("--hwnd", default="", help="指定层窗口句柄（十六进制），默认按类名找")
    args = ap.parse_args()

    set_dpi_awareness()
    progman = user32.FindWindowW("Progman", None)
    layer = int(args.hwnd, 16) if args.hwnd else find_layer(progman)
    out: list[str] = []

    def emit(msg: str = "") -> None:
        print(msg)
        out.append(msg)

    emit(f"Progman=0x{progman:X}  我们的层=0x{layer:X}")
    for line in report(progman, layer):
        emit(line)
    if args.probe:
        for line in sample(f"before-{args.below}"):
            emit(line)

    if args.below != "none" and layer:
        kids = children(progman)
        dv = next((h for h in kids if class_name(h) == "SHELLDLL_DefView"), 0)
        ww = next((h for h in kids if class_name(h) == "WorkerW"), 0)
        after = {"defview": dv, "workerw": ww, "top": 0}[args.below]
        ok = user32.SetWindowPos(layer, after, 0, 0, 0, 0,
                                 SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        emit(f"\nSetWindowPos(0x{layer:X}, insertAfter=0x{after:X}[{class_name(after) if after else 'TOP'}]) → {ok}")
        time.sleep(0.5)
        for line in report(progman, layer):
            emit(line)
        if args.probe:
            for line in sample(f"after-{args.below}"):
                emit(line)

    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    log = log_dir / f"zorder-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
    log.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"\n[已写入 {log}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
