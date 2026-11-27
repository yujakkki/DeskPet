# -*- coding: utf-8 -*-
"""离线出图：拿真实图标位置，合成一张像素风「海 + 岛屿」整屏图。

不挂窗口、不动桌面，随时可跑、可反复调参对比。图对了再上屏
（`tools/preview_sea.py --image preview/terrain-final.png` 能直接铺到壁纸层）。

    .venv\\Scripts\\python.exe tools\\preview_terrain.py
    .venv\\Scripts\\python.exe tools\\preview_terrain.py --palette 10 --shallow 70
    .venv\\Scripts\\python.exe tools\\preview_terrain.py --block 4 --out preview/t4.png

输出 `preview/terrain-final.png`（整屏）+ `-crop.png`（图标区裁切）+ `-small.png`（逻辑分辨率原图，
放大 3 倍后看的就是这张，出问题先看它）。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness  # noqa: E402
from petbot.scene import terrain  # noqa: E402


def primary_rect() -> tuple[int, int, int, int]:
    from tools.probe_wallpaper_layer import primary_rect as _p
    return _p()


def _arg(ap, name, typ, help_text):
    return ap.add_argument(f"--{name}", type=typ, default=None, help=help_text)


def main() -> int:
    ap = argparse.ArgumentParser()
    _arg(ap, "sigma", float, "海岸柔和度（屏幕像素），默认 70")
    _arg(ap, "shore-pad", float, "沙滩宽度（屏幕像素），默认 30")
    _arg(ap, "warp", float, "海岸曲折幅度（屏幕像素），默认 7")
    _arg(ap, "wet", int, "湿沙带宽度，默认 20")
    _arg(ap, "shallow", int, "浅滩带宽度，默认 54")
    _arg(ap, "block", int, "像素方块边长，默认 3（与机器人 sprite 3 倍放大对齐）")
    _arg(ap, "palette", int, "海面色数，默认 14")
    _arg(ap, "sand-palette", int, "沙地色数，默认 6")
    _arg(ap, "sand-tile", int, "沙纹理平铺块边长，默认 128")
    _arg(ap, "sand-dim", float, "沙整体压暗，默认 0.92")
    _arg(ap, "icon-pad", float, "图标落脚阴影密度，默认 0.42；0 = 关")
    _arg(ap, "pad-pad", int, "阴影外扩像素，默认 10")
    ap.add_argument("--no-dither", action="store_true", help="浅滩不用 Bayer 抖动")
    ap.add_argument("--sand", default="sand-warm-02.png")
    ap.add_argument("--sea", default="ocean-open-01.png")
    ap.add_argument("--out", default="preview/terrain-final.png")
    args = ap.parse_args()

    set_dpi_awareness()
    r = primary_rect()
    size = (r[2] - r[0], r[3] - r[1])

    with DesktopIcons() as icons:
        items = icons.items()
    rects = [(i.left, i.top, i.right, i.bottom) for i in items
             if r[0] <= i.left < r[2] and r[1] <= i.top < r[3]]
    print(f"桌面图标 {len(items)} 个，本屏 {len(rects)} 个")

    cfg = terrain.TerrainConfig()
    if args.sigma is not None:
        cfg.field.sigma = args.sigma
    if args.shore_pad is not None:
        cfg.field.shore_pad = args.shore_pad
    if args.warp is not None:
        cfg.field.warp = args.warp
    if args.wet is not None:
        cfg.wet_px = args.wet
    if args.shallow is not None:
        cfg.shallow_px = args.shallow
    if args.block is not None:
        cfg.block = args.block
    if args.palette is not None:
        cfg.palette = args.palette
    if args.sand_palette is not None:
        cfg.sand_palette = args.sand_palette
    if args.sand_tile is not None:
        cfg.sand_tile = args.sand_tile
    if args.sand_dim is not None:
        cfg.sand_dim = args.sand_dim
    if args.icon_pad is not None:
        cfg.icon_pad = args.icon_pad
    if args.pad_pad is not None:
        cfg.pad_pad = args.pad_pad
    if args.no_dither:
        cfg.dither = False

    ocean = terrain.load_sea(args.sea)
    if ocean is None:
        print(f"海面缺失（{args.sea}），用纯色兜底")
    sand = None
    if args.sand and args.sand.lower() != "none":
        sand = terrain.load_sand(args.sand)
        if sand is None:
            print(f"沙纹理缺失（{args.sand}），用纯色兜底")

    t0 = time.perf_counter()
    t = terrain.compose(ocean, rects, cfg, sand, origin=(r[0], r[1]), size=size)
    print(f"生成层 {t.ms}ms  逻辑画布 {t.small.size}  ×{cfg.block} → {t.image.size}")
    print("  分项：" + "  ".join(f"{k}={v}" for k, v in t.breakdown))

    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    t.image.save(out)
    print(f"已保存 {out.relative_to(ROOT)}")
    t.small.save(out.with_name(out.stem + "-small.png"))

    if rects:
        pad = 120
        box = (max(r[0], min(x[0] for x in rects) - pad),
               max(r[1], min(x[1] for x in rects) - pad),
               min(r[2], max(x[2] for x in rects) + pad),
               min(r[3], max(x[3] for x in rects) + pad))
        crop = t.image.crop((box[0] - r[0], box[1] - r[1], box[2] - r[0], box[3] - r[1]))
        crop.save(out.with_name(out.stem + "-crop.png"))
        print(f"已保存 {out.with_name(out.stem + '-crop.png').relative_to(ROOT)}  {crop.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
