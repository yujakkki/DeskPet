"""像素沙台 sprite：给每个落点画一块手绘感的地基。

    .venv\\Scripts\\python.exe tools\\probe_sandpad.py [--compare]

跟 field.py 的场函数是两条路：
  场函数  按图标数量实时生成形状，永远只能是一块「纯色 + 模糊边」
  sprite  手画的固定像素图，有浪花、沙粒、贝壳，但没有形状变化

输出 preview/sandpad.png：几款沙台 + 叠到真实桌面上的效果。
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from desktop_shot import capture  # noqa: E402
from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness  # noqa: E402

# 桌宠自己的色系
DARK = (59, 53, 39)
WETSAND = (156, 123, 78)
SAND = (212, 184, 126)
LIGHT = (237, 224, 196)
FOAM = (247, 242, 223)
SEA1 = (197, 230, 221)
SEA2 = (127, 192, 189)


def sand_pad(w: int = 52, h: int = 28, seed: int = 7, foam: bool = True) -> Image.Image:
    """在低分辨率上画，再整数倍放大 —— 像素块是「画」出来的，不是缩出来的。"""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = w / 2, h / 2

    # 三层同心椭圆：外圈湿沙、中圈干沙、内圈被踩亮的沙
    d.ellipse([1, h * 0.18, w - 2, h - 1], fill=WETSAND + (255,))
    d.ellipse([4, h * 0.24, w - 5, h - 3], fill=SAND + (255,))
    d.ellipse([10, h * 0.34, w - 11, h - 9], fill=LIGHT + (255,))

    rng = random.Random(seed)
    # 沙粒：只在椭圆内部撒，密度往外递减
    for _ in range(int(w * h * 0.55)):
        x = rng.randrange(3, w - 3)
        y = rng.randrange(int(h * 0.2), h - 3)
        e = ((x - cx) / (w / 2 - 3)) ** 2 + ((y - cy) / (h / 2 - 2)) ** 2
        if e > 1:
            continue
        if rng.random() > 1.15 - e * 0.6:
            continue
        d.point((x, y), fill=(WETSAND if rng.random() < 0.35 else LIGHT))

    if foam:
        # 贴近水边的一圈碎白：沿椭圆下半弧随机落点，像刚退去的浪
        for i in range(46):
            a = 0.12 + 0.76 * i / 45
            x = cx + (w / 2 - 2) * (1 - 2 * abs(a - 0.5) * 0.35) * (1 if i % 2 else -1)
            y = h * 0.18 + (h - h * 0.18) * a
            if rng.random() < 0.55:
                continue
            px, py = int(cx + (x - cx)), int(y)
            d.point((px, py), fill=FOAM)
            if rng.random() < 0.4:
                d.point((px + 1, py + 1), fill=FOAM)
    return img


def label(img: Image.Image, text: str) -> Image.Image:
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 12)
    except OSError:
        font = ImageFont.load_default()
    d.text((4, 2), text, fill=(60, 60, 60), font=font)
    return img


def main() -> int:
    variants = [
        (sand_pad(52, 28, 7, True), "沙台 104x56"),
        (sand_pad(40, 22, 3, True), "沙台 80x44"),
        (sand_pad(52, 28, 11, False), "无浪花"),
    ]

    # 上排：三款沙台，2 倍放大
    tiles = []
    for pad, name in variants:
        big = pad.resize((pad.width * 2, pad.height * 2), Image.NEAREST)
        cell = Image.new("RGB", (big.width + 16, big.height + 34), (236, 234, 228))
        cell.paste(big, (8, 22), big)
        tiles.append(label(cell, name))

    if "--compare" not in sys.argv:
        sheet = Image.new("RGB", (sum(t.width + 8 for t in tiles), max(t.height for t in tiles) + 8), (236, 234, 228))
        x = 4
        for t in tiles:
            sheet.paste(t, (x, 4))
            x += t.width + 8
        out = ROOT / "preview" / "sandpad.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out)
        print(f"saved {out}")
        return 0

    # 叠到真实桌面
    set_dpi_awareness()
    import ctypes

    user32 = ctypes.windll.user32
    progman = user32.FindWindowW("Progman", None)
    base = capture(progman)
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    base = base.crop((0, 0, min(sw, base.width), min(sh, base.height))).convert("RGBA")
    with DesktopIcons() as desk:
        items = desk.items()

    pad = sand_pad(52, 28, 7, True).resize((104, 56), Image.NEAREST)
    shot = base.copy()
    for it in items:
        cx = (it.left + it.right) // 2
        py = it.bottom - 14
        shot.alpha_composite(pad, (cx - pad.width // 2, py))
    # 图标补在最上层
    d = ImageDraw.Draw(shot)
    try:
        fs = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 12)
    except OSError:
        fs = ImageFont.load_default()
    for it in items:
        cx = (it.left + it.right) // 2
        gy = it.top + 2
        # 真机图标是透明底、只占 48x48，白卡片会把沙台全盖住、误判效果
        d.rounded_rectangle([cx - 18, gy, cx + 18, gy + 36], radius=4,
                            fill=(216, 224, 234), outline=(122, 136, 154))
        d.rectangle([cx - 9, gy + 11, cx + 9, gy + 13], fill=(152, 168, 188))
        d.rectangle([cx - 9, gy + 20, cx + 9, gy + 22], fill=(152, 168, 188))
        nm = it.name if len(it.name) <= 8 else it.name[:7] + "…"
        bb = d.textbbox((0, 0), nm, font=fs)
        tx = cx - (bb[2] - bb[0]) / 2
        ty = it.top + 40
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            d.text((tx + ox, ty + oy), nm, font=fs, fill=(22, 22, 22))
        d.text((tx, ty), nm, font=fs, fill=(255, 255, 255))

    thumb = shot.convert("RGB").resize((sw // 3, sh // 3), Image.LANCZOS)
    cx0 = max(0, min(sw - 640, items[0].left - 200))
    cy0 = max(0, min(sh - 400, items[0].top - 120))
    piece = shot.convert("RGB").crop((cx0, cy0, cx0 + 640, cy0 + 400))

    sheet = Image.new("RGB", (max(thumb.width, 640) + 16, thumb.height + 400 + 40), (236, 234, 228))
    sheet.paste(label(thumb, "整屏"), (8, 8))
    sheet.paste(label(piece, "1:1 局部"), (8, thumb.height + 24))
    out = ROOT / "preview" / "sandpad.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(f"saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
