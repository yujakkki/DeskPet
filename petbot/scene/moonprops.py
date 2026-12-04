# -*- coding: utf-8 -*-
"""月球装饰层：基地舱随机落在空地上，被环形山盖住就散成像素粒子再换地方。

坐标全部是**物理像素**（和壁纸层同一套），图片 1:1 贴上去 —— 地形是逻辑
分辨率再放大 4 倍，若装饰也画在逻辑层，293px 的图会先被压成 73px 再放大，
细节全糊。用户 2026-12-03 定：「像素大小可以不用统一」。

状态机：idle →（坑盖住）dissolve 0.55s → 空档 0.30s → 换个位置
appear 0.45s（粒子聚回）→ idle。被埋判定用坑的**几何**，与 moonactors
同一套归一化半径。
"""
from __future__ import annotations

import math
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

DISSOLVE_S = 0.55
GAP_S = 0.30
APPEAR_S = 0.45
PARTS = 420
GRAVITY = 130.0          # 物理像素 / 秒²
BURIED_R = 1.30          # 中心落入这个归一化半径就算被环形山埋了


class _Prop:
    def __init__(self, sprite: Image.Image, rng: random.Random):
        self.sprite = sprite
        self.rng = rng
        self.x = self.y = 0.0          # 脚底中心，物理坐标
        self.state = "idle"
        self.t = 0.0
        self.progress = 1.0
        self.placed = False
        self.parts: list[tuple[float, float, int, int, int, float, float]] = []
        ox, oy = -1, -1
        self.ox, self.oy = ox, oy

    # ---- 粒子：从精灵不透明像素里随机抽 ----
    def _seed_parts(self) -> None:
        a = np.array(self.sprite)[:, :, 3]
        ys, xs = np.nonzero(a > 128)
        if len(xs) == 0:
            self.parts = []
            return
        idx = self.rng.sample(range(len(xs)), min(PARTS, len(xs)))
        w, h = self.sprite.size
        px = np.array(self.sprite)
        out = []
        for i in idx:
            sx, sy = int(xs[i]), int(ys[i])
            r, g, b = (int(v) for v in px[sy, sx][:3])
            # 从精灵中心向外炸开 + 一点上抛
            dx = (sx - w / 2) / max(w, 1)
            dy = (sy - h / 2) / max(h, 1)
            sp = self.rng.uniform(28, 85)
            out.append((sx, sy, r, g, b,
                        dx * sp * 1.6, dy * sp * 1.6 - self.rng.uniform(20, 60)))
        self.parts = out

    # ---- 位置 ----
    def place(self, x: float, y: float) -> None:
        self.x, self.y = float(x), float(y)
        self.state = "appear"
        self.t = 0.0
        self.progress = 0.0
        self.placed = True
        self._seed_parts()

    def foot(self) -> tuple[float, float]:
        return self.x, self.y

    def box(self) -> tuple[int, int, int, int]:
        """当前需要重绘的物理框（含粒子外扩）。"""
        w, h = self.sprite.size
        x0 = int(self.x - w / 2) - 8
        y0 = int(self.y - h) - 8
        x1 = int(self.x + w / 2) + 8
        y1 = int(self.y) + 8
        if self.state in ("dissolve", "appear"):
            pad = int(max(60, 0.35 * max(w, h)))
            x0 -= pad
            y0 -= pad
            x1 += pad
            y1 += pad
        return (x0, y0, x1, y1)

    def step(self, dt: float, buried: bool) -> None:
        self.t += dt
        if self.state == "idle":
            if buried:
                self.state = "dissolve"
                self.t = 0.0
                self.progress = 1.0
        elif self.state == "dissolve":
            self.progress = max(0.0, 1.0 - self.t / DISSOLVE_S)
            if self.t >= DISSOLVE_S:
                self.state = "gap"
                self.t = 0.0
        elif self.state == "appear":
            self.progress = min(1.0, self.t / APPEAR_S)
            if self.t >= APPEAR_S:
                self.state = "idle"
                self.t = 0.0

    def draw_into(self, img: Image.Image, ox: int, oy: int) -> None:
        """画到局部物理图 img（左上角对应全屏 (ox, oy)）。"""
        if self.state == "gap":
            return
        w, h = self.sprite.size
        left = int(self.x - w / 2) - ox
        top = int(self.y - h) - oy
        if self.state == "idle":
            img.paste(self.sprite, (left, top), self.sprite)
            return
        # ---- 粒子态 ----
        d = ImageDraw.Draw(img)
        p = self.progress
        if self.state == "dissolve" and self.t < 0.22:
            # 头 0.22s 本体还在、只是变淡，粒子同时往外飞 —— 直接消失太突兀
            k = 1.0 - self.t / 0.22
            a = self.sprite.getchannel("A").point(lambda v: int(v * k))
            img.paste(self.sprite, (left, top), a)
        # 粒子**不透明**：曾按当前像素混色，但脏框裁剪范围不同会让同一颗
        # 粒子在不同补丁里混出不同颜色，屏幕互相污染（2026-12-03 bug）。
        # 改成按序号确定性隐现：消散时按序号逐渐熄灭，聚回时按进度逐颗落位。
        n = len(self.parts)
        for i, (sx, sy, r, g, b, vx, vy) in enumerate(self.parts):
            frac = i / max(1, n - 1)
            if self.state == "dissolve":
                t = self.t
                if frac < t / DISSOLVE_S * 0.9:
                    continue
                dx = vx * t
                dy = vy * t + 0.5 * GRAVITY * t * t
            else:
                if frac > p * 1.15:
                    continue
                k = 1.0 - p
                dx = vx * k * 0.55
                dy = vy * k * 0.55
            px_ = left + sx + int(dx)
            py_ = top + sy + int(dy)
            if 0 <= px_ < img.width - 1 and 0 <= py_ < img.height - 1:
                d.rectangle((px_, py_, px_ + 1, py_ + 1), fill=(r, g, b))

    def drawn_box(self) -> tuple[int, int, int, int]:
        """自己在局部图里的实际占位（只用来裁剪，缺一点无所谓）。"""
        return self.box()


