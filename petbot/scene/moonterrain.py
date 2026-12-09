# -*- coding: utf-8 -*-
"""月球主题地形：把 HTML 预览定稿的「圆台山体环形山」移植进场景管线。

## 与海岛的本质区别

海岛是**场驱动**的：`field.py` 出离岸码值，`terrain.py` 按码值画滩涂。
环形山是**每图标一个坑**：坑的几何只取决于「该像素相对最近坑心的
归一化距离 nr 和方位角 az」，与场图无关 —— 所以渲染分两层：

1. **几何层**（`_build_lut`）：在 (nr × az) 极坐标网格上做 HTML 同款
   45° 视线步进（march），每个格点算出「先撞到哪层表面 + 撞在哪档深度」。
   结果是一张**查找表**；nr/az 都按坑半径归一化，所有坑共用一张。
2. **着色层**（`compose`）：整屏 numpy —— 每像素求最近坑 → (nr, az)
   → 查表得表面类型/深度档 → 按定稿调色板与分块纹理上色。

为什么不用场插值做液态变形：坑的方位角信息不在场图里，两帧场混合
会把坑周方位搅乱。月球 v1 图标变化**直接重建**（整屏重算 <30ms）；
后续要不要补变形另议。

## 色板纪律

全部实测或取中点（AGENTS 硬规矩 3）：环顶/坑底/内壁/外坡四色来自
参考图逐像素聚类，中间档取已有两色的中点，不新造色。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from . import terrain as _terrain

MOON_ASSETS = Path(__file__).resolve().parents[2] / "assets" / "moon"

# ---------------------------------------------------------------- 色板
CREAM_HI = (249, 245, 236)   # 环顶（最亮，实测）
FLOOR = (250, 235, 221)      # 坑底中位色（实测）
INNER = (221, 209, 199)      # 内壁中位色（实测）
INNER_D = (188, 185, 183)    # 内壁暗档（实测）
WALL = (103, 106, 120)       # 外坡中位色（实测）
WALL_D = (65, 76, 95)        # 外坡暗档（实测）
WALL_DD = (47, 60, 82)       # 最暗缝/投影（实测）
PLAIN = (131, 130, 138)      # 平原主色（实测）
PLAIN_D = (108, 109, 124)    # 平原斑驳（实测）
LINE = (85, 90, 107)         # 分界线（实测）
SHADOW = (146, 146, 152)     # 坑底影色 = INNER_D 与 WALL 中点
INNER_HI = (240, 234, 226)   # 内壁受光提亮目标 = 内壁系浅档

# 表面类型编号（与 LUT 的 part 输出一致）
P_RING, P_OUTER, P_INNER, P_FLOOR, P_GROUND = 0, 1, 2, 3, 4

LAST_DEBUG: dict = {}     # 最近一次 compose 的面归属快照（压测诊断用）
DEBUG_CAPTURE = False     # 压测时置 True 才记录，生产路径零开销


@dataclass
class MoonConfig:
    """参数与 HTML 定稿 `preview/crater-parts-preview.html` 的 P 默认值一致。

    （曾按裁切截图估读改过一版 0.05/0.28/1.00/0/0.34/1.00/39/0.95/0.04/seed2，
    已作废 —— 以 HTML 为准，面板数值被裁不可靠。）
    """
    halfw: float = 0.06       # 环宽
    hwall: float = 0.18       # 墙高（Ry 归一化单位）
    kf: float = 0.77          # 坑底收窄（坑底半径 = kf × 坑口；1.00 = 圆柱）
    dish_in: float = 0.65     # 内壁凹陷（0 = 直锥面）
    flare: float = 0.14       # 外坡展开（坡脚外扩比例）
    dish_out: float = 0.85    # 外坡凹陷
    gullies: int = 20         # 外沟数
    facets: int = 6           # 内棱数
    aspect: float = 0.79      # 纵横比（Ry/Rx）
    wob: float = 0.033        # 轮廓起伏
    seed: int = 1             # 确定性噪声种子（重建间不重掷）
    stroke: bool = True       # 远侧轮廓描边
    crater_pad: float = 2.8   # 图标坑半径 = 图标矩形半宽 × 此系数（2.8 → 相邻坑连成台地）
    bg_craters: int = 0       # 背景坑数量（0 = 关，2026-12-03 用户定：没图标的地方不生成环形山）
    bg_min: float = 18.0      # 背景坑最小半径（逻辑像素）
    bg_max: float = 70.0      # 背景坑最大半径（对数均匀分布）
    merge_flatten: bool = True   # 并坑时把「贴着两个不同坑底」的内部矮墙淹没
    flatten_reach: int = 6    # 夹持距离：越小脊越长，越大脊越短（6 = 定稿）
    base_tex: str = "sky-base-01.png"   # 背景层：assets/moon/ 下的基底图
    base_palette: int = 64    # 基底图压色板的档数（原图 59 色，等于不压）
    base_dim: float = 0.97    # 基底压暗系数（让环顶的高光更跳）
    rover_px: int = 2         # 玉兔号：1 个精灵像素 = 几个屏幕像素（物理分辨率）
    astro_px: int = 2         # 宇航员同上
    deco_tex: str = "deco-01.png"   # 装饰层素材（基地舱）
    deco_count: int = 1       # 同时存在的装饰个数（0 = 关）
    deco_scale: float = 1.0   # 装饰缩放（1.0 = 原尺寸 293×183 物理像素）
    stone_count: int = 12     # 散落石头个数（0 = 关；素材 assets/moon/stones）
    stone_scale: float = 2.0  # 石头缩放（2.0 = 整数倍放大，与玉兔号同量级）
    astro_area: tuple = (0.0, 0.0, 1.0, 1.0)
    """宇航员活动框（逻辑尺寸的 0~1 比例，x0,y0,x1,y1）。
    2026-12-09 用户按桌面蓝框指定：只在这块区域里走，不贴两侧图标栏。"""
    actor_fps: float = 60.0   # 动态层帧率（与地形帧率无关）
    actor_walk_fps: float = 12.0  # 精灵走路循环的切换频率（帧/秒）
    grow_s: float = 0.7       # 出场动画时长（秒）
    grow_fps: float = 30.0    # 出场动画帧率；预生成后每帧只是点亮像素，开销 <1ms
    grow_noise: float = 0.4   # 像素前沿的噪声错位量（0 = 干净同心圆）


def _mix(a, b, t):
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def _ramp(*stops):
    return np.array([[c[0], c[1], c[2]] for c in stops], dtype=np.float32)

# 色阶表（内壁 2026-12-03 统一变浅一档定稿；外坡保持四档）
IN_RAMP = _ramp(_mix(CREAM_HI, INNER, 0.30), _mix(INNER, CREAM_HI, 0.40),
                _mix(INNER, CREAM_HI, 0.10), _mix(INNER, INNER_D, 0.45))
OUT_RAMP = _ramp(_mix(WALL, PLAIN, 0.30), WALL,
                 _mix(WALL, WALL_D, 0.55), WALL_D)


# ------------------------------------------------- 几何参数（无预计算表）

def _march_px(u, p, mask, prof, ge, wtab, hw, nstep=16):
    """视线步进（向量化），**与 HTML marchIn/marchOut 逐句同构**。

    u/p 为相对坑心的归一化坐标块；剖面参数取归一化深度 d/hn；
    轮廓起伏取**当前步进点**方位角、查**本坑**的 wtab。
    不分 LUT、不量化，逐像素算 —— 边界与 HTML 逐像素一致。
    """
    hit = np.zeros(u.shape, np.float32)
    a = np.zeros(u.shape, np.float32)
    b = np.zeros(u.shape, np.float32)
    alive = np.zeros(u.shape, bool)
    for s in range(1, nstep + 1):
        d = hw * s / nstep
        wy = p - d
        r = np.hypot(u, wy)
        widx = ((np.arctan2(wy, u) + np.pi) * 162.97466).astype(np.int64) & 1023
        edge = prof(np.float32(d / hw)) * wtab[widx]
        cross = (r >= edge) if ge else (r <= edge)
        fresh = cross & (hit <= 0) & mask & ~alive
        hit[fresh] = d
        a[fresh] = d - hw / nstep
        b[fresh] = d
        alive |= fresh
    act = alive & mask
    if act.any():
        for _ in range(4):
            m = (a + b) / 2
            wy = p - m
            r = np.hypot(u, wy)
            widx = ((np.arctan2(wy, u) + np.pi) * 162.97466).astype(np.int64) & 1023
            edge = prof(m / hw) * wtab[widx]
            cross = (r >= edge) if ge else (r <= edge)
            b = np.where(act & cross, m, b)
            a = np.where(act & ~cross, m, a)
    return np.where(act, b, 0.0).astype(np.float32)


class _Geo:
    """坑的几何参数与剖面函数（月球静帧，不预计算查找表）。"""

    WOB_N = 1024             # 与 HTML wtab 完全一致（1024 项 + &1023 索引）

    def __init__(self, cfg: MoonConfig):
        c = cfg
        self.cfg = c
        self.r_in = 1.0 - c.halfw
        self.r_out = 1.0 + c.halfw
        self.hw = c.hwall
        self.kf_r = c.kf * self.r_in
        self.g_in = 1.0 + 1.4 * c.dish_in
        self.g_out = 1.0 + 1.1 * c.dish_out
        # nr 上限：坡脚最外 + 墙高位移 + 接触投影带
        self.nr_max = self.r_out * (1.0 + c.flare) + self.hw + 0.25
        self._wob_cache: dict[int, np.ndarray] = {}

    # ---- 剖面与步进（逻辑与 HTML 逐句对应）----
    def wob_table(self, seed: int) -> np.ndarray:
        """**按坑**生成 1024 项轮廓起伏表（每坑一个种子，形状各不相同）。

        与 HTML wtab 逐项一致：th=(i/1024)*2π-π，查询走 ((th+π)*162.97466)&1023。
        """
        t = self._wob_cache.get(seed)
        if t is None:
            wth = (np.arange(self.WOB_N, dtype=np.float32) / self.WOB_N) \
                * 2 * np.pi - np.pi
            s = float(seed)
            t = (1.0 + self.cfg.wob * (
                0.60 * np.sin(5 * wth + s * 1.7)
                + 0.28 * np.sin(13 * wth + s * 3.1)
                + 0.14 * np.sin(29 * wth + s * 5.3))).astype(np.float32)
            self._wob_cache[seed] = t
        return t

    @staticmethod
    def wob_idx(az: np.ndarray) -> np.ndarray:
        return ((az + np.pi) * 162.97466).astype(np.int64) & (_Geo.WOB_N - 1)

    def _r_in_prof(self, t):
        """内壁母线：t∈[0,1]，0=墙顶坑口 → 1=墙脚坑底，幂指>1 = 内凹。"""
        return self.r_in * (1.0 - (1.0 - self.cfg.kf) * np.power(t, self.g_in))

    def _r_out_prof(self, t):
        """外坡母线：t∈[0,1]，0=环顶外缘 → 1=坡脚，外扩 + 内凹。"""
        return self.r_out * (1.0 + self.cfg.flare * np.power(t, self.g_out))


_GEOM_CACHE: dict[tuple, _Geo] = {}
_BG_CACHE: dict[tuple, list] = {}     # 背景坑布局：只生成一次，图标拖动不重排


def _geo_for(cfg: MoonConfig) -> _Geo:
    key = (cfg.halfw, cfg.hwall, cfg.kf, cfg.dish_in, cfg.flare, cfg.dish_out,
           cfg.aspect, cfg.wob, cfg.seed)
    g = _GEOM_CACHE.get(key)
    if g is None:
        g = _Geo(cfg)
        _GEOM_CACHE[key] = g
    return g


_BASE_CACHE: dict[tuple, np.ndarray] = {}


def _base_frame(c: MoonConfig, W: int, H: int) -> np.ndarray:
    """整屏月壤基底（逻辑分辨率）：基底图 → 等比放大 → 居中裁切 → 压暗。

    只取决于画布尺寸和参数，**与图标无关** —— 图标怎么拖，背景一像素都不变
    （背景一旦随图标重掷，整片月壤会「换脸」）。

    **等比放大**而不是拉伸到 (W, H)：像素图一旦横竖比不同，方块会变成
    长方形，读起来就是「糊」的。缩放比取 0.5 的整数倍（1.5 → 屏上 6px
    一格），比地形的 4px 粗一档，这是允许的（2026-12-03 用户定）。
    """
    key = (W, H, c.base_tex, c.base_palette, round(c.base_dim, 3))
    a = _BASE_CACHE.get(key)
    if a is None:
        im = Image.open(MOON_ASSETS / c.base_tex).convert("RGB")
        sw, sh = im.size
        s = max(W / sw, H / sh)
        s = math.ceil(s * 2) / 2.0                      # 0.5 的整数倍
        im = im.resize((max(W, int(round(sw * s))),
                        max(H, int(round(sh * s)))), Image.NEAREST)
        left, top = (im.width - W) // 2, (im.height - H) // 2
        im = im.crop((left, top, left + W, top + H))
        im = _terrain._quantize(im, c.base_palette)
        a = np.asarray(im, dtype=np.float32)
        if c.base_dim != 1.0:
            a = a * c.base_dim
        _BASE_CACHE[key] = a
    return a


def crater_geometry(rects: list[tuple[int, int, int, int]],
                    cfg: MoonConfig | None = None, block: int = 4,
                    origin: tuple[int, int] = (0, 0)
                    ) -> list[tuple[float, float, float, float]]:
    """每个图标的坑几何 (cx, cy, rx, ry)，**逻辑坐标**。

    动态层判「是不是平原」要用它，必须和 compose 里用的完全同一套数
    （两套算法算出来的坑位只要差半像素，实体就会站到坑壁上）。
    """
    c = cfg or MoonConfig()
    out = []
    for l, t, r, b in rects:
        rx = max((r - l) / 2, (b - t) / 2) / block * c.crater_pad
        out.append((((l + r) / 2 - origin[0]) / block,
                    ((t + b) / 2 - origin[1]) / block, rx, rx * c.aspect))
    return out


# ---------------------------------------------------------------- compose
def crater_bounds(rect: tuple[int, int, int, int],
                  cfg: MoonConfig | None = None, block: int = 4,
                  origin: tuple[int, int] = (0, 0)
                  ) -> tuple[int, int, int, int]:
    """一个图标坑在逻辑坐标下的完整外接框（生长动画算脏区用，含影余量）。"""
    c = cfg or MoonConfig()
    geo = _geo_for(c)
    cx = ((rect[0] + rect[2]) / 2 - origin[0]) / block
    cy = ((rect[1] + rect[3]) / 2 - origin[1]) / block
    rx = max(rect[2] - rect[0], rect[3] - rect[1]) / 2 / block * c.crater_pad
    ry = rx * c.aspect
    R = geo.nr_max + 0.2
    return (int(math.floor(cx - rx * R)) - 2, int(math.floor(cy - ry * R)) - 2,
            int(math.ceil(cx + rx * R)) + 3, int(math.ceil(cy + ry * R)) + 3)


def compose(size: tuple[int, int], rects: list[tuple[int, int, int, int]],
            cfg: MoonConfig | None = None, block: int = 4,
            origin: tuple[int, int] = (0, 0),
            seeds: list[int] | None = None,
            region: tuple[int, int, int, int] | None = None) -> Image.Image:
    """画月球底面 + 每个矩形一个环形山，返回逻辑分辨率 RGB 图。

    rects 为**物理像素**矩形（与 DesktopIcons 一致），内部按 block 缩到
    逻辑分辨率；origin 是屏幕左上角物理坐标。

    seeds 与 rects 一一对应，决定每个坑的**形态**（轮廓起伏/沟/棱）；
    不传则按序号派生。**大小只由矩形尺寸和 crater_pad 决定，与种子无关。**

    region 是逻辑坐标下的子矩形 (x0, y0, x1, y1)：只算这一块并返回该块，
    四周多算几像素保证 flatten / 接触影与整屏渲染逐像素一致。给生长动画用
    —— 单坑区域约 10ms，整屏 37 个坑要 200ms+。
    """
    cfg = cfg or MoonConfig()
    W, H = size
    geo = _geo_for(cfg)
    c = cfg

    # 区域渲染的边界：向外扩 pad，覆盖 flatten 夹持、接触影与「墙根采样」
    # （坑底影挂在墙根，采样半径约 0.85rx，pad 必须够，否则区域边上有接缝）
    pad = max(c.flatten_reach + 4, 24)
    if region is None:
        ax0, ay0, ax1, ay1 = 0, 0, W, H
    else:
        ax0 = max(0, int(region[0]) - pad)
        ay0 = max(0, int(region[1]) - pad)
        ax1 = min(W, int(region[2]) + pad)
        ay1 = min(H, int(region[3]) + pad)
    Rw, Rh = max(1, ax1 - ax0), max(1, ay1 - ay0)

    yy, xx = np.mgrid[ay0:ay1, ax0:ax1].astype(np.float32)
    xi, yi = xx, yy                                    # 整数网格（纹理 hash 用）
    xx = xx + 0.5                                      # 像素中心（HTML x+0.5）
    yy = yy + 0.5
    # ---- 背景层：用户给的基底图 ----
    s = c.seed
    img = _base_frame(c, W, H)[ay0:ay1, ax0:ax1].astype(np.float32, copy=True)

    if not rects:
        return _finish(img, region, ax0, ay0)

    # ---- 每坑几何（逻辑像素）：图标坑 + 自动生成的背景坑群 ----
    # 背景坑是月面地形本身（HTML「换一个」的思路搬进场景）：种子确定、
    # 大小对数均匀分布、位置随机；图标只是恰好坐在自己的坑里。
    geo_list = crater_geometry(rects, c, block, origin)
    centers = [(g[0], g[1]) for g in geo_list]
    rxs = [g[2] for g in geo_list]
    crater_seeds = [seeds[k] if seeds is not None else c.seed + k * 17
                    for k in range(len(rects))]
    # 背景坑只生成一次，按 (画布, 种子, 参数) 缓存。
    # **不能**每次按当前图标位置重排：图标拖动时整屏背景坑会集体跳位，
    # 流变再顺也会被「背景瞬移」毁掉（2026-12-03 做液态变形时确认）。
    bg_key = (W, H, c.seed, c.bg_craters, c.bg_min, c.bg_max, c.aspect)
    bg = _BG_CACHE.get(bg_key)
    if bg is None:
        rng = np.random.default_rng(1000 + c.seed)
        # 图标坑是用户的工作区标记，必须完整端正 —— 首次生成时避让它们。
        # 大坑之间再互相避让（大叠大会吃掉亮带、裙边互压，单坑读着歪）；
        # 小坑之间随便叠，保留自然感。
        icon_obs = [(centers[i][0], centers[i][1], rxs[i])
                    for i in range(len(rects))]
        big_obs: list[tuple[float, float, float]] = []
        bg = []
        tries = 0
        while len(bg) < c.bg_craters and tries < 300:
            tries += 1
            x, y = float(rng.uniform(0, W)), float(rng.uniform(0, H))
            r = float(c.bg_min * (c.bg_max / c.bg_min) ** rng.random())
            sd = int(rng.integers(1, 100000))      # 每坑独立随机种子
            if any((x - px) ** 2 + (y - py) ** 2 < (1.6 * (r + pr)) ** 2
                   for px, py, pr in icon_obs):
                continue
            if r > (c.bg_min * c.bg_max) ** 0.5:                # 大坑才避大坑
                if any((x - px) ** 2 + (y - py) ** 2 < (2.0 * (r + pr)) ** 2
                       for px, py, pr in big_obs):
                    continue
                big_obs.append((x, y, r))
            bg.append((x, y, r, sd))
        _BG_CACHE[bg_key] = bg
    for (x, y, r, sd) in bg:
        centers.append((x, y))
        rxs.append(r)
        crater_seeds.append(sd)
    cx_a = np.array([g[0] for g in centers], dtype=np.float32)
    cy_a = np.array([g[1] for g in centers], dtype=np.float32)
    rx_a = np.array(rxs, dtype=np.float32)
    ry_a = rx_a * c.aspect
    # 每坑一张轮廓起伏表（K×1024，很轻）；着色时按像素所属坑取行
    wob_all = np.stack([geo.wob_table(sd) for sd in crater_seeds])

    # ---- 多坑并集：逐坑在包围盒内**直接逐像素 march**，按表面优先级取胜者 ----
    # 坑底 > 内壁 > 环顶 > 外坡 > 平原：相交两坑的坑底融成一片洼地，
    # 墙只留在并集外缘 —— 不会出现「A 的环顶切进 B 的坑底」的接缝。
    # 不做极坐标查找表：月球是静帧，逐像素 march 每次重建约 200ms，
    # 换来与 HTML 逐像素一致的边界（查表量化会让边界抖 1px）。
    K = len(centers)                       # 图标坑 + 背景坑群一起并集
    rank = np.full((Rh, Rw), -1, dtype=np.int8)
    part = np.full((Rh, Rw), P_GROUND, dtype=np.uint8)
    band = np.zeros((Rh, Rw), dtype=np.uint8)
    tfrac = np.zeros((Rh, Rw), dtype=np.float32)
    sel = np.full((Rh, Rw), -1, dtype=np.int32)
    R = geo.nr_max
    for i in range(K):
        cx, cy = float(cx_a[i]), float(cy_a[i])
        rx, ry = float(rx_a[i]), float(ry_a[i])
        bx0 = max(ax0, int(np.floor(cx - rx * R)))
        bx1 = min(ax1, int(np.ceil(cx + rx * R)) + 1)
        by0 = max(ay0, int(np.floor(cy - ry * R)))
        by1 = min(ay1, int(np.ceil(cy + ry * R)) + 1)
        if bx1 <= bx0 or by1 <= by0:
            continue
        # 全域包围盒 → 本区域内的切片
        lx0, lx1 = bx0 - ax0, bx1 - ax0
        ly0, ly1 = by0 - ay0, by1 - ay0
        u = (xx[ly0:ly1, lx0:lx1] - cx) / rx
        p = (yy[ly0:ly1, lx0:lx1] - cy) / ry
        wtab_i = wob_all[i]
        wxi = geo.wob_idx(np.arctan2(p, u))
        rn0 = np.maximum(np.hypot(u, p), 1e-6) / wtab_i[wxi]
        p_i = np.full(u.shape, P_GROUND, dtype=np.uint8)
        b_i = np.zeros(u.shape, dtype=np.uint8)
        f_i = np.zeros(u.shape, dtype=np.float32)
        inside = rn0 < geo.r_in
        outside = rn0 > geo.r_out
        p_i[(rn0 <= geo.r_out) & (rn0 >= geo.r_in)] = P_RING
        hi = _march_px(u, p, inside, geo._r_in_prof, True, wtab_i, geo.hw)
        ho = _march_px(u, p, outside, geo._r_out_prof, False, wtab_i, geo.hw)
        for hit, ptype in ((hi, P_INNER), (ho, P_OUTER)):
            mm = hit > 0
            if mm.any():
                t = hit[mm] / max(geo.hw, 1e-6)
                b_i[mm] = np.minimum(3, (t * 4).astype(np.int64))
                f_i[mm] = t
                p_i[mm] = ptype
        p_i[inside & (hi <= 0)] = P_FLOOR
        # 表面优先级（-1 = 平原，永不覆盖）
        pr_i = np.full(u.shape, -1, dtype=np.int8)
        pr_i[p_i == P_OUTER] = 1
        pr_i[p_i == P_RING] = 2
        pr_i[p_i == P_INNER] = 3
        pr_i[p_i == P_FLOOR] = 4
        rv = rank[ly0:ly1, lx0:lx1]
        better = pr_i > rv
        rank[ly0:ly1, lx0:lx1] = np.where(better, pr_i, rv)
        part[ly0:ly1, lx0:lx1] = np.where(better, p_i,
                                          part[ly0:ly1, lx0:lx1])
        band[ly0:ly1, lx0:lx1] = np.where(better, b_i,
                                          band[ly0:ly1, lx0:lx1])
        tfrac[ly0:ly1, lx0:lx1] = np.where(better, f_i,
                                           tfrac[ly0:ly1, lx0:lx1])
        sel[ly0:ly1, lx0:lx1] = np.where(better, np.int32(i),
                                         sel[ly0:ly1, lx0:lx1])
    has = sel >= 0
    bi = np.where(has, sel, 0)
    # 可选：淹没内部矮墙 —— 两坑之间的环顶/内壁若在 N px 内被**两个不同
    # 坑的坑底**夹住，就降为坑底，让合并区连成一片洼地。
    # 单坑自己的环顶只被自己 1 个坑底覆盖，不会被淹（外缘环顶保留）。
    if c.merge_flatten:
        cov = np.zeros((Rh, Rw), dtype=np.uint8)
        fl = part == P_FLOOR
        for i in range(K):
            mm = fl & (sel == i)
            if not mm.any():
                continue
            for _ in range(c.flatten_reach):
                g = mm.copy()
                g[1:, :] |= mm[:-1, :]
                g[:-1, :] |= mm[1:, :]
                g[:, 1:] |= mm[:, :-1]
                g[:, :-1] |= mm[:, 1:]
                mm = g
            cov += mm
        drowned = (cov >= 2) & ((part == P_RING) | (part == P_INNER))
        part[drowned] = P_FLOOR
        band[drowned] = 3
        tfrac[drowned] = 1.0
    cxg = cx_a[bi]
    cyg = cy_a[bi]
    rxg = rx_a[bi]
    ryg = ry_a[bi]
    seed_map = np.array(crater_seeds, dtype=np.int64)[bi]   # 每像素所属坑的种子

    dxn = (xx - cxg) / np.maximum(rxg, 1e-6)
    dyn = (yy - cyg) / np.maximum(ryg, 1e-6)
    azg = np.arctan2(dyn, dxn)
    wob = wob_all[bi, geo.wob_idx(azg)]              # 按所属坑取起伏
    nr_eff = np.hypot(dxn, dyn) / wob
    deff = nr_eff - 1.0
    d_in, d_out = geo.r_in - 1.0, geo.r_out - 1.0
    # 命中点坐标：视线沿 y 投到深度 t 处（u 不变）。纹理（外沟/内棱）
    # 必须锚在命中点方位角上（HTML atan2(p-t, u)），锚像素点会错位。
    h_dep = np.where((part == P_OUTER) | (part == P_INNER),
                     tfrac * c.hwall, 0.0).astype(np.float32)
    hy = dyn - h_dep
    az_hit = np.arctan2(hy, dxn)
    r_hit = np.hypot(dxn, hy) + 1e-6

    # ---- 接触投影（坡脚外，往左下拖）----
    rr2 = np.hypot(dxn, dyn - c.hwall)
    base_w = geo.r_out * (1.0 + c.flare)
    sw = 0.10 + 0.10 * c.hwall
    tt = (rr2 - base_w) / sw
    cosaz = dxn / np.maximum(rr2, 1e-6)
    smt = np.clip((dyn - c.hwall + 0.05) / 0.35, 0, 1)
    sm = smt * smt * (3 - 2 * smt)                 # smoothstep(-0.05, 0.30, p-hn)
    sh = 0.55 * np.power(np.clip(1 - np.clip(tt, 0, 1), 0, 1), 1.6) \
        * (0.55 - 0.35 * np.clip(cosaz, -1, 1)) * sm * (tt > 0)
    for i in range(3):
        img[..., i] += (WALL_DD[i] - img[..., i]) * np.clip(sh, 0, 1)

    # ---- ① 环顶 ----
    m = has & (part == P_RING)
    for i in range(3):
        img[..., i][m] = CREAM_HI[i]
    m_edge = m & (deff <= d_in + 0.035)
    for i in range(3):
        img[..., i][m_edge] = CREAM_HI[i] * 0.55 + LINE[i] * 0.45

    # ---- ② 外坡：放射楔形沟（锚命中点方位角）----
    m = has & (part == P_OUTER)
    if m.any():
        cfo = (az_hit + np.pi) / (2 * np.pi) * c.gullies
        cell = np.floor(cfo).astype(np.int64)
        frac = cfo - cell
        # hash 用**本坑种子**（float64 向量化，与 HTML hash 同公式）
        hcv = np.mod(np.sin((cell * 1.7 + seed_map * 11.3) * 127.1)
                     * 43758.5453, 1.0)
        lit = np.cos(2 * np.pi * frac)
        cols = OUT_RAMP[np.clip(band, 0, 3)]
        ch3 = cols.copy()
        ch3 += (np.array([147, 147, 151], np.float32) - ch3) \
            * (0.25 * (0.5 + 0.5 * lit))[..., None]      # 受光侧提亮
        ch3 += (np.array(WALL_DD, np.float32) - ch3) \
            * (0.30 * (0.5 - 0.5 * lit))[..., None]      # 背光侧压深
        sliver = ((hcv > 0.88) & (tfrac < 0.6))[..., None]
        ch3 = np.where(sliver, ch3 + (np.array(INNER_D, np.float32) - ch3) * 0.45, ch3)
        deep = (hcv < 0.08)[..., None]
        ch3 = np.where(deep, ch3 + (np.array(WALL_DD, np.float32) - ch3) * 0.50, ch3)
        top = (tfrac < 0.10)[..., None]
        ch3 = np.where(top, ch3 + (np.array(WALL_DD, np.float32) - ch3) * 0.30, ch3)
        for i in range(3):
            img[..., i][m] = ch3[..., i][m]

    # ---- ③ 内月牙：分块棱 + 细竖缝（锚命中点方位角）----
    m = has & (part == P_INNER)
    if m.any():
        cfi = (az_hit + np.pi) / (2 * np.pi) * c.facets
        celli = np.floor(cfi).astype(np.int64)
        fraci = cfi - celli
        hcv = np.mod(np.sin((celli * 1.31 + seed_map * 4.7) * 127.1)
                     * 43758.5453, 1.0)
        litf = np.cos(2 * np.pi * fraci)
        left = np.clip(0.5 - 0.5 * dxn / r_hit, 0, 1)
        cols = IN_RAMP[np.clip(band, 0, 3)]
        ch3 = cols.copy()
        ch3 += (np.array(CREAM_HI, np.float32) - ch3) \
            * (0.22 + 0.20 * litf)[..., None]
        bright = (hcv > 0.80)[..., None]
        ch3 = np.where(bright, ch3 + (np.array(CREAM_HI, np.float32) - ch3) * 0.45, ch3)
        seam = ((fraci < 0.10) | (fraci > 0.90))[..., None]
        ch3 = np.where(seam, ch3 + (np.array(INNER_D, np.float32) - ch3) * 0.60, ch3)
        ch3 += (np.array(INNER_HI, np.float32) - ch3) * (0.12 * left)[..., None]
        for i in range(3):
            img[..., i][m] = ch3[..., i][m]

    # ---- ④ 坑底：碎点 + 远壁柔影 + 内壁投影 ----
    m = has & (part == P_FLOOR)
    if m.any():
        for i in range(3):
            img[..., i][m] = FLOOR[i]
        # 碎点：与 HTML 同一公式 hash(x*3.7+y*9.1+seed*13.7)，float64 算
        # （float32 在 sin 输入 ~3e5 处分辨率不足，碎点会整体错位）
        spv = np.mod(np.sin((xi.astype(np.float64) * 3.7
                             + yi.astype(np.float64) * 9.1
                             + s * 13.7) * 127.1) * 43758.5453,
                     1.0).astype(np.float32)
        for i in range(3):
            ch = img[..., i]
            ch = np.where(m & (spv > 0.988), ch + (INNER_D[i] - ch) * 0.55, ch)
            ch = np.where(m & (spv > 0.968) & (spv <= 0.988),
                          ch + (INNER_D[i] - ch) * 0.28, ch)
            img[..., i] = ch
        # 内壁投到坑底的影子：光源右上 → 影贴远壁脚、往左拖更长
        azf = np.arctan2(dyn - c.hwall, dxn)
        far = np.clip(-np.sin(azf), 0, 1)
        lef = np.clip(0.5 - 0.5 * np.cos(azf), 0, 1)
        reach = 0.10 + 0.22 * lef
        rff = np.hypot(dxn, dyn - c.hwall) + 1e-6
        edge = np.clip(1 - (geo.kf_r - rff) / reach, 0, 1)
        shK = np.clip(0.42 * edge * edge * (0.30 + 0.70 * far)
                      * (0.55 + 0.45 * lef), 0, 0.55)
        far_side = (dyn - c.hwall) < 0
        # 悬空影防护：并坑会把某坑的墙吃掉，墙没了它的坑底影就悬空。
        # 沿地面方位角采样墙根位置，那边不是自家内壁就不画影。
        rr_w = geo.kf_r + 0.08
        sx = np.rint(cxg + rr_w * np.cos(azf) * rxg).astype(np.int64)
        sy = np.rint(cyg + (rr_w * np.sin(azf) + c.hwall) * ryg
                     ).astype(np.int64)
        # 先按画布夹到边界（整屏渲染时与旧行为一致），再换到区域局部坐标
        sxl = np.clip(sx, 0, W - 1) - ax0
        syl = np.clip(sy, 0, H - 1) - ay0
        inb = (sxl >= 0) & (sxl < Rw) & (syl >= 0) & (syl < Rh)
        sxl = np.clip(sxl, 0, Rw - 1)
        syl = np.clip(syl, 0, Rh - 1)
        wall_there = inb & (part[syl, sxl] == P_INNER) & (sel[syl, sxl] == sel)
        far_side &= wall_there
        for i in range(3):
            ch = img[..., i]
            ch = np.where(m & far_side, ch + (INNER[i] - ch) * 0.22 * edge, ch)
            ch = np.where(m & far_side, ch + (SHADOW[i] - ch) * shK, ch)
            img[..., i] = ch

    # ---- 描边：远侧/侧向轮廓（外坡自身分界处不描）----
    if c.stroke:
        outline = has & (deff > d_out) \
            & (deff < d_out + 1.4 / np.maximum(rxg, 1e-6)) \
            & (dyn < 0.10) & (part != P_OUTER)
        for i in range(3):
            ch = img[..., i]
            ch = np.where(outline, ch + (LINE[i] - ch) * 0.40, ch)
            img[..., i] = ch

    # 调试快照（压测用：看每像素面归属；DEBUG_CAPTURE=False 时完全跳过）
    if DEBUG_CAPTURE:
        LAST_DEBUG.update(part=part, band=band, sel=sel, tfrac=tfrac,
                          cx=cx_a, cy=cy_a, rx=rx_a, ry=ry_a,
                          seeds=crater_seeds)
    return _finish(img, region, ax0, ay0)


def _finish(img: np.ndarray, region, ax0: int, ay0: int) -> Image.Image:
    """区域渲染：把算好的（带 pad 的）数组裁回调用方要的那块。"""
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")
    if region is None:
        return im
    x0, y0, x1, y1 = (int(v) for v in region)
    return im.crop((x0 - ax0, y0 - ay0, x1 - ax0, y1 - ay0))
