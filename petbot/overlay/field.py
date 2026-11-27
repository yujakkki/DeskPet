"""图标场：把桌面图标的矩形变成一张「离岸距离」图。

概念取自 Deskland（GPL-3.0）的 computeField —— 每个图标当一个密度源，
叠加后取等值线就是海岸线。实现完全重写，不复用它的代码：

  原版  逐格累加高斯核 Float32Array，再用 -ln 反解距离
  这里  画掩膜 → Pillow 高斯模糊（C 实现）→ 255 级查表反解

好处是不引入 numpy（本机装第三方包会被批量删除保护拦），
一次全场 10~20ms，且网格步长可以更细。

距离约定：s < 0 在陆地上（沙），s > 0 在海里。单位像素。
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

@dataclass
class FieldConfig:
    """场参数。数值是像素，跟屏幕分辨率无关。"""

    step: int = 3                 # 网格步长（px）。4 → 1920 宽只要 480 格
    sigma: float = 70.0           # 过渡柔和度：越大海岸线越平缓、沙带越宽
    shore_pad: float = 30.0       # 海岸线离图标边缘的距离（px）。这就是视觉上的「沙滩宽度」
    warp: float = 7.0            # 海岸曲折：低频噪声把等值线推来推去的幅度
    inset_x: int = 0              # 负值 = 外扩。覆盖层已经在图标处挖洞，这里不用再让
    inset_y: int = 0
    s_min: float = -130.0         # 场的最负值（最深处陆地），用于量化
    s_max: float = 380.0          # 场的最正值（最深海）

    @property
    def span(self) -> float:
        return self.s_max - self.s_min

    @property
    def shore_code(self) -> int:
        """海岸线在 0..255 码值上的位置。"""
        return int(round((0.0 - self.s_min) / self.span * 255))

    def code_to_s(self, code: int) -> float:
        return self.s_min + code / 255.0 * self.span

    def s_to_code(self, s: float) -> int:
        c = int(round((s - self.s_min) / self.span * 255))
        return 0 if c < 0 else (255 if c > 255 else c)


@dataclass
class Field:
    """一张算好的场。code 是 0..255 的量化距离，255 = 深海。"""

    img: Image.Image             # L 模式，尺寸 = 网格尺寸
    cfg: FieldConfig
    size: tuple[int, int]        # 像素尺寸
    gw: int = 0
    gh: int = 0
    ms: float = 0.0
    raw: Image.Image | None = None   # 模糊后、查表前的密度图，诊断用
    breakdown: list[tuple[str, float]] | None = None   # 各阶段耗时（ms），调优用

    def code_at(self, x: float, y: float) -> int:
        gx = int(x / self.cfg.step)
        gy = int(y / self.cfg.step)
        if gx < 0 or gy < 0 or gx >= self.gw or gy >= self.gh:
            return 255
        return self.img.getpixel((gx, gy))

    def distance_at(self, x: float, y: float) -> float:
        return self.cfg.code_to_s(self.code_at(x, y))


def _rand_image(w: int, h: int, seed: int) -> Image.Image:
    """均匀随机灰度图。

    用 randbytes 而不是 Image.effect_noise：后者逐像素调 chcgauss，
    232k 像素要 17ms；randbytes 是 C 的随机源，同样尺寸只要 1ms。
    """
    return Image.frombytes("L", (w, h), random.Random(seed).randbytes(w * h))


def _warp_noise(size: tuple[int, int], seed: int = 0) -> Image.Image:
    """低频起伏 + 一点高频颗粒。

    低频那三层负责海岸的大尺度弯曲；最后一层高频是给等值线「撒点毛」，
    否则网格量化出来的海岸会是一串 3px 的直角台阶。
    """
    w, h = size
    acc = None
    for octave in range(3):
        sw = max(3, w >> (octave + 2))
        sh = max(3, h >> (octave + 2))
        layer = _rand_image(sw, sh, seed * 31 + octave).resize((w, h), Image.BICUBIC)
        acc = layer if acc is None else Image.blend(acc, layer, 0.5)
    hw, hh = max(2, w // 2), max(2, h // 2)
    detail = _rand_image(hw, hh, seed * 97 + 7).resize((w, h), Image.NEAREST)
    return Image.blend(acc.convert("L"), detail, 0.22)


def _build_lut(cfg: FieldConfig) -> bytes:
    """亮度 → 距离码。

    模糊后的灰度 f 与到图标边缘的距离 d 满足 f ≈ exp(-(d/σ)²)，
    所以 d = σ·√(-ln f)。把 s = d - c0·σ 里的 c0 取成 shore_pad/σ，
    海岸线（s=0）就恰好落在离图标边缘 shore_pad 像素的地方。
    """
    lut = bytearray(256)
    for v in range(256):
        f = v / 255.0
        if f <= 0.004:
            lut[v] = 255                    # 亮度 0 = 离图标无穷远 = 深海
            continue
        d = cfg.sigma * math.sqrt(-math.log(f))
        s = d - cfg.shore_pad
        lut[v] = cfg.s_to_code(s)
    return bytes(lut)


def _icon_template(
    iw: int, ih: int, cfg: FieldConfig, n_layers: int, d_max: float
) -> tuple[Image.Image, int]:
    """一个图标贡献的密度图，以图标外框中心为原点。

    返回 (图, 中心在几格)。图是正方形，边长 2*rad+1，边缘已经衰减到 0。
    """
    step = cfg.step
    hw = max(1.0, (iw - 2 * cfg.inset_x) / 2.0 / step)
    hh = max(1.0, (ih - 2 * cfg.inset_y) / 2.0 / step)
    reach = d_max / step
    rad = int(math.ceil(reach + max(hw, hh))) + 2
    side = rad * 2 + 1

    img = Image.new("L", (side, side), 0)
    d = ImageDraw.Draw(img)
    c = float(rad)
    for k in range(n_layers, 0, -1):           # 外 → 内，后画的盖住先画的
        e_px = d_max * k / n_layers
        val = int(round(255.0 * math.exp(-((e_px / cfg.sigma) ** 2))))
        if val <= 0:
            continue
        e = e_px / step
        d.rounded_rectangle(
            [c - hw - e, c - hh - e, c + hw + e, c + hh + e],
            radius=e + 4,
            fill=val,
        )
    d.rectangle([c - hw, c - hh, c + hw, c + hh], fill=255)
    return img, rad


def build_field(
    rects: list[tuple[int, int, int, int]],
    size: tuple[int, int],
    cfg: FieldConfig | None = None,
) -> Field:
    """rects 是屏幕坐标 (left, top, right, bottom)，size 是画布像素尺寸。"""
    import time

    t0 = time.perf_counter()
    marks: list[tuple[str, float]] = []

    def mark(name: str) -> None:
        marks.append((name, (time.perf_counter() - t0) * 1000))

    cfg = cfg or FieldConfig()
    w, h = size
    step = cfg.step
    gw = w // step + 2
    gh = h // step + 2

    mask = None

    # 每个图标：从外向内叠 N 层同心圆角矩形，亮度按 exp(-(e/σ)²) 衰减。
    #
    # 一开始我用「对图标掩膜做高斯模糊」来求这个密度，是错的：
    # 卷积算的是「核覆盖到多少面积」，而 76×52 的图标比模糊核还小，
    # 峰值会被抹到 10/255，反解出来的距离永远是大数，沙滩整个消失。
    # 直接按「到矩形边缘的距离 e」取值才是对的，而且小图标和大文件夹表现一致。
    #
    # 桌面图标尺寸是统一的，所以模板只算一次，之后每个图标只是一次 paste：
    # 28 个图标 448 次绘制压到 16 次。
    n_layers = 16
    d_max = cfg.sigma * 2.4                   # exp(-5.76)=0.003 → 取整已经是 0，再远没意义
    templates: dict[tuple[int, int], tuple[Image.Image, int]] = {}
    acc: Image.Image | None = None

    for left, top, right, bottom in rects:
        key = (right - left, bottom - top)
        tmpl = templates.get(key)
        if tmpl is None:
            tmpl = _icon_template(key[0], key[1], cfg, n_layers, d_max)
            templates[key] = tmpl
        patch, rad = tmpl

        bx = int(round((left + right) / 2.0 / step)) - rad
        by = int(round((top + bottom) / 2.0 / step)) - rad
        if bx >= gw or by >= gh or bx + patch.width <= 0 or by + patch.height <= 0:
            continue

        if acc is None:
            acc = Image.new("L", (gw, gh), 0)

        # 裁剪到画布内（贴在屏幕边上的图标）
        sx = max(0, -bx)
        sy = max(0, -by)
        bx2, by2 = bx + sx, by + sy
        tw = min(gw - bx2, patch.width - sx)
        th = min(gh - by2, patch.height - sy)
        if tw <= 0 or th <= 0:
            continue
        piece = patch.crop((sx, sy, sx + tw, sy + th))

        # 相加而不是取最大：两个图标的高斯叠在一起，融合处的密度更高、
        # 等值线往外鼓，陆地就连成一片了 —— 这就是「视觉分组」的来源。
        box = (bx2, by2, bx2 + tw, by2 + th)
        acc.paste(ImageChops.add(acc.crop(box), piece), (bx2, by2))

    mask = acc

    mark("mask")
    if mask is None:                           # 桌面空着 → 全是海
        mask = Image.new("L", (gw, gh), 0)

    # 层与层之间有台阶，一次小半径模糊抹平。半径要远小于层间距，只做平滑不改形状。
    blurred = mask.filter(ImageFilter.GaussianBlur(1.5))
    mark("blur")

    # 亮度 → 距离码。这一步之后已经不透明了：码值就是「离岸多少像素」。
    img = blurred.point(_build_lut(cfg))
    mark("lut")

    # 噪声必须加在距离域，不能加在亮度域。
    # 亮度域里远离图标的地方 f≈0，加一点正向噪声就会凭空造出一片陆地；
    # 距离域里深海是饱和值 255，扰动只会原地抖，不会冒岛。
    if cfg.warp > 0:
        noise = _warp_noise((gw, gh))
        amp = cfg.warp / cfg.span * 255.0     # warp 像素折算成码值
        # 先把噪声缩放到「128 = 不动」的偏移图（查表，C 走），
        # 再用 add 的 offset 参数做 code + n - 128。
        # 之前用 ImageMath.lambda_eval 逐像素解释执行，232k 像素要 19ms；这样是 1ms 级。
        scale = bytes(
            max(0, min(255, int(round(128 + (v - 128) * amp / 128.0))))
            for v in range(256)
        )
        img = ImageChops.add(img, noise.point(scale), scale=1.0, offset=-128)

    mark("warp")
    ms = (time.perf_counter() - t0) * 1000
    return Field(img=img, cfg=cfg, size=size, gw=gw, gh=gh, ms=ms, raw=blurred,
                 breakdown=marks)
    ms = (time.perf_counter() - t0) * 1000
    return Field(img=img, cfg=cfg, size=size, gw=gw, gh=gh, ms=ms)


# ---------------------------------------------------------------- 上色

SAND_DRY = (253, 249, 240)
SAND_WET = (244, 233, 213)
SAND_DEEP = (231, 218, 197)
FOAM = (254, 255, 253)
SEA_SHALLOW = (186, 234, 222)
SEA_MID = (110, 203, 205)
SEA_DEEP = (38, 152, 187)
SEA_ABYSS = (20, 112, 160)


def _mix(a, b, t: float):
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def _ramp(code: int, cfg: FieldConfig) -> tuple[int, int, int]:
    """码值 → 颜色。以海岸线为界分段。"""
    shore = cfg.shore_code
    if code < shore:                        # 陆地
        t = code / max(1, shore)            # 0 = 最里面，1 = 贴着水
        if t < 0.72:
            return _mix(SAND_DRY, SAND_WET, t / 0.72)
        return _mix(SAND_WET, SAND_DEEP, (t - 0.72) / 0.28)
    sea_t = (code - shore) / max(1, 255 - shore)
    if sea_t < 0.006:                       # 泡沫是贴着海岸线的一条细线，不是一个色带
        return FOAM
    if sea_t < 0.09:
        return _mix(FOAM, SEA_SHALLOW, (sea_t - 0.006) / 0.084)
    if sea_t < 0.36:
        return _mix(SEA_SHALLOW, SEA_MID, (sea_t - 0.09) / 0.27)
    if sea_t < 0.70:
        return _mix(SEA_MID, SEA_DEEP, (sea_t - 0.36) / 0.34)
    return _mix(SEA_DEEP, SEA_ABYSS, (sea_t - 0.70) / 0.30)


def render_beach(fld: Field) -> Image.Image:
    """码值图 → RGB 海滩。768 项查表，一次 C 遍历。"""
    lut = bytearray(768)
    for code in range(256):
        r, g, b = _ramp(code, fld.cfg)
        lut[code] = r
        lut[256 + code] = g
        lut[512 + code] = b
    small = fld.img.point(bytes(lut), "RGB")
    return small.resize(fld.size, Image.BICUBIC)


def _alpha(fld: Field, mode: str, rects: list | None) -> Image.Image:
    """覆盖层的透明度（网格尺寸）。覆盖层在图标上面，整片不透明会把桌面糊掉。"""
    shore = fld.cfg.shore_code
    lut = bytearray(256)
    for code in range(256):
        if mode == "full":
            a = 255
        elif code < shore:
            a = 255
        else:
            sea_t = (code - shore) / max(1, 255 - shore)
            if mode == "ring":
                a = int(255 * max(0.0, 1.0 - sea_t / 0.10))
            else:
                a = int(255 * max(0.0, 1.0 - sea_t / 0.16))
        lut[code] = a
    alpha = fld.img.point(bytes(lut))

    # 在图标处挖洞：覆盖层在图标「上面」，沙地一铺过去图标就没了（实拍确认）。
    # 洞要比图标大一圈再羽化，否则边缘是生硬的矩形切口。
    if rects and mode != "full":
        step = fld.cfg.step
        hole = Image.new("L", (fld.gw, fld.gh), 0)
        hd = ImageDraw.Draw(hole)
        for left, top, right, bottom in rects:
            hd.rectangle(
                [left / step, top / step, right / step, bottom / step], fill=255
            )
        hole = hole.filter(ImageFilter.GaussianBlur(2.0))
        alpha = ImageChops.multiply(alpha, ImageOps.invert(hole))
    return alpha


def _band_mask(fld: Field, lo: int, hi: int) -> Image.Image:
    """码值落在 [lo, hi] 的像素 → 255，其余 0。

    等值线带天生平行于海岸线，所以「离岸 10~12 格」这条带子
    就是一道沿岸的浪 —— 不用另外算平行曲线。
    """
    lut = bytes(255 if lo <= c <= hi else 0 for c in range(256))
    return fld.img.point(lut)


def render_pixel_rich(fld: Field, block: int = 4) -> Image.Image:
    """像素风海滩：结构化纹理，不是量化噪点。

    量化噪声出来的是随机霉斑（试过，很丑）。像素画的纹理是「排出来的」：
    沙是棋盘粒、海是横纹、浪是沿岸的等值线带、泡沫贴着海岸线碎开。
    每一层都是规律图案被场遮罩切出来的，所以放大后是像素画而不是糊。
    """
    shore = fld.cfg.shore_code
    gw, gh = fld.gw, fld.gh
    d = ImageDraw.Draw

    # 1) 底色：8 档硬边色阶
    lut = bytearray(768)
    for code in range(256):
        if code < shore:
            t = 0.44 * code / max(1, shore)
        else:
            t = 0.44 + 0.56 * (code - shore) / max(1, 255 - shore)
        level = 0
        for i, (thr, _c) in enumerate(PIXEL_RAMP):
            if t >= thr:
                level = i
        r, g, b = PIXEL_RAMP[level][1]
        lut[code] = r
        lut[256 + code] = g
        lut[512 + code] = b
    base = fld.img.point(bytes(lut), "RGB")

    def fill(color, mask):
        layer = Image.new("RGB", (gw, gh), color)
        base.paste(layer, mask=mask)

    # 2) 湿沙：紧贴水线内侧一条更深的带（被浪泡过的地方）
    fill((186, 152, 96), _band_mask(fld, max(0, shore - 9), shore - 2))

    # 3) 沙地棋盘粒：隔行错位，2x2 一格 —— 这是像素画最典型的沙纹
    sand = Image.new("L", (gw, gh), 0)
    ds = d(sand)
    for y in range(1, gh, 4):
        for x in range((y // 4 % 2) * 2, gw, 4):
            ds.point((x, y), fill=255)
    sand = ImageChops.multiply(sand, _band_mask(fld, 0, max(0, shore - 3)))
    fill((228, 210, 174), sand)

    # 4) 海面横纹：每 5 行一条更亮的线，让大片水有质感而不是死色块
    sea = Image.new("L", (gw, gh), 0)
    de = d(sea)
    for y in range(0, gh, 5):
        de.line([(0, y), (gw, y)], fill=255)
    sea = ImageChops.multiply(sea, _band_mask(fld, shore + 6, 255))
    fill((110, 176, 182), sea)

    # 5) 沿岸浪：几道平行的等值线带，越往外越暗、越细
    for i, (off, wid) in enumerate(((7, 2), (20, 2), (38, 1), (62, 1), (92, 1))):
        color = (247, 242, 223) if i < 2 else (183, 219, 210)
        fill(color, _band_mask(fld, shore + off, shore + off + wid))

    # 6) 泡沫：贴着水线碎开的一圈
    fill((247, 242, 223), _band_mask(fld, shore - 2, shore + 4))

    # 7) 深海反光点：稀疏白点，只在远处
    spark = Image.new("L", (gw, gh), 0)
    dp = d(spark)
    rng = random.Random(11)
    for _ in range(int(gw * gh * 0.004)):
        dp.point((rng.randrange(gw), rng.randrange(gh)), fill=255)
    spark = ImageChops.multiply(spark, _band_mask(fld, 210, 255))
    fill((196, 233, 240), spark)

    w, h = fld.size
    if block > 1:
        base = base.resize((max(1, w // block), max(1, h // block)), Image.NEAREST)
    return base.resize((w, h), Image.NEAREST)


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


def render_from_art(
    fld: Field,
    art: Image.Image,
    sand_box: tuple[int, int, int, int] | None = None,
    sea_box: tuple[int, int, int, int] | None = None,
) -> Image.Image:
    """用一张真实像素画当纹理源，场函数只负责决定「哪里是沙、哪里是海」。

    自己写程序化纹理试过了，出来的是扫描线和霉斑 —— 图案的美术判断
    没法靠算。所以纹理从画好的图里裁，代码只做遮罩和边界。
    """
    W, H = fld.size
    shore = fld.cfg.shore_code
    w, h = art.size
    # 默认裁块：中央一块纯沙、左下角一块纯海。传入的图不一样时自己覆盖。
    sand_box = sand_box or (int(w * 0.26), int(h * 0.24), int(w * 0.52), int(h * 0.50))
    sea_box = sea_box or (int(w * 0.02), int(h * 0.52), int(w * 0.28), int(h * 0.78))

    sand_bg = _tile_mirror(art.crop(sand_box), (W, H))
    sea_bg = _tile_mirror(art.crop(sea_box), (W, H))

    # 海面：把海纹理平铺后按场遮罩贴上去，边缘给一跳像素台阶
    sea_mask = _band_mask(fld, shore, 255).resize((W, H), Image.NEAREST)
    out = sand_bg.copy()
    out.paste(sea_bg, mask=sea_mask)

    # 湿沙：紧贴水线的一条暗带，用亮度压一档
    wet_mask = _band_mask(fld, max(0, shore - 7), shore - 2).resize((W, H), Image.NEAREST)
    out.paste(_shade(sand_bg, 0.82), mask=wet_mask)

    # 泡沫：水线两侧一条窄白带，中间夹几粒随机的白点，像没退干净的浪
    foam_mask = _band_mask(fld, shore - 1, shore + 3).resize((W, H), Image.NEAREST)
    foam = Image.new("RGB", (W, H), (247, 243, 232))
    out.paste(foam, mask=foam_mask)
    return out


def _cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """等比放大到铺满，再居中裁切。NEAREST 保留像素块。"""
    w, h = img.size
    W, H = size
    k = max(W / w, H / h)
    big = img.resize((max(W, int(w * k + 0.5)), max(H, int(h * k + 0.5))), Image.NEAREST)
    x = (big.width - W) // 2
    y = (big.height - H) // 2
    return big.crop((x, y, x + W, y + H))


def _shade(img: Image.Image, k: float) -> Image.Image:
    """整体压暗/提亮，保持色相。"""
    return Image.eval(img, lambda v: max(0, min(255, int(v * k))))


def render_overlay(
    fld: Field,
    rects: list[tuple[int, int, int, int]] | None = None,
    mode: str = "fade",
    style: str = "pixel",
    block: int = 6,
    art: Image.Image | None = None,
) -> Image.Image:
    """带 alpha 的覆盖层。

    覆盖层画在图标「上面」，整片铺开会把图标埋掉，所以必须给透明度：

      fade  陆地实心，往海里渐渐透明 —— 沙洲浮在桌面上，远处的壁纸还在
      ring  只在海岸线两侧留一条带，其余全透明 —— 最不挡壁纸
      full  整片不透明 —— 就是一张新壁纸，图标要靠 Explorer 自己画在上面

    style="pixel" 用离散色阶 + 最近邻放大，跟桌宠的 8-bit 语言统一；
    style="smooth" 是之前的连续渐变（水彩味，容易跟像素小机器人打架）。
    """
    if style == "art_full":
        if art is None:
            raise ValueError("style='art_full' 需要传入 art 图")
        # 整张画直接铺满：零重复、画质最高，但沙海的形状是定的、不跟图标走
        rgb = _cover(art, fld.size)
        alpha = _alpha(fld, mode, rects).resize(fld.size, Image.NEAREST)
    elif style == "art":
        if art is None:
            raise ValueError("style='art' 需要传入 art 图")
        rgb = render_from_art(fld, art)
        alpha = _alpha(fld, mode, rects).resize(fld.size, Image.NEAREST)
    elif style == "rich":
        rgb = render_pixel_rich(fld, block)
        alpha = _alpha(fld, mode, rects).resize(fld.size, Image.NEAREST)
    elif style == "pixel":
        rgb = render_pixel(fld, block)
        alpha = _alpha(fld, mode, rects).resize(fld.size, Image.NEAREST)
    else:
        rgb = render_beach(fld)
        alpha = _alpha(fld, mode, rects).resize(fld.size, Image.BICUBIC)
    rgb.putalpha(alpha)
    return rgb


# 像素调色板。全部落在桌宠自己的色系里：深棕描边 / 金 / 米白 / 砖红，
# 再补一组低饱和青蓝当海。像素画的美感来自「色少 + 过渡用抖动」，
# 不是来自渐变 —— 一旦用上连续渐变，就跟 8-bit 机器人不是一套语言了。
PIXEL_RAMP: list[tuple[float, tuple[int, int, int]]] = [
    (0.00, (156, 123, 78)),    # 暗驼：陆地最深处（湿沙）
    (0.16, (212, 184, 126)),   # 驼：干沙。不要用机器人身上那个金 #d9a441，
                               # 大面积铺开会像撒了金箔，只适合当小面积点缀
    (0.34, (237, 224, 196)),   # 米：晒干的沙
    (0.44, (247, 242, 223)),   # 米白：泡沫线
    (0.50, (197, 230, 221)),   # 极浅青：刚没过脚背
    (0.62, (127, 192, 189)),   # 浅青
    (0.78, (74, 138, 149)),    # 中青
    (1.00, (47, 93, 107)),     # 深青：最暗，和深棕描边同一个明度层
]


def render_pixel(fld: Field, block: int = 6) -> Image.Image:
    """像素风着色：把连续码值压成 8 档，再用最近邻放大成方块。

    码值本身已经带高频噪声（warp 那一层），所以档与档的边界会自己抖开，
    不会出现整齐的同心环 —— 这就是像素画的「抖动过渡」，
    不需要额外做 Bayer 矩阵。
    """
    shore = fld.cfg.shore_code
    lut = bytearray(768)
    for code in range(256):
        # 归一化：陆地 0→0.44 走到海岸线，海 0.44→1 走到最深处
        if code < shore:
            t = 0.44 * code / max(1, shore)
        else:
            t = 0.44 + 0.56 * (code - shore) / max(1, 255 - shore)
        level = 0
        for i, (thr, _c) in enumerate(PIXEL_RAMP):
            if t >= thr:
                level = i
        r, g, b = PIXEL_RAMP[level][1]
        lut[code] = r
        lut[256 + code] = g
        lut[512 + code] = b

    small = fld.img.point(bytes(lut), "RGB")
    w, h = fld.size
    if block > 1:
        small = small.resize((max(1, w // block), max(1, h // block)), Image.NEAREST)
    return small.resize((w, h), Image.NEAREST)


def render_distance(fld: Field) -> Image.Image:
    """诊断用：陆地=暖灰，海岸线=红，海=蓝，越深越暗。"""
    shore = fld.cfg.shore_code
    lut = bytearray(768)
    for code in range(256):
        if abs(code - shore) <= 1:
            c = (220, 40, 40)
        elif code < shore:
            t = code / max(1, shore)
            c = _mix((60, 56, 52), (238, 230, 214), t)
        else:
            t = (code - shore) / max(1, 255 - shore)
            c = _mix((236, 246, 252), (16, 42, 74), t ** 0.8)
        lut[code] = c[0]
        lut[256 + code] = c[1]
        lut[512 + code] = c[2]
    small = fld.img.point(bytes(lut), "RGB")
    return small.resize(fld.size, Image.BICUBIC)