class Props:
    """一组装饰（基地舱 / 散落石头）。pick(净空半径) → (逻辑x, 逻辑y) 或 None。

    sprite_paths 传单个路径或路径列表；count 个装饰按列表轮流取素材
    （石头目录五块轮着用，同一目录也能放 count 个不重样的）。"""

    def __init__(self, sprite_paths, block: int = 4, seed: int = 11,
                 count: int = 1, scale: float = 1.0):
        paths = [sprite_paths] if isinstance(sprite_paths, (str, Path)) \
            else list(sprite_paths)
        self.block = block
        self.rng = random.Random(seed)
        self.items = []
        for k in range(count):
            sp = Image.open(paths[k % len(paths)]).convert("RGBA")
            if scale != 1.0:
                sp = sp.resize((max(1, int(sp.width * scale)),
                                max(1, int(sp.height * scale))), Image.NEAREST)
            self.items.append(_Prop(sp, self.rng))
        self._prev: list[tuple] = []

    def place_all(self, pick) -> None:
        """只给**还没出现过**的装饰找位置（already placed 的不动，
        否则每次图标变化都会整片瞬移）。净空半径按各自动精灵算。"""
        for it in self.items:
            if it.placed:
                continue
            pad = (it.sprite.width / 2) / self.block + 6
            pt = pick(pad)
            if pt is None:
                continue
            it.place(pt[0] * self.block, pt[1] * self.block)

    def step(self, dt: float, buried_fn) -> None:
        blk = self.block
        for it in self.items:
            w, h = it.sprite.size
            fx, fy = it.foot()
            # 本体 293px 宽，只看脚尖会被「半个舱埋进坑里」漏判
            pts = ((fx, fy), (fx - w * 0.33, fy), (fx + w * 0.33, fy),
                   (fx, fy - h * 0.5), (fx - w * 0.3, fy - h * 0.5),
                   (fx + w * 0.3, fy - h * 0.5))
            buried = any(buried_fn(px / blk, py / blk) for px, py in pts)
            it.step(dt, buried)

    def respawn(self, pick) -> None:
        """消散完的那些换个地方出现。"""
        for it in self.items:
            if it.state == "gap" and it.t >= GAP_S:
                pad = (it.sprite.width / 2) / self.block + 6
                pt = pick(pad)
                if pt is None:
                    it.t = 0.0
                    continue
                it.place(pt[0] * self.block, pt[1] * self.block)

    def boxes(self) -> list[tuple[int, int, int, int]]:
        out = [it.box() for it in self.items]
        boxes = out + self._prev
        self._prev = out
        return boxes

    def draw_into(self, img: Image.Image, ox: int, oy: int) -> None:
        for it in self.items:
            it.draw_into(img, ox, oy)
