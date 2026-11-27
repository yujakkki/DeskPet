"""生成层：图标矩形 → 像素风海岛，合成到像素风海面上。

四层架构里的第二层。给定图标位置，算出一张整屏图；算完不动，直到图标变化。

## 为什么像素风要「先缩小再放大」

桌宠机器人是 64×112 的 sprite，按 **3 倍**显示（`RobotWindow(scale=3)`）——
它的一个美术像素 = 屏幕 3×3 个像素。

场景要跟它统一，就不能在 1920×1080 上直接画再「像素化」，那样会出现
1px 和 3px 两种颗粒混在一起。正确做法是**整条管线在 640×360 上跑**，
最后一步 `resize(×3, NEAREST)` 一次成型。这样全屏只有一种方块尺寸。

    屏幕 1920×1080  ──÷3──▶  逻辑 640×360  ──运算──▶  ×3 NEAREST  ──▶ 屏幕

## 像素感从哪来

不是「放大就有像素感」，是三件事叠出来的：

1. **调色板量化**：颜色数压到 12–16 个，色阶之间必须是硬边，不能有渐变
2. **抖动过渡**：两个色阶相接的地方用 4×4 Bayer 点阵交错，这是 16-bit 的语法
3. **整数对齐**：所有边缘落在逻辑像素格上，不落在半格

## 场的分辨率刚好对上

`FieldConfig.step=3` 时，1920×1080 的场网格是 642×362 —— 和逻辑画布 640×360
几乎重合（多出来的是边界余量）。所以**不需要改场，裁掉两格就直接是像素网格**。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance

from ..overlay.field import Field, FieldConfig, build_field

ROOT = Path(__file__).resolve().parents[2]
SEA_DIR = ROOT / "assets" / "sea"

# 场景像素块边长。4 是用户 2026-11-27 选定的值（比机器人的 3 更「像画出来的」）。
# 注意：机器人 sprite 仍按 3 倍显示，两者颗粒不同 —— 机器人是小面积元素，
# 实测不打架；要完全统一得把 RobotWindow(scale=3) 改成 4。
BLOCK = 4

# 4×4 Bayer 点阵：16 级有序抖动。像素画里两色相接的标准做法，
# 比随机噪点干净（噪点会变成霉斑），也比直接混色更像老硬件。
_BAYER4 = (
    0, 8, 2, 10,
    12, 4, 14, 6,
    3, 11, 1, 9,
    15, 7, 13, 5,
)


@dataclass
class TerrainConfig:
    """生成层参数。长度单位一律是**屏幕像素**，内部再折算到逻辑格。"""

    block: int = BLOCK
    field: FieldConfig = dc_field(default_factory=FieldConfig)

    wet_px: int = 10
    """湿沙带宽度（从水线往陆地量）。只是「刚被冲过」的一线暗沙，
    太宽（原来 20px）会变成给岛描了一圈咖啡色硬边，像贴纸。"""

    foam_px: int = 12
    """浪花白边宽度（从水线往海里量）。参考图的岸线是
    「浅水 → 白浪 → 干沙」，白边是最抢眼的那一笔，必须有。"""

    foam_color: tuple[int, int, int] = (245, 247, 242)
    """浪花白。不用纯白，纯白在米沙旁边会发灰。"""

    shallow_px: int = 26
    """浅滩带宽度（从白浪外缘往海里量）。分内外两档，朝大海方向变深。"""

    palette: int = 40
    """海面基础色数。

    14 色只够「几块平涂」；现在的基底是**大尺度平滑渐变**，14 色会把它压成
    几条肉眼可见的色阶断层（A 版右上那条斜线就是这么来的）。40 色才撑得住。
    """

    sand_palette: int = 8
    """沙地色数。沙本身颜色接近，给 5–7 档足够。"""

    wet_shade: float = 0.90
    """湿沙相对干沙的亮度。像素风不用混合，直接压到调色板下一档。"""

    dome_shade: float = 1.0
    """岸边那一圈的压暗比例，做出「沙丘是隆起的」的侧壁阴影。

    为什么必须有：只靠一圈白浪，岛看起来像**贴在木板上的标本**（用户原话）。
    挨着水线加一条更暗的沙带，大脑就会把它读成「这是个鼓起来的丘，侧壁在背光」。
    0.84 是实测值：再暗就成了描边，再亮就看不出隆起。
    """

    dome_ramp_px: int = 12
    """侧壁阴影的过渡宽度（屏幕像素）。硬切会变成描边，必须有个渐变才像曲面。"""

    shallow_inner: tuple[int, int, int] = (136, 212, 188)
    """浅滩内圈（贴白浪）。最亮，才有「水在岸边变浅」的感觉。"""

    shallow_color: tuple[int, int, int] = (136, 212, 188)
    """浅滩的青色。参考图里近岸的水是**更亮更浅的薄荷绿**，
    不是压暗的青 —— 用压暗会看着像沙丘的投影。"""

    shallow_solid: float = 0.88
    """浅滩里「实心」占的比例，剩下的用抖动淡出。
    全抖动会变成一片噪点（像素画里噪声 = 脏）。"""

    sand_contrast: float = 1.02
    """沙纹理在量化前的对比度倍数。沙本身太平，不拉开它压完色板就只剩一两个色。"""

    sand_dim: float = 0.93
    """沙整体压暗系数。桌面图标是**白字**，沙太亮就读不出来 —— 这是实测出来的，
    不是审美偏好：米白沙滩上白字几乎糊成一片。"""

    icon_pad: float = 0.0
    """图标名字底下的「托底阴影」强度（0 = 关）。

    为什么必须有：桌面图标的名字是**白色字 + 细阴影**，这套配色在深色壁纸上
    读得清，压在米白沙上几乎糊掉（实测过的，不是审美问题）。
    只在**标签那一条**压一小块暗沙，不动整个图标格 —— 早先按整格铺，
    相邻图标的暗块会连成脏斑。"""

    pad_pad: int = 10
    """阴影比标签外框外扩多少屏幕像素。"""

    label_color: tuple[int, int, int] = (228, 190, 142)
    """图标名字底下那块湿沙的暖褐色。比干沙暗三档，和沙是同一套色系。"""

    sand_tile: int = 1024
    """沙纹理平铺块边长（屏幕像素）。太小重复感明显，太大颗粒过细。"""

    shore_wobble_codes: int = 2
    """岸线的低频扰动幅度（码）。0 = 干净的等距岸线。

    1 码 = 2 屏效像素。开了之后浅滩和白浪的边会被水下沙脊「顶」出高低，
    看起来像地形而不是描边 —— 但也会让岸线失去规整感，手感要试。
    """

    decor_count: int = 0
    """沙滩点缀物的数量（0 = 关）。贝壳/石子/海草/海星，只在离水线够远的沙面上。"""

    dither: bool = True
    """浅滩过渡是否用 Bayer 抖动。关掉就是两级硬边。"""


@dataclass
class Terrain:
    image: Image.Image                # RGB，整屏尺寸（已放大）
    small: Image.Image                # RGB，逻辑尺寸（真正算出来的那张）
    field_: Field
    mask_land: Image.Image            # L，逻辑尺寸
    mask_wet: Image.Image
    mask_shallow: Image.Image
    ms: float = 0.0
    breakdown: list[tuple[str, float]] = dc_field(default_factory=list)

    @property
    def size(self) -> tuple[int, int]:
        return self.image.size


# ---------------------------------------------------------------- 工具

def _quantize(img: Image.Image, colors: int, dither: bool = False) -> Image.Image:
    """压色板。MEDIANCUT 是 C 实现，640×360 约 5ms。

    量化之后色阶变硬，这就是像素感的第一个来源。
    `dither=True` 时用 Floyd–Steinberg：沙面本来只有极细微的起伏，
    开了它这些起伏会变成颗粒感的点阵 —— 像素画里「用抖动代替渐变」的语法。
    海面不能开，会变成噪点。
    """
    if colors >= 256:
        return img
    return img.quantize(
        colors=colors, method=Image.MEDIANCUT,
        dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE,
    ).convert("RGB")


def _bayer(width: int, height: int) -> Image.Image:
    """铺满整张的 Bayer 点阵（0..255）。"""
    tile = Image.new("L", (4, 4))
    tile.putdata([v * 17 for v in _BAYER4])
    out = Image.new("L", (width, height))
    for y in range(0, height, 4):
        for x in range(0, width, 4):
            out.paste(tile, (x, y))
    return out


def _dither_mask(density: Image.Image, width: int, height: int) -> Image.Image:
    """密度图（0..255）→ 抖动遮罩（0 或 255），用 Bayer 4×4。

    做法：`density - bayer + 127 >= 128` 就是该点落色。
    offset 必须是 **127 不是 128**：取 128 时，「密度 0」的区域里 Bayer 值为 0
    的那 1/16 个格子仍会满足条件 → 整片海被打上一层规整网点。
    2026-11-27 踩过，症状是海面出现均匀脏点，看着像半调印刷。

    Bayer 是**规则**点阵，只适合给色阶之间做过渡（沙/浅滩）。浪花、碎沫这种
    有机形状必须用 `_noise_mask`，否则会看到一层棋盘格。
    """
    diff = ImageChops.subtract(density, _bayer(width, height), scale=1.0, offset=127)
    return diff.point(lambda v: 255 if v >= 128 else 0)


def _noise_mask(density: Image.Image, width: int, height: int,
                sigma: float = 90.0) -> Image.Image:
    """同 `_dither_mask`，但用高斯白噪代替 Bayer 点阵 → 不规则碎点。

    浪花外缘、泡沫沫子用它。用 Bayer 会得到整齐的棋盘格，一眼假。
    """
    noise = Image.effect_noise((width, height), sigma)
    diff = ImageChops.subtract(density, noise, scale=1.0, offset=127)
    return diff.point(lambda v: 255 if v >= 128 else 0)


def _ramp_density(fld: Field, lo: int, hi: int, size: tuple[int, int],
                  top: int) -> Image.Image:
    """码值 lo→hi 线性衰减的密度图（lo 处最密）。"""
    lut = bytearray(256)
    span = max(1, hi - lo)
    for c in range(256):
        if c <= lo:
            lut[c] = top
        elif c >= hi:
            lut[c] = 0
        else:
            lut[c] = int(round(top * (1.0 - (c - lo) / span)))
    return fld.img.point(bytes(lut)).resize(size, Image.NEAREST)


def _hard_band(fld: Field, lo: int, hi: int, size: tuple[int, int]) -> Image.Image:
    """码值落在 [lo, hi] → 255，其余 0。硬边，不做模糊。"""
    lut = bytes(255 if lo <= c <= hi else 0 for c in range(256))
    return fld.img.point(lut).resize(size, Image.NEAREST)


def _tile_mirror(tile: Image.Image, size: tuple[int, int]) -> Image.Image:
    """镜像平铺。直接平铺会在接缝处出现一条硬线，翻转拼接能让颜色对上。"""
    w, h = tile.size
    out = Image.new("RGB", size)
    flips = {
        (0, 0): tile,
        (1, 0): tile.transpose(Image.FLIP_LEFT_RIGHT),
        (0, 1): tile.transpose(Image.FLIP_TOP_BOTTOM),
        (1, 1): tile.transpose(Image.FLIP_LEFT_RIGHT).transpose(Image.FLIP_TOP_BOTTOM),
    }
    ny = (size[1] + h - 1) // h
    nx = (size[0] + w - 1) // w
    for ty in range(ny):
        for tx in range(nx):
            out.paste(flips[(tx % 2, ty % 2)], (tx * w, ty * h))
    return out


def _brightness(img: Image.Image, k: float) -> Image.Image:
    return Image.eval(img, lambda v: max(0, min(255, int(v * k))))


# ---------------------------------------------------------------- 资源

def load_sea(name: str = "ocean-open-01.png") -> Image.Image | None:
    p = SEA_DIR / name
    return Image.open(p).convert("RGB") if p.exists() else None


def load_sand(name: str = "sand-warm-02.png") -> Image.Image | None:
    p = SEA_DIR / name
    return Image.open(p).convert("RGB") if p.exists() else None


# ---------------------------------------------------------------- 主流程

def compose(
    ocean: Image.Image | None,
    rects: list[tuple[int, int, int, int]],
    cfg: TerrainConfig | None = None,
    sand: Image.Image | None = None,
    origin: tuple[int, int] = (0, 0),
    size: tuple[int, int] = (1920, 1080),
) -> Terrain:
    """海面 + 岛屿 → 一张整屏像素图。

    `rects` 是屏幕坐标，`origin` 是画布左上角在屏幕上的位置。
    `build_field` 要的是画布局部坐标（它的 docstring 写反了，见阶段A审计记录）。
    """
    import time

    t0 = time.perf_counter()
    marks: list[tuple[str, float]] = []

    def mark(name: str) -> None:
        marks.append((name, round((time.perf_counter() - t0) * 1000, 1)))

    cfg = cfg or TerrainConfig()
    block = max(1, cfg.block)
    # 场的网格步长必须等于像素块边长，否则遮罩在缩放时会被压到半格，
    # 全屏就出现两种颗粒尺寸 —— 这是像素风最容易翻车的地方，绑死。
    cfg.field.step = block
    lw, lh = size[0] // block, size[1] // block
    ox, oy = origin
    local = [(l - ox, t - oy, r - ox, b - oy) for l, t, r, b in rects]

    fld = build_field(local, size, cfg.field)
    shore = cfg.field.shore_code
    per_code = cfg.field.span / 255.0          # 1 个码值 = 多少屏幕像素
    wet_codes = max(1, int(round(cfg.wet_px / per_code)))
    foam_codes = max(1, int(round(cfg.foam_px / per_code)))
    shallow_codes = max(1, int(round(cfg.shallow_px / per_code)))
    mark("field")

    # ---- 逻辑画布上的海面 ----
    if ocean is None:
        base = Image.new("RGB", (lw, lh), (26, 62, 78))
    else:
        base = ocean.resize((lw, lh), Image.LANCZOS)
    base = _quantize(base, cfg.palette)
    mark("sea")

    land = _hard_band(fld, 0, shore - 1, (lw, lh))
    wet = _hard_band(fld, max(0, shore - wet_codes), shore - 1, (lw, lh))
    mark("masks")

    small = base.copy()

    # ---- 岸线三段：白浪 → 浅滩（实心 + 抖动淡出） ----
    # 顺序按水往陆走：浅滩在外、白浪贴岸。参考图就是这三段，
    # 少掉白浪那一段，沙和海就是硬碰硬地贴在一起，像色块拼图。
    foam_end = shore + foam_codes

    # 岸线不能是「离岸 N 码」的等距偏移 —— 那样是一条尺子画的圆弧，看着像
    # 贴在木板上的标本（用户原话）。真实的海岸线是被水下的沙脊撑出高低的，
    # 你看到的「尖尖的东西一半埋在水里」就是这个：浅水的边被地形扰动过。
    #
    # 做法：给场值叠一层**低频**噪声位移（±3 码 ≈ ±6px），再用位移后的场取带。
    # 噪声必须先缩到很小再 BICUBIC 放大，才是「大块起伏」而不是碎点。
    if cfg.shore_wobble_codes > 0:
        small_w, small_h = max(4, lw // 14), max(4, lh // 14)
        rough = Image.effect_noise((small_w, small_h), 70).resize(
            (lw, lh), Image.BICUBIC)
        top = cfg.shore_wobble_codes
        # 二值位移而不是 0/1/2 三档：三档会把白浪切成「一层层同心环」，
        # 二值出来才是整块粗细不一的浪。
        wob = rough.point(lambda v: top if v >= 132 else 0)
    else:
        wob = Image.new("L", (lw, lh), 0)
    fd = ImageChops.add(fld.img, wob)

    def band_on(lo: int, hi: int) -> Image.Image:
        """在「扰动后的场」上取带。岸线由此变成一条有起伏的曲线。"""
        return fd.point(bytes(255 if lo <= c <= hi else 0
                              for c in range(256))).resize((lw, lh),
                                                           Image.NEAREST)

    foam = band_on(shore, foam_end)

    density = land
    if cfg.shallow_px > 0 and cfg.shallow_color:
        solid_end = max(1, int(shallow_codes * cfg.shallow_solid))
        dither_end = max(solid_end + 1, shallow_codes)
        small.paste(Image.new("RGB", (lw, lh), cfg.shallow_color),
                    mask=_hard_band(fld, foam_end, foam_end + solid_end - 1,
                                    (lw, lh)))
        if cfg.dither:
            dens = _ramp_density(fld, foam_end + solid_end,
                                 foam_end + dither_end, (lw, lh), top=245)
            small.paste(Image.new("RGB", (lw, lh), cfg.shallow_color),
                        mask=_noise_mask(dens, lw, lh))
        density = _ramp_density(fld, shore, foam_end + dither_end,
                                (lw, lh), top=245)
    mark("shallow")

    # ---- 沙：纹理缩到逻辑尺度再镜像平铺，然后压色板 ----
    if sand is not None:
        tile = sand.resize((max(4, cfg.sand_tile // block),) * 2, Image.LANCZOS)
        if cfg.sand_contrast != 1.0:
            tile = ImageEnhance.Contrast(tile).enhance(cfg.sand_contrast)
        sand_full = _tile_mirror(tile, (lw, lh))
    else:
        sand_full = Image.new("RGB", (lw, lh), (226, 205, 168))
    # 不用 FS 抖动：新版沙纹理本身是「平涂 + 硬点」，抖动只会把它搅成噪点
    sand_full = _quantize(sand_full, cfg.sand_palette, dither=False)
    if cfg.sand_dim != 1.0:
        sand_full = _brightness(sand_full, cfg.sand_dim)
    # 隆起侧壁：按「离水线多少码」压暗。码小=靠岸，压得狠；往里很快回到 1.0。
    if cfg.dome_shade < 1.0:
        ramp_codes = max(1, int(round(cfg.dome_ramp_px / per_code)))
        lut = bytearray(256)
        for c in range(256):
            inside = shore - c
            if inside <= 0:
                lut[c] = 255
            else:
                k = cfg.dome_shade + (1.0 - cfg.dome_shade) * min(
                    1.0, inside / ramp_codes)
                lut[c] = int(255 * min(1.0, k))
        shade = fld.img.point(bytes(lut)).resize((lw, lh), Image.NEAREST)
        sand_full = ImageChops.multiply(
            sand_full, Image.merge("RGB", (shade, shade, shade)))
    small.paste(sand_full, mask=land)
    mark("sand")

    # ---- 湿沙：同一张沙直接压暗，色板自然落到下一档 ----
    wet_sand = _quantize(_brightness(sand_full, cfg.wet_shade),
                         cfg.sand_palette, dither=False)
    small.paste(wet_sand, mask=wet)
    mark("wet")

    # ---- 浪花白边：压在沙与浅滩之间 ----
    small.paste(Image.new("RGB", (lw, lh), cfg.foam_color), mask=foam)
    mark("foam")

    # ---- 标签托底：白字压在米沙上读不出来，只给名字那一条压暗 ----
    if cfg.icon_pad > 0 and rects:
        from PIL import ImageDraw
        core = Image.new("L", (lw, lh), 0)
        ring = Image.new("L", (lw, lh), 0)
        dc, dr = ImageDraw.Draw(core), ImageDraw.Draw(ring)
        half_w = (28 + cfg.pad_pad) // block
        for l, t, r_, bb in local:
            cx = (l + r_) // 2 // block
            y0 = (bb - 22 - cfg.pad_pad) // block
            y1 = (bb + 1) // block
            # 芯实心、外圈抖动淡出。注意不能给「芯」也塞一个中间密度——
            # _dither_mask 只看密度与 Bayer 的大小关系，密度 140 出来是 55% 网点，
            # 不是实心，整块就变成脏疙瘩（2026-11-27 踩过）。
            dc.ellipse([cx - half_w + 4, y0 + 2, cx + half_w - 4, y1 - 2], fill=255)
            dr.ellipse([cx - half_w, y0, cx + half_w, y1], fill=255)
        rim = _dither_mask(ImageChops.subtract(ring, core), lw, lh)
        shadow = ImageChops.multiply(ImageChops.lighter(core, rim), land)
        # 用**暖褐色的湿沙**而不是把沙压暗：压暗出来的是一块灰板，看着脏。
        # 暖褐色读起来是「这块沙子被海水打湿了」，和整个配色还是一套。
        small.paste(Image.new("RGB", (lw, lh), cfg.label_color), mask=shadow)
    mark("pad")

    # ---- 装饰层：贝壳 / 石子 / 海草 / 海星，只在沙上、避开水线与图标 ----
    if cfg.decor_count > 0:
        from .decor import DecorConfig, scatter
        n_dec = scatter(small, fld, [(l + ox, t + oy, r_ + ox, b + oy)
                                     for l, t, r_, b in local],
                        DecorConfig(count=cfg.decor_count), block)
        marks.append(("decor_n", n_dec))
    mark("decor")

    image = small.resize(size, Image.NEAREST)
    mark("upscale")

    return Terrain(image=image, small=small, field_=fld, mask_land=land,
                   mask_wet=wet, mask_shallow=density if cfg.shallow_px else land,
                   ms=round((time.perf_counter() - t0) * 1000, 1), breakdown=marks)
