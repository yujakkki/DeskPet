"""Render 32x32 pixel-art robot candidates to real PNGs.

The bot is authored as axis-aligned rects on a 32x32 logical grid, then
upscaled with NEAREST so every pixel stays a hard square block.

Body occupies y 2..23 (22 rows); the foot line is the row-24 boundary, leaving
rows 24..31 fully transparent. That keeps the on-screen footprint identical to
the old 16x16 sprite at scale 6 (96x96 on screen at scale 3).

Vertical structure (22 rows, local y 0..21):
    0..9    head   16 wide,  x 4..19
    10..14  body   14 wide,  x 5..18
    15..21  tracks 20 wide,  x 2..21
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CELL_BOX = (2, 2)          # body origin inside the 32x32 canvas
CANVAS = 32
FOOT_ROW = 24

OUT = Path(__file__).resolve().parents[1] / "assets" / "candidates"

# shared track block, rows 15..21: 1px outline all round, two large wheels
TRACK = [
    (2, 15, 20, 7, "o"),
    (3, 16, 18, 5, "g"),
    (4, 17, 6, 4, "t"), (14, 17, 6, 4, "t"),
    (6, 18, 2, 2, "o"), (16, 18, 2, 2, "o"),
]

# shared head block, rows 0..9
HEAD = [
    (6, 0, 12, 1, "o"),
    (4, 1, 16, 9, "o"),
    (5, 1, 14, 1, "m"),
    (5, 2, 14, 6, "m"),
    (5, 8, 14, 1, "s"),
    (6, 1, 5, 1, "h"),
    (5, 2, 1, 3, "h"),
    (6, 3, 4, 4, "e"), (14, 3, 4, 4, "e"),
    (7, 4, 2, 2, "o"), (15, 4, 2, 2, "o"),
    (9, 7, 2, 1, "o"), (12, 7, 2, 1, "o"),
]
# same head without the 5px top sheen: reads as a blemish on grey / dark bodies
HEAD_PLAIN = [r for r in HEAD if r != (6, 1, 5, 1, "h")]

# shared body block, rows 10..14
BODY = [
    (5, 10, 14, 5, "o"),
    (6, 11, 12, 2, "m"),
    (6, 13, 12, 2, "s"),
]


def render(rects, palette) -> Image.Image:
    img = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bx, by = CELL_BOX
    for x, y, w, h, key in rects:
        x0, y0 = bx + x, by + y
        draw.rectangle([x0, y0, x0 + w - 1, y0 + h - 1], fill=palette[key])
    return img


def upscale(img: Image.Image, factor: int) -> Image.Image:
    return img.resize((CANVAS * factor, CANVAS * factor), Image.NEAREST)


# ---------------------------------------------------------------- variant A
A_PAL = {
    "o": "#3b3527", "m": "#d9a441", "h": "#f2c86b", "s": "#a87a2a",
    "e": "#f7f2df", "g": "#5c5a50", "t": "#7d7b6e", "x": "#b5533b",
    "a": "#e8892b", "d": "#17454a", "c": "#f2c86b",
}
A = HEAD + BODY + [
    (6, 11, 1, 2, "h"), (17, 11, 1, 2, "h"),
] + TRACK

# ---------------------------------------------------------------- variant B
B_PAL = dict(A_PAL, o="#1c1a17", m="#8e938f", h="#c2c6c0", s="#5b605d",
             e="#ffd166", g="#3f4340", t="#6d726e", a="#e8892b")
B = [(11, -2, 2, 1, "a"), (11, -1, 2, 1, "o")] + HEAD_PLAIN + BODY + [
    (6, 11, 12, 1, "a"),
] + TRACK

# ---------------------------------------------------------------- variant C
C_PAL = dict(A_PAL, o="#6b5a4a", m="#f4e7d2", h="#fffaf0", s="#ddc9ab",
             e="#2e2a26", g="#e6d6bb", t="#a89070", a="#f09a5b")
C = [
    # rounder head: narrower cap, two-step corners
    (7, 0, 10, 1, "o"),
    (5, 1, 14, 1, "o"),
    (4, 2, 16, 8, "o"),
    (6, 1, 12, 1, "m"),
    (5, 2, 14, 1, "m"),
    (5, 3, 14, 5, "m"),
    (5, 8, 14, 1, "s"),
    (7, 1, 4, 1, "h"),
    # small eyes with a single catchlight pixel
    (6, 3, 4, 3, "e"), (14, 3, 4, 3, "e"),
    (6, 3, 1, 1, "h"), (14, 3, 1, 1, "h"),
    # four-pixel mouth line + blush
    (10, 6, 4, 1, "o"),
    (5, 6, 1, 1, "a"), (18, 6, 1, 1, "a"),
] + [
    (5, 10, 14, 5, "o"),
    (6, 11, 12, 2, "m"),
    (6, 13, 12, 2, "s"),
] + TRACK

# ---------------------------------------------------------------- variant D
D_PAL = dict(A_PAL, o="#101820", m="#2b3a45", h="#46697c", s="#1a2630",
             e="#38e1c8", g="#16212a", t="#2d404d", a="#38e1c8", d="#17454a")
D = [(11, -2, 2, 1, "a"), (11, -1, 2, 1, "o")] + HEAD_PLAIN[:7] + [
    # single wide visor, solid, no scanline (a stripe read as two bars at 32px)
    (6, 3, 12, 4, "d"),
    (7, 4, 10, 2, "e"),
] + BODY + [
    (9, 11, 6, 1, "a"),
] + TRACK

VARIANTS = [
    ("A_amber", "A · 琥珀升级", A, A_PAL),
    ("B_industrial", "B · 工业硬核", B, B_PAL),
    ("C_cream", "C · 萌系奶油", C, C_PAL),
    ("D_teal", "D · 冷调科技", D, D_PAL),
]


def load_font(size: int):
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
        try:
            return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default()


def contact_sheet(rendered: dict[str, Image.Image]) -> Image.Image:
    W, H = 840, 900
    sheet = Image.new("RGB", (W, H), "#fbf9f4")
    draw = ImageDraw.Draw(sheet)
    f_title, f_label = load_font(26), load_font(20)

    draw.text((24, 22), "桌宠机器人 · 32×32 像素四版造型", fill="#2b2620", font=f_title)

    for i, (stem, label, _rects, _pal) in enumerate(VARIANTS):
        col, row = i % 2, i // 2
        x0, y0 = 20 + col * 420, 70 + row * 410
        draw.rounded_rectangle([x0, y0, x0 + 380, y0 + 400], radius=12,
                               fill="#ffffff", outline="#e6e1d8", width=2)
        big = upscale(rendered[stem], 11)
        sheet.paste(big, (x0 + 14, y0 + 14), big)
        draw.text((x0 + 16, y0 + 372), label, fill="#2b2620", font=f_label)

    return sheet


def actual_size_sheet(rendered: dict[str, Image.Image]) -> Image.Image:
    """Each bot at the real on-screen size (32 x scale 3 = 96px) next to a
    76x52 desktop icon, which is the thing it has to line up with."""
    W, H = 840, 300
    sheet = Image.new("RGB", (W, H), "#d9d5cc")
    draw = ImageDraw.Draw(sheet)
    f_title, f_label = load_font(22), load_font(15)

    draw.text((24, 20), "真机尺寸 · 机器人 96×96px，桌面图标 76×52px", fill="#2b2620", font=f_title)

    for i, (stem, label, _r, _p) in enumerate(VARIANTS):
        cx = 90 + i * 200
        bot = rendered[stem].resize((96, 96), Image.NEAREST)
        icon_top = 150
        icon = Image.new("RGBA", (76, 52), (0, 0, 0, 0))
        ImageDraw.Draw(icon).rounded_rectangle([0, 0, 75, 51], radius=4,
                                               fill="#9aa9c4", outline="#5d6a80")
        # the sprite is 96px tall but the foot line is row 24 (= 72px), so the
        # body bottom must land on the icon top, not the canvas bottom
        sheet.paste(bot, (cx - 48, icon_top - FOOT_ROW * 3), bot)
        sheet.paste(icon, (cx - 38, icon_top), icon)
        draw.text((cx - 44, 232), label, fill="#2b2620", font=f_label)

    draw.text((24, 268), "机器人脚底正好压在图标上边沿 —— 这是它搬文件时站的位置。", fill="#5c564c", font=f_label)
    return sheet


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rendered: dict[str, Image.Image] = {}

    for stem, label, rects, pal in VARIANTS:
        img = render(rects, pal)
        rendered[stem] = img
        img.resize((512, 512), Image.NEAREST).save(OUT / f"{stem}.png")
        for y in range(FOOT_ROW, CANVAS):
            for x in range(CANVAS):
                assert img.getpixel((x, y))[3] == 0, f"{stem}: pixel below foot row at {x},{y}"
        img.save(OUT / f"{stem}_32.png")
        bbox = img.getbbox()
        print(f"{stem:<14} bbox={bbox}  size={bbox[2] - bbox[0]}x{bbox[3] - bbox[1]}")

    contact_sheet(rendered).save(OUT / "compare.png")
    actual_size_sheet(rendered).save(OUT / "actual_size.png")
    print(f"\n写入 {OUT}")


if __name__ == "__main__":
    main()
