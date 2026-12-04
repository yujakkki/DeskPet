"""动态层：沿岸滚动的浪。

四层架构里的第三层。它夹在海面和图标之间 —— 浪沿着水线走，但**不盖图标**，
所以它画在同一块壁纸层里，靠局部重绘刷新，不另开覆盖窗。

## 为什么不每帧现算

像素画的水面动画不需要连续插值，8 帧循环就是标准做法（比 60fps 更像手绘）。
所以做法是：**预先把 N 帧全算好**（每帧只是逻辑画布 480×270 的图，约 0.4MB），
运行时每帧只做两件事 —— 裁出脏区、×block NEAREST 放大、塞进 DIB。

实测单帧 3–5ms，8fps 下 CPU 占用可以忽略。

## 浪的形状从哪来

还是查那张场（`petbot/overlay/field.py`）。码值是「离岸距离」，
所以「离岸 10–16px 的一条带」天生就是一条平行于海岸线的浪 ——
不用另外算平行曲线。两个带用不同相位错开，就是两道浪先后推上来。
"""
from __future__ import annotations

from dataclasses import dataclass

from PIL import Image, ImageChops

from ..overlay.field import Field


@dataclass
class WaveConfig:
    frames: int = 8
    """循环帧数。8 帧在 8fps 下约 1 秒一个周期，像呼吸。"""

    travel_px: int = 46
    """一道浪从水线往外推进的距离（屏幕像素）。超过浅滩宽度就跑到深水里去了。"""

    width_px: int = 6
    """浪带宽度（屏幕像素）。像素画里 8px ≈ 2 个方块，够看清又不成块。"""

    phases: tuple[float, ...] = (0.0, 0.58)
    """几道浪的相位差。0.55 而不是 0.5，是故意的：完全对半会看出规律。"""

    color: tuple[int, int, int] = (245, 247, 242)
    """浪的颜色。比纯白柔一点，纯白在青绿上会跳出来。"""

    alpha_edge: float = 0.55
    """浪尾用抖动淡出，不留一条硬边。0 = 干净硬边。"""

    ease: bool = True
    """用余弦来回涌退，而不是锯齿式「推到底瞬间跳回岸边」。
    锯齿在 8 帧下会被看成闪烁，余弦才像水在呼吸。"""


def _band_lut(lo: int, hi: int) -> bytes:
    return bytes(255 if lo <= c <= hi else 0 for c in range(256))




def _noise_full(w: int, h: int, sigma: float = 90.0) -> Image.Image:
    """铺满整张的高斯白噪（0..255）。

    原来用 4×4 Bayer，浪尾抖出来是**规则棋盘格**，放大 4 倍后是一圈珠子，
    和「泡沫碎成点」完全是两回事。白噪才是不规则碎沫。
    """
    return Image.effect_noise((w, h), sigma)


def hot_strips(fld: Field, size: tuple[int, int], height: int = 48,
               reach_codes: int | None = None) -> list[tuple[int, int, int, int]]:
    """把「会有浪的区域」横切成若干条，每条给一个包围盒（逻辑坐标）。

    为什么不用一整块包围盒：桌面图标是分散的（左边一列 + 中间一堆），
    整块包围盒会横跨大半个屏幕 —— 实测占 61%，等于每帧都在重画小半屏。
    横切之后每条只覆盖真正有海岸的那一段，总量掉到 10% 上下。
    """
    lw, lh = size
    shore = fld.cfg.shore_code
    reach = min(255, reach_codes if reach_codes is not None else shore + 40)
    hot = fld.img.point(_band_lut(0, reach)).resize((lw, lh), Image.NEAREST)
    strips: list[tuple[int, int, int, int]] = []
    for top in range(0, lh, height):
        bottom = min(lh, top + height)
        bb = hot.crop((0, top, lw, bottom)).getbbox()
        if bb is None:
            continue
        strips.append((max(0, bb[0] - 2), top, min(lw, bb[2] + 2), bottom))
    return strips


def paint_wave_frame(
    img: Image.Image, fld: Field, cfg: WaveConfig, i: int,
    bayer: Image.Image | None,
) -> None:
    """把第 i 帧浪就地画到 img 上。

    `build_frames` 逐帧调用；液态变形过渡期（controller）也逐帧现算单帧，
    让浪跟着变形中的海岸线走。`bayer` 传调用方缓存的噪声图，
    避免变形期逐帧重掷导致浪尾碎沫闪烁。
    """
    shore = fld.cfg.shore_code
    per_code = fld.cfg.span / 255.0
    width_codes = max(1, int(round(cfg.width_px / per_code)))
    travel_codes = max(1, int(round(cfg.travel_px / per_code)))
    lw, lh = img.size
    foam = Image.new("RGB", (lw, lh), cfg.color)
    t = (i % cfg.frames) / cfg.frames
    for phase in cfg.phases:
        p = (t + phase) % 1.0
        if cfg.ease:
            import math
            p = 0.5 - 0.5 * math.cos(2.0 * math.pi * p)
        off = int(round(travel_codes * p))
        lo = max(0, shore + off)
        hi = min(255, lo + width_codes)

        # 尾部（朝岸一侧）用噪声打掉一半像素，才有「浪在退」的意思；
        # 前沿保持实心 —— 浪尖是硬的，浪尾是散的。
        if bayer is not None:
            tail = fld.img.point(
                _band_lut(max(0, lo - width_codes), lo - 1)
            ).resize((lw, lh), Image.NEAREST)
            dens = tail.point(lambda v: int(v * cfg.alpha_edge))
            diff = ImageChops.subtract(dens, bayer, scale=1.0, offset=127)
            img.paste(foam, mask=diff.point(lambda v: 255 if v >= 128 else 0))

        img.paste(foam, mask=fld.img.point(_band_lut(lo, hi)).resize(
            (lw, lh), Image.NEAREST))


def draw_wave_frame(
    base_small: Image.Image, fld: Field, cfg: WaveConfig, i: int,
    bayer: Image.Image | None = None,
) -> Image.Image:
    """现算单帧浪（液态变形过渡期用）。"""
    if bayer is None and cfg.alpha_edge > 0:
        bayer = _noise_full(*base_small.size)
    img = base_small.copy()
    paint_wave_frame(img, fld, cfg, i, bayer)
    return img


def build_frames(
    base_small: Image.Image,
    fld: Field,
    cfg: WaveConfig,
    block: int,
    bayer: Image.Image | None = None,
) -> tuple[list[Image.Image], list[tuple[int, int, int, int]]]:
    """预生成 N 帧。返回 (帧列表, 横条脏区列表)。

    帧是**整块逻辑画布**（480×270，约 0.4MB/帧，8 帧才 3MB），
    横条脏区由调用方在每帧上裁 —— 只更新有海岸的那几条。
    `bayer` 传入调用方缓存的噪声图，保证与 `draw_wave_frame` 用的
    是同一张：落定提交那一刻浪尾碎沫才不会突然换一副图案。
    """
    lw, lh = base_small.size
    if bayer is None and cfg.alpha_edge > 0:
        bayer = _noise_full(lw, lh)

    frames: list[Image.Image] = []
    for i in range(cfg.frames):
        img = base_small.copy()
        paint_wave_frame(img, fld, cfg, i, bayer)
        frames.append(img)

    shore = fld.cfg.shore_code
    per_code = fld.cfg.span / 255.0
    travel_codes = max(1, int(round(cfg.travel_px / per_code)))
    width_codes = max(1, int(round(cfg.width_px / per_code)))
    strips = hot_strips(fld, (lw, lh),
                        reach_codes=shore + travel_codes + width_codes + 2)
    return frames, strips
