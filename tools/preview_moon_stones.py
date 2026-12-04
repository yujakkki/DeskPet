# -*- coding: utf-8 -*-
"""离线出图：把 assets/moon/stones 的五块石头素材按 deco-01 的逻辑
散落在月壤上给用户定数量/大小。

不动源码、不挂窗口。地形走 moonterrain 正式 compose，落点查
moonactors.MoonActors 的可达图（和基地舱 pick 同一套），石头本体用
moonprops._Prop 直接实例化 —— 预览的就是将来落码要跑的逻辑。

    .venv\\Scripts\\python.exe tools\\preview_moon_stones.py --count 12 --scale 1.0
输出 preview/moon-stones-scatter.png（整屏）+ 右下角两处 3 倍放大特写。
"""
from __future__ import annotations

import argparse
import ctypes
import random
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness  # noqa: E402
from petbot.scene import moonactors, moonprops, moonterrain, theme as themes  # noqa: E402

STONES = ROOT / "assets" / "moon" / "stones"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=12)
    ap.add_argument("--scale", type=float, default=1.0, choices=(1.0, 2.0),
                    help="1.0 = 素材物理像素 1:1；2.0 = 整数倍最近邻放大")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--out", default="preview/moon-stones-scatter.png")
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

    base = moonterrain.compose(size, rects, cfg, block, seeds=seeds)
    geo = moonterrain.crater_geometry(rects, cfg, block)
    actors = moonactors.MoonActors(size, geo, rover_px=cfg.rover_px,
                                   astro_px=cfg.astro_px,
                                   walk_fps=cfg.actor_walk_fps)
    print(f"地形 + 可达图就绪，玉兔({actors.rover.x:.0f},{actors.rover.y:.0f})")

    rng = random.Random(args.seed)
    sprites = sorted(STONES.glob("stone-*.png"))

    # ---- 按 deco-01 的方式落位：pick(净空半径) → 逻辑坐标 → ×block ----
    # 每块石头随机抽一个素材；净空半径 = 半宽/4 + 6（与 Props.place_all 同式）
    class _Pick:
        """模拟 Props.place_all 里的 pick 闭包，同时避开已放的石头。"""

        def __init__(self, actors, rng, taken):
            self.a, self.rng, self.taken = actors, rng, taken

        def __call__(self, pad: float):
            for _ in range(400):
                pt = self.a.random_plain(self.a.rng, pad)
                if pt is None:
                    return None
                # 与已放石头保持间距（逻辑像素），散开别叠罗汉
                if all(abs(pt[0] - x) + abs(pt[1] - y) > 22
                       for x, y in self.taken):
                    self.taken.append(pt)
                    return pt
            return None

    taken: list[tuple[float, float]] = []
    pick = _Pick(actors, rng, taken)
    props = []
    for k in range(args.count):
        sp = Image.open(sprites[k % len(sprites)]).convert("RGBA")
        if args.scale != 1.0:
            sp = sp.resize((int(sp.width * args.scale),
                            int(sp.height * args.scale)), Image.NEAREST)
        pad = (sp.width / 2) / block + 6
        pt = pick(pad)
        if pt is None:
            print(f"石头 {k}: 没找到空地，跳过")
            continue
        pr = moonprops._Prop(sp, rng)
        pr.place(pt[0] * block, pt[1] * block)
        pr.state = "idle"          # 预览只看落定态
        props.append(pr)
        print(f"石头 {k}: {sp.width}x{sp.height} 物理 @ 逻辑({pt[0]:.0f},{pt[1]:.0f})")

    # ---- 贴到物理分辨率底图（与正式动态层同一坐标体系）----
    phys = base.resize((size[0] * block, size[1] * block), Image.NEAREST)
    actors.draw_into(phys, block)          # 玉兔/宇航员也画上，看相对大小
    for pr in props:
        pr.draw_into(phys, 0, 0)
    phys.save(ROOT / args.out)
    print(f"已存 {args.out}")

    # ---- 特写：挑前两块石头各裁一块 3 倍放大 ----
    full = Image.open(ROOT / args.out)
    for i, pr in enumerate(props[:2]):
        w, h = pr.sprite.size
        cx, cy = int(pr.x), int(pr.y)
        box = (max(0, cx - 160), max(0, cy - 90),
               min(full.width, cx + 160), min(full.height, cy + 90))
        crop = full.crop(box)
        crop = crop.resize((crop.width * 3, crop.height * 3), Image.NEAREST)
        out = ROOT / f"preview/moon-stones-zoom{i}.png"
        crop.save(out)
        print(f"特写 {out.name}  精灵 {w}x{h} 物理px")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
