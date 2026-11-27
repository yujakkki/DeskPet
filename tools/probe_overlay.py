"""把海滩覆盖层叠到真实桌面上看效果。

    .venv\\Scripts\\python.exe tools\\probe_overlay.py

离屏截 Progman（被窗口挡住也能截），再按真实图标位置算场、叠上去。
输出 preview/field_overlay.png：上排三种透明度模式的整屏，下排 1:1 局部。
"""
from __future__ import annotations

import ctypes
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from desktop_shot import capture  # noqa: E402
from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.win32defs import set_dpi_awareness  # noqa: E402
from petbot.overlay.field import (  # noqa: E402
    FieldConfig, build_field, render_overlay,
)

# (mode, style, cfg 覆盖, 标题)
MODES = [
    ("full", "art_full", {}, "现状·图标散落"),
    ("full", "art_full", {}, "模拟·图标整理到沙区"),
    ("full", "art", {}, "对照·裁纹理平铺（重复）"),
]
THUMB_W = 420
CROP = (640, 400)


def label(img: Image.Image, text: str, h: int = 22) -> Image.Image:
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, img.width, h], fill=(255, 255, 255))
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13)
    except OSError:
        font = ImageFont.load_default()
    d.text((8, 4), text, fill=(40, 40, 40), font=font)
    return img


def stub_icons(shot: Image.Image, items, font_small) -> None:
    """在覆盖层之上补画图标占位。

    PrintWindow(Progman) 只渲染壁纸层，截不到 SysListView32 的图标和文字，
    所以底图是干净的壁纸。真机上图标压在覆盖层之上，这里必须补上才看得出
    「挖洞的位置对不对、沙会不会挡住图标」。
    占位块按 icon 的完整外框铺满，避免露出半截壁纸造成误判。
    """
    d = ImageDraw.Draw(shot)
    for it in items:
        cx = (it.left + it.right) // 2
        d.rounded_rectangle(
            [it.left + 1, it.top + 1, it.right - 1, it.bottom - 1],
            radius=6, fill=(250, 251, 253), outline=(208, 214, 223), width=1,
        )
        gy = it.top + 5
        d.rounded_rectangle([cx - 15, gy, cx + 15, gy + 26], radius=4, fill=(146, 168, 196))
        d.rectangle([cx - 6, gy + 9, cx + 6, gy + 11], fill=(232, 238, 246))
        d.rectangle([cx - 6, gy + 15, cx + 6, gy + 17], fill=(232, 238, 246))
        label = it.name if len(it.name) <= 8 else it.name[:7] + "\u2026"
        bb = d.textbbox((0, 0), label, font=font_small)
        tw = bb[2] - bb[0]
        d.text((cx - tw / 2, it.top + 34), label, font=font_small, fill=(52, 58, 68))


ART_PATH = ROOT / "assets" / "overlay" / "beach-source.png"
ART = None


def main() -> int:
    global ART
    if ART_PATH.exists():
        ART = Image.open(ART_PATH).convert("RGB")
    set_dpi_awareness()
    user32 = ctypes.windll.user32

    progman = user32.FindWindowW("Progman", None)
    if not progman:
        print("找不到 Progman")
        return 1
    base = capture(progman)
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    if base.size != (sw, sh):
        print(f"截图 {base.size} 不是主屏 {sw}x{sh}，裁左上角")
        base = base.crop((0, 0, min(sw, base.width), min(sh, base.height)))
    sw, sh = base.size
    print(f"桌面 {sw}x{sh}")

    with DesktopIcons() as desk:
        items = desk.items()
    rects = [(i.left, i.top, i.right, i.bottom) for i in items]
    print(f"图标 {len(rects)} 个")

    fld = build_field(rects, (sw, sh), FieldConfig())
    print(f"场 {fld.ms:.1f} ms  网格 {fld.gw}x{fld.gh}")

    # 局部放大区域：取所有图标的中位位置，保证一定截到图标
    if rects:
        cx = int(statistics.median((l + r) / 2 for l, _t, r, _b in rects))
        cy = int(statistics.median((t + b) / 2 for _l, t, _r, b in rects))
    else:
        cx, cy = sw // 2, sh // 2
    cx0 = max(0, min(sw - CROP[0], cx - CROP[0] // 2))
    cy0 = max(0, min(sh - CROP[1], cy - CROP[1] // 2))

    try:
        f_small = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 12)
    except OSError:
        f_small = ImageFont.load_default()

    thumbs, crops = [], []
    # 「整理后」用的 3x3 排布：居中在画的沙区上
    cx0, cy0 = sw // 2, int(sh * 0.46)
    arranged = []
    for slot in range(9):
        col, row = slot % 3, slot // 3
        x = cx0 + (col - 1) * 116
        y = cy0 + (row - 1) * 118
        arranged.append((x - 38, y - 26, x + 38, y + 26))

    for mode, style, over, cn in MODES:
        f2 = build_field(rects, (sw, sh), FieldConfig(**over)) if over else fld
        layer = render_overlay(f2, rects, mode, style=style, art=ART)
        shot = base.convert("RGBA")
        shot.alpha_composite(layer)
        if "整理" in cn:
            fake = [
                type("I", (), {"left": r[0], "top": r[1], "right": r[2],
                               "bottom": r[3], "name": n})()
                for r, n in zip(arranged, ["Word", "PDF", "PPT", "Excel", "文本",
                                           "图片", "压缩包", "安装包", "音视频"])
            ]
            stub_icons(shot, fake, f_small)
        else:
            stub_icons(shot, items, f_small)

        th = shot.convert("RGB").resize(
            (THUMB_W, int(THUMB_W * sh / sw)), Image.LANCZOS
        )
        thumbs.append(label(th, f"{mode} · {cn}"))

        piece = shot.convert("RGB").crop((cx0, cy0, cx0 + CROP[0], cy0 + CROP[1]))
        crops.append(label(piece, f"{mode} · 1:1 局部"))

    gap = 8
    top_h = max(t.height for t in thumbs)
    bot_h = max(c.height for c in crops)
    width = gap + len(thumbs) * (THUMB_W + gap)
    bottom_w = gap + len(crops[:-1]) * (CROP[0] + gap)
    width = max(width, bottom_w)

    sheet = Image.new("RGB", (width, 30 + top_h + gap + bot_h + gap), (238, 238, 234))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 15)
    except OSError:
        font = ImageFont.load_default()
    d.text((gap, 6), f"真实桌面 {sw}x{sh} · {len(rects)} 个图标 · 覆盖层三种透明度",
           fill=(30, 30, 30), font=font)

    y = 30
    x = gap
    for t in thumbs:
        sheet.paste(t, (x, y))
        x += THUMB_W + gap
    y += top_h + gap
    x = gap
    for c in crops:
        sheet.paste(c, (x, y))
        x += CROP[0] + gap

    out = ROOT / "preview" / "field_overlay.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(f"\n已输出 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
