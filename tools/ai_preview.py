"""Preview AI-generated robot concepts at the real on-screen size.

The desk pet renders its body 66px tall, standing on a 76x52 desktop icon. A
1024px concept render means nothing until you shrink it to that size, so every
candidate is shown twice: detail crop, and actual footprint.

Background removal is a crude corner-sampled chroma key. Good enough for judging
legibility, NOT good enough to ship as a sprite - the real pipeline needs proper
edge handling (see the purple fringe left on the gemini render).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "source"
OUT = SRC / "_compare_ai.png"

BODY_H = 66          # real body height in screen pixels
ICON = (76, 52)      # real desktop icon size
TOL = 46             # chroma-key distance tolerance

CANDIDATES = [
    ("2026-11-26T05-03-48_0.png", "像素 A", "方块头 + 天线 + 双轮"),
    ("2026-11-26T05-04-34_0.png", "3D 亮面", "Pixar 质感，最强对比"),
    ("2026-11-26T05-09-37_0.png", "3D 屏幕脸", "整脸是屏，简笔表情"),
    ("2026-11-26T05-06-59_0.png", "3D 哑光", "搪胶玩具，奶油+芥末"),
    ("2026-11-26T05-10-13_0.png", "像素 机甲", "暗甲 + 橙色护目镜"),
    ("2026-11-26T05-06-23_0.png", "像素 Q 版", "大头小身，最萌"),
    ("2026-11-26T05-11-37_0.png", "体素 3D", "方块堆，Crossy 风"),
    ("2026-11-26T05-10-58_0.png", "Game Boy", "四色绿，手绘抖动"),
    ("2026-11-26T05-05-29_0.png", "gemini 像素", "边缘发虚，色键留紫边"),
]

COLS = 5
CELL_W = 172
BLOCK_H = 356


def key_out(img: Image.Image) -> Image.Image:
    """Drop the flat backdrop sampled from the four corners."""
    img = img.convert("RGB")
    w, h = img.size
    corners = [img.getpixel(p) for p in ((4, 4), (w - 5, 4), (4, h - 5), (w - 5, h - 5))]
    bg = tuple(sum(c[i] for c in corners) // 4 for i in range(3))

    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    src = img.load()
    dst = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b = src[x, y]
            if (r - bg[0]) ** 2 + (g - bg[1]) ** 2 + (b - bg[2]) ** 2 > TOL * TOL:
                dst[x, y] = (r, g, b, 255)
    return out


def load_font(size: int):
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
        try:
            return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default()


def main() -> None:
    f_title, f_label, f_sub = load_font(22), load_font(15), load_font(12)

    rows = (len(CANDIDATES) + COLS - 1) // COLS
    W = 24 + COLS * CELL_W
    H = 78 + rows * BLOCK_H
    sheet = Image.new("RGB", (W, H), "#fbf9f4")
    draw = ImageDraw.Draw(sheet)
    draw.text((22, 18), "AI 九版候选 · 按真机尺寸检验", fill="#2b2620", font=f_title)
    draw.text((22, 48), "每格上为细节放大、下为 96px 真机尺寸（脚踩 76×52 桌面图标）", fill="#7a7264", font=f_sub)

    for i, (name, label, note) in enumerate(CANDIDATES):
        path = SRC / name
        if not path.exists():
            print(f"missing {name}")
            continue
        cut = key_out(Image.open(path))
        bbox = cut.getbbox()
        if bbox is None:
            continue
        cut = cut.crop(bbox)

        col, row = i % COLS, i // COLS
        cx = 24 + col * CELL_W
        cy = 78 + row * BLOCK_H

        detail_h = 128
        det_w = round(cut.width * detail_h / cut.height)
        det = cut.resize((det_w, detail_h), Image.LANCZOS)
        sheet.paste(det, (cx + (CELL_W - det_w) // 2, cy), det)

        real_w = max(1, round(cut.width * BODY_H / cut.height))
        real = cut.resize((real_w, BODY_H), Image.LANCZOS)
        real_top = cy + 168
        sheet.paste(real, (cx + (CELL_W - real_w) // 2, real_top), real)

        icon = Image.new("RGBA", ICON, (0, 0, 0, 0))
        ImageDraw.Draw(icon).rounded_rectangle([0, 0, ICON[0] - 1, ICON[1] - 1], radius=4,
                                               fill="#9aa9c4", outline="#5d6a80")
        sheet.paste(icon, (cx + (CELL_W - ICON[0]) // 2, real_top + BODY_H), icon)

        draw.text((cx + 4, real_top + BODY_H + ICON[1] + 10), label, fill="#2b2620", font=f_label)
        draw.text((cx + 4, real_top + BODY_H + ICON[1] + 30), note, fill="#a89e8c", font=f_sub)
        draw.text((cx + 4, real_top + BODY_H + ICON[1] + 47), f"{real_w}×{BODY_H}px", fill="#c8bfae", font=f_sub)

    sheet.save(OUT)
    print(f"写入 {OUT}  {sheet.size}")


if __name__ == "__main__":
    main()
