# -*- coding: utf-8 -*-
"""阶段二取证：桌面可见性 A/B 测试（Win+D 进桌面 → 抓图 → 调 Z 序 → 再抓 → 比对）。

    .venv\\Scripts\\python.exe tools\\probe_raised_visible.py            # 插到 DefView 下方
    .venv\\Scripts\\python.exe tools\\probe_raised_visible.py --below workerw

输出两张整屏截图 + 像素差异比例 + 主色统计，结果写 logs/visible-*.txt。
结束时再按一次 Win+D 还原窗口。**不需要真实操作桌面，可以无人值守跑。**
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from petbot.desktop.win32defs import set_dpi_awareness, user32  # noqa: E402
from petbot.desktop.window_host import class_name, window_rect  # noqa: E402

GW_CHILD, GW_HWNDNEXT = 5, 2
SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0002, 0x0001, 0x0010, 0x0040
VK_LWIN, VK_D = 0x5B, 0x44
KEYEVENTF_KEYUP = 0x0002

user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]


def children(hwnd: int) -> list[int]:
    out, child = [], user32.GetWindow(hwnd, GW_CHILD)
    while child:
        out.append(child)
        child = user32.GetWindow(child, GW_HWNDNEXT)
    return out


def toggle_desktop() -> None:
    user32.keybd_event(VK_LWIN, 0, 0, 0)
    user32.keybd_event(VK_D, 0, 0, 0)
    user32.keybd_event(VK_D, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)


def grab(tag: str, out_dir: Path):
    from PIL import ImageGrab

    img = ImageGrab.grab(all_screens=True)
    path = out_dir / f"{tag}.png"
    img.save(path)
    return img, path


def top_colors(img, n: int = 8) -> list[tuple[tuple[int, int, int], int]]:
    small = img.convert("RGB").resize((240, 135))
    return Counter(small.getdata()).most_common(n)


def diff_ratio(a, b) -> float:
    sa = a.convert("RGB").resize((480, 270))
    sb = b.convert("RGB").resize((480, 270))
    total = 480 * 270
    changed = 0
    for pa, pb in zip(sa.getdata(), sb.getdata()):
        if sum(abs(x - y) for x, y in zip(pa, pb)) > 24:
            changed += 1
    return changed / total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--below", choices=["defview", "workerw"], default="defview")
    ap.add_argument("--settle", type=float, default=1.2)
    args = ap.parse_args()

    set_dpi_awareness()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / ".screenshots" / f"visible-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def emit(msg: str = "") -> None:
        print(msg)
        lines.append(msg)

    progman = user32.FindWindowW("Progman", None)
    layer = next((h for h in children(progman) if class_name(h) == "SeaPetWallpaperLayer"), 0)
    if not layer:
        emit("找不到 SeaPetWallpaperLayer —— 先启动 run_scene.py")
        return 1
    kids = children(progman)
    dv = next((h for h in kids if class_name(h) == "SHELLDLL_DefView"), 0)
    ww = next((h for h in kids if class_name(h) == "WorkerW"), 0)
    emit(f"Progman=0x{progman:X} layer=0x{layer:X} defview=0x{dv:X} workerw=0x{ww:X}")

    emit("Win+D 进桌面…")
    toggle_desktop()
    time.sleep(args.settle)
    a, pa = grab("A-before", out_dir)
    emit(f"A（未改 Z 序）：{pa.name}")
    for rgb, cnt in top_colors(a):
        emit(f"    {rgb} × {cnt}")

    target = dv if args.below == "defview" else ww
    ok = user32.SetWindowPos(layer, target, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
    emit(f"SetWindowPos(layer, insertAfter=0x{target:X}[{class_name(target)}]) → {ok}")
    time.sleep(args.settle)

    b, pb = grab("B-after", out_dir)
    emit(f"B（改 Z 序后）：{pb.name}")
    for rgb, cnt in top_colors(b):
        emit(f"    {rgb} × {cnt}")
    ratio = diff_ratio(a, b)
    emit(f"像素差异比例 = {ratio * 100:.1f}%")
    emit("判定：" + ("可见（画面变了）" if ratio > 0.15 else "仍不可见（画面几乎没变）"))

    emit("Progman 子窗口：")
    for i, h in enumerate(children(progman)):
        emit(f"  z{i} 0x{h:X} {class_name(h):<24s} {window_rect(h)}")

    emit("再按 Win+D 还原窗口…")
    toggle_desktop()
    time.sleep(0.8)

    log = ROOT / "logs" / f"visible-{stamp}.txt"
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[已写入 {log}]  截图目录 {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
