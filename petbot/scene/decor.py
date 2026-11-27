# -*- coding: utf-8 -*-
"""随机装饰层：沙滩上的贝壳、小石子、海草、海星。

四层架构里的最后一层。规矩只有一条：**只能在沙上，而且要在离水线够远的地方**。
靠水线太近会被白浪压住，压在图标底下又看不见 —— 两个都要避开。

精灵全是手写点阵，尺寸 2–5 格，和滩岛同一套颗粒。颜色从「沙＋一点偏移」取，
不用饱和色，否则在整片米沙上会像贴纸。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from PIL import Image

from ..overlay.field import Field

# 色板：全部是沙色系的邻近色，只差色相不差明度。
PALETTE = {
    ".": (0, 0, 0, 0),
    "s": (246, 226, 190, 255),   # 贝壳亮
    "S": (232, 200, 162, 255),   # 贝壳暗/纹
    "r": (222, 168, 132, 255),   # 海星
    "R": (192, 134, 100, 255),   # 海星暗
    "p": (198, 172, 138, 255),   # 石子亮
    "P": (158, 132, 100, 255),   # 石子暗
    "g": (140, 172, 104, 255),   # 海草
    "G": (98, 132, 72, 255),     # 海草暗
    "k": (120, 96, 70, 255),     # 投影/落地暗
}

SPRITES: dict[str, list[str]] = {
    "shell": [
        ".ss.",
        "sSSs",
        ".SS.",
    ],
    "shell2": [
        ".s.",
        "sSs",
        ".s.",
    ],
    "star": [
        ".r.r.",
        "rrrrr",
        ".rrr.",
        "rrrrr",
        ".r.r.",
    ],
    "pebble": [
        "pp",
        "PP",
    ],
    "pebble2": [
        ".pp.",
        "pPPp",
        ".pp.",
    ],
    "grass": [
        "g..g",
        "gG.g",
        ".GGG",
        ".gG.",
        "..G.",
    ],
    "grass2": [
        ".g.g",
        "gGgG",
        ".GG.",
        "..G.",
    ],
}


@dataclass
class DecorConfig:
    count: int = 46
    """整屏放多少个。少了看不出点缀，多了就脏。"""

    edge_margin_px: int = 12
    """离水线至少这么远才放下（屏幕像素）。太近会被白浪压住。"""

    icon_margin_px: int = 12
    """离图标外框至少这么远。

    一开始给了 46px，结果小岛的可用面积被保护圈吃光，46 个装饰只落下 2 个。
    图标本身是 76×72，岛就是围着它长的，所以只要不正好压在图标下面就够了。
    """

    seed: int = 11
    """固定种子 —— 每次重排后装饰的位置会变（因为岛变了），但同一次构建可复现。"""


def _build(rows: list[str]) -> Image.Image:
    w = max(len(r) for r in rows)
    img = Image.new("RGBA", (w, len(rows)), (0, 0, 0, 0))
    px = img.load()
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch != "." and ch in PALETTE:
                px[x, y] = PALETTE[ch]
    return img


def _sprites() -> list[Image.Image]:
    return [_build(rows) for rows in SPRITES.values()]


def scatter(small: Image.Image, fld: Field,
            rects: list[tuple[int, int, int, int]],
            cfg: DecorConfig, block: int) -> int:
    """往逻辑画布 `small` 上撒装饰，返回实际放下几个。

    `rects` 是图标外框（屏幕坐标），用来避开图标。
    """
    lw, lh = small.size
    rng = random.Random(cfg.seed)
    per_code = fld.cfg.span / 255.0
    edge_codes = int(round(cfg.edge_margin_px / per_code))
    need = fld.cfg.shore_code - edge_codes          # 码值小于它才算「够里面」
    fp = fld.img.load()
    gw, gh = fld.img.size

    # 图标保护圈换算到逻辑格
    blocked = [(l // block - cfg.icon_margin_px // block,
                t // block - cfg.icon_margin_px // block,
                r // block + cfg.icon_margin_px // block,
                b // block + cfg.icon_margin_px // block) for l, t, r, b in rects]

    sprites = _sprites()
    placed = 0
    tries = 0
    while placed < cfg.count and tries < cfg.count * 60:
        tries += 1
        x, y = rng.randrange(lw), rng.randrange(lh)
        # 场是按网格存的，换算到网格坐标再查
        gx = min(gw - 1, int(x * gw / lw))
        gy = min(gh - 1, int(y * gh / lh))
        if fp[gx, gy] >= need:
            continue
        if any(bx0 <= x <= bx1 and by0 <= y <= by1
               for bx0, by0, bx1, by1 in blocked):
            continue
        img = rng.choice(sprites)
        if x + img.width >= lw or y + img.height >= lh:
            continue
        small.paste(img, (x, y), img)
        placed += 1
    return placed


__all__ = ["DecorConfig", "scatter", "SPRITES"]
