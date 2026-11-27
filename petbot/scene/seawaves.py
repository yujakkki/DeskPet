# -*- coding: utf-8 -*-
"""开阔海面上的浪脊线（不是岸边那圈白浪）。

## 它长什么样

参考图里的海面不只是平涂，上面有几道**横着游过去的长浪脊**：一条深青灰的细线
（暗部），线上零散压着白点（浪花）。暗线把水面分成了「浪后面深一点 / 浪前面浅一点」，
所以它同时是**明暗的界限**。

配色是量出来的，不是猜的：

    暗部     (58, 82, 92)      浪脊的影
    最白     (250, 252, 251)   浪尖
    中间白   (245, 247, 242)   浪身
    暗白     (216, 232, 226)   浪尾

## 为什么要预烘焙

每条浪脊是整屏宽的一条曲线，每帧现算 = 480×3 次正弦 + 逐点画，太贵。
所以按「相位」预生成 K 帧，每帧是一张 480×H 的 RGBA 条带；
运行时只做 alpha_composite（一次几万像素），几乎不花钱。

**水陆遮罩烘进 alpha 里**：浪脊不能画到沙滩上。构建时就把场里「这一格是水」
写进 alpha，运行时不用再判断。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from ..overlay.field import Field

DARK = (58, 82, 92)
WHITE_HI = (250, 252, 251)
WHITE_MID = (245, 247, 242)
WHITE_DIM = (216, 232, 226)


@dataclass
class SeaWaveConfig:
    count: int = 3
    """屏幕上同时有几道浪脊。3 道就有「海是活的」的感觉，再多会乱。"""

    frames: int = 24
    """相位帧数。24 帧跑 16fps = 1.5 秒一个相位循环。"""

    amp_px: int = 22
    """浪脊起伏的幅度（屏幕像素）。"""

    wavelength_px: int = 190
    """主波长（屏幕像素）。太短会像心电图，太长就看不出是浪。"""

    band_h: int = 22
    """每条浪脊的条带高度（逻辑格）。够装下起伏就行。"""

    margin_px: int = 26
    """离岸至少这么远才画。贴岸是那圈白浪的地盘，别抢。"""


class OpenWaves:
    """开阔海面的浪脊。`draw()` 把当前帧贴到画布上并返回脏区。"""

    def __init__(self, size: tuple[int, int], fld: Field,
                 cfg: SeaWaveConfig | None = None, block: int = 4,
                 seed: int = 21):
        self.size = size
        self.cfg = cfg or SeaWaveConfig()
        self.block = block
        self.stripes: list[tuple[list[Image.Image], int]] = []
        self._build(fld, seed)

    # ------------------------------------------------------------------ 构建
    def _water_mask(self, fld: Field, y_top: int, h: int, w: int,
                    block: int) -> Image.Image:
        """这一条带里哪些列是水（L 图，255 = 可以画）。

        逐列取「带子中线处的场值」判断，比逐像素判断便宜得多，
        而且浪脊本来就只有一两像素厚，用中线代表整列完全够。
        """
        per_code = fld.cfg.span / 255.0
        need = fld.cfg.shore_code + int(round(self.cfg.margin_px / per_code))
        gw, gh = fld.img.size
        px = fld.img.load()
        mask = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(mask)
        for x in range(w):
            gx = min(gw - 1, int(x * gw / w))
            gy = min(gh - 1, int((y_top + h // 2) * gh / self.size[1]))
            if px[gx, gy] >= need:
                d.line([(x, 0), (x, h - 1)], fill=255)
        return mask

    def _build(self, fld: Field, seed: int) -> None:
        cfg = self.cfg
        w, h = self.size
        band_h = cfg.band_h
        # 每条浪脊的基准高度：按纵向分散，别叠在一起
        for i in range(cfg.count):
            y0 = int(h * (i + 1) / (cfg.count + 1))
            # 三条浪的波长错开一点，看起来才不是同一道浪复制三份
            lam = cfg.wavelength_px / self.block * (1.0 + 0.18 * (i - 1))
            k = 2 * math.pi / lam
            amp = cfg.amp_px / self.block * (0.85 + 0.25 * i)
            y_top = max(0, y0 - band_h // 2)
            water = self._water_mask(fld, y_top, band_h, w, self.block)

            frames = []
            spans = []
            for f in range(cfg.frames):
                t = f / cfg.frames * 2 * math.pi
                img = Image.new("RGBA", (w, band_h), (0, 0, 0, 0))
                px = img.load()
                for x in range(w):
                    p = k * x + t + i * 1.7
                    # 三个**不可通约**的频率叠加。只叠两个同族频率出来的还是
                    # 周期性的正弦，一眼就是机器画的；0.37 / 0.13 这种比例
                    # 会让浪脊走上好几屏才重复一次。
                    s1 = math.sin(p)
                    s2 = math.sin(p * 0.37 + 2.1)
                    s3 = math.sin(p * 0.13 + 0.7)
                    # 低频包络：让浪脊时高时低，有的地方几乎平掉
                    env = 0.55 + 0.45 * math.sin(p * 0.09 + i * 2.3)
                    yy = int(round(band_h / 2
                                   + amp * env * (s1 + 0.42 * s2)
                                   + amp * 0.55 * s3))
                    # 起伏大起来会顶出条带，裁掉就行（浪跑出带子不影响观感）
                    if yy < 3 or yy >= band_h - 1:
                        continue
                    if water.getpixel((x, yy)) == 0:
                        continue
                    # 暗部厚度 2 格：1 格在 4 倍放大后只有 4px，看着像电线；
                    # 浪脊本身是有厚度的，2 格才像「一道坡的背面」。
                    thickness = 2 if s1 > 0.55 else 1
                    for k2 in range(thickness):
                        if water.getpixel((x, yy - k2)):
                            px[x, yy - k2] = DARK + (255,)
                    # 浪花：成团出现，不按固定节拍（固定取模会变成虚线）
                    # 白沫按「簇」出现：同一段连续几格共用一个随机数，
                    # 逐格独立随机会变成均匀的胡椒点。
                    ch = (((x // 6) * 2246822519 + (f // 4) * 3266489917)
                          >> 16) & 0x3FFF
                    hv = ch / 0x3FFF
                    if s1 > -0.1 and hv > 0.38:
                        if s1 > 0.62:
                            col = WHITE_HI
                        elif s1 > 0.12:
                            col = WHITE_MID
                        else:
                            col = WHITE_DIM
                        yy2 = yy - thickness
                        if water.getpixel((x, yy2)):
                            px[x, yy2] = col + (255,)
                        # 浪尖上再加一层：白沫是有厚度的，1 格在 4 倍下只有
                        # 4px，看着像一条细线；浪高的地方必须 2 格才压得住。
                        if s1 > 0.42 and water.getpixel((x, yy2 - 1)):
                            px[x, yy2 - 1] = (WHITE_HI if hv > 0.6
                                              else WHITE_MID) + (255,)
                        if hv > 0.80 and water.getpixel((x, yy2 - 2)):
                            px[x, yy2 - 2] = WHITE_HI + (255,)
                # 只上报真正画到的那几行：整条带 22 格里有近一半是空的，
                # 全传的话每帧多搬 40% 的像素，白花钱。
                bb = img.getbbox()
                spans.append((bb[1], bb[3]) if bb else (0, 1))
                frames.append(img)
            self.stripes.append((frames, y_top, spans))

    # ------------------------------------------------------------------ 运行时
    @property
    def frame_count(self) -> int:
        return self.cfg.frames

    def draw(self, canvas: Image.Image, t: float, fps: float,
             block: int) -> list[tuple[int, int, int, int]]:
        """把当前相位的那一帧贴上去。返回各自的脏区（逻辑坐标）。"""
        if not self.stripes:
            return []
        idx = int(t * fps) % self.frame_count
        boxes = []
        for frames, y_top, spans in self.stripes:
            y0, y1 = spans[idx]
            # 裁成和脏区一样高，否则 alpha_composite 会因为尺寸不符直接报错
            strip = frames[idx].crop((0, y0, canvas.width, y1))
            box = (0, y_top + y0, canvas.width, y_top + y1)
            crop = canvas.crop(box).convert("RGBA")
            canvas.paste(Image.alpha_composite(crop, strip).convert("RGB"),
                         box[:2])
            boxes.append(box)
        return boxes


__all__ = ["SeaWaveConfig", "OpenWaves"]
