# -*- coding: utf-8 -*-
"""离线出图：月球主题**动态场景**预览 —— 石头/基地舱/玉兔号/宇航员全上场。

不挂窗口、不动桌面、不改 petbot/ 源码（硬规矩 2）。地形管线复制自
preview_moon.py（那边的逻辑都在 main 里，不便整函数复用）。

动态元素（全部查真实场数据，硬约束「不得瞬移」= 每帧只走 speed*dt）：
  石头   六块素材散点平原，只落码值够大的位置，离环缘/图标有余量
  基地舱 落最宽平地（全场码值最大的可放点），脚下自画椭圆投影
         （抠图时投影被吃掉了，见 docs/月球主题设定.md）
  玉兔号 基地舱门口出生，平地巡走，车后留双行车辙（确定性累加，
         不重掷）；前方码值不够就转 35° 试探，全堵则换目标
  宇航员 平原自由走 + 每 7s 低重力小跳（跳起时 y 抬 5px）
  图标变化时石头被坑挤开：本预览演示的是稳态；挤开机制落正式代码时
  按「原位置码值掉进坑带 → 沿场梯度外推」实现（设定文档）

    .venv\\Scripts\\python.exe tools\\preview_moon_scene.py
输出 preview/moon-scene.gif（半尺寸 GIF）+ moon-scene-<t>s.png 关键帧。
"""
from __future__ import annotations

import argparse
import math
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageChops  # noqa: E402

from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness  # noqa: E402
from petbot.overlay.field import FieldConfig, build_field  # noqa: E402
from petbot.scene import terrain  # noqa: E402
from tools.preview_moon import PALETTE, _band, _grad_zones  # noqa: E402
from tools.probe_wallpaper_layer import primary_rect as _primary  # noqa: E402

MOON = ROOT / "assets" / "moon"


def load_sprites() -> tuple[list[Image.Image], list[Image.Image],
                            list[Image.Image], Image.Image]:
    def frames(pat):
        return [Image.open(p).convert("RGBA") for p in sorted(MOON.glob(pat))]

    stones = frames("stones/stone-*.png")
    astro = frames("astro/astro-*.png")
    rover = frames("rover/rover-*.png")
    hab = Image.open(MOON / "base" / "hab-00.png").convert("RGBA")
    return stones, astro, rover, hab


