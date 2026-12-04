"""中心盘两行排版预览：上行文件名、下行格式，不改源码。

Run: .venv\\Scripts\\python.exe tools\\preview_ring_center_twoline.py
Out: docs\\ring_center_twoline.png
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

os.environ.pop("QT_QPA_PLATFORM", None)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import petbot.convert.ring as R  # noqa: E402
from petbot.convert import categories  # noqa: E402
from petbot.convert.ring import RingMenu, render_pixel_text  # noqa: E402


class TwoLineRing(RingMenu):
    """中心盘两行：上行去后缀的文件名，下行大写格式。"""

    top_grid = 10
    top_scale = 2
    bot_grid = 10
    bot_scale = 2
    gap = 8

    def _paint_texts(self, p: QPainter, c, span: float) -> None:
        fam10 = R.PIXEL_FAMILY_10 or R.PIXEL_FAMILY
        fam12 = R.PIXEL_FAMILY
        name = self._title
        stem = Path(name).stem if Path(name).suffix else name
        ext = Path(name).suffix.lstrip(".").upper()
        # 格式行也带上（PDF 工具那一屏 ext 仍是 PDF）
        if not ext:
            ext = ""

        top_fam = fam12 if self.top_grid == 12 else fam10
        f = QFont(top_fam)
        f.setPixelSize(self.top_grid)
        fm = QFontMetrics(f)
        avail_screen = (R.R_IN - 5) * 2 - 20
        elided = fm.elidedText(stem, Qt.ElideMiddle, int(avail_screen // self.top_scale))
        img_top = render_pixel_text(elided, top_fam, self.top_grid, R.INK, 1.0)
        img_bot = render_pixel_text(ext, fam10, self.bot_grid, R.INK, 1.0) if ext else None

        h1 = img_top.height() * self.top_scale
        h2 = img_bot.height() * self.bot_scale if img_bot else 0
        gap = self.gap if img_bot else 0
        total = h1 + gap + h2
        y = c.y() - total / 2
        self._draw_scaled_image(p, img_top, c.x(), y + h1 / 2, self.top_scale)
        if img_bot:
            self._draw_scaled_image(p, img_bot, c.x(), y + h1 + gap + h2 / 2, self.bot_scale)

        # 环上标签：与正式实现同一套参数
        band_mid = (R.R_IN + 4 + R.R_OUT - 12) / 2
        for i, target in enumerate(self._targets):
            grow = self._grow[i] if i < len(self._grow) else 0.0
            mid = math.radians(-90.0 + (i + 0.5) * span)
            rm = band_mid + grow
            lx = c.x() + rm * math.cos(mid)
            ly = c.y() + rm * math.sin(mid)
            text = categories.label_of(target)
            spacing = 3.0 if len(text) <= 3 else 2.0
            img = render_pixel_text(text, fam10, 10, R.LABEL, spacing, bold=True)
            self._draw_scaled_image(p, img, lx, ly, 3 if i == self._hover else 2)


VARIANTS = [
    (dict(top_grid=12, top_scale=2, bot_grid=10, bot_scale=2, gap=8),
     "甲：名 24px + 格式 20px"),
    (dict(top_grid=10, top_scale=2, bot_grid=10, bot_scale=2, gap=8),
     "乙：名 20px + 格式 20px"),
    (dict(top_grid=10, top_scale=2, bot_grid=10, bot_scale=1, gap=6),
     "丙：名 20px + 格式 10px"),
]


def main() -> int:
    app = QApplication.instance() or QApplication([])
    R._load_pixel_fonts()

    panels = []
    for kw, note in VARIANTS:
        cls = type("V", (TwoLineRing,), kw)
        ring = cls()
        ring.setAttribute(Qt.WA_DontShowOnScreen, True)
        ring.open_at(400, 400, "瑶海区墙绘.docx", ["pdf", "md", "txt", "html"], "#185fa5")
        ring._scale = 1.0
        ring.update()
        img = ring.grab().toImage()
        ring.close()
        cx, cy = img.width() // 2, img.height() // 2
        half = R.R_IN + 4
        crop = img.copy(QRect(cx - half, cy - half, half * 2, half * 2))
        panels.append((img, crop.scaled(half * 2 * 3, half * 2 * 3,
                                        Qt.IgnoreAspectRatio, Qt.FastTransformation), note))

    cell = 460
    pad_out = 18
    label_h = 30
    ring_h = panels[0][0].height()
    crop_h = panels[0][1].height()
    W = pad_out * 2 + cell * len(panels)
    H = pad_out * 2 + ring_h + crop_h + label_h * 2
    out = QImage(W, H, QImage.Format_ARGB32)
    out.fill(QColor("#e9f1f8"))
    p = QPainter(out)
    p.setRenderHint(QPainter.SmoothPixmapTransform, False)

    for i, (img, crop, note) in enumerate(panels):
        x0 = pad_out + i * cell
        p.drawImage(x0 + (cell - img.width()) // 2, pad_out, img)
        p.setPen(QColor("#2c2c2a"))
        p.setFont(QFont("Microsoft YaHei", 9))
        p.drawText(QRect(x0, pad_out + ring_h, cell, label_h), Qt.AlignCenter, note)
        y1 = pad_out + ring_h + label_h
        p.setPen(QColor("#7a7a76"))
        p.drawText(QRect(x0, y1, cell, label_h), Qt.AlignCenter, "中心盘 3 倍放大")
        p.drawImage(x0 + (cell - crop.width()) // 2, y1 + label_h, crop)
    p.end()

    dest = ROOT / "docs" / "ring_center_twoline.png"
    out.save(str(dest))
    print("已生成:", dest, out.width(), "x", out.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
