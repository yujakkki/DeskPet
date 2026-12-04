# -*- coding: utf-8 -*-
"""把 pixeltool 处理后的宇航员行走帧表拆成独立精灵。

用户流程（2026-12-02 定）：image2.0 出黑底帧表 → 用户 pixeltool 像素化
→ 本脚本抠背景、拆帧、对齐脚底基线。

与抠石头脚本的区别：那批是**纯黑底**，靠亮度键控；这批 pixeltool 输出
是**浅灰白底**，得按「与角落背景色的距离」键控，且要做整数倍还原
（pixeltool 输出的每个逻辑像素被放大成了 n×n 个方块）。

    .venv\\Scripts\\python.exe tools\\extract_astro_walk.py 源图路径
输出 assets/moon/astro-walk/walk-00..05.png + preview/astro-walk-extracted.png
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "assets" / "moon" / "astro-walk"


def bg_color(im: Image.Image) -> tuple[int, int, int]:
    """四角与边缘取众数当背景色。"""
    w, h = im.size
    samples = []
    for x in range(w):
        samples.append(im.getpixel((x, 0)))
        samples.append(im.getpixel((x, h - 1)))
    for y in range(h):
        samples.append(im.getpixel((0, y)))
        samples.append(im.getpixel((w - 1, y)))
    return Counter(samples).most_common(1)[0][0]


def key_background(im: Image.Image, bg, tol: int = 18) -> Image.Image:
    out = im.copy()
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            r, g, b = px[x, y][:3]
            if abs(r - bg[0]) <= tol and abs(g - bg[1]) <= tol \
                    and abs(b - bg[2]) <= tol:
                px[x, y] = (0, 0, 0, 0)
    return out


def detect_scale(im: Image.Image, bg) -> int:
    """估计 pixeltool 的整数放大倍数：取所有横向色变位置的**最大公因数**。

    按「游程众数」算会失败（实测给出 2，真实是 7–8）——像素画里有大量
    2px 宽的暗部分块，众数被它们带偏。色变位置全部落在 n 的整数倍上，
    用 gcd 才稳。
    """
    from math import gcd
    px = im.load()
    g = 0
    for y in range(0, im.height, 7):
        prev = px[0, y]
        for x in range(1, im.width):
            cur = px[x, y]
            if cur != prev:
                g = gcd(g, x)
                prev = cur
    return g if g >= 2 else 1


def segment(im: Image.Image) -> list[tuple[int, int]]:
    """按「整列全透明」的竖直空档切帧。"""
    w, h = im.size
    px = im.load()
    busy = []
    for x in range(w):
        busy.append(any(px[x, y][3] > 0 for y in range(h)))
    segs, start = [], None
    for x in range(w):
        if busy[x] and start is None:
            start = x
        elif not busy[x] and start is not None:
            segs.append((start, x))
            start = None
    if start is not None:
        segs.append((start, w))
    return [s for s in segs if s[1] - s[0] > 8]


TARGET_H = 48


def source_palette(keyed: Image.Image, n: int = 8) -> list[tuple[int, int, int]]:
    """从源图里取主色当调色板。

    先按距离把相近色**合并成簇**再取最大的 N 个——直接取众数会失败：
    描边色像素最多，且有大量 ±2 的抖动变体，取出来 8 个几乎全是同一个
    深藏青（实测 (15,25,39)/(14,24,38)/…），白色和金色全被挤掉。
    """
    c: Counter[tuple[int, int, int]] = Counter()
    px = keyed.load()
    for y in range(0, keyed.height, 2):
        for x in range(0, keyed.width, 2):
            r, g, b, a = px[x, y]
            if a > 110:
                c[(r, g, b)] += 1
    clusters: list[list] = []      # [代表色, 累计数]
    for col, cnt in c.most_common():
        for cl in clusters:
            rc, gc, bc = cl[0]
            if (col[0] - rc) ** 2 + (col[1] - gc) ** 2 + (col[2] - bc) ** 2 < 900:
                cl[1] += cnt
                break
        else:
            clusters.append([col, cnt])
    clusters.sort(key=lambda cl: cl[1], reverse=True)
    return [tuple(cl[0]) for cl in clusters[:n]]


def normalize(cell: Image.Image, palette: list[tuple[int, int, int]]) -> Image.Image:
    """**不缩放、不量化**（颜色已经是对的），只在颜色数过多时兜底量化。

    上传图每次都经过聊天管道重采样（横向色变点恒为 1/n 均匀分布，没有
    任何整数像素格），所以「还原像素格」这条路走不通；能做的是保留原生
    颜色、接场景时用整数倍 NEAREST 缩小。之前发灰是硬套手写色板导致的，
    这版直接沿用它自己的颜色。
    """
    colors = cell.convert("RGB").getcolors(maxcolors=4096)
    if colors is not None and len(colors) <= 48:
        out = cell.copy()          # 颜色已经干净，原样保留
    else:
        out = cell.convert("RGB").quantize(
            colors=16, method=Image.MEDIANCUT).convert("RGBA")
    src = cell.load()
    dst = out.load()
    for y in range(out.height):
        for x in range(out.width):
            if src[x, y][3] < 110:
                dst[x, y] = (0, 0, 0, 0)
    return out


def shrink_int(im: Image.Image, factor: int) -> Image.Image:
    """整数倍 NEAREST 缩小，保住像素格。"""
    return im.resize((max(1, im.width // factor), max(1, im.height // factor)),
                     Image.NEAREST)


def anchor_x(cell: Image.Image) -> float:
    """横向锚点 = 顶部 30% 行内不透明像素的重心（头盔，最稳）。

    之前按整帧包围盒居中：每帧手/腿伸出的宽度不同，包围盒一变人就左右
    被推一下，循环起来就是「来回晃动」（用户 2026-12-02 指出）。
    """
    px = cell.load()
    h = cell.height
    sx = n = 0
    for y in range(0, max(1, int(h * 0.3))):
        for x in range(cell.width):
            if px[x, y][3] > 110:
                sx += x
                n += 1
    return (sx / n) if n else cell.width / 2


def main(src: str) -> int:
    raw = Image.open(src).convert("RGBA")
    # pixeltool 导出的图多半**自带透明通道**（这里 convert 成 RGB 会变全黑，
    # 实测踩过一次）。有透明通道就直接用，没有才按键控背景色处理。
    if raw.getchannel("A").getextrema()[0] < 250:
        keyed = raw
        scale_src = raw
        print("检测到透明通道，直接使用")
    else:
        bg = bg_color(raw)
        keyed = key_background(raw, bg)
        scale_src = raw
        print("背景色", bg)
    scale = detect_scale(scale_src, (0, 0, 0))
    print("放大倍数", scale, "尺寸", raw.size)

    segs = segment(keyed)
    segs = [s for s in segs if s[1] - s[0] > 60]
    if len(segs) > 6:
        segs = sorted(segs, key=lambda s: s[1] - s[0], reverse=True)[:6]
        segs.sort()
    print("切出帧数", len(segs), segs)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # 先清掉上一轮的帧：残留文件会被下游 walk-*.png 通配加载，
    # 旧帧里有全透明的空帧 → 动画循环里人消失 2 帧，表现为「一闪一闪」。
    for old in OUT_DIR.glob("walk-*.png"):
        old.unlink()
    palette = source_palette(keyed)
    print("源图主色", palette)
    raw_frames, anchors = [], []
    for i, (x0, x1) in enumerate(segs):
        cell = keyed.crop((x0, 0, x1, keyed.height))
        bbox = cell.getbbox()
        if bbox:
            cell = cell.crop(bbox)
        small = normalize(cell, palette)
        raw_frames.append(small)
        anchors.append(anchor_x(small))

    # **出图即对齐**：所有帧画在同一个画布上，头盔重心对齐到画布中线、
    # 脚底对齐到画布底线。之前存的是各自的紧包围盒，每帧宽高不同，
    # 贴上屏按各自宽度居中，伸腿的那几帧就被横推一下 → 走路一闪一闪。
    W = max(f.width for f in raw_frames) + 8
    H = max(f.height for f in raw_frames) + 2
    cx = W // 2
    frames = []
    for i, (f, ax) in enumerate(zip(raw_frames, anchors)):
        c = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        c.alpha_composite(f, (cx - int(round(ax)), H - f.height - 1))
        frames.append(c)
        c.save(OUT_DIR / f"walk-{i:02d}.png")
    anchors = [cx] * len(frames)

    # 统一画布已经对齐过了，直接横向拼接
    sheet = Image.new("RGBA", (W * len(frames), H), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        sheet.alpha_composite(f, (i * W, 0))
    sheet.save(ROOT / "preview" / "astro-walk-extracted.png")
    # 预览按整数倍缩小（原生 ~640 高，缩 12 倍约 53px，接近场景里的尺寸）
    div = max(1, sheet.height // 56)
    Z = 6
    big = shrink_int(sheet, div).resize(
        (sheet.width // div * Z, sheet.height // div * Z), Image.NEAREST)
    big.save(ROOT / "preview" / "astro-walk-extracted-zoom.png")
    # 顺带出一版 GIF 看循环（用缩小后的帧，原生 640 高直接出 GIF 会爆）
    small_frames = [shrink_int(f, div) for f in frames]
    sw, sh_ = max(f.width for f in small_frames) + 4, max(
        f.height for f in small_frames) + 2
    Z2 = 6
    bgc = Image.new("RGBA", (sw * Z2, sh_ * Z2), (196, 186, 176, 255))
    gif_frames = []
    for f, ax in zip(small_frames, anchors):
        c = bgc.copy()
        s = f.resize((f.width * Z2, f.height * Z2), Image.NEAREST)
        ox = (sw * Z2) // 2 - int(round(ax / div)) * Z2
        c.alpha_composite(s, (ox, sh_ * Z2 - s.height - Z2))
        gif_frames.append(c.convert("P", palette=Image.ADAPTIVE, colors=64))
    gif_frames[0].save(ROOT / "preview" / "astro-walk.gif", save_all=True,
                       append_images=gif_frames[1:], duration=90, loop=0)
    print("单帧尺寸(原生)", [(f.width, f.height) for f in frames], "缩小倍数", div)
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python tools/extract_astro_walk.py <源图>")
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