def render_terrain(fld, cfg, lw, lh, block,
                   wall_px=26, rim_px=7, floor_px=40,
                   tex_name="moon-base-01.png", tex_palette=16, dim=0.97):
    """五段带 + 纹理染色，逻辑尺度小图。逻辑同 preview_moon.py main。"""
    shore = cfg.shore_code
    per_code = cfg.span / 255.0
    wall_codes = max(2, int(round(wall_px / per_code)))
    rim_codes = max(1, int(round(rim_px / per_code)))
    floor_m = _band(fld.img, 0, shore - wall_codes - 1, (lw, lh))
    wall_m = _band(fld.img, shore - wall_codes, shore - rim_codes - 1, (lw, lh))
    rim_m = _band(fld.img, shore - rim_codes, shore + rim_codes, (lw, lh))

    def mid(a, b):
        return tuple((x + y) // 2 for x, y in zip(a, b))

    wall_mid = mid(PALETTE["wall_dark"], PALETTE["wall_bright"])
    rim_mid = mid(PALETTE["rim_hi"], PALETTE["rim_dark"])
    pos, neg = _grad_zones(fld.img)
    pos, neg = pos.resize((lw, lh), Image.NEAREST), neg.resize((lw, lh), Image.NEAREST)
    wall_dark = ImageChops.multiply(wall_m, neg)
    wall_bright = ImageChops.multiply(wall_m, pos)
    rim_hi = ImageChops.multiply(rim_m, neg)
    rim_dark = ImageChops.multiply(rim_m, pos)

    tex = Image.open(MOON / tex_name).convert("RGB")
    base = terrain._quantize(tex.resize((lw, lh), Image.LANCZOS), tex_palette)

    def tinted(color, blend):
        chans = []
        for i in range(3):
            k = color[i] / PALETTE["plain"][i]
            chans.append(base.getchannel(i).point(
                lambda v, k=k: max(0, min(255, int(v * k)))))
        mult = Image.merge("RGB", chans)
        return Image.blend(mult, Image.new("RGB", base.size, color), blend)

    small = base.copy()
    for m, img in (
        (floor_m, tinted(PALETTE["floor"], 0.35)),
        (wall_m, tinted(wall_mid, 0.25)),
        (wall_dark, tinted(PALETTE["wall_dark"], 0.5)),
        (wall_bright, tinted(PALETTE["wall_bright"], 0.45)),
        (rim_m, Image.new("RGB", (lw, lh), rim_mid)),
        (rim_dark, Image.new("RGB", (lw, lh), PALETTE["rim_dark"])),
        (rim_hi, Image.new("RGB", (lw, lh), PALETTE["rim_hi"])),
    ):
        small.paste(img, mask=m)
    if dim != 1.0:
        small = Image.eval(small, lambda v: max(0, min(255, int(v * dim))))
    return small


def paste_feet(canvas, sprite, x, y, scale=1.0):
    """以脚底中心为锚点贴精灵。"""
    if scale != 1.0:
        sprite = sprite.resize((max(1, int(sprite.width * scale)),
                                max(1, int(sprite.height * scale))), Image.NEAREST)
    canvas.alpha_composite(sprite, (int(x - sprite.width / 2),
                                    int(y - sprite.height)))


def ellipse_shadow(canvas, x, y, rx, ry, color=(70, 66, 62, 90)):
    """贴地椭圆投影（基地舱的投影抠图时丢了，渲染补）。"""
    d = ImageDraw.Draw(canvas)
    d.ellipse([x - rx, y - ry, x + rx, y + ry], fill=color)


from PIL import ImageDraw  # noqa: E402  （椭圆投影用，放这里省一次顶部改动）


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--block", type=int, default=4)
    ap.add_argument("--out", default="preview/moon-scene.gif")
    args = ap.parse_args()

    set_dpi_awareness()
    r = _primary()
    size = (r[2] - r[0], r[3] - r[1])
    block = args.block
    lw, lh = size[0] // block, size[1] // block

    with DesktopIcons() as icons:
        items = icons.items()
    rects = [(i.left, i.top, i.right, i.bottom) for i in items
             if r[0] <= i.left < r[2] and r[1] <= i.top < r[3]]
    local = [(l - r[0], t - r[1], rr - r[0], b - r[1]) for l, t, rr, b in rects]
    print(f"图标 {len(rects)} 个")

    cfg = FieldConfig(step=block)
    fld = build_field(local, size, cfg)
    shore = cfg.shore_code
    terrain_small = render_terrain(fld, cfg, lw, lh, block)
    print(f"建场 {fld.ms:.0f}ms  逻辑画布 {(lw, lh)}")

    stones, astro_f, rover_f, hab = load_sprites()
    shore = cfg.shore_code
    per_code = cfg.span / 255.0
    # 活物步行判据 v2：不是「离岸线够远」——坑内边缘处码值同样够远，
    # 宇航员会站在坑里（实测翻过两次）。正确语义 = **连通到深空的开阔平原**：
    # 从屏幕边缘的深平原格洪泛，只有连通区可走，坑盆整体不可达。
    walk_min = shore + 20
    gw, gh = fld.img.size
    gcode = fld.img.load()
    reach = [[False] * gw for _ in range(gh)]
    stack = []
    for x in range(gw):
        for y in (0, gh - 1):
            if gcode[x, y] >= walk_min and not reach[y][x]:
                reach[y][x] = True
                stack.append((x, y))
    for y in range(gh):
        for x in (0, gw - 1):
            if gcode[x, y] >= walk_min and not reach[y][x]:
                reach[y][x] = True
                stack.append((x, y))
    while stack:
        x, y = stack.pop()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < gw and 0 <= ny < gh and not reach[ny][nx] \
                    and gcode[nx, ny] >= walk_min:
                reach[ny][nx] = True
                stack.append((nx, ny))

    def ok(x, y, extra=0):
        gx, gy = int(x / block), int(y / block)
        if not (0 <= gx < gw and 0 <= gy < gh) or not reach[gy][gx]:
            return False
        return fld.code_at(x, y) >= walk_min + extra

    def valid_rect(x, y, w, h):
        """矩形四角+边中点都在平原才算能放。"""
        for dx, dy in ((-w/2, -h/2), (w/2, -h/2), (-w/2, h/2), (w/2, h/2),
                       (0, 0), (-w/2, 0), (w/2, 0), (0, -h/2), (0, h/2)):
            if not ok(x + dx, y + dy):
                return False
        return True

    rng = random.Random(42)

    # ---- 基地舱：全场码值最大的可放点 = 最宽的平地（0.8 缩放，420px 屏显）----
    hab = hab.resize((int(hab.width * 0.8), int(hab.height * 0.8)), Image.NEAREST)
    hab_w, hab_h = hab.width, hab.height
    best, best_code, best_any, best_any_code = None, -1, None, -1
    lo_x, hi_x = hab_w // 2 + 2, lw - hab_w // 2 - 3
    lo_y, hi_y = hab_h // 2 + 2, lh - hab_h // 2 - 3
    if lo_x >= hi_x or lo_y >= hi_y:
        print("画布放不下基地舱，跳过动态元素")
        return 1
    for _ in range(600):
        x = rng.randint(lo_x, hi_x)
        y = rng.randint(lo_y, hi_y)
        c = min(fld.code_at(x + dx, y + dy) for dx in (-hab_w // 2, 0, hab_w // 2)
                for dy in (-hab_h // 2, 0, hab_h // 2))
        if c > best_any_code:
            best_any, best_any_code = (x, y), c
        if c > best_code and valid_rect(x, y, hab_w, hab_h):
            best, best_code = (x, y), c
    hx, hy = best or best_any
    print(f"基地舱 ({hx},{hy}) 周边最小码 {max(best_code, best_any_code)}"
          + ("" if best else "（无全合格点，取最大码兜底）"))

    # ---- 石头：平原散点，避开基地舱矩形 ----
    placed = []

    def far_enough(x, y, d=14):
        return all(abs(x - px) + abs(y - py) > d for px, py, _ in placed)

    for _ in range(400):
        if len(placed) >= 13:
            break
        x, y = rng.randint(12, lw - 12), rng.randint(12, lh - 12)
        if not ok(x, y, 4) or not far_enough(x, y):
            continue
        if abs(x - hx) < hab_w / 2 + 16 and abs(y - hy) < hab_h / 2 + 16:
            continue
        s = stones[rng.randrange(len(stones))]
        scale = rng.choice((0.5, 0.6, 0.75, 1.0))
        placed.append((x, y, s.resize(
            (max(1, int(s.width * scale)), max(1, int(s.height * scale))),
            Image.NEAREST)))
    print(f"石头 {len(placed)} 块")

    # ---- 玉兔号：舱门口出生 ----
    door = (hx, hy + hab_h // 2 + 10)
    if not ok(*door):
        for dy in range(10, 80):
            if ok(hx, hy + hab_h // 2 + dy):
                door = (hx, hy + hab_h // 2 + dy)
                break

    class Walker:
        def __init__(self, x, y, speed, sprites):
            self.x, self.y, self.speed = float(x), float(y), speed
            self.heading = rng.uniform(0, 6.283)
            self.sprites = sprites
            self.target = None
            self.blocked = 0

        def pick(self):
            for _ in range(200):
                # 就近选目标（60px 内优先），巡走更自然、少穿场
                if rng.random() < 0.7:
                    tx = max(10, min(lw - 10, int(self.x + rng.uniform(-60, 60))))
                    ty = max(10, min(lh - 10, int(self.y + rng.uniform(-60, 60))))
                else:
                    tx, ty = rng.randint(10, lw - 10), rng.randint(10, lh - 10)
                if ok(tx, ty):
                    self.target = (tx, ty)
                    return

        def step(self, dt):
            if self.target is None or math.dist(
                    (self.x, self.y), self.target) < 6:
                self.pick()
                return
            want = math.atan2(self.target[1] - self.y, self.target[0] - self.x)
            diff = (want - self.heading + math.pi * 3) % (math.pi * 2) - math.pi
            self.heading += max(-2.5 * dt, min(2.5 * dt, diff))
            nx = self.x + math.cos(self.heading) * self.speed * dt
            ny = self.y + math.sin(self.heading) * self.speed * dt
            if ok(nx, ny):
                self.x, self.y = nx, ny
                self.blocked = 0
            else:
                self.heading += 2.1   # 前方堵 → 大幅转向，不瞬移不穿坑
                self.blocked += 1
                if self.blocked > 12:  # 连续堵 12 帧 = 卡在坑沿打转，换目标
                    self.blocked = 0
                    self.target = None

        def frame(self):
            deg = (math.degrees(self.heading) + 360) % 360
            return self.sprites[int(((deg + 22.5) % 360) / 45) % len(self.sprites)]

    rover = Walker(*door, 9.0, rover_f)
    astro = None
    for dx, dy in ((40, 6), (-40, 6), (0, 26), (60, 20), (-60, 20)):
        if ok(door[0] + dx, door[1] + dy):
            astro = Walker(door[0] + dx, door[1] + dy, 5.0, astro_f)
            break
    if astro is None:
        astro = Walker(lw // 2, lh // 2, 5.0, astro_f)

    # ---- 逐帧渲染 ----
    fps = args.fps
    n_frames = int(args.seconds * fps)
    dt = 1.0 / fps
    tracks: list[tuple[float, float, float]] = []
    track_clock = 0.0
    frames_png = []
    frames_out: list[Image.Image] = []
    t0 = time.perf_counter()
    for fi in range(n_frames):
        t = fi * dt
        canvas = terrain_small.convert("RGBA")
        # 车辙（画在石头底下，历史线不消失）
        d = ImageDraw.Draw(canvas)
        for tx, ty, th in tracks:
            ox = math.cos(th + math.pi / 2) * 2.2
            oy = math.sin(th + math.pi / 2) * 2.2
            d.point((tx + ox, ty + oy), fill=(96, 94, 90))
            d.point((tx - ox, ty - oy), fill=(96, 94, 90))
        for x, y, s in placed:
            canvas.alpha_composite(s, (int(x - s.width / 2), int(y - s.height)))
        ellipse_shadow(canvas, hx, hy + 2, hab_w * 0.42, hab_h * 0.16)
        paste_feet(canvas, hab, hx, hy + 2)

        rover.step(dt)
        track_clock += dt
        if track_clock >= 0.12:      # 每 0.12s 落一组车辙点
            track_clock = 0.0
            tracks.append((rover.x, rover.y, rover.heading))
        paste_feet(canvas, rover.frame(), rover.x, rover.y, scale=1.2)

        astro.step(dt)
        hop = 0
        ph = t % 7.0                  # 每 7s 一次低重力小跳
        if ph < 0.45:
            hop = -int(5 * math.sin(math.pi * ph / 0.45))
        paste_feet(canvas, astro.frame(), astro.x, astro.y + hop, scale=1.0)

        if fi % (fps * 2) == 0:
            key = canvas.convert("RGB").resize(size, Image.NEAREST)
            out = ROOT / "preview" / f"moon-scene-{t:.0f}s.png"
            key.save(out)
            frames_png.append(t)
        # GIF 用半尺寸（960×540），控制体积
        frames_out.append(canvas.convert("RGB").resize(
            (lw * block // 2, lh * block // 2), Image.NEAREST))

    print(f"渲染 {n_frames} 帧 {(time.perf_counter() - t0) * 1000:.0f}ms  "
          f"车辙 {len(tracks)} 组")

    out = ROOT / args.out
    frames_out[0].save(out, save_all=True, append_images=frames_out[1:],
                       duration=int(1000 / fps), loop=0)
    print(f"GIF {out.relative_to(ROOT)}  {len(frames_out)} 帧  {out.stat().st_size // 1024}KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
