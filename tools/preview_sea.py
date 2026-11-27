# -*- coding: utf-8 -*-
"""把一张真实图片铺到壁纸层上，看「图标踩在画面上」到底对不对味。

这一步不接任何地形逻辑，就是换一张图。目的是**先定视觉方向，再谈算法**：
如果一张纯海面铺上去就已经好看，那四层架构里的第一层成立；
如果不好看，问题在审美不在代码，早发现比晚发现省事。

    .venv\\Scripts\\python.exe tools\\preview_sea.py --image assets/sea/ocean.png
    .venv\\Scripts\\python.exe tools\\preview_sea.py --image x.png --dim 0.82 --shot preview/sea.png
    .venv\\Scripts\\python.exe tools\\preview_sea.py --image x.png --seconds 0 --shot preview/sea.png

`--seconds 0` = 截一张图就退出，不挂屏。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageEnhance  # noqa: E402

from petbot.applog import log  # noqa: E402
from petbot.desktop.wallpaper_layer import WallpaperLayer  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness, user32  # noqa: E402
from tools.probe_wallpaper_layer import primary_rect  # noqa: E402


def fit_cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """等比放大到铺满，再居中裁切。桌面背景就该铺满，不该留黑边。"""
    tw, th = size
    sw, sh = img.size
    scale = max(tw / sw, th / sh)
    nw, nh = round(sw * scale), round(sh * scale)
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - tw) // 2
    top = (nh - th) // 2
    return img.crop((left, top, left + tw, top + th))


def darken_for_icons(img: Image.Image, factor: float) -> Image.Image:
    """压一点亮度。桌面图标是白字，底图太亮会糊成一片。"""
    return ImageEnhance.Brightness(img).enhance(factor)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--shot", default="")
    ap.add_argument("--dim", type=float, default=1.0,
                    help="亮度系数，1.0 原图；0.8 左右能明显提升白色图标文字的可读性")
    args = ap.parse_args()

    src = Path(args.image)
    if not src.is_absolute():
        src = ROOT / src
    if not src.exists():
        print(f"图片不存在：{src}")
        return 1

    set_dpi_awareness()
    rect = primary_rect()
    size = (rect[2] - rect[0], rect[3] - rect[1])

    img = Image.open(src).convert("RGB")
    print(f"源图 {src.name} {img.size} → 画布 {size}")
    img = fit_cover(img, size)
    if args.dim != 1.0:
        img = darken_for_icons(img, args.dim)
        print(f"亮度 ×{args.dim}")

    layer = WallpaperLayer(rect, logger=log)
    if not layer.create():
        print("壁纸层创建失败")
        return 1
    t0 = time.perf_counter()
    layer.set_image(img)
    print(f"上屏耗时 {(time.perf_counter() - t0) * 1000:.1f} ms")

    def grab(out: str) -> None:
        from tools.desktop_shot import capture
        p = Path(out)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        shot = capture(user32.FindWindowW("Progman", None))
        pl = shot.size[0] // 2
        shot.crop((pl, 0, pl + size[0], size[1])).save(p)
        print(f"已截图 {p.relative_to(ROOT)}")

    try:
        if args.seconds <= 0:
            time.sleep(0.5)
            if args.shot:
                grab(args.shot)
            return 0
        if args.shot:
            time.sleep(0.5)
            grab(args.shot)
        print(f"画布已挂上，{args.seconds:.0f} 秒后自动撤除（Ctrl+C 立即撤）")
        time.sleep(args.seconds)
    except KeyboardInterrupt:
        pass
    finally:
        layer.close()
        print("已撤除，壁纸恢复原样")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
