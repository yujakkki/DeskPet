# -*- coding: utf-8 -*-
"""动态层的「活物」：海鸥、帆船。

四层架构里的第 2 层。三件事：

1. **位置在逻辑坐标里算**（480×270），和滩岛、浪同一套格子，放大交给上层。
2. **每帧只画不擦**：调用方每帧都从「干净的背景帧」开始画（浪的帧就是干净的），
   所以不需要「恢复上一帧的像素」这种容易出错的逻辑，脏区 = 本帧精灵占的框。
3. **船必须待在水里**：出生点和航道都靠查场（`Field`）筛出来的，
   不能凭感觉放 —— 否则船会开到沙滩上。

    from petbot.scene.creatures import CreatureLayer, CreatureConfig
    layer = CreatureLayer((480, 270), terrain.field_, CreatureConfig())
    layer.update(dt); boxes = layer.draw(canvas)
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from PIL import Image

from ..overlay.field import Field
from .sprites import boat_frames, flip, gull_frames


@dataclass
class CreatureConfig:
    gulls: int = 3
    """屏幕上同时有几只海鸥。3 只刚好「有生气」又不吵。"""

    boats: int = 2
    """几条船。2 条足够看出「远处有人在海上」，再多就杂。"""

    gull_speed: tuple[float, float] = (9.0, 18.0)
    """海鸥速度（逻辑格/秒）。逻辑 1 格 = 4 屏幕像素，所以 12 格/秒 ≈ 48px/秒。"""

    boat_speed: tuple[float, float] = (2.5, 5.5)
    """船速度。必须比海鸥慢得多，否则看不出「船在漂、鸟在飞」的差别。"""

    flap_ms: int = 140
    """扇翅间隔。140ms 一帧 → 一个完整扇翅约 0.42 秒，比真实鸟慢一点但更可爱。"""

    bob_ms: int = 900
    """船的起伏周期。船是「随浪轻轻沉浮」，不是抖动。"""

    gull_wander: float = 3.0
    """海鸥上下飘的幅度（逻辑格）。直线飞的鸟像纸飞机。"""

    shore_margin_px: int = 40
    """船离岸至少这么多屏幕像素。太近会看起来要搁浅。"""


@dataclass
class _Entity:
    kind: str                      # "gull" | "boat"
    x: float
    y: float
    vx: float
    frames: list[Image.Image] = field(default_factory=list)
    frames_l: list[Image.Image] = field(default_factory=list)
    phase: float = 0.0
    wander_amp: float = 0.0
    wander_freq: float = 0.0
    wander_phase: float = 0.0
    bob_amp: float = 0.0
    lane: tuple[int, int] | None = None   # 船的可航段（逻辑 x），到边就掉头
    prev_box: tuple[int, int, int, int] | None = None
    """上一帧占的框。**脏区必须是「旧框 ∪ 新框」**，只刷新新框会把旧位置的
    像素留在屏幕上 —— 症状是海鸥拖着一条虚线尾巴（实测踩过）。"""

    @property
    def facing_left(self) -> bool:
        return self.vx < 0

    def image(self, now: float, cfg: CreatureConfig) -> Image.Image:
        if self.kind == "gull":
            # 0,1,2,1 循环：直接 0,1,2 会像「跳帧」，加个回程才像扇
            seq = (0, 1, 2, 1)
            i = seq[int(now * 1000 / max(1, cfg.flap_ms)) % len(seq)]
        else:
            i = int(now * 1000 / max(1, cfg.bob_ms)) % len(self.frames)
        # 注意是取「那一帧」，不是整个列表 —— 写成 return self.frames_l 就是把
        # list 当 Image 用，报的是 'list' object has no attribute 'width'
        return self.frames_l[i] if self.facing_left else self.frames[i]

    def box(self, cfg: CreatureConfig) -> tuple[int, int, int, int]:
        img = self.image(0.0, cfg)
        x = int(round(self.x))
        y = int(round(self.y))
        return (x, y, x + img.width, y + img.height)


def _union(a: tuple[int, int, int, int],
           b: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return (min(a[0], b[0]), min(a[1], b[1]),
            max(a[2], b[2]), max(a[3], b[3]))


class CreatureLayer:
    """所有活物的集合。`update()` 推时间，`draw()` 往画布上贴。"""

    def __init__(self, size: tuple[int, int], fld: Field,
                 cfg: CreatureConfig | None = None, seed: int = 7):
        self.size = size
        self.cfg = cfg or CreatureConfig()
        self.rng = random.Random(seed)
        self._t = 0.0
        self.entities: list[_Entity] = []
        self._gull = gull_frames()
        self._boat = boat_frames()
        self._gull_l = [flip(f) for f in self._gull]
        self._boat_l = [flip(f) for f in self._boat]
        self._lanes = self._water_lanes(fld)
        self._spawn_all()

    # ---------------------------------------------------------------- 摆位
    def refresh(self, fld: Field) -> None:
        """图标变化后只刷新水道，**不重置活物**。

        之前每次地形提交都整个重建 CreatureLayer：_t 归零、所有实体回到
        出生点，用户看到海鸥和船集体瞬移、翅膀相位跳变（2026-11-27 拍板修掉）。
        水道按新场重算；只有船会「搁浅」（所在格变成了陆地），受影响的
        个体单独挪到新水道，其余一切保持连续。
        """
        self._lanes = self._water_lanes(fld)
        w, h = self.size
        need = fld.cfg.shore_code + int(round(
            self.cfg.shore_margin_px / max(0.1, fld.cfg.span / 255.0)))
        px = fld.img.load()
        gw, gh = fld.img.size
        for e in self.entities:
            if e.kind != "boat":
                continue                      # 海鸥在天上飞，不受岛屿变化影响
            gx = min(gw - 1, max(0, int(e.x / w * gw)))
            gy = min(gh - 1, max(0, int(e.y / h * gh)))
            if px[gx, gy] >= need:
                continue                      # 还在水道上，不动
            lanes = self._lanes or [(int(h * 0.80), 0, w)]
            low = [s for s in lanes if h * 0.42 <= s[0] <= h * 0.90] or lanes
            usable = [s for s in low if s[2] - s[1] >= 60] or low
            y, x0, x1 = usable[self.rng.randrange(len(usable))]
            e.y = float(y)
            e.x = self.rng.uniform(x0, max(x0 + 1, x1 - 16))
            e.lane = (x0 + 1, x1 - 1)

    def _water_lanes(self, fld: Field) -> list[tuple[int, int, int]]:
        """筛出可通航的**水道段**：[(y, x0, x1), ...]，逻辑格。

        为什么不是「整行深水」：桌面图标几乎占满全屏，整行全是水的就只有最底下
        三四行，船会被挤到屏幕边缘还被切掉一半（实测过）。
        所以按**连续水段**找：一行里从左到右扫，凡是连续够长的深水区就算一条
        水道，船在里面往返。这样左边图标列和中间岛之间那条缝也能跑船。
        """
        w, h = self.size
        margin_codes = int(round(self.cfg.shore_margin_px /
                                 max(0.1, fld.cfg.span / 255.0)))
        need = fld.cfg.shore_code + margin_codes
        px = fld.img.load()
        gw, gh = fld.img.size
        step_y = max(2, gh // 60)          # 每 4~5 格扫一行，够密也不会太慢
        min_len = 46                       # 太短的水道放船会一直撞头
        body = 8                           # 船高（逻辑格，含投影），行要留出空间
        out: list[tuple[int, int, int]] = []
        for yy in range(2, gh - body - 1, step_y):
            y = int(yy * h / gh)
            run_start = None
            for x in range(gw + 1):
                water = x < gw and px[x, yy] >= need
                if water and run_start is None:
                    run_start = x
                elif not water and run_start is not None:
                    ln = int((x - run_start) * w / gw)
                    if ln >= min_len:
                        out.append((y,
                                    int(run_start * w / gw),
                                    int(x * w / gw)))
                    run_start = None
        return out

    def _spawn_all(self) -> None:
        w, h = self.size
        cfg = self.cfg
        for i in range(cfg.gulls):
            self.entities.append(_Entity(
                kind="gull",
                # 出生点全屏随机。之前锁在 6%–55% 的高度看久了会觉得鸟只在天上一条带里
                x=self.rng.uniform(0, w),
                y=self.rng.uniform(h * 0.04, h * 0.80),
                vx=self.rng.choice((-1, 1)) * self.rng.uniform(*cfg.gull_speed),
                frames=self._gull,
                frames_l=self._gull_l,
                wander_amp=cfg.gull_wander,
                wander_freq=self.rng.uniform(0.5, 1.1),
                wander_phase=self.rng.uniform(0, 6.283),
            ))
        lanes = self._lanes
        if not lanes:
            lanes = [(int(h * 0.80), 0, w)]
        # 只在下半屏放船：贴近屏幕顶端的航道视觉上像「船在天上」。
        low = [(y, a, b) for y, a, b in lanes
               if h * 0.42 <= y <= h * 0.90]
        if low:
            lanes = low
        # 只要够长就能跑，然后**随机挑**：按长度排序再取前 N 条的话，
        # 每次启动船都出现在同一条水道上，看两次就腻了。
        usable = [s for s in lanes if s[2] - s[1] >= 60] or lanes
        self.rng.shuffle(usable)
        lanes = usable
        for i in range(cfg.boats):
            y, x0, x1 = lanes[i % len(lanes)]
            vx = self.rng.choice((-1, 1)) * self.rng.uniform(*cfg.boat_speed)
            self.entities.append(_Entity(
                kind="boat",
                x=self.rng.uniform(x0, max(x0 + 1, x1 - 16)),
                y=float(y),
                vx=vx,
                frames=self._boat,
                frames_l=self._boat_l,
                bob_amp=1.0,
                lane=(x0 + 1, x1 - 1),
            ))

    # ---------------------------------------------------------------- 更新
    def update(self, dt: float) -> None:
        self._t += dt
        w, h = self.size
        for e in self.entities:
            e.x += e.vx * dt
            if e.lane is not None:
                # 船在可航段里往返：撞到水道的头就掉头，不能穿岛上岸
                lo, hi = e.lane
                if e.x < lo:
                    e.x = lo
                    e.vx = abs(e.vx)
                elif e.x > hi:
                    e.x = hi
                    e.vx = -abs(e.vx)
                continue
            margin = 16
            if e.vx > 0 and e.x > w + margin:
                e.x = -margin
                self._reroll_y(e)
            elif e.vx < 0 and e.x < -margin:
                e.x = w + margin
                self._reroll_y(e)

    def _reroll_y(self, e: _Entity) -> None:
        """飞出屏幕后换一条高度回来，不然三只鸟会一直排成一条线。"""
        w, h = self.size
        if e.kind == "gull":
            e.y = self.rng.uniform(h * 0.06, h * 0.55)
            e.wander_phase = self.rng.uniform(0, 6.283)
        else:
            lanes = self._lanes or [(int(h * 0.80), 0, w)]
            y, x0, x1 = self.rng.choice(lanes)
            e.y = float(y)
            e.lane = (x0 + 1, x1 - 1)

    # ---------------------------------------------------------------- 绘制
    def draw(self, canvas: Image.Image) -> list[tuple[int, int, int, int]]:
        """把活物贴到 canvas（逻辑尺寸的 RGB）上，返回各自占的框。"""
        boxes: list[tuple[int, int, int, int]] = []
        for e in self.entities:
            img = e.image(self._t, self.cfg)
            # 上下飘：海鸥用正弦，船用方波（随浪一起一落）
            if e.kind == "gull" and e.wander_amp:
                dy = e.wander_amp * math.sin(
                    e.wander_freq * self._t + e.wander_phase)
            elif e.kind == "boat" and e.bob_amp:
                dy = float(int(self._t * 1000 / max(1, self.cfg.bob_ms) % 2))
            else:
                dy = 0.0
            x = int(round(e.x))
            y = int(round(e.y + dy))
            box = (x, y, x + img.width, y + img.height)
            prev = e.prev_box
            e.prev_box = box
            if box[2] <= 0 or box[0] >= canvas.width:
                continue
            crop = canvas.crop(box).convert("RGBA")
            canvas.paste(Image.alpha_composite(crop, img).convert("RGB"), box[:2])
            # 旧位置也要一起报给上层，否则旧像素留着不擦 → 拖尾
            boxes.append(_union(prev, box) if prev else box)
        return boxes
