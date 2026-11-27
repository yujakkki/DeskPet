"""Recolour the Game Boy 4-shade robot into the vanilla-cream ramp.

Why a straight remap instead of regenerating: the source is already a clean
Game Boy style image with exactly four shades plus dithering. Re-prompting the
model would change the silhouette. Mapping shade -> shade by luminance rank
keeps every dithered pixel where it was and only swaps the colour.

Background classification is "nearer magenta than any shade" rather than a plain
magenta threshold. Thresholds leave the anti-aliased border pixels half-keyed
and you get a coloured fringe; nearest-of-five assigns those pixels to a shade
instead, so the silhouette stays hard.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "source" / "2026-11-26T05-10-58_0.png"
SPRITE_DIR = ROOT / "assets" / "sprite_src"
REVIEW = ROOT / "assets" / "审核"

# source Game Boy shades, ordered dark -> light by luminance
GB_SHADES = [(0x0F, 0x38, 0x0F), (0x30, 0x62, 0x30), (0x8B, 0xAC, 0x0F), (0x9B, 0xBC, 0x0F)]
# vanilla cream ramp, same order
CREAM = [(0x2E, 0x24, 0x15), (0x8A, 0x6F, 0x42), (0xD9, 0xC0, 0x90), (0xFB, 0xF2, 0xDC)]

ICON = (76, 52)


def dist2(a, b) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def recolor(img: Image.Image, src_shades, dst_shades) -> Image.Image:
    """Classify each pixel against `src_shades`, emit the matching `dst_shades` entry.

    The two lists must be the same length and ordered by luminance, so shade i of
    the source lands on shade i of the target and the dithering pattern survives.
    """
    img = img.convert("RGB")
    w, h = img.size
    corners = [img.getpixel(p) for p in ((4, 4), (w - 5, 4), (4, h - 5), (w - 5, h - 5))]
    magenta = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
    print(f"背景色采样: #{magenta[0]:02x}{magenta[1]:02x}{magenta[2]:02x}")

    cache: dict[tuple[int, int, int], tuple[int, int, int, int]] = {}
    src = img.load()
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dst = out.load()

    for y in range(h):
        for x in range(w):
            rgb = src[x, y]
            hit = cache.get(rgb)
            if hit is None:
                dm = dist2(rgb, magenta)
                best_i, best_d = -1, 1 << 30
                for i, s in enumerate(src_shades):
                    d = dist2(rgb, s)
                    if d < best_d:
                        best_i, best_d = i, d
                hit = dst_shades[best_i] + (255,) if best_d < dm else (0, 0, 0, 0)
                cache[rgb] = hit
            dst[x, y] = hit

    return out.crop(out.getbbox())


def load_font(size: int):
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
        try:
            return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default()


def icon_block() -> Image.Image:
    ic = Image.new("RGBA", ICON, (0, 0, 0, 0))
    ImageDraw.Draw(ic).rounded_rectangle([0, 0, ICON[0] - 1, ICON[1] - 1], radius=4,
                                         fill="#9aa9c4", outline="#5d6a80")
    return ic


def detail_sheet(cream: Image.Image, path: Path) -> None:
    f_t, f_s = load_font(22), load_font(13)
    h = 520
    w = round(cream.width * h / cream.height)
    W, H = max(w + 60, 420), h + 100
    sheet = Image.new("RGB", (W, H), "#fbf9f4")
    d = ImageDraw.Draw(sheet)
    d.text((24, 18), "Game Boy 奶油版 · 细节放大（保留原抖动）", fill="#2b2620", font=f_t)
    big = cream.resize((w, h), Image.NEAREST)
    sheet.paste(big, ((W - w) // 2, 62), big)
    d.text((24, H - 22), f"原生 {cream.width}×{cream.height}px · 4 色 · NEAREST 放大", fill="#a89e8c", font=f_s)
    sheet.save(path)


def size_sheet(cream: Image.Image, path: Path) -> None:
    """Same robot at the three plausible on-screen sizes, feet on the icon."""
    f_t, f_s, f_l = load_font(22), load_font(12), load_font(15)
    heights = [66, 88, 110]
    labels = ["66px 高 (scale 3)", "88px 高 (scale 4)", "110px 高 (scale 5)"]
    W, H = 720, 470
    sheet = Image.new("RGB", (W, H), "#d9d5cc")
    d = ImageDraw.Draw(sheet)
    d.text((24, 20), "Game Boy 奶油版 · 真机尺寸", fill="#2b2620", font=f_t)
    d.text((24, 48), "三种体型对比，脚踩 76×52 桌面图标", fill="#5c564c", font=f_s)

    for i, (bh, lab) in enumerate(zip(heights, labels)):
        cx = 130 + i * 220
        rw = max(1, round(cream.width * bh / cream.height))
        real = cream.resize((rw, bh), Image.NEAREST)
        top = 330 - bh
        sheet.paste(real, (cx - rw // 2, top), real)
        ic = icon_block()
        sheet.paste(ic, (cx - ICON[0] // 2, 330), ic)
        d.text((cx - 80, 400), lab, fill="#2b2620", font=f_l)
        d.text((cx - 80, 422), f"{rw}×{bh}px", fill="#6b645a", font=f_s)

    sheet.save(path)


def compare_sheet(green: Image.Image, cream: Image.Image, path: Path) -> None:
    f_t, f_l = load_font(22), load_font(15)
    W, H = 660, 560
    sheet = Image.new("RGB", (W, H), "#fbf9f4")
    d = ImageDraw.Draw(sheet)
    d.text((24, 18), "绿版 vs 奶油版 · 同尺寸对照", fill="#2b2620", font=f_t)

    for i, (img, lab) in enumerate(((green, "原版 · Game Boy 绿"), (cream, "新版 · 香草奶油"))):
        cx = 40 + i * 320
        dh = 200
        dw = round(img.width * dh / img.height)
        det = img.resize((dw, dh), Image.NEAREST)
        sheet.paste(det, (cx + (280 - dw) // 2, 60), det)

        bh = 66
        rw = round(img.width * bh / img.height)
        real = img.resize((rw, bh), Image.NEAREST)
        sheet.paste(real, (cx + (280 - rw) // 2, 340 - bh), real)
        ic = icon_block()
        sheet.paste(ic, (cx + (280 - ICON[0]) // 2, 340), ic)

        d.text((cx, 412), lab, fill="#2b2620", font=f_l)
        d.text((cx, 436), f"{img.width}×{img.height}px · 4 色", fill="#a89e8c", font=f_l)

    d.text((24, 500), "下排是 96px 真机尺寸 —— 看抖动缩到这么小之后还剩多少。", fill="#7a7264", font=load_font(12))
    sheet.save(path)


def main() -> None:
    SPRITE_DIR.mkdir(parents=True, exist_ok=True)
    REVIEW.mkdir(parents=True, exist_ok=True)

    src = Image.open(SRC)
    print(f"源图 {src.size}")

    cream = recolor(src, GB_SHADES, CREAM)
    green = recolor(src, GB_SHADES, GB_SHADES)
    print(f"奶油版 bbox {cream.size}   绿版 bbox {green.size}")

    # ---- verification -------------------------------------------------
    def opaque_colors(im: Image.Image) -> set[tuple[int, int, int]]:
        raw = im.tobytes()
        return {tuple(raw[i:i + 3]) for i in range(0, len(raw), 4) if raw[i + 3] == 255}

    assert cream.mode == "RGBA"
    assert set(cream.tobytes()[3::4]) <= {0, 255}, "alpha 不是二值"
    assert opaque_colors(cream) == set(CREAM), f"奶油版颜色没收敛: {sorted(opaque_colors(cream))}"
    assert opaque_colors(green) == set(GB_SHADES), f"绿版颜色异常: {sorted(opaque_colors(green))}"

    raw = cream.tobytes()
    leftover = sum(
        1 for i in range(0, len(raw), 4)
        if raw[i + 3] == 255 and raw[i] > 180 and raw[i + 2] > 180 and raw[i + 1] < 110
    )
    assert leftover == 0, f"洋红残留 {leftover} 像素"
    print(f"校验通过 · 奶油版 4 色 / 绿版 4 色 / 洋红残留 0")

    cream.save(SPRITE_DIR / "gameboy_cream_1024.png")
    detail_sheet(cream, REVIEW / "14_GameBoy奶油_放大预览.png")
    size_sheet(cream, REVIEW / "15_GameBoy奶油_真机尺寸.png")
    compare_sheet(green, cream, REVIEW / "16_GameBoy_绿vs奶油.png")

    print(f"原生尺寸 {cream.width}×{cream.height}px")
    print(f"写入 {SPRITE_DIR} 与 {REVIEW}")


if __name__ == "__main__":
    main()
