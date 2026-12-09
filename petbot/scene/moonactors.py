# -*- coding: utf-8 -*-
"""月球动态层：玉兔号在平地巡走 + 留车辙，宇航员漫步 + 低重力小跳。

## 为什么不用 Field

海岛活物靠 `Field` 的离岸码值判「是不是开阔水面」。月球没有场图里的
语义 —— 能不能走只取决于**环形山的几何**（坑半径内的都是坑，不能站）。
所以这里自己按 `moonterrain` 同一套几何算一张「平原可达图」：

1. 每个图标坑按 (cx, cy, rx, ry) 在逻辑网格上抠掉一个椭圆（外坡也抠）；
2. 从屏幕边缘洪泛，只有连通到边缘的平原才算可走 —— 坑盆内部是死区，
   实体不会掉进坑里（预览里踩过这个坑，见 docs/月球主题设定.md）。

## 不瞬移 / 不重掷

实体只在重建（图标变了）时可能被挪出坑位，且只挪受影响的那一只；
车辙是持久采集的点列（限量滚动），不随帧重掷，重建也不清空。
"""
from __future__ import annotations

import math
import random
from collections import deque

import numpy as np
from PIL import Image, ImageDraw

from . import moonterrain as mt

SPRITE_CACHE: dict[tuple, list[Image.Image]] = {}
TRACK_COLOR = (96, 94, 90)     # 车辙（从基底图中央区域实测的暗色）
TRACK_STEP = 0.12              # 每隔几秒落一组车辙点
TRACK_MAX = 120                # 车辙点上限（限量滚动，见设定文档）
COARSE = 4                     # 可达图粗网格（逻辑像素 / 4）

WHEEL_K_ART = 8                # 车轮半跨（艺术像素）：实测切片条车轮层跨度 20 → (20-4)//2
BOB_HZ = 2.6                   # 行驶颠簸频率：车身以 1 艺术像素振幅上下浮动
DUST_EVERY = 0.16              # 每隔几秒在车尾扬一次尘
DUST_LIFE = 0.5                # 尘粒寿命（秒），寿命末整颗消失（不用 alpha 渐变）
DUST_COLOR = (254, 244, 236)   # 月壤平原实测 (227,218,211) 提亮 12%（硬规矩 3）
BLOCK = 4                      # 逻辑→物理倍率（与 SceneConfig.block 一致，step 里无 block 参数）


def _frames(sub: str, prefix: str, px: int = 2) -> list[Image.Image]:
    """按**整数倍**放大精灵（px 个屏幕像素 = 1 个精灵像素）。"""
    key = (sub, prefix, px)
    fr = SPRITE_CACHE.get(key)
    if fr is None:
        fr = []
        for p in sorted((mt.MOON_ASSETS / sub).glob(f"{prefix}-*.png")):
            im = Image.open(p).convert("RGBA")
            if px != 1:
                im = im.resize((im.width * px, im.height * px), Image.NEAREST)
            fr.append(im)
        SPRITE_CACHE[key] = fr
    return fr


ASTRO_ANIMS = ("idle", "walk", "run", "jump", "attack", "hit")
"""宇航员六组动画（2026-12-09 换成美工输出的像素小人，素材在
`assets/moon/astro/<anim>/`）。走路是常态，其余按类型随机插入。"""

ASTRO_FPS = {"idle": 6.0, "walk": 12.0, "run": 16.0,
             "jump": 11.0, "attack": 13.0, "hit": 10.0}
"""每组动画自己的帧率：run 比 walk 快、idle 慢，动作才读得出差别。"""

ASTRO_ACTIONS = ("idle", "run", "jump", "attack", "hit")
"""走路之外的动作池。用**洗牌袋**抽取：一轮里每个动作各出现一次、
顺序随机 —— 纯 randint 会在种子路径下连续出同一种（实测 seed 7 连抽
7 次只有 idle/jump，attack/hit 一次没出），洗牌袋保证每种都看得到。"""

RUN_SPEED_K = 2.3              # 跑步时的移动倍率（用户要求跑起来要更快）
ASTRO_WAIT = (4.0, 9.0)        # 两段动作之间的走路时长
ASTRO_SHADOW = (15, 14, 13, 140)   # 脚底接触影（与玉兔号同一档灰度）


