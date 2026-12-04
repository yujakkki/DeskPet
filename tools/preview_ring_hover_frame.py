"""悬停时像素外框是否跟着扇区外扩 —— 改码前预览。

Run: .venv\\Scripts\\python.exe tools/preview_ring_hover_frame.py
Out: docs/ring_hover_frame.png

左：现状（整圈木框画死，扇区悬停顶穿框，外缘没有描边）
右：修复（每块扇区的木框那一截跟着外扩，并补深色描边闭合）
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

os.environ.pop("QT_QPA_PLATFORM", None)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import petbot.convert.ring as R  # noqa: E402
from petbot.convert.ring import RingMenu  # noqa: E402


def arc_hits(a0: float, a1: float, lo: float, hi: float) -> list[tuple[float, float]]:
    """[a0,a1] 与 [lo,hi] 按 360 环绕求交，返回若干段。"""
    out = []
    for k in (-1, 0, 1):
        s = max(a0, lo + 360 * k)
        e = min(a1, hi + 360 * k)
        if e - s > 0.5:
            out.append((s, e))
    return out


class FixedFrameRing(RingMenu):
    """外框跟扇区一起动的画法（待确认后并入 ring.py）。"""

    def _paint_stardew_shapes(self, sp: QPainter, c: QPointF, span: float) -> None:
        gmax = max(self._grow) if self._grow else 0.0
        self._pixel_shadow(sp, c, R.R_OUT + 2 + gmax)
        # 静息木盘：撑住扇区之间的缝
        sp.setPen(QPen(R.OUTLINE, R.PIX))
        sp.setBrush(R.WOOD)
        sp.drawEllipse(c, R.R_OUT, R.R_OUT)

        for i, _target in enumerate(self._targets):
            grow = self._grow[i] if i < len(self._grow) else 0.0
            col = QColor(self._colors[i])
            if i == self._hover:
                col = col.lighter(115)
            a0 = -90.0 + i * span + 1.6
            a1 = -90.0 + (i + 1) * span - 1.6
            r_in = R.R_IN + 4 + grow
            r_mid = R.R_OUT - 12 + grow
            r_out = R.R_OUT + grow
            # 木框那一截跟着外扩，并补深色描边把外缘闭合
            if grow > 0.1:
                sp.setPen(QPen(R.OUTLINE, R.PIX))
                sp.setBrush(R.WOOD)
                sp.drawPath(self._slice_path(c, r_mid, r_out, a0, a1))
            # 木纹光影按扇区切段画，跟着木框半径走
            for lo, hi, color in ((233.0, 307.0, R.WOOD_HI), (53.0, 127.0, R.WOOD_DK)):
                for s, e in arc_hits(a0, a1, lo, hi):
                    sp.setPen(QPen(color, 6))
                    sp.setBrush(Qt.NoBrush)
                    sp.drawPath(self._arc_polyline(c, r_out - 5, s, e))
            # 扇区填色 + 内外两条明暗带
            sp.setPen(Qt.NoPen)
            sp.setBrush(col)
            sp.drawPath(self._slice_path(c, r_in, r_mid, a0, a1))
            sp.setBrush(col.darker(112))
            sp.drawPath(self._slice_path(c, r_in, r_in + 7, a0, a1))
            sp.setBrush(col.darker(107))
            sp.drawPath(self._slice_path(c, r_mid - 8, r_mid, a0, a1))
        # 缝线：只画到两侧都还是填色的高度，避免在木框上拖出悬浮线
        for i in range(len(self._targets)):
            ang = math.radians(-90.0 + i * span)
            gl = self._grow[i - 1] if i > 0 else 0.0
            gr = self._grow[i] if i < len(self._grow) else 0.0
            rg = R.R_OUT - 12 + min(gl, gr)
            sp.setPen(QPen(R.SEAM, R.PIX))
            sp.drawLine(QPointF(c.x() + (R.R_IN + 4) * math.cos(ang),
                                c.y() + (R.R_IN + 4) * math.sin(ang)),
                        QPointF(c.x() + rg * math.cos(ang),
                                c.y() + rg * math.sin(ang)))
        # 中心盘
        sp.setPen(QPen(R.OUTLINE, R.PIX))
        sp.setBrush(QColor("#cc6d1f"))
        sp.drawEllipse(c, R.R_IN + 4, R.R_IN + 4)
        sp.setPen(Qt.NoPen)
        sp.setBrush(R.PARCH)
        sp.drawEllipse(c, R.R_IN - 5, R.R_IN - 5)
        sp.setBrush(R.PARCH.darker(106))
        sp.drawPath(self._slice_path(c, R.R_IN - 12, R.R_IN - 5, 45.0, 135.0))


PANELS = [
    (RingMenu, 0, "悬停上方扇区（PDF）：木框+描边跟着外扩"),
    (RingMenu, 1, "悬停侧面扇区（MD）：同样跟手"),
    (RingMenu, 2, "悬停下方扇区（TXT）：同样跟手"),
]


def main() -> int:
    app = QApplication.instance() or QApplication([])
    R._load_pixel_fonts()

    cell = 400
    pad = 20
    label_h = 34
    W = pad * 2 + cell * len(PANELS)
    H = pad * 2 + cell + label_h
    out = QImage(W, H, QImage.Format_ARGB32)
    out.fill(QColor("#e9f1f8"))
    p = QPainter(out)

    for i, (cls, hover, note) in enumerate(PANELS):
        ring = cls()
        ring.setAttribute(Qt.WA_DontShowOnScreen, True)
        ring.open_at(400, 400, "瑶海区墙绘.docx", ["pdf", "md", "txt", "html"], "#185fa5")
        ring._scale = 1.0
        ring._hover = hover
        ring._grow = [7.0 if j == hover else 0.0 for j in range(4)]
        ring.update()
        img = ring.grab().toImage()
        p.drawImage(pad + i * cell + (cell - img.width()) // 2,
                    pad + (cell - img.height()) // 2, img)
        p.setPen(QColor("#2c2c2a"))
        p.setFont(QFont("Microsoft YaHei", 9))
        p.drawText(QRect(pad + i * cell, pad + cell, cell, 26), Qt.AlignCenter, note)
        ring.close()
    p.end()

    dest = ROOT / "docs" / "ring_hover_frame.png"
    out.save(str(dest))
    print("已生成:", dest, out.width(), "x", out.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
