# -*- coding: utf-8 -*-
"""沿岸浪的实机验证：地形 + 8 帧浪循环，铺到桌面跑一段时间。

要看的四件事：
  1. 浪是不是**沿着海岸线**走，而不是一团白块在滑动
  2. 单帧重绘多少毫秒（决定这条动画到底吃不吃 CPU）
  3. 只重绘脏区时，屏幕上有没有残留（脏区算小了就会留白边）
  4. 图标和文字是不是完全不受影响

    .venv\\Scripts\\python.exe tools\\preview_waves.py --seconds 30
    .venv\\Scripts\\python.exe tools\\preview_waves.py --seconds 0 --gif preview/waves.gif
    .venv\\Scripts\\python.exe tools\\preview_waves.py --fps 8 --frames 12 --travel 56
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from petbot.applog import log  # noqa: E402
from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.wallpaper_layer import WallpaperLayer  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness, user32  # noqa: E402
from petbot.scene import terrain, waves  # noqa: E402


def primary_rect() -> tuple[int, int, int, int]:
    from tools.probe_wallpaper_layer import primary_rect as _p
    return _p()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=25, help="挂屏时长；0 = 只出 GIF 不挂屏")
    ap.add_argument("--fps", type=float, default=16.0)
    ap.add_argument("--frames", type=int, default=40,
                    help="浪的帧数。8 帧降速会一格一格跳；40 帧才顺")
    ap.add_argument("--travel", type=int, default=40, help="浪推进距离（屏幕像素）")
    ap.add_argument("--width", type=int, default=8, help="浪带宽度（屏幕像素）")
    ap.add_argument("--gif", default="", help="导出循环动图到指定路径")
    ap.add_argument("--shot", default="", help="挂屏后截一张图")
    ap.add_argument("--sea", default="ocean-open-01.png")
    ap.add_argument("--sand", default="sand-warm-02.png")
    ap.add_argument("--palette", type=int, default=40,
                    help="海面色数；平滑渐变基底要给到 32 以上，否则出色阶断层")
    args = ap.parse_args()

    set_dpi_awareness()
    r = primary_rect()
    size = (r[2] - r[0], r[3] - r[1])

    with DesktopIcons() as icons:
        items = icons.items()
    rects = [(i.left, i.top, i.right, i.bottom) for i in items
             if r[0] <= i.left < r[2] and r[1] <= i.top < r[3]]

    tcfg = terrain.TerrainConfig()
    tcfg.palette = args.palette
    ocean = terrain.load_sea(args.sea)
    sand = terrain.load_sand(args.sand)
    t0 = time.perf_counter()
    t = terrain.compose(ocean, rects, tcfg, sand, origin=(r[0], r[1]), size=size)
    t1 = time.perf_counter()
    print(f"地形 {t.ms}ms（{len(rects)} 个图标，逻辑 {t.small.size}）")

    wcfg = waves.WaveConfig(frames=args.frames, travel_px=args.travel, width_px=args.width)
    frames, strips = waves.build_frames(t.small, t.field_, wcfg, tcfg.block)
    t2 = time.perf_counter()
    if not frames or not strips:
        print("没有陆地，生成不出浪（先整理一次桌面让图标形成岛屿）")
        return 1
    blk = tcfg.block
    areas = [(r - l) * (b - top) for l, top, r, b in strips]
    cover = sum(areas) * blk * blk / (size[0] * size[1]) * 100
    print(f"{len(frames)} 帧 预生成 {(t2 - t1) * 1000:.0f}ms  "
          f"{len(strips)} 条脏区 合计占整屏 {cover:.0f}%")

    if args.gif:
        p = Path(args.gif)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        bb = (min(s[0] for s in strips), min(s[1] for s in strips),
              max(s[2] for s in strips), max(s[3] for s in strips))
        bw, bh = (bb[2] - bb[0]) * blk, (bb[3] - bb[1]) * blk
        big = [f.crop(bb).resize((bw, bh), Image.NEAREST) for f in frames]
        big[0].save(p, save_all=True, append_images=big[1:],
                    duration=int(1000 / args.fps), loop=0, optimize=False)
        print(f"已导出 {p.relative_to(ROOT)}")

    if args.seconds <= 0:
        return 0

    layer = WallpaperLayer(r, logger=log)
    if not layer.create():
        print("壁纸层创建失败")
        return 1
    layer.set_image(t.image)

    stamp = time.strftime("%H:%M:%S")
    print(f"开始播放 {stamp}，{args.seconds:.0f} 秒后撤除（Ctrl+C 立即撤）")
    cost: list[float] = []
    n = 0
    shot_done = not args.shot            # 没要求截图就当已完成
    started = time.time()
    try:
        end = started + args.seconds
        while time.time() < end:
            # 播一秒后再截，否则拍到的还是没浪的第一帧
            if not shot_done and time.time() - started > 1.0:
                shot_done = True
                from tools.desktop_shot import capture
                shot = capture(user32.FindWindowW("Progman", None))
                pl = shot.size[0] // 2
                out = Path(args.shot)
                if not out.is_absolute():
                    out = ROOT / out
                shot.crop((pl, 0, pl + size[0], size[1])).save(out)
                print(f"已截图 {out.relative_to(ROOT)}")

            f = frames[n % len(frames)]
            a = time.perf_counter()
            for l, top, r_, b in strips:
                img = f.crop((l, top, r_, b)).resize(
                    ((r_ - l) * blk, (b - top) * blk), Image.NEAREST)
                layer.set_region(img, (l * blk, top * blk, r_ * blk, b * blk),
                                 repaint=False)
            layer.repaint()          # 整批改完再让 Windows 重画一次
            cost.append((time.perf_counter() - a) * 1000)
            n += 1
            time.sleep(max(0.0, 1.0 / args.fps))
    except KeyboardInterrupt:
        print("手动中断")
    finally:
        layer.close()
        if cost:
            cost.sort()
            avg = sum(cost) / len(cost)
            print(f"共 {n} 帧 | 单帧 平均 {avg:.1f}ms 中位 {cost[len(cost) // 2]:.1f}ms "
                  f"最差 {cost[-1]:.1f}ms → {args.fps:.0f}fps 理论占用 "
                  f"{avg * args.fps / 10:.0f}% 单核")
        print("已撤除，壁纸恢复原样")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
