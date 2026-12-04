"""小环 + 可读文字的四个方案对比，不改源码。

Run: .venv\\Scripts\\python.exe tools\\preview_ring_readable.py
Out: docs\\ring_readable_preview.png
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

os.environ.pop("QT_QPA_PLATFORM", None)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import petbot.convert.ring as R  # noqa: E402
from petbot.convert import categories  # noqa: E402
from petbot.convert.ring import RingMenu, render_pixel_text  # noqa: E402


def render_pixel_text_bold(text: str, family: str, grid: int, color: QColor,
                           spacing: float = 0.0) -> QImage:
    """网格级加粗：同文字横移 1 原生像素双画再合并，不糊。"""
    f = QFont(family)
    f.setPixelSize(grid)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    fm = QFontMetrics(f)
    w = max(1, fm.horizontalAdvance(text)) + grid // 2 + 1
    h = fm.height() + grid // 2
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(0)
    pp = QPainter(img)
    pp.setFont(f)
    pp.setPen(color)
    pp.drawText(grid // 4, grid // 4 + fm.ascent(), text)
    pp.drawText(grid // 4 + 1, grid // 4 + fm.ascent(), text)
    pp.end()
    solid = color.rgba() & 0x00FFFFFF
    for y in range(h):
        for x in range(w):
            if (img.pixel(x, y) >> 24) & 255 > 100:
                img.setPixel(x, y, solid | 0xFF000000)
    return img


class FlexRing(RingMenu):
    """可配置：悬停标签放大倍数 / 是否网格级加粗。"""

    hover_scale = 2
    bold = False

    def _paint_texts(self, p: QPainter, c: QPointF, span: float) -> None:
        inner_w = (R.R_IN - 16) * 2
        if R.PIXEL_FAMILY:
            f12 = QFont(R.PIXEL_FAMILY)
            f12.setPixelSize(12)
            fm = QFontMetrics(f12)
            elided = fm.elidedText(self._title, Qt.ElideMiddle, int(inner_w // 2))
            img = render_pixel_text(elided, R.PIXEL_FAMILY, 12, R.INK, 1.0)
            self._draw_scaled_image(p, img, c.x(), c.y(), 2)
            fam = R.PIXEL_FAMILY_10 or R.PIXEL_FAMILY
            band_mid = (R.R_IN + 4 + R.R_OUT - 12) / 2
            for i, target in enumerate(self._targets):
                grow = self._grow[i] if i < len(self._grow) else 0.0
                mid = math.radians(-90.0 + (i + 0.5) * span)
                rm = band_mid + grow
                lx = c.x() + rm * math.cos(mid)
                ly = c.y() + rm * math.sin(mid)
                text = categories.label_of(target)
                spacing = 3.0 if len(text) <= 3 else 2.0
                if self.bold:
                    img = render_pixel_text_bold(text, fam, 10, R.LABEL, spacing)
                else:
                    img = render_pixel_text(text, fam, 10, R.LABEL, spacing)
                scale = self.hover_scale if i == self._hover else 2
                self._draw_scaled_image(p, img, lx, ly, scale)
            return
        p.setFont(self._title_font)
        p.setPen(R.INK)
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(c.x() - inner_w / 2, c.y() - 10, inner_w, 20), Qt.AlignCenter,
                   fm.elidedText(self._title, Qt.ElideMiddle, int(inner_w)))
        p.setFont(self._font)
        band_mid = (R.R_IN + R_OUT) / 2
        for i, target in enumerate(self._targets):
            grow = self._grow[i] if i < len(self._grow) else 0.0
            mid = math.radians(-90.0 + (i + 0.5) * span)
            rm = band_mid + grow
            lx = c.x() + rm * math.cos(mid)
            ly = c.y() + rm * math.sin(mid)
            p.setPen(R.LABEL)
            p.drawText(QRectF(lx - 46, ly - 11, 92, 22), Qt.AlignCenter,
                       categories.label_of(target))


PANELS = [
    (130, 74, 3, False, "A · 环130 + 悬停标签放大到30px"),
    (130, 74, 2, True, "B · 环130 + 标签20px网格加粗"),
    (140, 80, 2, False, "C · 环140 + 字不变（之前预览的140档）"),
    (160, 91, 2, False, "D · 现状160（对照）"),
]


def main() -> int:
    app = QApplication.instance() or QApplication([])
    R._load_pixel_fonts()

    cell = 400
    pad = 20
    label_h = 40
    W = pad * 2 + cell * len(PANELS)
    H = pad * 2 + cell + label_h
    out = QImage(W, H, QImage.Format_ARGB32)
    out.fill(QColor("#e9f1f8"))
    p = QPainter(out)

    for i, (rout, rin, hscale, bold, note) in enumerate(PANELS):
        R.R_OUT, R.R_IN = rout, rin
        ring = FlexRing()
        ring.hover_scale = hscale
        ring.bold = bold
        ring.setAttribute(Qt.WA_DontShowOnScreen, True)
        ring.open_at(400, 400, "瑶海区墙绘.docx", ["pdf", "md", "txt", "html"], "#185fa5")
        ring._scale = 1.0
        if hscale > 2:
            ring._hover = 0   # A 方案演示悬停：PDF 标签放大到 30px
            ring._grow = [7.0, 0.0, 0.0, 0.0]
        ring.update()
        img = ring.grab().toImage()
        x = pad + i * cell + (cell - img.width()) // 2
        y = pad + (cell - img.height()) // 2
        p.drawImage(x, y, img)
        p.setPen(QColor("#2c2c2a"))
        p.setFont(QFont("Microsoft YaHei", 9))
        p.drawText(QRect(pad + i * cell, pad + cell, cell, 30), Qt.AlignCenter, note)
        ring.close()
    p.end()

    dest = ROOT / "docs" / "ring_readable_preview.png"
    out.save(str(dest))
    print("已生成:", dest, out.width(), "x", out.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
