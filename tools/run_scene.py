# -*- coding: utf-8 -*-
"""把海景场景**常驻地**挂在桌面上跑（不是跑几秒就撤的验证脚本）。

和 `preview_*.py` 的区别：那个是「跑 N 秒看效果」，这个是「一直挂着」，
而且是走 `SceneRunner` —— 也就是以后接进桌宠主程序的那条路。

    .venv\\Scripts\\python.exe tools\\run_scene.py --minutes 30
    .venv\\Scripts\\python.exe tools\\run_scene.py --minutes 0      # 一直跑，Ctrl+C 停
    .venv\\Scripts\\python.exe tools\\run_scene.py --minutes 5 --shot preview/live-scene.png

跑起来之后可以去拖几个桌面图标动一动：4 秒内岛屿会自己重排、浪跟着重新贴岸。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from petbot.desktop.win32defs import set_dpi_awareness, user32  # noqa: E402
from petbot.scene.controller import SceneConfig, SceneRunner  # noqa: E402


def primary_rect() -> tuple[int, int, int, int]:
    from tools.probe_wallpaper_layer import primary_rect as _p
    return _p()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=30,
                    help="挂多久；0 = 一直跑（Ctrl+C 停）")
    ap.add_argument("--fps", type=float, default=16.0)
    ap.add_argument("--shot", default="")
    ap.add_argument("--shot-at", type=float, default=3.0, help="第几秒截图")
    ap.add_argument("--gulls", type=int, default=3)
    ap.add_argument("--boats", type=int, default=2)
    ap.add_argument("--theme", choices=["sea", "moon"], default="sea",
                    help="sea = 海岛（默认）；moon = 月球环形山（v1 静帧）")
    ap.add_argument("--no-watch", action="store_true",
                    help="关掉图标变化监测（想测「不动」时的 CPU 占用就用它）")
    args = ap.parse_args()

    set_dpi_awareness()
    rect = primary_rect()
    cfg = SceneConfig(fps=args.fps, gulls=args.gulls, boats=args.boats,
                      theme_id={"sea": "open-01", "moon": "moon-01"}[args.theme])
    if args.no_watch:
        cfg.icon_watch_s = 1e9

    runner = SceneRunner(rect, cfg, on_error=lambda m: print("错误:", m))
    t0 = time.time()
    if not runner.start():
        print("场景没能上屏（看 logs/scene-*.log）")
        return 1
    print(f"场景已上屏。脏区 {runner.stats.get('strips')} 条，"
          f"地形 {runner.stats.get('terrain_ms')}ms")
    print("拖动桌面图标试试：4 秒内岛屿会重排。Ctrl+C 停。")

    shot_done = not args.shot
    deadline = t0 + args.minutes * 60 if args.minutes > 0 else None
    try:
        while deadline is None or time.time() < deadline:
            if not shot_done and time.time() - t0 > args.shot_at:
                shot_done = True
                from tools.desktop_shot import capture
                shot = capture(user32.FindWindowW("Progman", None))
                half = shot.size[0] // 2
                out = Path(args.shot)
                if not out.is_absolute():
                    out = ROOT / out
                shot.crop((half, 0, half + rect[2] - rect[0],
                           rect[3] - rect[1])).save(out)
                print(f"已截图 {out.relative_to(ROOT)}")
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("手动停止")
    finally:
        st = runner.stats
        runner.stop(timeout=2.0)
        print(f"共 {st.get('frames', 0)} 帧 | 单帧均值 {st.get('frame_ms', 0)}ms "
              f"→ {args.fps:.0f}fps 约 {st.get('frame_ms', 0) * args.fps / 10:.0f}% 单核")
        print("已撤除，壁纸恢复原样")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
