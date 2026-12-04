# -*- coding: utf-8 -*-
"""从用户 pixeltool 转出的活物素材图抠出游戏精灵 → assets/moon/。

三张源图（2026-12-02 用户自产，走 pixeltool 像素化管线）：
  astronaut_sheet.png  宇航员走路循环 8 帧（4 列 × 2 行），黑底
  rover_sheet.png      玉兔号多朝向 8 帧（4 列 × 2 行），白底
  hab.png              基地舱单张，黑底

抠法：格子边缘洪泛标记背景（黑底白底通吃， tolerance 颜色距）→
按块中心降采样（游程实测块尺寸，失败退 1）→ bbox 收紧 → 最大连通域。

    .venv\\Scripts\\python.exe tools\\extract_moon_creatures.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

SRC_DIR = Path(r"c:\Users\189\.trae-cn\attachments")

SHEETS = [
    # (源文件名, 网格(列,行), 输出目录, 输出前缀, 块覆盖, 洪泛容差)
    # astro/hab 黑底贴深色描边：TOL 70 会顺着描边渗进身体，收紧到 35
    ("d9a73ffc-2b28-4995-ac15-ef4cc5dca017_ff51c457-3d38-417e-ac74-f0e85248d1a5"
     "_pixel-art-1796197947766.png", (4, 2), "astro", "astro", 10, 35),
    ("c4275e94-a334-43e2-bbe1-dce16173f35b_ee2719d4-11e2-46ad-b37c-5eee047c62df"
     "_pixel-art-1796197536521.png", (4, 2), "rover", "rover", 8, 70),
    ("f86682f1-f2a2-465e-a83f-cb135094a043_f92005d0-1cfc-42db-8182-af54bf588f7a"
     "_pixel-art-1796198186799.png", (1, 1), "base", "hab", 6, 35),
]

TOL = 70          # 背景色容差（欧氏距离）
BORDER_DEPTH = 3  # 从格子边缘向内算几圈像素当背景种子


def detect_block(img: Image.Image) -> int:
    """全图游程直方图取众数估像素块尺寸（背景大片游程占比低不影响）；
    失败退 1。2026-12-02 教训：别在背景行上测，会量出噪点间距。"""
    from collections import Counter
    px = img.load()
    hist = Counter()
    for y in range(0, img.height, 7):
        run, prev = 1, px[0, y]
        for x in range(1, img.width):
            if px[x, y] == prev:
                run += 1
            else:
                hist[run] += 1
                prev, run = px[x, y], 1
    for length, _ in hist.most_common(10):
        if 2 <= length <= 64:
            return length
    return 1


def flood_bg(cell: Image.Image, tol: int = TOL) -> None:
    """从边缘种子洪泛：与边缘主色接近的连通区 → 全透明。"""
    w, h = cell.size
    px = cell.load()
    # 背景主色 = 四角中点最常见的颜色
    corners = [px[1, 1], px[w - 2, 1], px[1, h - 2], px[w - 2, h - 2]]
    bg = min(corners, key=corners.count)  # 出现最多的就是背景
    seeds = []
    for d in range(BORDER_DEPTH):
        for x in range(w):
            seeds += [(x, d), (x, h - 1 - d)]
        for y in range(h):
            seeds += [(d, y), (w - 1 - d, y)]
    seen = [[False] * w for _ in range(h)]
    stack = []
    for x, y in seeds:
        if 0 <= x < w and 0 <= y < h and not seen[y][x]:
            c = px[x, y]
            if sum((a - b) ** 2 for a, b in zip(c[:3], bg[:3])) < tol ** 2:
                seen[y][x] = True
                stack.append((x, y))
    while stack:
        x, y = stack.pop()
        px[x, y] = (0, 0, 0, 0)
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx]:
                c = px[nx, ny]
                if sum((a - b) ** 2 for a, b in zip(c[:3], bg[:3])) < tol ** 2:
                    seen[ny][nx] = True
                    stack.append((nx, ny))


def keep_largest(cell: Image.Image) -> None:
    """非最大连通域清零（清边缘杂点）。"""
    w, h = cell.size
    px = cell.load()
    seen = [[False] * w for _ in range(h)]
    best = None
    for y0 in range(h):
        for x0 in range(w):
            if seen[y0][x0] or px[x0, y0][3] == 0:
                continue
            blob, stack = [], [(x0, y0)]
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


def extract_cell(cell: Image.Image, block: int, tol: int = TOL) -> Image.Image:
    flood_bg(cell, tol)
    if block > 1:
        bw, bh = cell.width // block, cell.height // block
        small = Image.new("RGBA", (bw, bh))
        spx, cpx = small.load(), cell.load()
        for y in range(bh):
            for x in range(bw):
                small.putpixel((x, y),
                               cpx[x * block + block // 2, y * block + block // 2])
        cell = small
    keep_largest(cell)
    bbox = cell.getchannel("A").point(lambda v: 255 if v > 30 else 0).getbbox()
    if bbox:
        cell = cell.crop(bbox)
    return cell


def main() -> int:
    total = 0
    for fname, (cols, rows), sub, prefix, block_hint, tol in SHEETS:
        src = SRC_DIR / fname
        if not src.exists():
            print(f"缺源图 {fname[:20]}…，跳过")
            continue
        img = Image.open(src).convert("RGBA")
        block = block_hint or detect_block(img)
        print(f"{prefix}: {img.size} 块={block} 容差={tol}")
        out_dir = ROOT / "assets" / "moon" / sub
        out_dir.mkdir(parents=True, exist_ok=True)
        cw, ch = img.width // cols, img.height // rows
        n = 0
        for r in range(rows):
            for c in range(cols):
                cell = img.crop((c * cw, r * ch, (c + 1) * cw, (r + 1) * ch))
                sprite = extract_cell(cell, block, tol)
                if sprite.width < 2 or sprite.height < 2:
                    continue
                out = out_dir / f"{prefix}-{n:02d}.png"
                sprite.save(out)
                n += 1
        total += n
        print(f"  {n} 帧 → {out_dir.relative_to(ROOT)}")
    print(f"共 {total} 帧")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
