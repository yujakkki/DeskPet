# -*- coding: utf-8 -*-
"""月球液态变形预览：图标移动 → 坑参数按 easeOutCubic 插值 → 每帧重算。

不改生产代码，只调用 moonterrain.compose。
同时统计「每帧与上一帧的差异包围盒占比」——这就是局部脏区重算理论上
只需要重算的面积，用来估算把全量重建改成局部重建后能压到多少毫秒。

用法：
  .venv\\Scripts\\python.exe tools\\preview_moon_morph.py
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageChops
from petbot.scene import moonterrain as mt

W, H, BLK = 480, 270, 4          # 逻辑 480×270 = 物理 1920×1080
OUT = ROOT / "preview"
OUT.mkdir(exist_ok=True)
CFG = mt.MoonConfig(crater_pad=3.0, bg_craters=12)
FPS = 30
SECONDS = 1.0


def lerp_rects(r0, r1, a):
    return [tuple(p0 + (p1 - p0) * a for p0, p1 in zip(a0, a1))
            for a0, a1 in zip(r0, r1)]


def render_morph(name, start, end):
    """start/end 是物理像素矩形列表；按 easeOutCubic 插值后逐帧重算。"""
    n = int(FPS * SECONDS)
    frames, times, areas = [], [], []
    prev = None
    for f in range(n + 1):
        t = f / n
        a = 1.0 - (1.0 - t) ** 3                      # easeOutCubic
        rects = lerp_rects(start, end, a)
        t0 = time.perf_counter()
        img = mt.compose((W, H), rects, CFG, BLK)
        times.append((time.perf_counter() - t0) * 1000)
        if prev is not None:
            bb = ImageChops.difference(img, prev).getbbox()
            if bb:
                areas.append((bb[2] - bb[0]) * (bb[3] - bb[1]) / (W * H))
        prev = img
        frames.append(img.resize((W * 2, H * 2), Image.NEAREST))

    gif = OUT / f"{name}.gif"
    frames[0].save(gif, save_all=True, append_images=frames[1:],
                   duration=1000 // FPS, loop=0, optimize=True)
    full_ms = float(np.mean(times))
    area = float(np.mean(areas)) if areas else 0.0
    print(f"{name}: {len(frames)} 帧  全量重建 {full_ms:.0f}ms/帧  "
          f"平均变化面积 {area * 100:.1f}%  → 局部重算约 {full_ms * area:.0f}ms/帧")
    print(f"  {gif.relative_to(ROOT)}  {gif.stat().st_size / 1024 / 1024:.1f}MB")
    return frames


# 场景一：单个图标从左中拖到右下（跨屏 1200px）
drag_start = [(220, 300, 320, 400)]
drag_end = [(1500, 700, 1600, 800)]

# 场景二：4 个图标整体右移 + 下移（模拟拖一整组）
group_start = [(200, 200, 300, 300), (200, 460, 300, 560),
               (640, 200, 740, 300), (640, 460, 740, 560)]
group_end = [(300, 260, 400, 360), (300, 520, 400, 620),
             (740, 260, 840, 360), (740, 520, 840, 620)]

f1 = render_morph("moon-morph-drag", drag_start, drag_end)
f2 = render_morph("moon-morph-group", group_start, group_end)

# 关键帧横排（t = 0 / .25 / .5 / .75 / 1）
keys = [f1[0], f1[len(f1) // 4], f1[len(f1) // 2], f1[3 * len(f1) // 4], f1[-1]]
sheet = Image.new("RGB", (keys[0].width * len(keys), keys[0].height), (16, 16, 20))
for k, im in enumerate(keys):
    sheet.paste(im, (k * im.width, 0))
sheet.save(OUT / "moon-morph-keys.png")
print("已保存 preview/moon-morph-keys.png（拖动场景 5 个关键帧）")
