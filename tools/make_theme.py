# -*- coding: utf-8 -*-
"""按用户认可的那张参考图，程序化生成主题素材：海面基底 + 沙纹理。

## 为什么不用 AI 出图

AI 给的是一张「照片感的图」，压成像素风后颜色是被量化出来的，暖米黄出不来、
青绿也偏。颜色只能量、不能猜。

色板是从 `assets/overlay/beach-source.png`（用户明确说「这张的大海和沙滩是我
喜欢的」）里**逐个像素量出来**的：

    海面底色   (53,168,154)   出现率 3.5%，是整片海的基调
    浪体亮色   (74,183,162)   ≈ 底色 +20
    浪心亮色   (102,199,176)  ≈ 底色 +50
    浪花短划   (170,226,206) / (212,240,226)
    沙底       (253,219,165)  量出来和我原来用的 SAND_LIGHT 一模一样
    沙暗颗粒   (245,200,139)

## 第一版为什么丑（重要，别再犯）

第一版拿 Bayer 抖动去铺「深浅斑块」，结果整屏是**印刷网点**：海面像迷彩布，
沙滩像脏噪点。参考图里根本没有渐变抖动，它的结构是三样东西：

  1. 大块**平涂**软浪（不是渐变），边缘是 8–16px 的**硬阶梯**；
  2. 浪尖上有**不规则白色短划**，跟着阶梯走折线，长短随机、带缺口；
  3. 除此之外一律干净——没有横纹、没有网点、没有满屏反光点。

所以这一版：**全程不平滑、不抖动**，只做「台阶化」的色块堆叠 + 顶边短划。

## 产出

    assets/sea/ocean-warm-02.png   1920×1080 纯海面（4px 方块）
    assets/sea/sand-warm-02.png    512×512 沙地贴片（可镜像平铺）

两张都是「先按逻辑尺寸画，再 ×4 NEAREST 放大」，颗粒和场景完全一致。

    .venv\\Scripts\\python.exe tools\\make_theme.py
    .venv\\Scripts\\python.exe tools\\make_theme.py --block 4 --seed 3
"""
from __future__ import annotations

import argparse
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageChops, ImageDraw  # noqa: E402

# ── 色板：从参考图量出来的，不是猜的 ────────────────────────────────────
# 整张图海面（排除沙滩浪花）逐像素统计：
#   最暗 10%  (53,168,154)   中位 (79,187,161)   最亮 10% (126,205,171)
#   均值      (87,187,161)   亮度峰在 G180–199 占 49%
# 结论：**基调是中间调 (86,190,163)**，暗色只占一小片、亮色也只占两三成。
# 第一版把 (53,168,154) 当底色铺满全屏 → 暗色占了七成，自然发闷不清透。
# 第二版又把明暗各铺一半 → 变成海洋迷彩。清透的关键是「底占大头、明暗都是点缀」。
SEA_BASE = (86, 190, 163)      # 基调（占九成）
SEA_BASE_TINT = (90, 193, 166)  # 水下略亮处（只 +4，几乎看不出）
SEA_BASE_DIM = (82, 187, 160)   # 水下略暗处
SEA_LIGHT = (126, 206, 174)     # 波纹线
SEA_CORE = (150, 216, 192)      # 浪尖
SEA_DARK = (62, 174, 158)       # 暗涌（未用，留档）
FOAM_MID = (206, 238, 224)      # 浪花（次级）
FOAM_HI = (234, 247, 239)       # 浪花（高光）

SAND_LIGHT = (253, 219, 165)  # 沙底
SAND_DIM = (250, 212, 157)    # 沙的暗斑（只暗一档，暗两档就成污渍）
SAND_DRY = (245, 200, 139)    # 沙颗粒
SAND_PALE = (254, 229, 183)   # 沙脊高光
SAND_DARK = (200, 150, 90)    # 小石子