def _anim_frames(anim: str, px: int = 2) -> list[Image.Image]:
    """加载 `<anim>/<anim>_XX.png`（导入时已统一画布、脚底对齐）。"""
    key = ("astro-anim", anim, px)
    fr = SPRITE_CACHE.get(key)
    if fr is None:
        fr = []
        for p in sorted((mt.MOON_ASSETS / "astro" / anim).glob(f"{anim}_*.png")):
            im = Image.open(p).convert("RGBA")
            if px != 1:
                im = im.resize((im.width * px, im.height * px), Image.NEAREST)
            fr.append(im)
        SPRITE_CACHE[key] = fr
    return fr


def _rover_frames(sub: str, px: int = 2) -> list[Image.Image]:
    """按 DIR_NAMES 顺序加载 rover-<方向>.png，返回列表下标 = DIRS 下标。"""
    key = (sub, "dir", px)
    fr = SPRITE_CACHE.get(key)
    if fr is None:
        fr = []
        for name in DIR_NAMES:
            p = mt.MOON_ASSETS / sub / f"rover-{name}.png"
            im = Image.open(p).convert("RGBA")
            if px != 1:
                im = im.resize((im.width * px, im.height * px), Image.NEAREST)
            fr.append(im)
        SPRITE_CACHE[key] = fr
    return fr


DIRS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
"""八个方向（0° / 45° … 315°，y 轴向下）。玉兔号只走这八向 —— 斜 30°
那种小角度转向在像素画里既读不出方向、也解释不了车辙为什么是弯的。"""

_ELLIPSE_CACHE: dict[tuple, Image.Image] = {}
"""接触影椭圆按精灵尺寸缓存（八向尺寸 24×51~40×54，逐帧画浪费）。"""

_ASTRO_SHADOW_CACHE: dict[tuple, Image.Image] = {}
"""宇航员脚底影子按精灵尺寸缓存（六组动画同画布，实际只有一项）。"""

DIR_NAMES = ("e", "se", "s", "sw", "w", "nw", "n", "ne")
"""与 DIRS 一一对应。精灵文件按**方向**命名（rover-e.png …，2026-12-03
用户定），加载时按名字取，不再依赖文件名排序 —— 原来按序号对齐
DIRS，八个文件的朝向根本不是那个序，小车往东开显示朝北的车身。"""


class _Walker:
    """平地巡走：**只在八向里走**，当前方向能走就一直走（直线感），
    被坑挡住才按角度就近换成另一向，连续被堵就换目标。"""

    def __init__(self, x, y, speed, sprites, rng, walkable):
        self.x, self.y = float(x), float(y)
        self.speed = speed
        self.sprites = sprites
        self.rng = rng
        self.walkable = walkable
        self.dir = rng.randrange(8)
        self.target = None
        self.blocked = 0

    def _pick(self, lw, lh):
        for _ in range(120):
            if self.rng.random() < 0.7:
                tx = max(6, min(lw - 6, int(self.x + self.rng.uniform(-70, 70))))
                ty = max(6, min(lh - 6, int(self.y + self.rng.uniform(-70, 70))))
            else:
                tx, ty = self.rng.randint(6, lw - 6), self.rng.randint(6, lh - 6)
            if self.walkable(tx, ty):
                self.target = (tx, ty)
                return
        self.target = None

    def step(self, dt, lw, lh):
        if self.target is None or math.dist((self.x, self.y), self.target) < 6:
            self._pick(lw, lh)
            if self.target is None:
                return
        want = math.atan2(self.target[1] - self.y, self.target[0] - self.x)
        want_dir = int(round((math.degrees(want) % 360) / 45.0)) % 8

        def gap(d):
            return min((d - want_dir) % 8, (want_dir - d) % 8)

        # 先试当前方向（保持直线），再按「离目标方向最近」依次试其余七向
        order = [self.dir] + sorted((d for d in range(8) if d != self.dir), key=gap)
        for d in order:
            ux, uy = DIRS[d]
            k = self.speed * dt / (2 ** 0.5 if ux and uy else 1.0)
            nx, ny = self.x + ux * k, self.y + uy * k
            if self.walkable(nx, ny):
                self.dir = d
                self.x, self.y = nx, ny
                self.blocked = 0
                return
        self.blocked += 1
        if self.blocked > 6:
            self.blocked = 0
            self.target = None


