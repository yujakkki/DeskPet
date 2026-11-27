"""Build the desk pet's animation frames from the cream Game Boy robot.

The AI render is not aligned to an integer pixel grid, so the first step is a
NEAREST resample to the exact on-screen size: a 64x88 body drawn 1:1. Every
frame below is derived from that one base image, which guarantees the robot
never changes shape between states - the single biggest failure mode when you
try to generate animation frames with an image model.

Canvas is 64x112: rows 0..87 are the robot, rows 88..111 are transparent space
below the feet. FOOT_ROW (88) is where the robot touches the desktop icon.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "sprite_src" / "gameboy_cream_1024.png"
OUT = ROOT / "assets" / "sprites"
REVIEW = ROOT / "assets" / "审核"

BODY_W, BODY_H = 64, 88
CANVAS_W, CANVAS_H = 64, 112
FOOT_ROW = 88

DARK = (0x2E, 0x24, 0x15)
SHADE = (0x8A, 0x6F, 0x42)
MID = (0xD9, 0xC0, 0x90)
LIGHT = (0xFB, 0xF2, 0xDC)
RED = (0xC0, 0x55, 0x3B)

EYES = [(17, 31, 24, 38), (39, 31, 46, 38)]


def load_base() -> Image.Image:
    src = Image.open(SRC).convert("RGBA")
    src = src.crop(src.getbbox())
    return src.resize((BODY_W, BODY_H), Image.NEAREST)


def to_canvas(body: Image.Image) -> Image.Image:
    out = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    out.paste(body, (0, 0))
    return out


def roll_treads(img: Image.Image, dy: int = 2) -> Image.Image:
    """Slide the horizontal tread bars down inside the track band.

    Only the inner rows move. Wrapping the whole band (ImageChops.offset) drags
    the wide outline row up onto row 64 and shows up as a stray bright streak.
    """
    top, bottom = 66, 85
    band = img.crop((0, top + dy, BODY_W, bottom))
    out = img.copy()
    out.paste(band, (0, top))
    return out


def add_arms(img: Image.Image) -> Image.Image:
    """Two short lifting arms, attached to the torso, not floating beside it."""
    out = img.convert("RGBA")
    d = ImageDraw.Draw(out)
    for left, right in ((8, 16), (47, 55)):
        d.rectangle([left, 55, right, 63], fill=DARK + (255,))
        d.rectangle([left + 2, 57, right - 2, 61], fill=SHADE + (255,))
        # a lighter knuckle so the arm reads as a hand, not a dark notch
        d.rectangle([left + 4, 57, right - 4, 58], fill=MID + (255,))
    return out


def blink(img: Image.Image) -> Image.Image:
    """Closed eyes for the idle loop: wipe the light pupils, draw a lid line.

    The face colour is sampled next to each eye instead of hardcoded, so this
    keeps working if the palette is ever changed.
    """
    out = img.convert("RGBA")
    px = out.load()
    for x0, y0, x1, y1 in EYES:
        face = px[x0 - 1, y0]
        face = face if face[3] == 255 else MID + (255,)
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if px[x, y][3] == 255 and px[x, y][:3] == LIGHT:
                    px[x, y] = face
        for x in range(x0, x1 + 1):
            px[x, y1 - 2] = DARK + (255,)
            px[x, y1 - 1] = DARK + (255,)
    return out


def red_eyes(img: Image.Image) -> Image.Image:
    out = img.copy()
    px = out.load()
    for x0, y0, x1, y1 in EYES:
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if px[x, y][3] == 255 and px[x, y][:3] == LIGHT:
                    px[x, y] = RED + (255,)
    return out


def peek(img: Image.Image, dy: int = 8) -> Image.Image:
    """Duck down: whole body sinks into the foot space, feet no longer visible."""
    out = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    out.paste(img.crop((0, 0, BODY_W, BODY_H)), (0, dy))
    return out


def load_font(size: int):
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf"):
        try:
            return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default()


def contact_sheet(frames: dict[str, Image.Image], path: Path) -> None:
    f = load_font(13)
    items = list(frames.items())
    cols = 5
    cw, ch = 160, 260
    W, H = 24 + cols * cw, 80 + ((len(items) + cols - 1) // cols) * ch
    sheet = Image.new("RGB", (W, H), "#fbf9f4")
    d = ImageDraw.Draw(sheet)
    d.text((24, 20), f"奶油机器人 · 动画帧总览（{len(frames)} 帧，共用同一底图）", fill="#2b2620", font=load_font(20))

    for i, (name, img) in enumerate(items):
        col, row = i % cols, i // cols
        x0, y0 = 24 + col * cw, 80 + row * ch
        d.rounded_rectangle([x0, y0, x0 + 148, y0 + 236], radius=8,
                            fill="#ffffff", outline="#e6e1d8", width=2)
        big = img.resize((128, 224), Image.NEAREST)
        sheet.paste(big, (x0 + 10, y0 + 6), big)
        d.text((x0 + 12, y0 + 214), name, fill="#2b2620", font=f)

    sheet.save(path)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    REVIEW.mkdir(parents=True, exist_ok=True)

    base = load_base()
    c = to_canvas(base)
    walk = roll_treads(base, 2)
    pick = add_arms(base)
    pick_walk = roll_treads(pick, 2)

    frames = {
        "idle_0": c,
        "idle_1": to_canvas(blink(base)),
        "idle_2": to_canvas(roll_treads(base, 1)),
        "walk_0": c,
        "walk_1": to_canvas(walk),
        "pick_0": to_canvas(pick),
        "put_0": to_canvas(pick),
        "carry_0": to_canvas(pick),
        "carry_1": to_canvas(pick_walk),
        "bump_0": to_canvas(red_eyes(base)),
        "peek_0": peek(c),
    }

    for name, img in frames.items():
        assert img.size == (CANVAS_W, CANVAS_H), (name, img.size)
        for y in range(FOOT_ROW + 8, CANVAS_H):
            for x in range(CANVAS_W):
                assert img.getpixel((x, y))[3] == 0, f"{name}: 脚下有像素 {x},{y}"
        img.save(OUT / f"{name}.png")

    # tray icon: body only, no foot space; Qt scales this down to the tray
    base.save(OUT / "tray.png")

    contact_sheet(frames, REVIEW / "17_奶油机器人_动画帧总览.png")

    # report per-frame colours, useful for spotting accidental new colours
    for name, img in frames.items():
        raw = img.tobytes()
        cols = {tuple(raw[i:i + 3]) for i in range(0, len(raw), 4) if raw[i + 3] == 255}
        print(f"{name:<10} {len(cols)} 色")

    print(f"\n写入 {OUT}  ({len(frames)} 帧 + tray.png)")


if __name__ == "__main__":
    main()
