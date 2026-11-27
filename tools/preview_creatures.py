# -*- coding: utf-8 -*-
"""动态层实机验证：滩岛 + 沿岸浪 + 海鸥 + 帆船，一起铺到桌面上跑。

要看的四件事：
  1. 三样东西是不是**同一套颗粒**（都是逻辑 480×270 画完 ×4 NEAREST）
  2. 船是不是真的只在水里（不掉到沙滩上）
  3. 脏区合并后单帧多少毫秒
  4. 屏幕上有没有残留（脏区算小了会留残影）

    .venv\\Scripts\\python.exe tools\\preview_creatures.py --seconds 12
    .venv\\Scripts\\python.exe tools\\preview_creatures.py --seconds 12 --shot preview/live-creatures.png
    .venv\\Scripts\\python.exe tools\\preview_creatures.py --no-waves --seconds 8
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
from petbot.scene import creatures, terrain, waves  # noqa: E402


def primary_rect() -> tuple[int, int, int, int]:
    from tools.probe_wallpaper_layer import primary_rect as _p
    return _p()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=12)
    ap.add_argument("--fps", type=float, default=16.0)
    ap.add_argument("--frames", type=int, default=40,
                    help="浪的帧数。8 帧降速会一格一格跳；40 帧才顺")
    ap.add_argument("--travel", type=int, default=40)
    ap.add_argument("--width", type=int, default=8)
    ap.add_argument("--shot", default="")
    ap.add_argument("--sea", default="ocean-open-01.png")
    ap.add_argument("--sand", default="sand-warm-02.png")
    ap.add_argument("--palette", type=int, default=40)
    ap.add_argument("--gulls", type=int, default=3)
    ap.add_argument("--boats", type=int, default=2)
    ap.add_argument("--wave-fps", type=float, default=16.0,
                    help="浪帧推进速率，默认跟 --fps 一致：每渲染帧换一张浪帧才顺")
    ap.add_argument("--gif", default="", help="导出循环动图（不挂屏，纯离线渲染）")
    ap.add_argument("--gif-seconds", type=float, default=5.0)
    ap.add_argument("--no-waves", action="store_true")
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
    t = terrain.compose(ocean, rects, tcfg, sand, origin=(r[0], r[1]), size=size)
    blk = tcfg.block
    print(f"地形 {t.ms}ms（{len(rects)} 个图标，逻辑 {t.small.size}）")

    if args.no_waves:
        frames, strips = [t.small.copy()], []
    else:
        wcfg = waves.WaveConfig(frames=args.frames, travel_px=args.travel,
                                width_px=args.width)
        frames, strips = waves.build_frames(t.small, t.field_, wcfg, blk)
        if not strips:
            print("没有陆地，生成不出浪（先整理一次桌面让图标形成岛屿）")
            return 1

    ccfg = creatures.CreatureConfig(gulls=args.gulls, boats=args.boats)
    cre = creatures.CreatureLayer(t.small.size, t.field_, ccfg)
    lanes = cre._lanes
    print(f"活物 {len(cre.entities)} 个（海鸥 {ccfg.gulls} + 船 {ccfg.boats}）"
          f"  可用航道 {len(lanes)} 条 {lanes[:6]}{'…' if len(lanes) > 6 else ''}")
    if ccfg.boats and not lanes:
        print("  ⚠ 整屏没有一条「全是深水」的航道，船会用兜底高度")

    if args.gif:
        # 离线导出：只渲一小块（岛的包围盒），挂屏那套一行都不用动
        gif_frames = []
        t_cur = 0.0
        n = int(args.gif_seconds * args.fps)
        for i in range(n):
            frame = frames[int(t_cur * args.wave_fps) % len(frames)].copy()
            cre.draw(frame)
            cre.update(1.0 / args.fps)
            t_cur += 1.0 / args.fps
            gif_frames.append(frame.copy())
        bb = (0, 0, frame.width, frame.height)
        if strips:
            bb = (min(s_[0] for s_ in strips), min(s_[1] for s_ in strips),
                  max(s_[2] for s_ in strips), max(s_[3] for s_ in strips))
        pad = 10
        bb = (max(0, bb[0] - pad), max(0, bb[1] - pad),
              min(frame.width, bb[2] + pad), min(frame.height, bb[3] + pad))
        bw, bh = (bb[2] - bb[0]) * blk, (bb[3] - bb[1]) * blk
        big = [f.crop(bb).resize((bw, bh), Image.NEAREST) for f in gif_frames]
        out = Path(args.gif)
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        big[0].save(out, save_all=True, append_images=big[1:],
                    duration=int(1000 / args.fps), loop=0, optimize=False)
        print(f"已导出 {out.relative_to(ROOT)}  {len(big)} 帧 "
              f"{bw}×{bh}  浪循环 {args.wave_fps:.1f}→{len(frames) / args.wave_fps:.2f}s")
        if args.seconds <= 0:
            return 0

    layer = WallpaperLayer(r, logger=log)
    if not layer.create():
        print("壁纸层创建失败")
        return 1
    layer.set_image(t.image)

    print(f"开始播放 {time.time() and time.strftime('%H:%M:%S')}，"
          f"{args.seconds:.0f} 秒后撤除（Ctrl+C 立即撤）")
    cost: list[float] = []
    n = 0
    shot_done = not args.shot
    started = time.time()
    last = started
    try:
        end = started + args.seconds
        while time.time() < end:
            now = time.time()
            dt = min(0.25, now - last)
            last = now

            if not shot_done and now - started > 1.2:
                shot_done = True
                from tools.desktop_shot import capture
                shot = capture(user32.FindWindowW("Progman", None))
                half = shot.size[0] // 2
                out = Path(args.shot)
                if not out.is_absolute():
                    out = ROOT / out
                shot.crop((half, 0, half + size[0], size[1])).save(out)
                print(f"已截图 {out.relative_to(ROOT)}")

            a = time.perf_counter()
            frame = frames[int((now - started) * args.wave_fps) % len(frames)].copy()
            boxes = cre.draw(frame)
            cre.update(dt)

            patches = []
            for l, top, r_, b in strips:
                patches.append((
                    frame.crop((l, top, r_, b)).resize(
                        ((r_ - l) * blk, (b - top) * blk), Image.NEAREST),
                    (l * blk, top * blk, r_ * blk, b * blk),
                ))
            for l, top, r_, b in boxes:
                # 精灵框可能有一部分在屏外，裁到画布内再换算
                l2, t2 = max(0, l), max(0, top)
                r2, b2 = min(frame.width, r_), min(frame.height, b)
                if r2 <= l2 or b2 <= t2:
                    continue
                patches.append((
                    frame.crop((l2, t2, r2, b2)).resize(
                        ((r2 - l2) * blk, (b2 - t2) * blk), Image.NEAREST),
                    (l2 * blk, t2 * blk, r2 * blk, b2 * blk),
                ))
            layer.set_regions(patches)
            cost.append((time.perf_counter() - a) * 1000)
            n += 1
            time.sleep(max(0.0, 1.0 / args.fps - dt))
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