class _Astro(_Walker):
    """宇航员：走路是常态，每隔几秒随机插入一个动作（2026-12-09 用户定）。

    动作规则（按类型给不同行为，不是纯摆样子）：
    - **run**：继续朝目标走，速度 ×`RUN_SPEED_K`，动作结束回走；
    - **jump**：原地跳（精灵按正弦抬 6×px 物理像素），不位移；
    - **attack / hit**：原地把整套帧播完再走（攻击当然要停下来）；
    - **idle**：原地站 1.2~2.6s。
    一次性动作以「帧走完」为结束条件，不用固定秒数 —— 帧率和帧数
    改了就自动跟着变，不会出现播一半被掐断。
    """

    def __init__(self, x, y, speed, anims, rng, walkable, px=2, bounds=None):
        super().__init__(x, y, speed, anims["walk"], rng, walkable)
        self.anims = anims
        self.bounds = bounds
        # 面向左时整套帧镜像一份（素材只有正面，镜像到 1:1 缓存，
        # 逐帧 transpose 没必要）
        self.flipped = {a: [f.transpose(Image.FLIP_LEFT_RIGHT) for f in fr]
                        for a, fr in anims.items()}
        self.facing = 1
        self.px = px
        self.base_speed = speed
        self.state = "walk"
        self.state_t = 0.0
        self.wait = rng.uniform(*ASTRO_WAIT)
        self.dur = 0.0
        self._bag: list[str] = []

    def _pick(self, lw, lh) -> None:
        """目标只在**活动框内**抽。框外走不过去，抽到外面会在边上打转。"""
        if self.bounds is None:
            super()._pick(lw, lh)
            return
        x0, y0, x1, y1 = self.bounds
        for _ in range(80):
            tx = int(self.rng.uniform(x0, x1))
            ty = int(self.rng.uniform(y0, y1))
            if self.walkable(tx, ty):
                self.target = (tx, ty)
                return
        self.target = None

    def _pick_action(self) -> None:
        if not self._bag:
            self._bag = list(ASTRO_ACTIONS)
            self.rng.shuffle(self._bag)
        pick = self._bag.pop()
        self.state = pick
        self.state_t = 0.0
        self.speed = self.base_speed * RUN_SPEED_K if pick == "run" else self.base_speed
        self.dur = {"idle": self.rng.uniform(1.2, 2.6),
                    "run": self.rng.uniform(2.0, 3.5)}.get(pick, 0.0)

    def _to_walk(self) -> None:
        self.state = "walk"
        self.state_t = 0.0
        self.speed = self.base_speed
        self.wait = self.rng.uniform(*ASTRO_WAIT)

    def step(self, dt, lw, lh) -> None:
        self.state_t += dt
        if self.state in ("walk", "run"):
            super().step(dt, lw, lh)
            ux = DIRS[self.dir][0]
            if ux:                       # 竖着走保持上一次朝向
                self.facing = 1 if ux > 0 else -1
            if self.state == "walk":
                self.wait -= dt
                if self.wait <= 0:
                    self._pick_action()
            elif self.state_t >= self.dur:
                self._to_walk()
            return
        if self.state == "idle":
            if self.state_t >= self.dur:
                self._to_walk()
            return
        # jump / attack / hit：整套帧播完才动
        if self.state_t * ASTRO_FPS[self.state] >= len(self.anims[self.state]):
            self._to_walk()

    def current(self) -> tuple[Image.Image, int]:
        """(当前帧, 竖直偏移物理像素)。跳跃在动作前半程抬到最高再落回。"""
        frames = (self.flipped if self.facing < 0 else self.anims)[self.state]
        f = int(self.state_t * ASTRO_FPS[self.state])
        if self.state in ("walk", "run", "idle"):
            f %= len(frames)
        else:
            f = min(f, len(frames) - 1)
        hop = 0
        if self.state == "jump":
            p = min(1.0, (f + 1) / len(frames))
            hop = -int(6 * self.px * math.sin(math.pi * p))
        return frames[f], hop


