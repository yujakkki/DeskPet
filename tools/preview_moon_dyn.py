# -*- coding: utf-8 -*-
"""离线出图：月球动态层（玉兔号 + 宇航员 + 车辙）盖在正式地形上。

不动源码、不挂窗口。地形走 petbot.scene.moonterrain 的正式 compose，
动态层走 petbot.scene.moonactors 的正式类 —— 和常驻跑的是同一份逻辑。

    .venv\\Scripts\\python.exe tools\\preview_moon_dyn.py
输出 preview/moon-dyn.gif（半尺寸）+ preview/moon-dyn-<t>s.png 关键帧。
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness  # noqa: E402
from petbot.scene import moonactors, moonterrain, theme as themes  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--fps", type=int, default=16)
    ap.add_argument("--out", default="preview/moon-dyn.gif")
    args = ap.parse_args()

    set_dpi_awareness()
    sw = ctypes.windll.user32.GetSystemMetrics(0)
    sh = ctypes.windll.user32.GetSystemMetrics(1)
    block = 4
    with DesktopIcons() as icons:
        items = [i for i in icons.items(icon_only=True)
                 if 0 <= i.left < sw and 0 <= i.top < sh]
        seeds = [zlib.crc32(i.name.encode("utf-8")) % 100000 for i in items]
    rects = [(i.left, i.top, i.right, i.bottom) for i in items]
    cfg = themes.load("moon-01").moon_config()
    size = (sw // block, sh // block)

    t0 = time.perf_counter()
    base = moonterrain.compose(size, rects, cfg, block, seeds=seeds)
    print(f"地形 {len(rects)} 坑 {(time.perf_counter() - t0) * 1000:.0f}ms")
    geo = moonterrain.crater_geometry(rects, cfg, block)
    t0 = time.perf_counter()
    actors = moonactors.MoonActors(size, geo, rover_px=cfg.rover_px,
                                   astro_px=cfg.astro_px,
                                   walk_fps=cfg.actor_walk_fps)
    print(f"可达图 {(time.perf_counter() - t0) * 1000:.0f}ms  "
          f"玉兔({actors.rover.x:.0f},{actors.rover.y:.0f}) "
          f"宇航员({actors.astro.x:.0f},{actors.astro.y:.0f})")

    fps = args.fps
    dt = 1.0 / fps
    # 动态层画在**物理分辨率**上（sprite 1:1，比地形的 4px 块细）
    phys = base.resize((size[0] * block, size[1] * block), Image.NEAREST)
    frames, stamps = [], []
    cost = 0.0
    for fi in range(int(args.seconds * fps)):
        t = fi * dt
        img = phys.copy()
        actors.step(dt)
        actors.draw_into(img, block)
        if fi % (fps * 2) == 0:
            img.resize((sw, sh), Image.NEAREST).save(
                ROOT / "preview" / f"moon-dyn-{t:.0f}s.png")
            stamps.append(t)
        frames.append(img.resize((size[0] * 2, size[1] * 2), Image.NEAREST))
        if fi:
            cost += 1.0
    out = ROOT / args.out
    frames[0].save(out, save_all=True, append_images=frames[1:],
                   duration=int(1000 / fps), loop=0)
    print(f"GIF {out.relative_to(ROOT)} {len(frames)} 帧 "
          f"{out.stat().st_size // 1024}KB  关键帧 {len(stamps)} 张")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
