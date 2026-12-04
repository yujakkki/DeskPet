# -*- coding: utf-8 -*-
"""从用户的石头素材图抠出六块月岩贴图 → assets/moon/stones/。

素材图（用户 2026-12-02 拍板直接用，程序生成方案废弃）：
黑底 + 灰光晕 + 六块像素石头（2 列 × 3 行，含向左的贴地长投影）。

抽取法：亮度键控（黑底/光晕压透明）→ 2×3 分格找包围盒 →
按 4px 像素块 NEAREST 降采样成真像素格。

    .venv\\Scripts\\python.exe tools\\extract_moon_stones.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = Path(r"c:\Users\189\.trae-cn\attachments\e221135e-9540-4701-a5a5-"
           r"7eb06d374128_2066dc0f-4bb8-4492-957b-7a5129ff96ea_"
           r"pixel-art-1796196303745.png")
OUT_DIR = ROOT / "assets" / "moon" / "stones"

# pixeltool.art 转出的干净像素版（2026-12-02 用户拍板用这版）：
# 纯黑底无光晕，键控只需亮度；开运算保留（去边角青色杂点）
SAT_MIN = 18
LUM_MIN = 40
BLOCK = 21  # 干净像素版的块尺寸（实测 y=100 游程）


def make_alpha(img):
    from PIL import ImageChops, ImageFilter
    r, g, b = img.split()
    mx = ImageChops.lighter(r, ImageChops.lighter(g, b))
    mn = ImageChops.darker(r, ImageChops.darker(g, b))
    sat = ImageChops.subtract(mx, mn)
    lum = img.convert("L")
    def _t(im, lo):
        return im.point(lambda v: 255 if v >= lo else 0)
    # 宽松 alpha：黑底上亮度键控就够（石头暗面 lum 25+，纯黑底 ≈0）
    loose = ImageChops.lighter(_t(sat, SAT_MIN), _t(lum, LUM_MIN))
    # 开运算：去贴边的青色杂点和残渣，石头块大不受影响
    eroded = loose.filter(ImageFilter.MinFilter(3))
    return eroded.filter(ImageFilter.MaxFilter(3))


def _keep_largest(img) -> None:
    """把 alpha 里非最大的连通域清零（BFS 标记，纯 PIL 实现）。"""
    w, h = img.size
    px = img.load()
    seen = [[False] * w for _ in range(h)]
    best = None
    for y0 in range(h):
        for x0 in range(w):
            if seen[y0][x0] or px[x0, y0][3] == 0:
                continue
            blob = []
            stack = [(x0, y0)]
            seen[y0][x0] = True
            while stack:
                x, y = stack.pop()
                blob.append((x, y))
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx] \
                            and px[nx, ny][3] > 0:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            if best is None or len(blob) > len(best):
                if best:
                    for x, y in best:
                        px[x, y] = (0, 0, 0, 0)
                best = blob
            else:
                for x, y in blob:
                    px[x, y] = (0, 0, 0, 0)


def main() -> int:
    from PIL import Image

    img = Image.open(SRC).convert("RGB")
    w, h = img.size
    print("素材图", img.size)

    alpha = make_alpha(img)
    rgba = img.convert("RGBA")
    rgba.putalpha(alpha)

    # 2×3 分格（先粗分再各自收紧包围盒）
    cells = []
    for row in range(3):
        for col in range(2):
            box = rgba.crop((col * w // 2, row * h // 3,
                             (col + 1) * w // 2, (row + 1) * h // 3))
            cells.append(box)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    n = 0
    for i, cell in enumerate(cells, 1):
        a = cell.getchannel("A")
        bbox = a.point(lambda v: 255 if v > 30 else 0).getbbox()
        if bbox is None:
            print(f"格 {i}: 空，跳过")
            continue
        pad = 6
        x0 = max(0, bbox[0] - pad)
        y0 = max(0, bbox[1] - pad)
        x1 = min(cell.width, bbox[2] + pad)
        y1 = min(cell.height, bbox[3] + pad)
        rock = cell.crop((x0, y0, x1, y1))
        # 实测块大小 21px（y=100 游程），按块中心采样防网格漂移采错块
        bw, bh = rock.width // BLOCK, rock.height // BLOCK
        small = Image.new("RGBA", (bw, bh))
        spx = small.load()
        rpx = rock.load()
        for yy in range(bh):
            for xx in range(bw):
                small.putpixel((xx, yy),
                               rpx[xx * BLOCK + BLOCK // 2, yy * BLOCK + BLOCK // 2])
        # 只保留最大连通域：黑底噪点斑块与石头不相连，直接清掉
        _keep_largest(small)
        out = OUT_DIR / f"stone-{i:02d}.png"
        small.save(out)
        n += 1
        print(f"stone-{i:02d}.png  {small.size[0]}x{small.size[1]} 逻辑px")
    print(f"共 {n} 块 → {OUT_DIR.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
