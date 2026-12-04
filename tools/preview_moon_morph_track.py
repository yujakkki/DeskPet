# -*- coding: utf-8 -*-
"""月球「按图标当前位置生成 + 追」预览（对齐海景 build_field 的行为）。

海景的事实（controller.py L334-345 / L499-510）：
  每 0.5s 读一次图标的**真实当前位置** → 按该位置重建场 →
  从「屏幕上当前的场」以 easeOutCubic 在 1s 内插值到新场。
  连续拖动时起点是当前中间态，所以不会断档回跳。

月球没法对「场」做 blend（坑的方位角/明暗不在标量场里），
所以这里插值的是坑的 (cx, cy)：每次采样把目标设为该时刻的真实位置，
起点取**当前已渲染到的位置**，1s 追过去。

用法：
  .venv\\Scripts\\python.exe tools\\preview_moon_morph_track.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image
from petbot.scene import moonterrain as mt

W, H, BLK = 480, 270, 4
OUT = ROOT / "preview"
CFG = mt.MoonConfig(crater_pad=3.0, bg_craters=12)
FPS = 30
SAMPLE_S = 0.5          # 图标轮询间隔（对齐 controller.icon_watch_s）
MORPH_S = 1.0           # 追一个目标的时长（对齐 cfg.morph_s）
DRAG_S = 1.5            # 真实拖动时长
TAIL_S = 1.4            # 拖完后继续追到落定
TOTAL_S = DRAG_S + TAIL_S

SZ = 100                         # 图标物理边长
X0, X1 = 220, 1420               # 拖动起止 x（物理）
Y0, Y1 = 320, 700


def icon_rect(x, y):
    return [(x - SZ // 2, y - SZ // 2, x + SZ // 2, y + SZ // 2)]


def true_pos(t):
    """真实拖动轨迹：匀速。t 超过 DRAG_S 后停在终点。"""
    u = min(1.0, t / DRAG_S)
    return X0 + (X1 - X0) * u, Y0 + (Y1 - Y0) * u


def render(tracked: bool, name: str):
    n = int(TOTAL_S * FPS)
    frames = []
    rendered = [float(X0), float(Y0)]     # 当前**已渲染**的坑心
    seg = None                            # (t_start, from_x, from_y, to_x, to_y)
    next_sample = 0.0
    for f in range(n):
        t = f / FPS
        if t + 1e-9 >= next_sample:
            tx, ty = true_pos(t)
            if tracked:
                # 关键：起点取当前已渲染位置，而不是上一段的目标
                seg = (t, rendered[0], rendered[1], tx, ty)
            else:
                rendered = [tx, ty]       # 不插值：直接跳到真实位置
            next_sample += SAMPLE_S
        if tracked and seg is not None:
            a = min(1.0, (t - seg[0]) / MORPH_S)
            aa = 1.0 - (1.0 - a) ** 3
            rendered = [seg[1] + (seg[3] - seg[1]) * aa,
                        seg[2] + (seg[4] - seg[2]) * aa]
        img = mt.compose((W, H), icon_rect(*rendered), CFG, BLK)
        frames.append(img.resize((W * 2, H * 2), Image.NEAREST))

    gif = OUT / f"{name}.gif"
    frames[0].save(gif, save_all=True, append_images=frames[1:],
                   duration=1000 // FPS, loop=0, optimize=True)
    print(f"{name}: {n} 帧  {gif.stat().st_size / 1024 / 1024:.1f}MB")
    return frames


f_track = render(True, "moon-track-smooth")
render(False, "moon-track-jump")

keys = [f_track[i] for i in (0, 15, 30, 45, 60, len(f_track) - 1)]
sheet = Image.new("RGB", (keys[0].width * len(keys), keys[0].height), (16, 16, 20))
for k, im in enumerate(keys):
    sheet.paste(im, (k * im.width, 0))
sheet.save(OUT / "moon-track-keys.png")
print("已保存 preview/moon-track-{smooth,jump}.gif 与 moon-track-keys.png")
