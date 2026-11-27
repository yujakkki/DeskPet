"""验证图标场：造几组假图标，输出 PNG 对着看。

    .venv\\Scripts\\python.exe tools\\probe_field.py
    .venv\\Scripts\\python.exe tools\\probe_field.py --real

--real 会读当前真实桌面图标（只读，不动任何东西）。
输出 preview/field_probe.png：每格左边是距离热力图，右边是海滩配色。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from petbot.overlay.field import (  # noqa: E402
    FieldConfig, build_field, render_beach, render_distance,
)

PANEL = (640, 400)
ICON = (76, 52)


def icon(cx: int, cy: int, w: int = ICON[0], h: int = ICON[1]):
    return (cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2)


def case_single():
    return "单个图标", [icon(320, 200)]


def case_pair():
    return "两个挨得近（应融合成一片）", [icon(250, 200), icon(330, 200)]


def case_block():
    """真实场景：3x3 分类文件夹块，pitch 76x100。"""
    cx, cy = PANEL[0] // 2, PANEL[1] // 2
    rects = []
    for slot in range(9):
        col, row = slot % 3, slot // 3
        x = cx + int((col - 1) * 76)
        y = cy + int((row - 1) * 100)
        rects.append(icon(x, y))
    return "3x3 分类块（你的真实布局）", rects


def case_scatter():
    return "分散摆放", [icon(120, 110), icon(300, 90), icon(500, 150),
                        icon(160, 300), icon(430, 320), icon(560, 260)]


def case_edge():
    return "贴着屏幕边缘", [icon(30, 40), icon(610, 380), icon(320, 26)]


CASES = [case_single, case_pair, case_block, case_scatter, case_edge]


def real_rects():
    """读真实桌面图标矩形（只读）。"""
    from petbot.desktop.icons import DesktopIcons

    with DesktopIcons() as desk:
        items = desk.items()
    print(f"真实桌面图标：{len(items)} 个")
    return "当前真实桌面", [(i.left, i.top, i.right, i.bottom) for i in items]


def label(img: Image.Image, text: str) -> Image.Image:
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, img.width, 22], fill=(255, 255, 255))
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13)
    except OSError:
        font = ImageFont.load_default()
    d.text((8, 5), text, fill=(40, 40, 40), font=font)
    return img


def main() -> int:
    cfg = FieldConfig()
    use_real = "--real" in sys.argv

    cases = [real_rects()] if use_real else []
    cases += [fn() for fn in CASES]

    tiles = []
    for title, rects in cases:
        # 真实桌面按主屏尺寸缩放，其余用固定面板
        size = PANEL
        if title.startswith("当前真实桌面"):
            from petbot.desktop.win32defs import user32

            size = (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
            if not rects:
                print("桌面没有图标，跳过真实用例")
                continue

        scale = min(PANEL[0] / size[0], PANEL[1] / size[1], 1.0)
        fld = build_field(rects, size, cfg)

        d = render_distance(fld)
        b = render_beach(fld)
        if scale < 1.0:
            thumb = (int(size[0] * scale), int(size[1] * scale))
            d = d.resize(thumb, Image.LANCZOS)
            b = b.resize(thumb, Image.LANCZOS)
        pair = Image.new("RGB", (PANEL[0], PANEL[1]), (250, 250, 248))
        pair.paste(d, (0, 0))
        pair.paste(b, (PANEL[0] - b.width, PANEL[1] - b.height))
        tiles.append(label(pair, f"{title} · {len(rects)} 个 · {fld.ms:.0f} ms"))
        print(f"{title:28s} {len(rects):3d} 个  场 {fld.ms:6.1f} ms")

    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (PANEL[0] * cols + 8 * (cols + 1),
                              PANEL[1] * rows + 8 * (rows + 1)), (238, 238, 234))
    for n, tile in enumerate(tiles):
        x = 8 + (n % cols) * (PANEL[0] + 8)
        y = 8 + (n // cols) * (PANEL[1] + 8)
        sheet.paste(tile, (x, y))

    out = ROOT / "preview" / "field_probe.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(f"\n已输出 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
