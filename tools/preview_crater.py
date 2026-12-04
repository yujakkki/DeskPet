# -*- coding: utf-8 -*-
"""参数化环形山原型：验证「程序能不能自动画出参考图三那种环脊 + 放射沟壑」。

不改任何源码（硬规矩 2）。色板全部**实测自参考图**（硬规矩 3）：
参考图三 338×255，逐像素聚类得到的 12 色，去掉重复后按亮→暗排成两条 ramp。

模型不是「码值带宽染色」，而是**高度场 + 硬量化平涂**：
  1. 在「世界坐标」里建 r/θ（屏幕 y 除以 ASPECT 还原成圆）
  2. 环脊高度剖面 p(r)，叠 θ 方向的三倍频噪声（外缘不规则）
  3. 内壁叠 44 道放射棱、外坡叠 120 道放射沟（参考图的「竖条纹」来源）
  4. p 量化成台阶 → 每个台阶一个法线 → 硬边平涂（参考图没有任何渐变）
  5. 环脊外侧换材质：cream → 蓝灰，交界处补 2px 深色描边
  6. 光源固定「右上偏上」，与全项目轴测一致

    .venv\\Scripts\\python.exe tools\\preview_crater.py
输出 preview/crater-gen-sheet.png（与参考图并排 + 尺寸阶梯）
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
REF = Path(r"c:\Users\189\.trae-cn\attachments"
           r"\68bfae9c-5cdb-428c-88f9-0a76c4078d28_3242803c-b46a-4914-8752-dd26535841ac_image.png")

# ---- 实测色板（参考图三，338×255，色簇占比见注释）----
# cream：坑底 17.7+9.9%，环脊 3.2%；灰：平原/外坡 21.2+16.0+12.2+4.3%
CREAM = np.array([            # 亮 → 暗
    (249, 245, 236),          # F9F5EC  环脊顶（最亮 9.9%）
    (245, 236, 224),          # 坑底中位色实测 (250,235,221)+环脊内沿
    (226, 221, 215),          # E2DDD7  17.7%
    (209, 204, 195),          # D1CCC3  3.2%
    (188, 185, 183),          # BCB9B7  3.0%
], dtype=np.float32)
GREY = np.array([             # 亮 → 暗
    (147, 147, 151),          # 939397  5.5%
    (131, 130, 138),          # 83828A  21.2%  平原主色
    (108, 109, 124),          # 6C6D7C  16.0%
    (85, 90, 107),            # 555A6B  4.3%
    (65, 76, 95),             # 414C5F  12.2%
    (47, 60, 82),             # 2F3C52  1.5%   最暗缝
], dtype=np.float32)
OUTLINE = np.array((47, 60, 82), dtype=np.float32)

ASPECT = 0.762        # 屏幕高/宽，实测参考图亮区 bbox 244×186
LIGHT = np.array((0.40, -0.90, 0.80), dtype=np.float32)
LIGHT /= np.linalg.norm(LIGHT)


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def tri(x):
    """三角波，-1..1。用 arcsin(sin) 比模运算在边界上更稳。"""
    return (2.0 / np.pi) * np.arcsin(np.sin(x))


def theta_noise(th, k, seed, octaves=3):
    """θ 方向的确定性噪声（不重掷，同一 seed 恒定）。"""
    rng = np.random.default_rng(seed)
    out = np.zeros_like(th)
    amp = 1.0
    freq = k
    for _ in range(octaves):
        out += amp * np.sin(freq * th + rng.uniform(0, 6.283))
        amp *= 0.45
        freq *= 2.37
    return out / 1.6


def crater_bands(R: int, seed: int = 1, aspect: float = ASPECT,
                 bands: int = 5, rib_wall: int = 16, rib_slope: int = 28,
                 floor_lo: float = 0.54, crest_lo: float = 0.78,
                 crest_hi: float = 0.90, plain_hi: float = 1.34,
                 margin: float = 1.45):
    """等高线填色版（对照用）：不做逐像素法线，直接按高度分层上色。

    参考图三的环脊是「一层层横条台阶」，不是平滑明暗；逐像素法线会把
    台阶算成噪点（首版实测），这一版改成 q = 高度 + 朝向权重，量化后
    直接查色板 —— 台阶边界是等高线，和参考图同构。
    """
    W = int(R * 2 * margin)
    H = int(R * 2 * margin * aspect)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u = xx - W / 2.0
    v = (yy - H / 2.0) / aspect
    r = np.hypot(u, v)
    th = np.arctan2(v, u)

    rw = (r / R) / (1.0 + 0.050 * theta_noise(th, 5.0, seed)
                    + 0.018 * theta_noise(th, 13.0, seed + 2))
    rise = smoothstep(floor_lo, crest_lo, rw)
    fall = smoothstep(crest_hi, plain_hi, rw)
    p = rise * (1.0 - fall)
    zone = np.clip(rise * (1.0 - fall), 0.0, 1.0) ** 0.55
    th_w = th + 0.05 * theta_noise(th, 3.0, seed + 11)
    p = p + zone * (0.075 * tri(th_w * rib_wall)
                    + 0.26 * tri(th_w * rib_slope + 0.7))

    # 朝向权重：内壁法线朝内、外坡法线朝外，与光向点积 → 受光面亮
    inner = rw < crest_hi
    nx = np.where(inner, -np.cos(th), np.cos(th))
    ny = np.where(inner, -np.sin(th), np.sin(th))
    lit = np.clip(nx * LIGHT[0] + ny * LIGHT[1], -1.0, 1.0) * 0.5 + 0.5

    q = np.clip(p * 0.62 + lit * 0.38, 0.0, 1.0)
    q = np.clip(q + (np.random.default_rng(seed + 9).random(q.shape,
                                                            dtype=np.float32)
                     - 0.5) * 0.03, 0, 1)
    idx = np.clip(np.round(q * (bands - 1)), 0, bands - 1).astype(np.int32)

    cream = rw < 0.995
    c_ramp = CREAM[np.clip((len(CREAM) - 1) - np.round(
        idx * (len(CREAM) - 1) / max(1, bands - 1)).astype(np.int32), 0,
        len(CREAM) - 1)]
    g_ramp = GREY[np.clip((len(GREY) - 1) - np.round(
        idx * (len(GREY) - 1) / max(1, bands - 1)).astype(np.int32), 0,
        len(GREY) - 1)]
    rgb = np.where(cream[..., None], c_ramp, g_ramp)

    # 坑底：压平成一档亮奶油（图标区不能有台阶纹理），只留稀疏碎点
    floor = rw < floor_lo - 0.02
    rgb[floor] = CREAM[1]
    rng = np.random.default_rng(seed + 21)
    speck = (rng.random(r.shape, dtype=np.float32) > 0.988) & (rw < floor_lo - 0.05)
    rgb[speck] = CREAM[3]

    # 内壁放射缝：棱谷压蓝灰细线
    crev = (rw > floor_lo) & (rw < crest_hi) & (tri(th_w * rib_wall) < -0.82)
    rgb[crev] = GREY[4]

    # 材质交界 1~2px 深描边
    e = np.zeros_like(cream)
    e[:, :-1] |= cream[:, :-1] != cream[:, 1:]
    e[:-1, :] |= cream[:-1, :] != cream[1:, :]
    thick = e.copy()
    for _ in range(1):
        sh = thick.copy()
        sh[1:, :] |= thick[:-1, :]
        sh[:-1, :] |= thick[1:, :]
        sh[:, 1:] |= thick[:, :-1]
        sh[:, :-1] |= thick[:, 1:]
        thick = sh
    rgb[thick & cream] = OUTLINE

    alpha = np.where(rw < plain_hi * 1.02, 255, 0).astype(np.uint8)
    rag = theta_noise(th, 17.0, seed + 31)
    alpha[(rw > plain_hi * 0.985) & (rag < -0.35)] = 0
    img = np.dstack([np.clip(rgb, 0, 255), alpha]).astype(np.uint8)
    return Image.fromarray(img, "RGBA"), dict(cream_share=float(cream.mean()),
                                             band_hist=np.bincount(
                                                 idx.ravel(), minlength=bands))


def plain_bg(size: tuple[int, int], brightness: float = 1.0) -> Image.Image:
    """参考图的平原：蓝灰 + 大块斑驳（不是碎点）。"""
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    n = (np.sin(xx * 0.031 + 1.3) * np.sin(yy * 0.027 + 0.4) * 0.5 + 0.5)
    n2 = (np.sin(xx * 0.093 + 3.1) * np.sin(yy * 0.071 + 2.2) * 0.5 + 0.5)
    t = np.clip(n * 0.7 + n2 * 0.3, 0, 1)
    lo, hi = GREY[3], GREY[1]
    rgb = lo[None, None, :] * (1 - t[..., None]) + hi[None, None, :] * t[..., None]
    return Image.fromarray(np.clip(rgb * brightness, 0, 255).astype(np.uint8), "RGB")


def compare_sheet(ref_path: Path, out: Path) -> None:
    ref = Image.open(ref_path).convert("RGB")
    rw, rh = ref.size
    # 参考图的「块」不是等距像素格：338×255 里只有 4 千个重复游程，
    # 说明它近似连续调（AI 出的），所以按本项目 block=4 的逻辑分辨率作画再放大。
    R_LOG, SCALE = 30, 4
    t0 = time.perf_counter()
    gen, meta = crater_bands(R_LOG, seed=7)
    ms = (time.perf_counter() - t0) * 1000
    gen = gen.resize((gen.width * SCALE, gen.height * SCALE), Image.NEAREST)

    panel_w, panel_h = rw, rh
    canvas = plain_bg((panel_w, panel_h))
    canvas.paste(gen, ((panel_w - gen.width) // 2, (panel_h - gen.height) // 2 - 4),
                 gen)

    variants = []
    for i, (bw, bs, bands) in enumerate([(14, 26, 5), (18, 32, 6),
                                        (12, 22, 4), (16, 28, 5)]):
        tile = plain_bg((panel_w, panel_h))
        c, _ = crater_bands(R_LOG, seed=7, rib_wall=bw, rib_slope=bs, bands=bands)
        c = c.resize((c.width * SCALE, c.height * SCALE), Image.NEAREST)
        tile.paste(c, ((panel_w - c.width) // 2, (panel_h - c.height) // 2), c)
        variants.append(tile)

    sheet = Image.new("RGB", (panel_w * 3, panel_h * 3), (24, 26, 32))
    sheet.paste(ref, (0, 0))
    sheet.paste(canvas, (panel_w, 0))
    sheet.paste(variants[0], (panel_w * 2, 0))
    sheet.paste(variants[1], (0, panel_h))
    sheet.paste(variants[2], (panel_w, panel_h))
    sheet.paste(variants[3], (panel_w * 2, panel_h))
    sheet.save(out)
    gen.save(out.with_name("crater-gen-closeup.png"))
    print(f"单坑渲染 {ms:.1f}ms  R={R_LOG}(×{SCALE})  cream占比 {meta['cream_share']:.2f}")
    print(f"已保存 {out}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="preview/crater-gen-sheet.png")
    args = ap.parse_args()
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    compare_sheet(REF, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
