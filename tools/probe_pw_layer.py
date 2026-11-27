# -*- coding: utf-8 -*-
"""PrintWindow(Progman) 能不能截到我们的分层子窗口？

能 → 长稳测试可以离屏判读「画面到底在不在」，不用最小化用户窗口。
不能 → 只能靠 `verify()`（z 序 + 矩形）判活，画面真值靠定时截图。

    .venv\\Scripts\\python.exe tools\\probe_pw_layer.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from petbot.desktop.wallpaper_layer import WallpaperLayer  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness, user32  # noqa: E402
from tools.desktop_shot import capture  # noqa: E402

MARK = (255, 206, 84)


def count_mark(img: Image.Image) -> int:
    """统计纯 MARK 色像素数。只有画布上那四条角标是这颜色。"""
    px = img.convert("RGB").load()
    w, h = img.size
    n = 0
    for y in range(0, h, 3):
        for x in range(0, w, 3):
            if px[x, y] == MARK:
                n += 1
    return n


def main() -> int:
    set_dpi_awareness()
    progman = user32.FindWindowW("Progman", None)
    if not progman:
        print("找不到 Progman")
        return 1

    print("[1] 先量一次没有画布的基线")
    base = capture(progman)
    base_n = count_mark(base)
    base.save("preview/pw-before.png")
    print(f"    基线 MARK 像素 {base_n}（应接近 0）")

    print("[2] 挂画布，画布上只有四角 MARK")
    layer = WallpaperLayer((0, 0, 1920, 1080))
    assert layer.create(), "画布创建失败"
    img = Image.new("RGB", (1920, 1080), (24, 32, 46))
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    for cx, cy, dx, dy in ((0, 0, 1, 1), (1919, 0, -1, 1),
                           (0, 1079, 1, -1), (1919, 1079, -1, -1)):
        d.line([(cx, cy), (cx + dx * 160, cy)], fill=MARK, width=5)
        d.line([(cx, cy), (cx, cy + dy * 160)], fill=MARK, width=5)
    layer.set_image(img)
    time.sleep(0.6)

    print("[3] PrintWindow 再截一次")
    shot = capture(progman)
    shot_n = count_mark(shot)
    shot.save("preview/pw-after.png")
    print(f"    画布在时 MARK 像素 {shot_n}")

    print("[4] 换一张全屏纯 MARK 的图，验证最极端的覆盖率")
    layer.set_image(Image.new("RGB", (1920, 1080), MARK))
    time.sleep(0.6)
    full = capture(progman)
    full_n = count_mark(full)
    full.save("preview/pw-full.png")
    print(f"    纯色时 MARK 像素 {full_n} / 采样点 {len(range(0, 1080, 3)) * len(range(0, 1920, 3))}")

    layer.close()
    time.sleep(0.4)
    print("[5] 撤掉后再截一次，确认基线回落到接近 0")
    after = capture(progman)
    after_n = count_mark(after)
    after.save("preview/pw-end.png")
    print(f"    撤除后 MARK 像素 {after_n}")

    ok = shot_n > 0 and full_n > base_n * 10
    print(f"\n结论：PrintWindow {'能' if ok else '不能'}截到分层子窗口")
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