class MoonActors:
    """玉兔号 + 宇航员。接口：refresh(craters) / step(dt) / draw(img)。"""

    def __init__(self, size: tuple[int, int],
                 craters: list[tuple[float, float, float, float]],
                 seed: int = 7, rover_px: int = 2,
                 astro_px: int = 2, walk_fps: float = 12.0,
                 astro_area: tuple = (0.0, 0.0, 1.0, 1.0)):
        self.size = size
        self.seed = seed
        self.rover_px = rover_px
        self.astro_px = astro_px
        self.walk_fps = walk_fps
        # 活动框：比例 → 逻辑像素（2026-12-09 用户桌面蓝框）
        W, H = size
        self._astro_box = (astro_area[0] * W, astro_area[1] * H,
                           astro_area[2] * W, astro_area[3] * H)
        self._prev_boxes: dict[str, tuple[int, int, int, int]] = {}
        self._evicted: list[tuple[float, float, float]] = []
        self.rover = None
        self.astro = None
        self.tracks: deque[tuple[float, float, float]] = deque(maxlen=TRACK_MAX)
        self._track_clock = 0.0
        self._walk_t = 0.0
        self.dust: list[tuple[float, float, float, float, float]] = []
        self._dust_clock = 0.0
        self.rng = random.Random(seed)
        self.refresh(craters, first=True)
        # 每向贴图的**车轮接地中点**（逻辑坐标偏移）：车辙落点用它，
        # 不用网格空间的后轴公式 —— 3/4 视角的车尾和网格「身后」不是
        # 一个方向，斜向行驶时车辙会和车子分离（2026-12-04 用户截图）
        self._axle_off = ([self._axle_offset(s) for s in self.rover.sprites]
                          if self.rover is not None else [])

    def _axle_offset(self, spr: Image.Image) -> tuple[float, float]:
        """贴图最底部有内容的一行往上共 3 行的不透明像素质心 =
        两个车轮的接地中点。返回相对脚点的逻辑坐标偏移（lift 已计入）。"""
        a = np.asarray(spr.getchannel("A"))
        occupied = np.nonzero((a > 40).any(axis=1))[0]
        yb = int(occupied[-1])
        rows = a[max(0, yb - 2):yb + 1, :]
        ys, xs = np.nonzero(rows > 40)
        ys = ys + max(0, yb - 2)
        return ((xs.mean() - spr.width / 2) / BLOCK,
                (ys.mean() - spr.height + 5 * self.rover_px) / BLOCK)

    # ------------------------------------------------------------ 可达图
    def _build(self, craters) -> None:
        W, H = self.size
        self._lw, self._lh = W, H
        gw, gh = (W + COARSE - 1) // COARSE, (H + COARSE - 1) // COARSE
        yy, xx = np.mgrid[0:gh, 0:gw].astype(np.float32)
        px, py = xx * COARSE + COARSE / 2, yy * COARSE + COARSE / 2
        free = np.ones((gh, gw), dtype=bool)
        for cx, cy, rx, ry in craters:
            if rx <= 1e-3 or ry <= 1e-3:
                continue
            # 外坡脚也抠掉：站在坡上会「悬空」；再留 0.14 的余量，
            # 让 18px 宽的精灵不至于有一半压在坑沿上（用户 2026-12-03 截图）
            free &= np.hypot((px - cx) / rx, (py - cy) / ry) > 1.39
        # 从边缘洪泛：只有连到屏幕边缘的平原可走，坑盆/夹缝是死区
        reach = np.zeros((gh, gw), dtype=bool)
        stack: list[tuple[int, int]] = []
        for gx in range(gw):
            for gy in (0, gh - 1):
                if free[gy, gx] and not reach[gy, gx]:
                    reach[gy, gx] = True
                    stack.append((gx, gy))
        for gy in range(gh):
            for gx in (0, gw - 1):
                if free[gy, gx] and not reach[gy, gx]:
                    reach[gy, gx] = True
                    stack.append((gx, gy))
        while stack:
            gx, gy = stack.pop()
            for nx, ny in ((gx + 1, gy), (gx - 1, gy), (gx, gy + 1), (gx, gy - 1)):
                if 0 <= nx < gw and 0 <= ny < gh and free[ny, nx] \
                        and not reach[ny, nx]:
                    reach[ny, nx] = True
                    stack.append((nx, ny))
        self._reach = reach

    def _ok(self, x: float, y: float, pad: float = 0.0) -> bool:
        """(x, y) 能不能站。pad > 0 时连脚下那圈一起查（精灵有宽度，
        只查脚尖会让它半个身子压在坑沿上）。"""
        pts = ((x, y),)
        if pad > 0:
            pts += ((x - pad, y), (x + pad, y),
                    (x, y - pad), (x, y + pad))
        for px_, py_ in pts:
            gx, gy = int(px_) // COARSE, int(py_) // COARSE
            if not (0 <= gx < self._reach.shape[1]
                    and 0 <= gy < self._reach.shape[0]):
                return False
            if not self._reach[gy, gx]:
                return False
        return True

    def _nearest_plain(self, x: float, y: float) -> tuple[float, float]:
        """越界实体挪到最近的可走格（只在这只被坑盖住时才用，不是每帧）。"""
        best, bd = (x, y), 1e18
        rx, ry = self._reach.shape[1], self._reach.shape[0]
        for gy in range(ry):
            for gx in range(rx):
                if self._reach[gy, gx]:
                    px, py = gx * COARSE + COARSE / 2, gy * COARSE + COARSE / 2
                    d = (px - x) ** 2 + (py - y) ** 2
                    if d < bd:
                        bd, best = d, (px, py)
        return best

    # ------------------------------------------------------------ 实体
    def _widest_plain(self, margin: int = 16) -> tuple[float, float]:
        """最宽平地的中心：从所有「不可走格」多源 BFS，取距离最大的可走格。

        不能取「离坑心最远」—— 那样永远贴着屏幕边（实测出生在下边缘，
        精灵有一半在屏外）。
        """
        reach = self._reach
        gh, gw = reach.shape
        dist = np.full((gh, gw), -1, dtype=np.int32)
        dq: deque[tuple[int, int]] = deque()
        for gy in range(gh):
            for gx in range(gw):
                if not reach[gy, gx]:
                    dist[gy, gx] = 0
                    dq.append((gx, gy))
        while dq:
            gx, gy = dq.popleft()
            for nx, ny in ((gx + 1, gy), (gx - 1, gy), (gx, gy + 1), (gx, gy - 1)):
                if 0 <= nx < gw and 0 <= ny < gh and reach[ny, nx] \
                        and dist[ny, nx] < 0:
                    dist[ny, nx] = dist[gy, gx] + 1
                    dq.append((nx, ny))
        W, H = self.size
        best, bd = (W / 2, H / 2), -1
        for gy in range(gh):
            for gx in range(gw):
                if dist[gy, gx] < 0:
                    continue
                px, py = gx * COARSE + COARSE / 2, gy * COARSE + COARSE / 2
                if not (margin <= px <= W - margin and margin <= py <= H - margin):
                    continue
                if dist[gy, gx] > bd:
                    bd, best = int(dist[gy, gx]), (px, py)
        return best

    def random_plain(self, rng: random.Random,
                     pad: float = 24) -> tuple[float, float] | None:
        """随机挑一块空地（给装饰层用）。pad 是**净空半径**（逻辑像素），
        装饰越大越要离坑远 —— 300px 宽的基地舱半宽就有 73 逻辑像素。
        返回逻辑坐标，找不到返回 None。"""
        gh, gw = self._reach.shape
        W, H = self.size
        m = min(pad, min(W, H) / 2 - 4)
        for _ in range(400):
            gx, gy = rng.randrange(gw), rng.randrange(gh)
            px, py = gx * COARSE + COARSE / 2, gy * COARSE + COARSE / 2
            if not (m <= px <= W - m and m <= py <= H - m):
                continue
            if self._ok(px, py, pad):
                return px, py
        return None

    def _in_box(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self._astro_box
        return x0 <= x <= x1 and y0 <= y <= y1

    def _plain_in_box(self) -> tuple[float, float]:
        """活动框内离框心最近的可走点（出生点/越界自救都用它）。"""
        x0, y0, x1, y1 = self._astro_box
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        best, bd = (cx, cy), 1e18
        gh, gw = self._reach.shape
        for gy in range(gh):
            if not (y0 <= gy * COARSE + COARSE / 2 <= y1):
                continue
            for gx in range(gw):
                if not self._reach[gy, gx]:
                    continue
                px, py = gx * COARSE + COARSE / 2, gy * COARSE + COARSE / 2
                if not (x0 <= px <= x1):
                    continue
                if not self._ok(px, py, 6):   # 与 a_ok 同口径：贴坑沿会卡死
                    continue
                d = (px - cx) ** 2 + (py - cy) ** 2
                if d < bd:
                    bd, best = d, (px, py)
        return best

    def refresh(self, craters, first: bool = False) -> None:
        self._build(craters)
        rng = self.rng
        if first:
            bx0, by0, bx1, by1 = self._astro_box

            def a_ok(x, y):
                return (bx0 <= x <= bx1 and by0 <= y <= by1
                        and self._ok(x, y, 6))
            # 玉兔号已删（2026-12-04 用户要求）：不再生成小车，车辙/扬尘
            # 随之消失。 rover 代码路径与素材全部保留，要加回来只需在此
            # 重建 _Walker（出生点 = 最宽平地中心）。
            # 宇航员出生在**活动框内**离框心最近的可走点
            ax, ay = self._plain_in_box()
            anims = {a: _anim_frames(a, self.astro_px) for a in ASTRO_ANIMS}
            self.astro = _Astro(ax, ay, 3.5, anims, rng, a_ok,
                                self.astro_px, self._astro_box)
            return
        # 图标变了：只把被新坑盖住的实体挪到最近平原，其余保持原位
        if self.astro is not None and not (
                self._in_box(self.astro.x, self.astro.y)
                and self._ok(self.astro.x, self.astro.y)):
            self.astro.x, self.astro.y = self._plain_in_box()
            self.astro.target = None
        for w in (self.rover,):
            if w is not None and not self._ok(w.x, w.y):
                w.x, w.y = self._nearest_plain(w.x, w.y)
                w.target = None
        # 车辙里被新坑盖住的点直接丢掉（不然会浮在坑壁上）；丢掉的点
        # 在屏幕上也要擦掉，走 _evicted 脏区
        keep = deque(maxlen=TRACK_MAX)
        for p in self.tracks:
            if self._ok(p[0], p[1]):
                keep.append(p)
            else:
                self._evicted.append(p)
        self.tracks = keep

    def step(self, dt: float) -> None:
        lw, lh = self.size
        if self.astro is not None:
            self.astro.step(dt, lw, lh)
        self._walk_t += dt
        if self.rover is None:          # 小车已删，车辙/扬尘一并停用
            self.dust = [(x, y, vx, vy, life - dt)
                         for x, y, vx, vy, life in self.dust if life - dt > 0]
            return
        self.rover.step(dt, lw, lh)
        self._track_clock += dt
        if self._track_clock >= TRACK_STEP:
            self._track_clock = 0.0
            # 落点 = 当前朝向贴图的**车轮接地中点**（_axle_offset，见
            # __init__ 注释）。旧「后轮轴 0.22 车长」公式落的是网格空间
            # 的后轴 —— 斜向行驶时和精灵画面上的车尾错开 20+ 物理像素，
            # 车辙与车子完全分离（2026-12-04 用户截图）。
            off = self._axle_off[self.rover.dir]
            dropped = self.tracks[0] if len(self.tracks) >= TRACK_MAX else None
            self.tracks.append((self.rover.x + off[0],
                                self.rover.y + off[1], self.rover.dir))
            if dropped is not None:
                # deque 淘汰最旧的点 —— 屏幕上那颗点必须重画擦掉，
                # 否则永久残留在旧路径上（2026-12-03 bug）
                self._evicted.append(dropped)
        # ---- 扬尘：车尾（反方向偏 0.3 车长）+ 轮距两侧各一颗（逻辑坐标）----
        self._dust_clock += dt
        if self._dust_clock >= DUST_EVERY:
            self._dust_clock = 0.0
            ux, uy = DIRS[self.rover.dir]
            spr = self.rover.sprites[self.rover.dir % len(self.rover.sprites)]
            k = WHEEL_K_ART * self.rover_px / BLOCK
            bx = self.rover.x - ux * (spr.height / BLOCK) * 0.3
            by = self.rover.y - uy * (spr.height / BLOCK) * 0.3
            for sgn in (1, -1):
                self.dust.append((bx - uy * k * sgn, by + ux * k * sgn,
                                  self.rng.uniform(-1.5, 1.5),
                                  self.rng.uniform(-3.5, -1.0), DUST_LIFE))
            if len(self.dust) > 40:
                del self.dust[:len(self.dust) - 40]
        self.dust = [(x, y, vx, vy, life - dt)
                     for x, y, vx, vy, life in self.dust if life - dt > 0]

    def draw_tracks(self, img: Image.Image, block: int,
                    ox: int = 0, oy: int = 0) -> None:
        """车辙：相邻点连成**连续双线**，轮距按实测 WHEEL_K_ART × rover_px。

        旧的 ±5px 固定轮距是 18px 小车时代的值，×2 车下与车轮对不上
        （2026-12-04 用户指出）。段长 >12px（转向/换目标）断开。
        """
        if not self.tracks or self.rover is None:
            return
        d = ImageDraw.Draw(img)
        k = WHEEL_K_ART * self.rover_px
        pts = [(int(tx * block) - ox, int(ty * block) - oy)
               for tx, ty, _di in self.tracks]
        for i in range(1, len(pts)):
            (x0, y0), (x1, y1) = pts[i - 1], pts[i]
            if abs(x1 - x0) + abs(y1 - y0) > 12:
                continue
            L = math.hypot(x1 - x0, y1 - y0) or 1.0
            px_, py_ = -(y1 - y0) / L * k, (x1 - x0) / L * k
            d.line((x0 + px_, y0 + py_, x1 + px_, y1 + py_), fill=TRACK_COLOR)
            d.line((x0 - px_, y0 - py_, x1 - px_, y1 - py_), fill=TRACK_COLOR)

    def draw_rover(self, img: Image.Image, block: int,
                   ox: int = 0, oy: int = 0) -> None:
        """接触椭圆影（贴脚点、左下、不随颠簸起跳）+ 车身 + 扬尘。

        轮廓影试过两版都不行：独立层会和车轮脱开（分层/悬浮感），
        烘进精灵又被车身盖住只剩碎点。椭圆贴地影是像素画的常规做法，
        大小按车身实测比例（半宽 0.38 / 高 0.10），随方向精灵尺寸变化。
        """
        if self.rover is None:
            return
        spr = self.rover.sprites[self.rover.dir % len(self.rover.sprites)]
        key = spr.size
        ell = _ELLIPSE_CACHE.get(key)
        if ell is None:
            # 宽而薄的接触条：车宽 88% × 高 14px，中心在脚点下 2px ——
            # 整车「坐」在条上。窄了像独立垫子，高了像悬空黑洞（教训×2）
            rx = max(10, int(spr.width * 0.44))
            ry = 7
            ew, eh = rx * 2 + 2, ry * 2 + 2
            ell = Image.new("RGBA", (ew, eh), (0, 0, 0, 0))
            ImageDraw.Draw(ell).ellipse((1, 1, ew - 1, eh - 1),
                                        fill=(15, 14, 13, 150))
            _ELLIPSE_CACHE[key] = ell
        rx_ = int(self.rover.x * block) - ox
        ry_ = int(self.rover.y * block) - oy
        # 贴图锚点上移：精灵底部有 ~6 行（艺术像素）收窄的「轮脚」尾巴，
        # 视觉车轮主体在脚点上方 —— 直接锚底会让阴影/车辙和车轮脱开
        # （悬浮感根因）。尾巴垂进接地线下方的阴影条里。
        lift = 5 * self.rover_px
        img.paste(ell, (rx_ - ell.width // 2 - 2 * self.rover_px,
                        ry_ - ell.height // 2 + 2 * self.rover_px), ell)
        bob = -round(1.0 * self.rover_px
                     * abs(math.sin(2 * math.pi * BOB_HZ * self._walk_t)))
        img.paste(spr, (rx_ - spr.width // 2,
                        ry_ - spr.height + lift + bob), spr)
        if self.dust:
            d = ImageDraw.Draw(img)
            for i, (dxp, dyp, _vx, _vy, _life) in enumerate(self.dust):
                if (i + int(self._walk_t * 100)) % 7 < 5:   # 确定性闪烁=翻滚感
                    x = int(dxp * block) - ox
                    y = int(dyp * block) - oy
                    if 0 <= x < img.width - 1 and 0 <= y < img.height - 1:
                        d.rectangle((x, y, x + 1, y + 1), fill=DUST_COLOR)

    def draw_astro(self, img: Image.Image, block: int,
                   ox: int = 0, oy: int = 0) -> None:
        spr, hop = self.astro.current()
        # 脚底接触影：锚在脚点、**不随跳跃抬起** —— 跳起来时影子留在地上
        # 才有离地感（2026-12-09 用户要「脚底下有阴影」）
        key = spr.size
        ell = _ASTRO_SHADOW_CACHE.get(key)
        if ell is None:
            rx = max(5, int(spr.width * 0.20))
            ry = max(2, int(spr.height * 0.045))
            ew, eh = rx * 2, ry * 2
            ell = Image.new("RGBA", (ew, eh), (0, 0, 0, 0))
            ImageDraw.Draw(ell).ellipse((0, 0, ew - 1, eh - 1),
                                        fill=ASTRO_SHADOW)
            _ASTRO_SHADOW_CACHE[key] = ell
        fx = int(self.astro.x * block) - ox
        fy = int(self.astro.y * block) - oy
        img.paste(ell, (fx - ell.width // 2, fy - ell.height // 2 + 1), ell)
        self._paste(img, self.astro, spr, hop, block, ox, oy)

    def draw_into(self, img: Image.Image, block: int,
                  ox: int = 0, oy: int = 0) -> None:
        """就地画到**物理分辨率**的局部图：img 左上角 = 全屏物理 (ox, oy)。

        精灵按整数倍放大（`rover_px/astro_px`），1 个精灵像素正好落在
        整数个屏幕像素上 —— 画在逻辑层再 ×4 会把 18px 的精灵糊成一团。
        正式管线的图层顺序见 controller._moon_render（石头/舱在车之下），
        这里是自足的完整绘制（车辙 → 车 → 宇航员），供预览工具用。
        """
        if self.rover is not None:
            self.draw_tracks(img, block, ox, oy)
            self.draw_rover(img, block, ox, oy)
        if self.astro is not None:
            self.draw_astro(img, block, ox, oy)

    def boxes(self, block: int) -> list[tuple[int, int, int, int]]:
        """物理像素脏区：本帧与上一帧的**并集**（移动的东西必须旧框∪新框）。

        框必须按**当前帧实际贴的精灵**算 —— 八向精灵尺寸各不相同
        （rover-00 40×57 vs rover-01 55×52），用 sprites[0] 算会把转向后
        更宽的精灵裁掉一条，屏幕上留下永久的黑色轮廓残条
        （2026-12-03 用户截图 bug）。顶部再留 5*block 的小跳余量。
        """
        out = []
        specs: list[tuple] = []
        # 余量 (左, 上, 右, 下)：车 = 扬尘外扩 16 / 颠簸顶 4；宇航员 = 小跳顶 22
        pads = {"r": (-16, -4, 16, 16), "a": (-2, -(5 * 4 + 2), 2, 8)}
        if self.rover is not None:
            specs.append((self.rover, "r",
                          self.rover.sprites[self.rover.dir % len(self.rover.sprites)]))
        if self.astro is not None:
            spr, _hop = self.astro.current()
            specs.append((self.astro, "a", spr))
        for w, name, spr in specs:
            cur = self.footprint(w, spr, block)
            # 车辙线在脚位 ±轮距，框底必须盖住，否则新车辙
            # 落在框外、永远推不上屏（2026-12-03 bug）
            pl, pt_, pr_, pb = pads[name]
            cur = (cur[0] + pl, cur[1] + pt_, cur[2] + pr_, cur[3] + pb)
            prev = self._prev_boxes.get(name)
            self._prev_boxes[name] = cur
            b = cur if prev is None else (min(prev[0], cur[0]), min(prev[1], cur[1]),
                                          max(prev[2], cur[2]), max(prev[3], cur[3]))
            out.append(b)
        # 被淘汰的车辙点：单独一小块（重画时自动擦掉）
        for tx, ty, _di in self._evicted:
            x0 = int(tx * block) - 8
            y0 = int(ty * block) - 8
            out.append((x0, y0, x0 + 17, y0 + 17))
        self._evicted.clear()
        return out

    @staticmethod
    def _paste(img: Image.Image, w: _Walker, sprite: Image.Image,
               dy: int = 0, block: int = 4, ox: int = 0, oy: int = 0) -> None:
        """以脚底中心为锚点贴（精灵脚下就是站位），坐标从逻辑换到物理。"""
        img.paste(sprite, (int(w.x * block - sprite.width / 2) - ox,
                           int(w.y * block - sprite.height) + dy - oy), sprite)

    # ------------------------------------------------------------ 供预览/调试
    def footprint(self, w: _Walker, sprite: Image.Image,
                  block: int = 4) -> tuple[int, int, int, int]:
        return (int(w.x * block - sprite.width / 2),
                int(w.y * block - sprite.height),
                int(w.x * block + sprite.width / 2) + 1,
                int(w.y * block) + 1)
