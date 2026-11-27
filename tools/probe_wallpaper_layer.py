# -*- coding: utf-8 -*-
"""阶段 A 正式原型：用 WallpaperLayer 把一张 Pillow 图铺到图标下面。

验收点（对应方案 §2.2）：
  1. 画面在图标和文字下面、原壁纸上面
  2. 桌面图标可点击、可框选、可拖动（图标层在我们上面，鼠标根本到不了我们）
  3. 层级被改动后能自己修回来
  4. 进程长时间运行不闪、不黑、不崩

    .venv\\Scripts\\python.exe tools\\probe_wallpaper_layer.py --seconds 600
    .venv\\Scripts\\python.exe tools\\probe_wallpaper_layer.py --shot preview/x.png
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from petbot.applog import log  # noqa: E402
from petbot.desktop.wallpaper_layer import WallpaperLayer  # noqa: E402
from petbot.desktop.win32defs import (  # noqa: E402
    MONITORENUMPROC, MONITORINFO, set_dpi_awareness, user32,
)
from petbot.desktop.window_host import explain_host  # noqa: E402


def primary_rect() -> tuple[int, int, int, int]:
    import ctypes

    out: list[tuple[int, int, int, int]] = []

    @MONITORENUMPROC
    def cb(hmon, _hdc, _rc, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            out.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, cb, 0)
    return next((r for r in out if r[0] <= 0 < r[2] and r[1] <= 0 < r[3]),
                out[0] if out else (0, 0, 1920, 1080))


def test_pattern(size: tuple[int, int]) -> Image.Image:
    """一眼能看出对错的测试图：网格 + 四角标记 + 原点十字 + 居中文字。"""
    w, h = size
    im = Image.new("RGB", (w, h), (24, 32, 46))
    d = ImageDraw.Draw(im)
    for x in range(0, w, 120):
        d.line([(x, 0), (x, h)], fill=(44, 58, 78))
    for y in range(0, h, 120):
        d.line([(0, y), (w, y)], fill=(44, 58, 78))
    # 四角
    for cx, cy, dx, dy in ((0, 0, 1, 1), (w - 1, 0, -1, 1),
                           (0, h - 1, 1, -1), (w - 1, h - 1, -1, -1)):
        d.line([(cx, cy), (cx + dx * 160, cy)], fill=(255, 206, 84), width=5)
        d.line([(cx, cy), (cx, cy + dy * 160)], fill=(255, 206, 84), width=5)
    # 原点十字
    d.line([(0, 0), (200, 0)], fill=(255, 92, 92), width=5)
    d.line([(0, 0), (0, 200)], fill=(255, 92, 92), width=5)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 26)
        small = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 16)
    except OSError:
        font = small = ImageFont.load_default()
    text = "SeaPet · 壁纸层原型"
    bb = d.textbbox((0, 0), text, font=font)
    d.text(((w - bb[2] + bb[0]) / 2, h / 2 - 40), text, font=font, fill=(236, 240, 246))
    hint = "图标与文字应压在这块画布之上；桌面右键、框选、拖动图标应完全正常"
    bb2 = d.textbbox((0, 0), hint, font=small)
    d.text(((w - bb2[2] + bb2[0]) / 2, h / 2 + 4), hint, font=small, fill=(150, 168, 190))
    return im


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=600)
    ap.add_argument("--shot", default="")
    args = ap.parse_args()

    set_dpi_awareness()
    rect = primary_rect()
    log("probe", f"宿主：{explain_host()}")
    log("probe", f"目标屏幕 {rect}")

    layer = WallpaperLayer(rect, logger=log)
    if not layer.create():
        log("probe", "创建壁纸层失败")
        return 1

    layer.set_image(test_pattern((rect[2] - rect[0], rect[3] - rect[1])))
    ok, reason = layer.verify()
    log("probe", f"校验 ok={int(ok)} {reason}")

    if args.shot:
        from PIL import ImageGrab
        from tools.shot_desktop import SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, covering_windows
        targets = covering_windows(280, 200)
        for h, _z in targets:
            user32.ShowWindow(h, SW_MINIMIZE)
        time.sleep(1.2)
        ImageGrab.grab(bbox=rect, all_screens=True).save(args.shot)
        for h, zoomed in targets:
            user32.ShowWindow(h, SW_MAXIMIZE if zoomed else SW_RESTORE)
        log("probe", f"已截图 {args.shot}")

    start = time.time()
    try:
        while time.time() - start < args.seconds:
            time.sleep(5)
            ok, reason = layer.verify()
            if not ok:
                log("probe", f"t={int(time.time() - start)}s 校验失败：{reason}，尝试修复")
                layer.repair()
                ok, reason = layer.verify()
            log("probe", f"t={int(time.time() - start)}s ok={int(ok)} {reason}")
    except KeyboardInterrupt:
        log("probe", "手动中断")
    finally:
        layer.close()
        log("probe", f"结束，共运行 {int(time.time() - start)} 秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
