# -*- coding: utf-8 -*-
"""离线出图：月球主题地形预览 —— 环形山围绕图标，外围月海平原。

不挂窗口、不动桌面、**不改任何源码**（AGENTS.md 硬规矩 2：先预览后改码）。
渲染逻辑全部在本脚本内，`petbot/` 只读不写。配色目前是**未实测的起步值**
（硬规矩 3：颜色只能量不能猜，正式色板等 moon-regolith 纹理生成后逐像素统计）。

明暗模型（光源固定左上）：
  内壁上半（离图标中心更远的那圈，即像素在中心上方）→ 背光 → 暗
  内壁下半 → 受光 → 亮
  环缘上沿 → 山脊受光 → 亮线
  环缘下沿 → 山脊投影 → 暗线
上下方位不存图标中心表，直接用场的竖直梯度判：场往哪边增大，图标就在哪边。

    .venv\\Scripts\\python.exe tools\\preview_moon.py
    .venv\\Scripts\\python.exe tools\\preview_moon.py --wall 22 --rim 6
    .venv\\Scripts\\python.exe tools\\preview_moon.py --flat   # 关掉平原斑驳，看纯色带

输出 preview/moon-final.png（整屏）+ -crop.png（图标区裁切）+ -small.png（逻辑分辨率）。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageChops  # noqa: E402

from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness  # noqa: E402
from petbot.overlay.field import FieldConfig, build_field  # noqa: E402
from petbot.scene import terrain  # noqa: E402  只用它的确定性噪声工具

# 起步色板：暖灰系（禁止蓝灰，会像混凝土）。全部是**占位值**，
# 正式色板必须从生成的月壤纹理逐像素统计后替换，中间档取中点。
PALETTE = {
    "plain":      (150, 148, 144),   # 月海平原
    "floor":      (136, 134, 130),   # 环形山山底（比平原暗一档，卖「下凹」）
    "wall_dark":  (106, 104, 100),   # 内壁背光段
    "wall_bright": (184, 182, 177),  # 内壁受光段
    "rim_hi":     (216, 214, 208),   # 环缘亮线（受光山脊）
    "rim_dark":   (82, 80, 77),      # 环缘暗线（山脊投影）
    "mottle":     (138, 136, 132),   # 平原斑驳的暗块
}


def primary_rect() -> tuple[int, int, int, int]:
    from tools.probe_wallpaper_layer import primary_rect as _p
    return _p()


def _band(fld_img: Image.Image, lo: int, hi: int, size: tuple[int, int]) -> Image.Image:
    """码值 [lo, hi] → 255 硬边遮罩，放大到逻辑画布。"""
    lut = bytes(255 if lo <= c <= hi else 0 for c in range(256))
    return fld_img.point(lut).resize(size, Image.NEAREST)


def _grad_zones(fld_img: Image.Image, thr: int = 2) -> tuple[Image.Image, Image.Image]:
    """场的竖直梯度 → (图标在上方, 图标在下方) 两张二值图（网格尺寸）。

    **码值是距离不是密度**：坑中心 ≈ 49，越远越大，255 = 远离一切图标。
    所以码值增大的方向是「背离图标」，不是「指向图标」——首版在这里把
    极性搞反，整屏明暗全部颠倒（合成测试还用了密度极性，假 PASS，教训：
    单元测试的极性必须跟真实数据一致）。

    上格(y-1) > 下格(y+1) = 码值往上增大 = 远方在上 = 图标在下方
      = 本像素在图标中心上方 = 内壁背光段 / 环缘受光山脊。
    阈值 2 码：实测坑壁梯度约 2 码/格（4px），阈值再高全变中性。
    """
    gw, gh = fld_img.size
    up = Image.new("L", (gw, gh), 0)            # up[y] = fld[y+1]（向下取样）
    up.paste(fld_img.crop((0, 1, gw, gh)), (0, 0))
    dn = Image.new("L", (gw, gh), 0)            # dn[y] = fld[y-1]（向上取样）
    dn.paste(fld_img.crop((0, 0, gw, gh - 1)), (0, 1))
    far_up = ImageChops.subtract(dn, up).point(lambda v: 255 if v >= thr else 0)
    far_dn = ImageChops.subtract(up, dn).point(lambda v: 255 if v >= thr else 0)
    # far_up: 远方在上 → 图标在下 → 该点在中心上方
    # far_dn: 远方在下 → 图标在上 → 该点在中心下方
    return far_dn, far_up


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wall", type=int, default=18, help="内壁带宽（屏幕像素），默认 18")
    ap.add_argument("--rim", type=int, default=5, help="环缘线宽（屏幕像素），默认 5")
    ap.add_argument("--block", type=int, default=4, help="像素方块边长，默认 4")
    ap.add_argument("--floor", type=int, default=30, help="山底带宽下限（屏幕像素），默认 30")
    ap.add_argument("--flat", action="store_true", help="关闭平原/山底的噪声斑驳")
    ap.add_argument("--no-tex", action="store_true", help="不用月壤纹理，退回纯色带")
    ap.add_argument("--tex", default="assets/moon/moon-regolith-01.jpg", help="月壤纹理路径")
    ap.add_argument("--tex-palette", type=int, default=20, help="纹理量化色数，默认 20")
    ap.add_argument("--dim", type=float, default=0.97, help="整屏压暗系数（白字图标可读性），默认 0.97")
    ap.add_argument("--out", default="preview/moon-final.png")
    args = ap.parse_args()

    set_dpi_awareness()
    r = primary_rect()
    size = (r[2] - r[0], r[3] - r[1])
    block = args.block

    with DesktopIcons() as icons:
        items = icons.items()
    rects = [(i.left, i.top, i.right, i.bottom) for i in items
             if r[0] <= i.left < r[2] and r[1] <= i.top < r[3]]
    print(f"桌面图标 {len(items)} 个，本屏 {len(rects)} 个")

    lw, lh = size[0] // block, size[1] // block
    cfg = FieldConfig(step=block)
    local = [(l - r[0], t - r[1], rr - r[0], b - r[1]) for l, t, rr, b in rects]

    t0 = time.perf_counter()
    fld = build_field(local, size, cfg)
    shore = cfg.shore_code
    per_code = cfg.span / 255.0
    wall_codes = max(2, int(round(args.wall / per_code)))
    rim_codes = max(1, int(round(args.rim / per_code)))
    floor_codes = max(1, int(round(args.floor / per_code)))
    print(f"建场 {fld.ms:.0f}ms  网格 {fld.img.size}  "
          f"1码={per_code:.1f}px  带宽(码) 山底{floor_codes} 内壁{wall_codes} 环缘{rim_codes}")

    # 明暗方向与码值带**必须同源**（都取全局合并场）：分场各算会错位。
    # 首版曾怀疑合并场梯度被邻近图标拖歪，后来证实是极性搞反造成的误读，
    # 场码值是「距离」，梯度指向背离图标的方向，方向本身始终可信。
    pos, neg = _grad_zones(fld.img)
    pos = pos.resize((lw, lh), Image.NEAREST)
    neg = neg.resize((lw, lh), Image.NEAREST)

    # ---- 五段带（码值从里到外）----
    floor_m = _band(fld.img, 0, shore - wall_codes - 1, (lw, lh))
    wall_m = _band(fld.img, shore - wall_codes, shore - rim_codes - 1, (lw, lh))
    rim_m = _band(fld.img, shore - rim_codes, shore + rim_codes, (lw, lh))
    plain_m = _band(fld.img, shore + rim_codes + 1, 255, (lw, lh))

    # 中性色 = 已有两色的中点，不新造色（硬规矩 3）
    def mid(a, b):
        return tuple((x + y) // 2 for x, y in zip(a, b))

    wall_mid = mid(PALETTE["wall_dark"], PALETTE["wall_bright"])
    rim_mid = mid(PALETTE["rim_hi"], PALETTE["rim_dark"])

    # neg = 远方在上 → 图标在下 → 该点在中心上方 → 上壁背光暗 / 上缘受光亮
    # pos = 远方在下 → 图标在上 → 该点在中心下方 → 下壁受光亮 / 下缘投影暗
    wall_dark = ImageChops.multiply(wall_m, neg)
    wall_bright = ImageChops.multiply(wall_m, pos)
    rim_hi = ImageChops.multiply(rim_m, neg)
    rim_dark = ImageChops.multiply(rim_m, pos)

    # ---- 纹理基底：生成的月壤图缩到逻辑尺度再量化， bands 按 PALETTE 比例染色 ----
    tex = None
    if not args.no_tex:
        p = Path(args.tex)
        if not p.is_absolute():
            p = ROOT / p
        if p.exists():
            tex = Image.open(p).convert("RGB")
        else:
            print(f"纹理缺失（{args.tex}），退回纯色带")

    def tinted(base_img, color, blend=0.4):
        """染色 = 逐通道比例 × 向实色混色。

        只做乘法染色对高频碎石纹理无效：纹理自身明暗幅度（±30+）比染色
        幅度（±25%）还大，带会被淹掉（实测翻过）。混入 blend 比例的实色，
        纹理保细节、实色保结构。染色比例全部来自 PALETTE 已有的色，不新造色。
        """
        chans = []
        for i in range(3):
            k = color[i] / PALETTE["plain"][i]
            chans.append(base_img.getchannel(i).point(
                lambda v, k=k: max(0, min(255, int(v * k)))))
        mult = Image.merge("RGB", chans)
        return Image.blend(mult, Image.new("RGB", base_img.size, color), blend)

    small = Image.new("RGB", (lw, lh), PALETTE["plain"])

    if tex is not None:
        base = terrain._quantize(tex.resize((lw, lh), Image.LANCZOS),
                                 args.tex_palette)
        small = base.copy()
        # 环缘线保持实色（细线要脆）；大面用「染色+混色」纹理保住石砾质感
        layers = [
            (floor_m, tinted(base, PALETTE["floor"], blend=0.35)),
            (wall_m, tinted(base, wall_mid, blend=0.25)),
            (wall_dark, tinted(base, PALETTE["wall_dark"], blend=0.5)),
            (wall_bright, tinted(base, PALETTE["wall_bright"], blend=0.45)),
            (rim_m, Image.new("RGB", (lw, lh), rim_mid)),
            (rim_dark, Image.new("RGB", (lw, lh), PALETTE["rim_dark"])),
            (rim_hi, Image.new("RGB", (lw, lh), PALETTE["rim_hi"])),
        ]
    else:
        # ---- 平原/山底斑驳：大块确定性噪声压暗，--flat 可对比 ----
        if not args.flat:
            mottle_zone = ImageChops.lighter(floor_m, plain_m)
            blob = terrain._det_noise((max(4, lw // 3), max(4, lh // 3)), 55).resize(
                (lw, lh), Image.BICUBIC)
            # 噪声亮处不动，暗处落入斑驳色 —— 大块而不是碎点
            m = ImageChops.multiply(
                blob.point(lambda v: 255 if v >= 118 else 0), mottle_zone)
            small.paste(Image.new("RGB", (lw, lh), PALETTE["mottle"]), mask=m)
        layers = [
            (floor_m, Image.new("RGB", (lw, lh), PALETTE["floor"])),
            (wall_m, Image.new("RGB", (lw, lh), wall_mid)),
            (wall_dark, Image.new("RGB", (lw, lh), PALETTE["wall_dark"])),
            (wall_bright, Image.new("RGB", (lw, lh), PALETTE["wall_bright"])),
            (rim_m, Image.new("RGB", (lw, lh), rim_mid)),
            (rim_dark, Image.new("RGB", (lw, lh), PALETTE["rim_dark"])),
            (rim_hi, Image.new("RGB", (lw, lh), PALETTE["rim_hi"])),
            (plain_m, Image.new("RGB", (lw, lh), PALETTE["plain"])),
        ]

    for m, img in layers:
        small.paste(img, mask=m)

    if args.dim != 1.0:
        small = Image.eval(small, lambda v: max(0, min(255, int(v * args.dim))))

    ms = (time.perf_counter() - t0) * 1000
    image = small.resize(size, Image.NEAREST)
    print(f"渲染 {ms:.0f}ms  逻辑画布 {(lw, lh)}  ×{block} → {image.size}")

    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out)
    print(f"已保存 {out.relative_to(ROOT)}")
    small.save(out.with_name(out.stem + "-small.png"))

    if rects:
        pad = 120
        box = (max(r[0], min(x[0] for x in rects) - pad),
               max(r[1], min(x[1] for x in rects) - pad),
               min(r[2], max(x[2] for x in rects) + pad),
               min(r[3], max(x[3] for x in rects) + pad))
        crop = image.crop((box[0] - r[0], box[1] - r[1], box[2] - r[0], box[3] - r[1]))
        crop.save(out.with_name(out.stem + "-crop.png"))
        print(f"已保存 {out.with_name(out.stem + '-crop.png').relative_to(ROOT)}  {crop.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
