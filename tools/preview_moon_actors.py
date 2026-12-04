# -*- coding: utf-8 -*-
"""离线性：月球活物的**程序化光影 + 程序化动画**预览。

用户定（2026-12-02）：
  1. 八张图是**八个朝向**，不是八帧动画。
  2. 只需做 5 个朝向的动画，其余 3 个水平镜像得到。
  3. 光影程序化打：轴测 45°，**光从右上来、投影向左下**，世界固定，
     不随朝向翻转（所以镜像方向不会把影子翻掉）。

程序化动画（不依赖美术帧，全部在本脚本算）：
  投影  从 alpha 压扁取形 → 45° 左下偏移 → 深灰半透明，画在脚下
  车身  2 像素级上下颠簸（1,1,2,1,1,2 循环）
  扬尘  车尾反向漂出的 1–2px 亮点，随帧淡出
  宇航员 上身起伏 + 下半身左右交替偏移（分腿迈步的廉价做法）

朝向映射：DIR_ORDER 是把「八格序号」排成 0/45/…/315 度的表。
**当前值是按图目测的猜测，未校准**；车头朝反了只改这张表。

    .venv\\Scripts\\python.exe tools\\preview_moon_actors.py
输出 preview/moon-actors.gif（4 倍特写）+ moon-actors-sheet.png
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

MOON = ROOT / "assets" / "moon"

# 四向制（用户 2026-12-02 定）：右 / 上 / 下 三张，**左 = 右的水平镜像**。
# 八格素材不干净（01/05 都是背面、00/02 都是朝左），所以不再按八向映射。
# 下表由**金色面窗重心**客观判定（不是目测）：
#   astro 06 面窗偏右→朝右；05 面窗居中→朝下；01 无面窗（纯背面）→朝上。
#   rover 用侧面那张 02（天线在尾、车头朝右），00 当正面朝下，03 当背面朝上。
DIR4 = {
    "rover": {"right": 2, "down": 0, "up": 3},
    "astro": {"right": 6, "down": 5, "up": 1},
}

SHADOW = (58, 56, 53)


def load_frames(pat: str) -> list[Image.Image]:
    return [Image.open(p).convert("RGBA") for p in sorted(MOON.glob(pat))]


def sprite_for(frames: list[Image.Image], kind: str, heading_deg: float) -> Image.Image:
    """四向取图：横向按 cos 判左右（左用镜像），纵向按 sin 判上下。"""
    ang = heading_deg % 360
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    d = DIR4[kind]
    if abs(c) >= abs(s):
        if c >= 0:
            return frames[d["right"]]
        return frames[d["right"]].transpose(Image.FLIP_LEFT_RIGHT)
    return frames[d["down"] if s > 0 else d["up"]]


def draw_shadow(canvas: Image.Image, sprite: Image.Image, x: float, y: float,
                squash: float = 1.0) -> None:
    """世界固定 45° 左下投影：压扁 alpha → 左下偏移 → 深灰。"""
    a = sprite.getchannel("A")
    sw, sh = sprite.width, max(1, int(sprite.height * 0.32))
    shp = a.resize((sw, sh), Image.LANCZOS).point(
        lambda v: min(255, int(v * 0.62)))
    shp = shp.resize((sw, max(1, int(sh * squash))), Image.LANCZOS)
    off = max(3, sprite.width // 5)          # 45°：横向偏移 = 纵向偏移的 2 倍
    layer = Image.new("RGBA", shp.size, SHADOW + (0,))
    layer.putalpha(shp)
    canvas.alpha_composite(layer, (int(x - sw / 2 - off),
                                  int(y - shp.height - off // 2)))


def find_wheels(sprite: Image.Image) -> list[tuple[int, int, int]]:
    """找轮子：轮心是一小块**亮色轮毂**，而车身连成一片深色，
    所以不能按深色连通域找（实测全糊成一坨），按亮斑找。

    ASCII 实测（rover-02）：轮毂约 3×5 亮斑，三等分排列在底部 30%。
    亮斑中心即轮心，半径统一取 5 逻辑 px。
    """
    px = sprite.load()
    w, h = sprite.size
    seen = [[False] * w for _ in range(h)]
    hubs = []
    for y0 in range(int(h * 0.62), h):
        for x0 in range(w):
            if seen[y0][x0] or px[x0, y0][3] < 80:
                continue
            r0, g0, b0, _a = px[x0, y0]
            if (r0 * 299 + g0 * 587 + b0 * 114) // 1000 < 165:
                continue
            blob, stack = [], [(x0, y0)]
            seen[y0][x0] = True
            while stack:
                x, y = stack.pop()
                blob.append((x, y))
                for nx, ny in ((x+1, y), (x-1, y), (x, y+1), (x, y-1)):
                    if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx] \
                            and px[nx, ny][3] >= 80:
                        r1, g1, b1, _ = px[nx, ny]
                        if (r1 * 299 + g1 * 587 + b1 * 114) // 1000 >= 165:
                            seen[ny][nx] = True
                            stack.append((nx, ny))
            xs = [p[0] for p in blob]
            ys = [p[1] for p in blob]
            bw, bh = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
            # 轮毂亮斑：2–9 宽、2–10 高。再大就是车顶传感器或车身亮面
            if not (2 <= bw <= 9 and 2 <= bh <= 10):
                continue
            cy = (min(ys) + max(ys)) // 2
            cx = (min(xs) + max(xs)) // 2
            if cy < h * 0.45:      # 轮子只可能在下半身
                continue
            # 关键判据：真轮毂外面一定套着一圈深色轮圈。
            # 前/后视角的精灵自带烘焙投影、车身被顶高，靠「底部 22%」会漏检，
            # 靠「外围深色占比」则视角无关。
            dark = ring = 0
            for yy in range(max(0, cy - 6), min(h, cy + 7)):
                for xx in range(max(0, cx - 6), min(w, cx + 7)):
                    d2 = (xx - cx) ** 2 + (yy - cy) ** 2
                    if not (9 <= d2 <= 36):
                        continue
                    ring += 1
                    rr, gg, bb, aa = px[xx, yy]
                    if aa < 80 or (rr * 299 + gg * 587 + bb * 114) // 1000 < 95:
                        dark += 1
            if ring == 0 or dark / ring < 0.5:
                continue
            hubs.append((cx, cy, 5))
    # 只认「同一行上三个轮心」——侧视才有轮子层。
    # 实测八个视角尺寸各不相同（40×57 / 55×52 / 52×44…），前/后视角的
    # 轮毂还会被烘焙投影干扰，任何通用判据都会误检；干脆只承认最干净的
    # 侧视，其余视角不做轮子层（那两面本来也看不见轮子转）。
    rows: dict[int, list[tuple[int, int, int]]] = {}
    for cx, cy, r in hubs:
        key = min((k for k in rows), key=lambda k: abs(k - cy), default=None)
        if key is not None and abs(key - cy) <= 1:
            rows[key].append((cx, cy, r))
        else:
            rows[cy] = [(cx, cy, r)]
    best = max(rows.values(), key=len, default=[])
    if len(best) < 3:
        return []
    return sorted(best)


def redraw_wheel(sprite: Image.Image, cx: int, cy: int, r: int,
                 angle_deg: float) -> Image.Image:
    """重绘一个轮子：保留原外圈，内部换成按角度旋转的亮色辐条。

    底色取轮内**出现最多的颜色**（不是最暗），否则整轮会被压成黑饼；
    辐条取轮内最亮色，保证 10px 尺度下也能看出在转。
    """
    box = (max(0, cx - r - 1), max(0, cy - r - 1),
           min(sprite.width, cx + r + 2), min(sprite.height, cy + r + 2))
    patch = sprite.crop(box).copy()
    px = patch.load()
    pcx, pcy = cx - box[0], cy - box[1]
    from collections import Counter
    hist = Counter()
    brightest, best_lum = (246, 208, 96), -1
    for y in range(patch.height):
        for x in range(patch.width):
            if (x - pcx) ** 2 + (y - pcy) ** 2 > (r - 1) ** 2:
                continue
            rr, gg, bb, aa = px[x, y]
            if aa < 80:
                continue
            hist[(rr, gg, bb)] += 1
            lum = (rr * 299 + gg * 587 + bb * 114) // 1000
            if lum > best_lum:
                best_lum, brightest = lum, (rr, gg, bb)
    base = hist.most_common(1)[0][0] if hist else (30, 40, 55)
    for y in range(patch.height):
        for x in range(patch.width):
            if (x - pcx) ** 2 + (y - pcy) ** 2 <= (r - 1) ** 2:
                px[x, y] = base + (255,)
    for k in range(4):
        a = math.radians(angle_deg + k * 90)
        for t in range(1, max(2, r)):
            x = int(round(pcx + math.cos(a) * t))
            y = int(round(pcy + math.sin(a) * t))
            if 0 <= x < patch.width and 0 <= y < patch.height:
                if (x - pcx) ** 2 + (y - pcy) ** 2 <= (r - 1) ** 2:
                    px[x, y] = brightest + (255,)
    px[pcx, pcy] = brightest + (255,)
    sprite.paste(patch, box)
    return sprite


def animate_wheels(sprite: Image.Image, angle_deg: float) -> Image.Image:
    """对一张车精灵做轮子转动（副本，不改原图）。"""
    out = sprite.copy()
    for cx, cy, r in find_wheels(sprite):
        redraw_wheel(out, cx, cy, r, angle_deg)
    return out


def bob(fi: int, amp: int = 2) -> int:
    """车身颠簸：6 帧一循环的 1/1/2 起伏。"""
    return -int(amp * (0.5 + 0.5 * math.sin(fi / 6 * 2 * math.pi)))


# 宇航员走路：这个视角（3/4 侧后视）**只露一条腿**，另一条被身体挡住，
# 切不出「两腿交替」。所以做的是「单腿抬落 + 重心上下 + 落地扬尘」：
# 抬脚那一拍重心压下来、落地那一拍弹起，读起来就是一步。
# 相位周期 8 帧，30fps 下 ≈ 3.75 步/秒。
WALK_UPPER = [0, -1, -1, 0, 0, -1, -1, 0]
WALK_LEG_DY = [0, 0, -1, -1, 0, 0, -1, -1]
WALK_LEG_DX = [1, 1, 0, -1, -1, -1, 0, 1]


# 发动机怠速抖：只抖**车身**，轮子固定不动（悬挂感）。
# 振幅 1px、频率高（几乎逐帧切换），手写非周期序列——
# 正弦出来是「上下浮」，读起来像船不像机器。
ENGINE_JITTER = [0, -1, -1, 0, -1, -1, 0, 0]


def engine_jitter(fi: int) -> int:
    return ENGINE_JITTER[fi % len(ENGINE_JITTER)]


_WHEEL_CACHE: dict[int, list[tuple[int, int, int]]] = {}
_BODY_CACHE: dict[int, Image.Image] = {}


def wheels_of(sprite: Image.Image) -> list[tuple[int, int, int]]:
    """轮子圆心与半径（缓存，避免每帧 BFS）。"""
    key = id(sprite)
    wheels = _WHEEL_CACHE.get(key)
    if wheels is None:
        wheels = find_wheels(sprite)
        _WHEEL_CACHE[key] = wheels
    return wheels


def body_layer(sprite: Image.Image) -> Image.Image:
    """车身层 = 原精灵**挖掉轮子**（轮子是独立图层，不该跟着车身抖）。

    挖坑半径 r+1：旧的烘焙轮子完全去掉，否则它会跟着车身一起抖，
    和固定的新轮子错位。
    """
    key = id(sprite)
    cached = _BODY_CACHE.get(key)
    if cached is not None:
        return cached
    body = sprite.copy()
    px = body.load()
    for cx, cy, r in wheels_of(sprite):
        R = r + 1
        for y in range(max(0, cy - R), min(body.height, cy + R + 1)):
            for x in range(max(0, cx - R), min(body.width, cx + R + 1)):
                if (x - cx) ** 2 + (y - cy) ** 2 <= R * R:
                    px[x, y] = (0, 0, 0, 0)
    _BODY_CACHE[key] = body
    return body


def wheel_color(sprite: Image.Image, cx: int, cy: int, r: int):
    """取该轮的原色：主色当轮盘、最亮色当辐条。"""
    from collections import Counter
    px = sprite.load()
    hist = Counter()
    bright, best = (246, 208, 96), -1
    for y in range(max(0, cy - r), min(sprite.height, cy + r + 1)):
        for x in range(max(0, cx - r), min(sprite.width, cx + r + 1)):
            rr, gg, bb, aa = px[x, y]
            if aa < 80:
                continue
            hist[(rr, gg, bb)] += 1
            lum = (rr * 299 + gg * 587 + bb * 114) // 1000
            if lum > best:
                best, bright = lum, (rr, gg, bb)
    base = hist.most_common(1)[0][0] if hist else (30, 40, 55)
    return base, bright


def wheel_layer(size: tuple[int, int], sprite: Image.Image,
                angle_deg: float) -> Image.Image:
    """独立的轮子图层：**原样取回素材里的轮子**，再叠一个绕圈跑的亮点。

    不重画整个轮盘——重画试过两版都跑偏（黑胎配细金十字太暗、金盘配
    暗辐条又不像原来的轮毂）。素材像素留着，用一个沿圆周运动的亮斑
    当「辐条在转」的指示，10px 尺度下足够读出来，也不会改掉原观感。
    """
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    px = layer.load()
    spx = sprite.load()
    for cx, cy, r in wheels_of(sprite):
        _base, bright = wheel_color(sprite, cx, cy, r)
        R = r + 1
        # 1) 原轮子像素（圆形裁切）
        for y in range(max(0, cy - R), min(size[1], cy + R + 1)):
            for x in range(max(0, cx - R), min(size[0], cx + R + 1)):
                if (x - cx) ** 2 + (y - cy) ** 2 <= R * R:
                    px[x, y] = spx[x, y]
        # 2) 转动指示：两点金色亮斑沿圆周跑（用金色不用白色，
        #    白点在金轮上跳得像坏像素）
        for k in (0, 180):
            a = math.radians(angle_deg + k)
            x = int(round(cx + math.cos(a) * (r - 1)))
            y = int(round(cy + math.sin(a) * (r - 1)))
            if 0 <= x < size[0] and 0 <= y < size[1]:
                px[x, y] = (246, 208, 96, 255)
    return layer


def dust(canvas: Image.Image, x: float, y: float, heading: float, fi: int) -> None:
    """车尾反向扬尘：3 个相位错开的亮点，越远越淡。"""
    bx = x - math.cos(heading) * 10
    by = y - math.sin(heading) * 6
    for k in range(3):
        ph = (fi + k * 3) % 9
        if ph > 6:
            continue
        alpha = int(160 * (1 - ph / 6))
        px = int(bx - math.cos(heading) * ph * 1.6 + (k - 1) * 2)
        py = int(by - math.sin(heading) * ph * 0.8 - (k - 1) * 2)
        canvas.alpha_composite(
            Image.new("RGBA", (2, 2), (214, 209, 200, alpha)), (px, py))


WALK_DIR = MOON / "astro-walk"
_WALK_CACHE: dict[int, list[Image.Image]] = {}


def walk_frames(h_target: int = 52) -> list[Image.Image]:
    """加载行走帧（pixeltool 导出 → extract_astro_walk.py 抠出来的 6 帧）。

    原生 600 多像素高，按**整数倍 NEAREST** 缩到场景尺度，避免二次插值。
    """
    if h_target in _WALK_CACHE:
        return _WALK_CACHE[h_target]
    out = []
    for p in sorted(WALK_DIR.glob("walk-*.png")):
        im = Image.open(p).convert("RGBA")
        if im.getbbox() is None:      # 空帧会让循环里人消失，直接跳过
            continue
        n = max(1, round(im.height / h_target))
        out.append(im.resize((max(1, im.width // n), max(1, im.height // n)),
                             Image.NEAREST))
    _WALK_CACHE[h_target] = out
    return out


def paste_actor(canvas: Image.Image, sprite: Image.Image, x: float, y: float,
                fi: int, kind: str, heading: float = 0.0) -> None:
    """贴一只活物：先投影，再贴本体，最后扬尘。"""
    if kind == "rover":
        draw_shadow(canvas, sprite, x, y)
        # 轮子是独立图层：位置固定、只转辐条；车身整块（已挖掉轮子）做怠速抖。
        # 不切图，所以没有接缝问题。
        left = int(x - sprite.width / 2)
        top = int(y - sprite.height)
        canvas.alpha_composite(wheel_layer(sprite.size, sprite, fi * 24),
                               (left, top))
        canvas.alpha_composite(body_layer(sprite),
                               (left, top + engine_jitter(fi)))
        dust(canvas, x, y, heading, fi)
        return

    # 宇航员：横向走用**真帧动画**（6 帧循环，腿是真摆的）；
    # 上/下方向没有对应帧，退回静态图 + 上下起伏。
    frames = walk_frames()
    horizontal = abs(math.cos(math.radians(heading))) >= 0.5
    if horizontal and frames:
        fr = frames[fi % len(frames)]
        if math.cos(math.radians(heading)) < 0:
            fr = fr.transpose(Image.FLIP_LEFT_RIGHT)
        draw_shadow(canvas, fr, x, y)
        canvas.alpha_composite(fr, (int(x - fr.width / 2),
                                    int(y - fr.height)))
        return
    draw_shadow(canvas, sprite, x, y)
    cut = int(sprite.height * 0.62)
    ph = fi % len(WALK_UPPER)
    upper = sprite.crop((0, 0, sprite.width, cut))
    lower = sprite.crop((0, cut, sprite.width, sprite.height))
    uy = int(y - sprite.height + WALK_UPPER[ph])
    canvas.alpha_composite(upper, (int(x - sprite.width / 2), uy))
    canvas.alpha_composite(lower, (int(x - sprite.width / 2 + WALK_LEG_DX[ph]), uy + cut))


def main() -> int:
    rover = load_frames("rover/rover-*.png")
    astro = load_frames("astro/astro-*.png")

    bg_src = Image.open(MOON / "moon-base-01.png").convert("RGB")
    W, H = 200, 100
    # 从基底中央取一块（避开顶部星空带），缩到逻辑尺度当月壤背景
    cw, ch = bg_src.size
    bg = bg_src.crop((cw // 3, ch // 3, cw // 3 + cw // 3, ch // 3 + ch // 3))
    bg = bg.resize((W, H), Image.LANCZOS)

    Z = 4
    frames = []
    n = 60                      # 30fps × 2 秒
    seg = n // 4                # 四段：右 → 下 → 左 → 上，正好走完四个朝向
    for fi in range(n):
        canvas = bg.convert("RGBA")
        k = (fi // seg) % 4
        t = (fi % seg) / seg
        if k == 0:
            rx, ry, heading = 40 + t * 120, 52, 0
        elif k == 1:
            rx, ry, heading = 160, 52 + t * 34, 90
        elif k == 2:
            rx, ry, heading = 160 - t * 120, 86, 180
        else:
            rx, ry, heading = 40, 86 - t * 34, 270
        ax = 20 + ((fi * 1.4) % 160)
        paste_actor(canvas, sprite_for(rover, "rover", heading),
                    rx, ry, fi, "rover", math.radians(heading))
        paste_actor(canvas, sprite_for(astro, "astro", 0), ax, 96, fi, "astro")
        big = canvas.convert("RGB").resize((W * Z, H * Z), Image.NEAREST)
        frames.append(big)

    out = ROOT / "preview" / "moon-actors.gif"
    frames[0].save(out, save_all=True, append_images=frames[1:],
                   duration=33, loop=0)   # 33ms = 30fps
    print(f"GIF {out.relative_to(ROOT)}  {out.stat().st_size // 1024}KB  {n} 帧")
    frames[0].save(ROOT / "preview" / "moon-actors-sheet.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
