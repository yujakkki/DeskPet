# -*- coding: utf-8 -*-
"""海面基底候选：只出图，不改管线。

用户的判断（2026-11-27 14:24）：
- 参考图其实**没有明显的深浅**，而且我加的波纹线太多，把视线打断了；
- 早先那版（`preview/warm.png`）的海面反而更好——有深浅、有颜色变化；
- 但整体还是「不清透」。

所以这一轮只做一件事：**用大尺度的明暗/水色变化造深度，一条线条都不画。**

## 深度的三种做法（各出一个候选）

    A 对角渐变   从浅薄荷一路过渡到深青，像站在浅滩往深水看
    B 柔斑       中调底 + 两三块极软的大斑（浅滩/深沟），边缘完全不硬
    C 泻湖       中调底 + 几片巨大的浅水圆域 + 一片深沟，像水下地形
    D 极浅       整体最亮、变化最小，主打「清」

四张都是逻辑 480×270 画完 ×4 NEAREST，和场景同一个颗粒。

    .venv\\Scripts\\python.exe tools\\try_ocean.py
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageChops, ImageDraw, ImageFilter  # noqa: E402

BLOCK = 4
LW, LH = 1920 // BLOCK, 1080 // BLOCK

# 一条从浅到深的水色梯子。参考图量出来的是中段 (86,190,163)，
# 上下各延伸到「浅滩薄荷」和「深沟青」，才有纵深。
SHALLOW = (176, 232, 210)
LIGHT = (132, 215, 188)
MID = (98, 197, 170)
DEEP = (68, 176, 152)
DEEPER = (52, 156, 138)
GLINT = (196, 236, 220)


def _flat(size, color):
    return Image.new("RGB", size, color)


def _diag_mask(w: int, h: int, mix: float = 0.5,
               flip_x: bool = False) -> Image.Image:
    """对角方向的线性渐变（0..255），纯 PIL，无 numpy。

    不能用 `rotate()`：`expand=False` 会把四角旋出画面，边缘出现一条硬折痕。
    正解是纵向渐变和横向渐变**相加再取均值** —— 得到的就是平滑对角坡。
    """
    v = Image.linear_gradient("L").resize((w, h), Image.BICUBIC)
    hz = Image.linear_gradient("L").rotate(-90, expand=True).resize(
        (w, h), Image.BICUBIC)
    if flip_x:
        hz = hz.transpose(Image.FLIP_LEFT_RIGHT)
    return Image.blend(v, hz, mix)


def _soft_blobs(w: int, h: int, spots, blur: int = 0) -> Image.Image:
    """若干椭圆叠成的极软权重图。

    spots = [(cx, cy, rx, ry, weight), ...]，weight 0..255。
    每个椭圆用「画实心 → 缩到 1/8 再 BICUBIC 放大」做出平滑的径向衰减，
    边缘完全不硬 —— 这是和「阈值化成色块」的根本区别。
    """
    acc = Image.new("L", (w, h), 0)
    for cx, cy, rx, ry, wt in spots:
        small_w, small_h = max(4, w // 8), max(4, h // 8)
        layer = Image.new("L", (small_w, small_h), 0)
        d = ImageDraw.Draw(layer)
        d.ellipse([(cx - rx) / 8, (cy - ry) / 8,
                   (cx + rx) / 8, (cy + ry) / 8], fill=wt)
        layer = layer.filter(ImageFilter.GaussianBlur(3))
        acc = ImageChops.add(acc, layer.resize((w, h), Image.BICUBIC))
    if blur:
        acc = acc.filter(ImageFilter.GaussianBlur(blur))
    return acc


def _blend(base: Image.Image, color, mask: Image.Image) -> Image.Image:
    return Image.composite(_flat(base.size, color), base, mask)


def _glints(img: Image.Image, rng: random.Random, n: int,
            mask: Image.Image | None = None,
            color: tuple[int, int, int] = GLINT) -> None:
    """极稀的短划微光。

    颜色必须只比水亮一线（浅青），**不能用白**：没有浪形做依附的白色短划，
    看起来就是撒了一把雪 / 一根根划痕，而不是水光。
    """
    d = ImageDraw.Draw(img)
    mp = mask.load() if mask else None
    w, h = img.size
    placed = 0
    tries = 0
    while placed < n and tries < n * 40:
        tries += 1
        x, y = rng.randrange(w), rng.randrange(h)
        if mp is not None and mp[x, y] < 128:
            continue
        d.line([(x, y), (min(w - 1, x + rng.randint(1, 3)), y)], fill=color)
        placed += 1


def var_a(seed: int = 1) -> Image.Image:
    """A 对角渐变：浅薄荷 → 深青，不要任何形状。"""
    rng = random.Random(seed)
    w, h = LW, LH
    img = _flat((w, h), LIGHT)
    m = _diag_mask(w, h, mix=0.5)
    # 三段缓过渡：浅 → 中 → 深，每段都留很宽的搭接区，不然会看出分界
    img = _blend(img, MID, m.point(lambda v: max(0, min(255, (v - 60) * 2))))
    img = _blend(img, DEEP, m.point(lambda v: max(0, (v - 175) * 4)))
    img = _blend(img, SHALLOW, m.point(lambda v: max(0, 130 - v) * 2))
    # 一层极低幅度的软斑，破掉渐变的机械感
    soft = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randrange(h), rng.randint(120, 200),
         rng.randint(60, 110), 80) for _ in range(4)
    ], blur=6)
    img = _blend(img, SHALLOW, soft.point(lambda v: max(0, v - 80)))
    _glints(img, rng, 26)
    return img


def var_b(seed: int = 2) -> Image.Image:
    """B 柔斑：中调底 + 两三块极软的大斑。最接近 warm.png 的气质但干净。"""
    rng = random.Random(seed)
    w, h = LW, LH
    img = _flat((w, h), MID)
    light = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randrange(h), rng.randint(150, 240),
         rng.randint(70, 130), 150) for _ in range(3)
    ], blur=4)
    img = _blend(img, LIGHT, light)
    pale = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randrange(h), rng.randint(80, 140),
         rng.randint(40, 80), 110) for _ in range(2)
    ], blur=4)
    img = _blend(img, SHALLOW, pale.point(lambda v: max(0, v - 90)))
    deep = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randrange(h), rng.randint(140, 220),
         rng.randint(70, 120), 130) for _ in range(2)
    ], blur=4)
    img = _blend(img, DEEP, deep.point(lambda v: max(0, v - 60)))
    _glints(img, rng, 22)
    return img


def var_c(seed: int = 3) -> Image.Image:
    """C 泻湖：巨大的浅水圆域 + 一片深沟，读起来像水下地形。"""
    rng = random.Random(seed)
    w, h = LW, LH
    img = _flat((w, h), MID)
    # 大片浅水（占大半屏），从浅到更浅叠两层
    sh1 = _soft_blobs(w, h, [
        (rng.randint(w // 5, w * 4 // 5), rng.randint(h // 4, h * 3 // 4),
         rng.randint(220, 320), rng.randint(100, 160), 200) for _ in range(2)
    ], blur=5)
    img = _blend(img, LIGHT, sh1)
    sh2 = _soft_blobs(w, h, [
        (rng.randint(w // 4, w * 3 // 4), rng.randint(h // 3, h * 2 // 3),
         rng.randint(120, 190), rng.randint(55, 95), 190) for _ in range(2)
    ], blur=5)
    img = _blend(img, SHALLOW, sh2.point(lambda v: max(0, v - 60)))
    # 一条深沟，压回去，才有「深」的对比（只一条，压过头就发闷）
    tr = _soft_blobs(w, h, [
        (rng.randint(0, w), rng.randint(h // 3, h * 2 // 3),
         rng.randint(240, 340), rng.randint(60, 90), 150)
    ], blur=7)
    img = _blend(img, DEEP, tr.point(lambda v: max(0, v - 30)))
    _glints(img, rng, 22)
    return img


def var_d(seed: int = 4) -> Image.Image:
    """D 极浅：整体最亮、变化最小，主打「清」。"""
    rng = random.Random(seed)
    w, h = LW, LH
    img = _flat((w, h), LIGHT)
    pale = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randrange(h), rng.randint(180, 260),
         rng.randint(90, 140), 120) for _ in range(3)
    ], blur=6)
    img = _blend(img, SHALLOW, pale.point(lambda v: max(0, v - 60)))
    # 一点点更深的地方，别整片糊成一个亮度
    md = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randrange(h), rng.randint(160, 240),
         rng.randint(80, 120), 100) for _ in range(2)
    ], blur=6)
    img = _blend(img, MID, md.point(lambda v: max(0, v - 60)))
    _glints(img, rng, 26)
    return img


# 参考图（beach-source.png）逐像素量出来的原色，一档都不改：
# 最暗10% (53,168,154) / 中位 (79,187,161) / 最亮10% (126,205,171)
REF_DEEP = (53, 168, 154)
REF_MID = (79, 187, 161)
REF_LIGHT = (126, 205, 171)
REF_PALE = (150, 214, 186)
REF_GLINT = (196, 232, 216)


def var_e(seed: int = 5) -> Image.Image:
    """E 参考原色 + 深度：颜色完全照参考图，只补它缺的「深浅」。"""
    rng = random.Random(seed)
    w, h = LW, LH
    img = _flat((w, h), REF_MID)
    # 浅：大面积、软
    lt = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randrange(h), rng.randint(200, 300),
         rng.randint(90, 150), 190) for _ in range(3)
    ], blur=5)
    img = _blend(img, REF_LIGHT, lt)
    pl = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randrange(h), rng.randint(110, 180),
         rng.randint(50, 90), 170) for _ in range(2)
    ], blur=5)
    img = _blend(img, REF_PALE, pl.point(lambda v: max(0, v - 55)))
    # 深：一两条沟，压出纵深感，但只压到参考图的最暗档，不要更暗
    dp = _soft_blobs(w, h, [
        (rng.randrange(w), rng.randint(h // 3, h), rng.randint(240, 340),
         rng.randint(70, 110), 150) for _ in range(2)
    ], blur=7)
    img = _blend(img, REF_DEEP, dp.point(lambda v: max(0, v - 35)))
    _glints(img, rng, 22, color=REF_GLINT)
    return img


def _caustics(img: Image.Image, rng: random.Random, n: int = 11,
              color=REF_PALE) -> None:
    """水下的柔光斑：小、软、极低对比。

    这是「细节」里最不容易出错的一类 —— 它没有边、没有方向，只是在明暗上
    加一点点起伏，看着像阳光透到水底的斑。放大 4 倍后是软过渡，不会打断视线。
    """
    w, h = img.size
    for _ in range(n):
        cx, cy = rng.randrange(w), rng.randrange(h)
        rx, ry = rng.randint(16, 44), rng.randint(8, 20)
        layer = Image.new("L", (max(4, w // 6), max(4, h // 6)), 0)
        d = ImageDraw.Draw(layer)
        d.ellipse([(cx - rx) / 6, (cy - ry) / 6,
                   (cx + rx) / 6, (cy + ry) / 6], fill=70)
        layer = layer.filter(ImageFilter.GaussianBlur(2))
        img.paste(_flat((w, h), color),
                  mask=layer.resize((w, h), Image.BICUBIC))


def _short_ripples(img: Image.Image, rng: random.Random, n: int = 90,
                   color=REF_GLINT) -> None:
    """短波纹：长 4–12 格、厚 1 格、带轻微起伏，**互相不连成线**。

    为什么不做长线：长线横贯全屏的时候，视线会被切成一条条；
    短划散布才是「水面上有东西在动」，而不是「画了几条线」。
    """
    d = ImageDraw.Draw(img)
    w, h = img.size
    for _ in range(n):
        x, y = rng.randrange(w), rng.randrange(h)
        ln = rng.randint(4, 12)
        slope = rng.choice((-1, 0, 0, 0, 1))
        for i in range(ln):
            xx = x + i
            if not 0 <= xx < w:
                break
            yy = y + (i // 4) * slope
            if 0 <= yy < h:
                d.point((xx, yy), color)


def var_e2(seed: int = 6) -> Image.Image:
    """E + 细节：柔光斑 + 短波纹。仍然没有任何横贯全屏的线。"""
    rng = random.Random(seed)
    img = var_e(seed)
    _caustics(img, rng, 11)
    _short_ripples(img, rng, 95)
    _glints(img, rng, 34, color=REF_GLINT)
    return img


def var_e3(seed: int = 7) -> Image.Image:
    """E + 更多细节：光斑更多、短波纹更密，接近参考图的信息量。"""
    rng = random.Random(seed)
    img = var_e(seed)
    _caustics(img, rng, 18, color=REF_PALE)
    _short_ripples(img, rng, 170)
    # 一部分短波纹再加深一档，做出两三层
    _short_ripples(img, rng, 55, color=REF_PALE)
    _glints(img, rng, 40, color=REF_GLINT)
    return img


# 短波纹专用色：只比水亮一线。用 REF_GLINT 会变成粉笔灰，用正弦会变成蚯蚓。
RIPPLE = (204, 240, 223)
RIPPLE_TIP = (236, 250, 243)


def _dash(img: Image.Image, x0: int, y0: int, ln: int, step: int,
          color) -> None:
    """一条近水平的短划：只在中间错一格，不做正弦。

    正弦在 10 格的长度上会画出 2–3 个弯，放大 4 倍就是一根小蚯蚓。
    真实的水面短划基本是平的，最多错一格 —— 有那一步就够像水了。
    """
    d = ImageDraw.Draw(img)
    w, h = img.size
    half = ln // 2
    for i in range(ln):
        xx = x0 + i
        if not 0 <= xx < w:
            continue
        yy = y0 + (step if i >= half else 0)
        if 0 <= yy < h:
            d.point((xx, yy), color)


def _dash_group(img: Image.Image, rng: random.Random, cx: int, cy: int) -> None:
    """一组短划：3–7 条挤在一个小范围里，走向大致一致。

    散落的单条是「杂点」，挤成一组才是「一片水纹」。分组是这一版的关键。
    """
    n = rng.randint(3, 7)
    step = rng.choice((-1, 0, 0, 1))
    for _ in range(n):
        x = cx + rng.randint(-34, 20)
        y = cy + rng.randint(-14, 14)
        ln = rng.randint(6, 14)
        _dash(img, x, y, ln, step, RIPPLE)
        if rng.random() < 0.3:
            _dash(img, x + rng.randint(2, 6), y - 1, rng.randint(3, 6),
                  step, RIPPLE_TIP)


def _soft_shimmer(img: Image.Image, rng: random.Random, n: int) -> None:
    """细长的柔光带：水下光斑的拉长版，最长也不到 1/4 屏宽。"""
    w, h = img.size
    for _ in range(n):
        cx, cy = rng.randrange(w), rng.randrange(h)
        rx, ry = rng.randint(40, 95), rng.randint(9, 20)
        layer = Image.new("L", (max(4, w // 6), max(4, h // 6)), 0)
        d = ImageDraw.Draw(layer)
        d.ellipse([(cx - rx) / 6, (cy - ry) / 6,
                   (cx + rx) / 6, (cy + ry) / 6], fill=34)
        layer = layer.filter(ImageFilter.GaussianBlur(2))
        img.paste(_flat((w, h), REF_PALE),
                  mask=layer.resize((w, h), Image.BICUBIC))


def var_e5(seed: int = 9) -> Image.Image:
    """E + 分组短划 + 细长柔光。细节够，仍然没有一条线横贯全屏。"""
    rng = random.Random(seed)
    img = var_e(seed)
    _caustics(img, rng, 8, color=REF_PALE)
    _soft_shimmer(img, rng, 12)
    for _ in range(20):
        _dash_group(img, rng, rng.randrange(LW), rng.randrange(LH))
    _glints(img, rng, 14, color=RIPPLE_TIP)
    return img


VARS = [
    ("A-对角渐变", var_a),
    ("B-柔斑", var_b),
    ("C-泻湖", var_c),
    ("D-极浅", var_d),
    ("E-参考原色", var_e),
    ("E2-参考+细节", var_e2),
    ("E3-参考+更多细节", var_e3),
    ("E5-分组短划", var_e5),
]


def main() -> int:
    out = ROOT / "assets" / "sea"
    out.mkdir(parents=True, exist_ok=True)
    prev = ROOT / "preview"
    prev.mkdir(exist_ok=True)

    made = []
    for i, (name, fn) in enumerate(VARS):
        logi = fn(seed=i + 1)
        big = logi.resize((LW * BLOCK, LH * BLOCK), Image.NEAREST)
        p = out / f"cand-{chr(65 + i)}.png"
        big.save(p)
        # E5（分组短划）是定稿版，同时写到正式文件名
        if fn is var_e5:
            big.save(out / "ocean-open-01.png")
            print(f"  → 定稿 {out / 'ocean-open-01.png'}")
        print(f"{p.relative_to(ROOT)}  {big.size}  {name}")
        made.append((name, p, big))

    # 一张总览：每张缩到 640 宽
    tw = 640
    th = int(tw * 1080 / 1920)
    sheet = Image.new("RGB", (8 + (tw + 8) * 2, 8 + (th + 26 + 8) * 2), (18, 20, 24))
    d = ImageDraw.Draw(sheet)
    from PIL import ImageFont
    try:
        f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 14)
    except OSError:
        f = ImageFont.load_default()
    for i, (name, _p, big) in enumerate(made):
        cx = 8 + (i % 2) * (tw + 8)
        cy = 8 + (i // 2) * (th + 26 + 8)
        d.text((cx + 4, cy + 4), name, fill=(232, 236, 240), font=f)
        sheet.paste(big.resize((tw, th), Image.LANCZOS), (cx, cy + 24))
    sheet.save(prev / "ocean-candidates.png")
    print(f"preview/ocean-candidates.png  {sheet.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
