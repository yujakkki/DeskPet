# -*- coding: utf-8 -*-
"""像素精灵：海鸥、帆船。

四层架构里第 2 层（动态层）的角色。全部**按逻辑格画**（1 格 = 4 屏幕像素），
和滩岛、浪用同一个颗粒，放大交给上层做 NEAREST。

## 为什么手写点阵而不是画形状

9×5 这种尺寸上，`ImageDraw.line` / `ellipse` 画出来的鸟一定糊成一坨；
手写点阵虽然土，但每一个像素都在控制里，3 帧动画也好对齐。

## 色板上的一条规矩

精灵是压在**亮青色水面**上的，所以：
- 海鸥用**近白 + 冷灰描边**。纯白会和水面的白划混在一起，需要一圈灰把轮廓咬出来。
- 帆船用**暖色**（赭红船身 + 米白帆）故意和海水拉开，否则一眼找不到。

    python -c "from petbot.scene.sprites import *; ..."
"""
from __future__ import annotations

from PIL import Image

# 海鸥：W 身体、G 冷灰、K 深色翼尖与轮廓
# 一条硬经验：**白鸟压在亮青水面上会消失**，因为水面本身就有近白的短水纹。
# 所以整只鸟要有一圈深色轮廓，再在下方烘一层投影（见 _with_shadow）。
GULL_PALETTE = {
    ".": (0, 0, 0, 0),
    "W": (250, 252, 251, 255),
    "G": (198, 214, 216, 255),
    "K": (58, 82, 92, 255),
}

# 三帧：翅膀抬 → 平 → 压。循环顺序 0,1,2,1，看起来才是「扇」不是「抖」。
GULL_FRAMES = [
    # 翅膀抬
    [
        "K.......K",
        ".W.....W.",
        "..W...W..",
        "...WWW...",
        "....W....",
    ],
    # 滑翔（平）
    [
        ".........",
        "K.......K",
        ".WW...WW.",
        "...WWW...",
        "....W....",
    ],
    # 翅膀压
    [
        "....W....",
        "...WWW...",
        "..W...W..",
        ".W.....W.",
        "K.......K",
    ],
]

# 俯视图专用色板：从正上方看，看到的是**甲板**和**船舷**，不是侧面。
# 甲板取暖米（和沙同色系，压在水面上才有「木头」感），船舷压深一档做轮廓，
# 桅杆和横杆用深褐。
BOAT_PALETTE = {
    ".": (0, 0, 0, 0),
    "D": (250, 238, 214, 255),   # 甲板（亮）
    "d": (226, 200, 160, 255),   # 甲板内侧/舱
    "H": (152, 84, 58, 255),     # 船舷
    "O": (196, 148, 104, 255),   # 桨（木）
    "M": (86, 64, 52, 255),      # 桅杆/横木
}

# 俯视小艇：船头在右，船尾在左，**两侧伸出桨**。
#
# 为什么一定要画桨：光画一个尖头椭圆，在 60×36 这个尺寸上看起来就是一块疤
# （试过两版，都被说「像一坨」）。俯视角度最强的提示不是船形，而是
# **左右对称伸出去的桨** —— 一眼就知道是从上往下看。
#
# 两帧只差桨的扫动方向：一帧桨往后（推水），一帧桨往前（回桨），就是划船。
BOAT_FRAMES = [
    [
        "..............O...........",
        "............O.............",
        "............O.............",
        "..........HdDDDH..........",
        ".......HDDDdDDDDdDH.......",
        ".....HDDDDDdDDDDdDDDDH....",
        "....HDDDDDDdDDDDdDDDDDDDH.",
        ".....HDDDDDdDDDDdDDDDH....",
        ".......HDDDdDDDDdDH.......",
        "..........HdDDDH..........",
        "............O.............",
        "............O.............",
        "..............O...........",
    ],
    [
        "..........O...............",
        "............O.............",
        "............O.............",
        "..........HdDDDH..........",
        ".......HDDDdDDDDdDH.......",
        ".....HDDDDDdDDDDdDDDDH....",
        "....HDDDDDDdDDDDdDDDDDDDH.",
        ".....HDDDDDdDDDDdDDDDH....",
        ".......HDDDdDDDDdDH.......",
        "..........HdDDDH..........",
        "............O.............",
        "............O.............",
        "..........O...............",
    ],
]


SHADOW = (34, 96, 104, 130)


def _with_shadow(img: Image.Image, dy: int = 1) -> Image.Image:
    """在精灵下方烘一层半透明投影。

    为什么必须烘进去：桌面是「亮青水面 + 近白短水纹」，白鸟 / 浅色甲板直接压
    上去是看不见的。一层 1 格落差的冷色投影把轮廓「咬」出来，比加描边更自然，
    也不会让精灵变脏（描边在 10px 尺度上会占掉一半像素，鸟直接变黑团）。
    """
    out = Image.new("RGBA", (img.width, img.height + dy), (0, 0, 0, 0))
    sh = Image.new("RGBA", img.size, SHADOW)
    sh.putalpha(img.getchannel("A").point(lambda a: a * 130 // 255))
    out.alpha_composite(sh, (0, dy))
    out.alpha_composite(img, (0, 0))
    return out


def _build(rows: list[str], palette: dict) -> Image.Image:
    h = len(rows)
    w = max(len(r) for r in rows)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = img.load()
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == " ":
                continue
            px[x, y] = palette.get(ch, (255, 0, 255, 255))
    return img


def gull_frames() -> list[Image.Image]:
    """海鸥 3 帧（RGBA，9×7 逻辑格 → 36×28 屏幕像素，含投影）。"""
    return [_with_shadow(_build(r, GULL_PALETTE)) for r in GULL_FRAMES]


def boat_frames() -> list[Image.Image]:
    """俯视小艇 2 帧（RGBA，26×13 逻辑格 → 104×52 屏幕像素，含投影）。"""
    return [_with_shadow(_build(r, BOAT_PALETTE)) for r in BOAT_FRAMES]


def flip(img: Image.Image) -> Image.Image:
    """朝向翻转。往左飞/开的时候用。"""
    return img.transpose(Image.FLIP_LEFT_RIGHT)


def scaled(img: Image.Image, block: int) -> Image.Image:
    """×block NEAREST 放大。给离屏预览/调试用。"""
    if block <= 1:
        return img
    return img.resize((img.width * block, img.height * block), Image.NEAREST)


__all__ = ["gull_frames", "boat_frames", "flip", "scaled"]
