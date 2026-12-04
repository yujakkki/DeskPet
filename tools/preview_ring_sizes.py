"""圆环放大尺寸对比预览（中心盘只留文件名），不改源码。

Run: .venv\\Scripts\\python.exe tools\\preview_ring_sizes.py
Out: docs\\ring_sizes_preview.png
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

os.environ.pop("QT_QPA_PLATFORM", None)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtCore import QPointF, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import petbot.convert.ring as R  # noqa: E402
from petbot.convert import categories  # noqa: E402
from petbot.convert.ring import RingMenu, render_pixel_text  # noqa: E402


class TitleOnlyRing(RingMenu):
    """中心盘只显示文件名；标签半径按 R_IN/R_OUT 比例重算。"""

    def _paint_texts(self, p: QPainter, c: QPointF, span: float) -> None:
        inner_w = (R.R_IN - 16) * 2
        if R.PIXEL_FAMILY:
            f12 = QFont(R.PIXEL_FAMILY)
            f12.setPixelSize(12)
            fm = QFontMetrics(f12)
            elided = fm.elidedText(self._title, Qt.ElideMiddle, int(inner_w // 2))
            img = render_pixel_text(elided, R.PIXEL_FAMILY, 12, R.INK, 1.0)
            self._draw_scaled_image(p, img, c.x(), c.y() - 22 + img.height(), 2)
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
                img = render_pixel_text(text, fam, 10, R.LABEL, spacing)
                self._draw_scaled_image(p, img, lx, ly, 2)
            return
        p.setFont(self._title_font)
        p.setPen(R.INK)
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(c.x() - inner_w / 2, c.y() - 10, inner_w, 20), Qt.AlignCenter,
                   fm.elidedText(self._title, Qt.ElideMiddle, int(inner_w)))
        p.setFont(self._font)
        band_mid = (R.R_IN + R.OUT) / 2
        for i, target in enumerate(self._targets):
            grow = self._grow[i] if i < len(self._grow) else 0.0
            mid = math.radians(-90.0 + (i + 0.5) * span)
            rm = band_mid + grow
            lx = c.x() + rm * math.cos(mid)
            ly = c.y() + rm * math.sin(mid)
            p.setPen(R.LABEL)
            p.drawText(QRectF(lx - 46, ly - 11, 92, 22), Qt.AlignCenter,
                       categories.label_of(target))


SIZES = [(130, 74, "现状 130"), (140, 80, "140"), (150, 85, "150"), (160, 91, "160")]


def main() -> int:
    app = QApplication.instance() or QApplication([])
    R._load_pixel_fonts()

    cell = 360
    pad = 20
    label_h = 34
    W = pad * 2 + cell * len(SIZES)
    H = pad * 2 + cell + label_h
    out = QImage(W, H, QImage.Format_ARGB32)
    out.fill(QColor("#e9f1f8"))
    p = QPainter(out)

    for i, (rout, rin, note) in enumerate(SIZES):
        R.R_OUT, R.R_IN = rout, rin
        ring = TitleOnlyRing()
        ring.setAttribute(Qt.WA_DontShowOnScreen, True)
        ring.open_at(400, 400, "瑶海区墙绘.docx", ["pdf", "md", "txt", "html"], "#185fa5",
                     note="源格式 DOCX 已排除")
        ring._scale = 1.0
        ring.update()
        img = ring.grab().toImage()
        x = pad + i * cell + (cell - ring.width()) // 2
        y = pad + (cell - ring.height()) // 2
        p.drawImage(x, y, img)
        p.setPen(QColor("#2c2c2a"))
        p.setFont(QFont("Microsoft YaHei", 9))
        p.drawText(QRect(pad + i * cell, pad + cell, cell, 24), Qt.AlignCenter,
                   f"R_OUT={rout}（{note}）· 字体不变")
        ring.close()
    p.end()

    dest = ROOT / "docs" / "ring_sizes_preview.png"
    out.save(str(dest))
    print("已生成:", dest, out.width(), "x", out.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