# 台阶化步长（逻辑格）。参考图的阶梯约 10–16 屏幕像素，÷4 后是 2–4 逻辑格；
# 取 2 保证了是 4 的倍数关系不出现半格，同时阶梯足够明显。
STAIR = 2


def _stairs(mask: Image.Image, step: int = STAIR) -> Image.Image:
    """把掩膜台阶化：先按 step 抽样，再 NEAREST 放大回原尺寸。

    这是全篇唯一让它「像像素画」的地方。不做台阶化，曲线边就是抗锯齿的
    圆滑过渡，放大 4 倍后是一圈毛边，完全不像参考图里那种方块棱角。
    """
    w, h = mask.size
    sw, sh = max(1, w // step), max(1, h // step)
    return mask.resize((sw, sh), Image.NEAREST).resize((w, h), Image.NEAREST)


def _noise(w: int, h: int, seed: int, cells: int,
           stretch: float = 2.0) -> Image.Image:
    """二维值噪声，**横向拉长** stretch 倍。

    拉长是关键：水纹是横着走的。等比噪声阈值化出来是一堆圆疙瘩，看着像水里
    的石头；横向拉长之后才是「一片片长条状的水色变化」。
    注意列数要除 stretch 而不是乘——除才是「列更少 → 每格更宽 → 横向拉长」。
    """
    sw = max(2, int(w / (cells * stretch)))
    sh = max(2, int(h / cells))
    small = Image.frombytes("L", (sw, sh), random.Random(seed).randbytes(sw * sh))
    return small.resize((w, h), Image.BICUBIC)


def _pct(img: Image.Image, p: float) -> int:
    """按面积分位取阈值（纯 PIL，不用 numpy）。p=0.72 表示 72% 的像素低于它。"""
    hist = img.histogram()
    total = sum(hist)
    acc = 0
    for v, n in enumerate(hist):
        acc += n
        if acc >= total * p:
            return v
    return 255


def _stairs(mask: Image.Image, step: int = STAIR) -> Image.Image:
    """把掩膜台阶化：先按 step 抽样，再 NEAREST 放大回原尺寸。

    这是全篇唯一让它「像像素画」的地方。不做台阶化，噪声边就是抗锯齿的
    软过渡，放大 4 倍后是一圈毛边，完全不像参考图里那种方块棱角。
    """
    w, h = mask.size
    sw, sh = max(1, w // step), max(1, h // step)
    return mask.resize((sw, sh), Image.NEAREST).resize((w, h), Image.NEAREST)


def _ripple(w: int, h: int, rng: random.Random, y0: float,
            amp: float, thick: int) -> list[tuple[int, int]]:
    """一条横贯左右的波纹折线：正弦叠加，返回逐列 (x, y)。

    参考图的海面本质上是**平涂 + 细长浅色波纹线**，像等高线一样一道道横着
    游过去。之前几版一直在做「大色块/大浪带」，方向就错了——那是迷彩的思路。

    波长要长：主项给一条跨屏 1/3 的缓弧，只在上面叠两三个短项做小抖动。
    全是中频项时，每条线都是一样密的小波浪，看着像绕线而不是水纹。
    """
    big_f = rng.uniform(0.0035, 0.0085)      # 跨屏 1/2 – 1 条
    terms = [(big_f, amp * rng.uniform(0.7, 1.0), rng.uniform(0, 6.283)),
             (rng.uniform(0.012, 0.026), amp * rng.uniform(0.15, 0.35),
              rng.uniform(0, 6.283)),
             (rng.uniform(0.040, 0.080), amp * rng.uniform(0.05, 0.12),
              rng.uniform(0, 6.283))]
    pts = []
    for x in range(w):
        y = y0
        for f, a, ph in terms:
            y += a * math.sin(f * x + ph)
        for k in range(thick):
            pts.append((x, int(round(y)) + k))
    return pts


def ocean(logical: tuple[int, int], seed: int = 1) -> Image.Image:
    """纯海面：平底色 + 极淡大起伏 + 细长波纹线 + 线上白划。

    配比照参考图：基调占九成，浅色波纹线只有几个百分点，白划不到 0.5%。
    清透的来路不是「多加细节」，而是「底色干净 + 细节细而少」。
    """
    w, h = logical
    rng = random.Random(seed)

    img = Image.new("RGB", (w, h), SEA_BASE)

    # 1) 极淡的大块起伏：只 ±4，人看得出「水下有深浅」但绝不抢戏
    fld = _noise(w, h, seed, 26, stretch=2.3)
    t_hi, t_lo = _pct(fld, 0.82), _pct(fld, 0.18)
    img.paste(Image.new("RGB", (w, h), SEA_BASE_TINT),
              mask=_stairs(fld.point(lambda v: 255 if v >= t_hi else 0)))
    img.paste(Image.new("RGB", (w, h), SEA_BASE_DIM),
              mask=_stairs(fld.point(lambda v: 255 if v <= t_lo else 0)))

    # 2) 波纹线：按纵向槽位放，但**不是每槽都有**、抖动给到 ±13%。
    #    每个槽都放一条会得到等间距的横格纸；随机跳过两三槽才像水面。
    light = Image.new("L", (w, h), 0)
    dl = ImageDraw.Draw(light)
    slots = rng.randint(6, 7)
    for i in range(slots):
        if rng.random() < 0.28:
            continue
        y0 = h * (i + 0.5) / slots + rng.uniform(-h * 0.13, h * 0.13)
        amp = rng.uniform(5, 20)
        thick = rng.choices((1, 2, 2, 3), weights=(4, 4, 3, 1))[0]
        n_par = rng.choices((1, 2, 3), weights=(5, 3, 1))[0]
        gap = rng.uniform(3, 9)
        for j in range(n_par):
            for x, y in _ripple(w, h, rng, y0 + j * (thick + gap), amp, thick):
                if 0 <= y < h:
                    dl.point((x, y), 255)

    # 3) 线上白划：只在波纹线上连笔。逐格检查掩膜，一旦离开线就断——
    #    否则短划会浮在空水上，像撒了一把纸屑而不是水光。
    foam = Image.new("L", (w, h), 0)
    df = ImageDraw.Draw(foam)
    lp = light.load()
    for _ in range(int(w * 2.4)):
        x = rng.randrange(w)
        y = rng.randrange(h)
        if not lp[x, y]:
            continue
        slope = rng.choice((-1, 0, 0, 1))
        ln = rng.randint(2, 9)
        for i in range(ln):
            xx, yy = x + i, y + (i // 3) * slope
            if not (0 <= xx < w and 0 <= yy < h):
                break
            if not lp[xx, yy]:
                break
            df.point((xx, yy), 255)

    img.paste(Image.new("RGB", (w, h), SEA_LIGHT), mask=light)
    img.paste(Image.new("RGB", (w, h), FOAM_MID), mask=foam)

    # 4) 零星几笔更亮的高光，压在波纹线上，做出「水在闪」的层次
    hi = Image.new("L", (w, h), 0)
    dh = ImageDraw.Draw(hi)
    for _ in range(26):
        x = rng.randrange(w)
        y = rng.randrange(h)
        if not lp[x, y]:
            continue
        dh.line([(x, y), (min(w - 1, x + rng.randint(2, 5)), y)], fill=255)
    img.paste(Image.new("RGB", (w, h), FOAM_HI), mask=hi)
    return img


def sand(logical: tuple[int, int], seed: int = 2) -> Image.Image:
    """沙地：米底 + 大块斑驳 + 稀疏驼色沙粒 + 淡沙脊 + 零星小石子。

    参考图的沙并不是纯色：有一片片**略深一档的斑**（被风吹出来的干湿差）和
    几条更亮的沙脊，再撒一点点深点。完全没有斑驳会显得像塑料板；
    斑驳掺太多又会像脏泥——所以斑只用「暗一档 + 亮一档」两色，不抖动。
    """
    w, h = logical
    rng = random.Random(seed)

    # 1) 大块斑驳：低频噪声阈值化，横向拉长，约三成面积
    img = Image.new("RGB", (w, h), SAND_LIGHT)
    fld = _noise(w, h, seed + 3, 5, stretch=2.2)
    img.paste(Image.new("RGB", (w, h), SAND_DIM),
              mask=fld.point(lambda v, t=_pct(fld, 0.56): 255 if v <= t else 0))
    img.paste(Image.new("RGB", (w, h), SAND_PALE),
              mask=fld.point(lambda v, t=_pct(fld, 0.90): 255 if v >= t else 0))

    px = img.load()

    # 2) 沙粒：单格深驼，0.9%，取模保证跨边界也平铺
    for _ in range(int(w * h * 0.009)):
        px[rng.randrange(w), rng.randrange(h)] = SAND_DRY

    # 3) 沙脊淡弧：横向 1px、长 6–26，颜色只比底色亮一点点
    for _ in range(max(2, w * h // 1400)):
        x0, y0 = rng.randrange(w), rng.randrange(h)
        for i in range(rng.randint(6, 26)):
            px[(x0 + i) % w, (y0 + i // 7) % h] = SAND_PALE

    # 3) 小石子：2×1 深驼，密度极低
    for _ in range(max(2, w * h // 2200)):
        x, y = rng.randrange(w), rng.randrange(h)
        for dx in (0, 1):
            px[(x + dx) % w, y] = SAND_DARK
    return img


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--block", type=int, default=4)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--outdir", default="assets/sea")
    args = ap.parse_args()

    out = ROOT / args.outdir
    out.mkdir(parents=True, exist_ok=True)
    b = max(1, args.block)

    # 海面：逻辑 480×270 → ×4 = 1920×1080，和主屏一致
    lw, lh = 1920 // b, 1080 // b
    sea = ocean((lw, lh), args.seed).resize((lw * b, lh * b), Image.NEAREST)
    p1 = out / "ocean-warm-02.png"
    sea.save(p1)
    print(f"{p1.relative_to(ROOT)}  {sea.size}  逻辑 {lw}×{lh}")

    # 沙：128 逻辑格 → 512px 贴片
    sand_l = 128
    sd = sand((sand_l, sand_l), args.seed + 1).resize((sand_l * b, sand_l * b),
                                                     Image.NEAREST)
    p2 = out / "sand-warm-02.png"
    sd.save(p2)
    print(f"{p2.relative_to(ROOT)}  {sd.size}  逻辑 {sand_l}×{sand_l}")

    # 拼一张对比图：上=新海面缩略，中=参考图海面 1:1，下=沙
    ref = ROOT / "assets" / "overlay" / "beach-source.png"
    prev = Image.new("RGB", (1920, 1080))
    prev.paste(sea, (0, 0))
    prev.save(ROOT / "preview" / "theme-sea-new.png")
    if ref.exists():
        r = Image.open(ref).convert("RGB").crop((0, 0, 1920, 1080)) \
            if Image.open(ref).width >= 1920 else Image.open(ref).convert("RGB")
        prev2 = Image.new("RGB", (1920, r.height * 2 + 8), (0, 0, 0))
        prev2.paste(sea.resize((1920, 1080)), (0, 0))
        prev2.paste(r, (0, 1088))
        prev2.save(ROOT / "preview" / "theme-compare.png")

    sheet = Image.new("RGB", (sd.width * 3 + 16, sd.height), (0, 0, 0))
    for i in range(3):
        sheet.paste(sd, (i * (sd.width + 8), 0))
    sheet.save(ROOT / "preview" / "theme-sand-tile.png")
    print("已输出 preview/theme-sea-new.png、preview/theme-compare.png、"
          "preview/theme-sand-tile.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
