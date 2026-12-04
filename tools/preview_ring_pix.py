"""中心盘锯齿对比预览：只改「一个屏幕像素 = 几个真实 px」（PIX），不动源码。

Run: .venv\\Scripts\\python.exe tools\\preview_ring_pix.py
Out: docs\\ring_pix_compare.png
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.pop("QT_QPA_PLATFORM", None)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import petbot.convert.ring as R  # noqa: E402
from petbot.convert.ring import RingMenu  # noqa: E402

# (PIX, PAD) —— 窗体半宽 (R_OUT + PAD) 必须能被 PIX 整除，
# 否则最近邻放大不是整数倍，像素宽窄不均。
CASES = [(4, 76, "现状 PIX=4"), (3, 77, "PIX=3（细一档）"), (2, 76, "PIX=2（最细）")]


def render(pix: int, pad: int) -> QImage:
    R.PIX = pix
    R.PAD = pad
    ring = RingMenu()
    ring.setAttribute(Qt.WA_DontShowOnScreen, True)
    ring.open_at(400, 400, "瑶海区墙绘.docx", ["pdf", "md", "txt", "html"], "#185fa5")
    ring._scale = 1.0
    ring.update()
    img = ring.grab().toImage()
    ring.close()
    return img


def main() -> int:
    app = QApplication.instance() or QApplication([])
    R._load_pixel_fonts()

    halves = []
    for pix, pad, _note in CASES:
        img = render(pix, pad)
        cx, cy = img.width() // 2, img.height() // 2
        half = R.R_IN + 4          # 刚好套住中心盘外描边
        crop = img.copy(QRect(cx - half, cy - half, half * 2, half * 2))
        halves.append((img, crop.scaled(half * 2 * 3, half * 2 * 3,
                                        Qt.IgnoreAspectRatio, Qt.FastTransformation)))

    cell = 460
    pad_out = 18
    label_h = 30
    ring_h = halves[0][0].height()
    crop_h = halves[0][1].height()
    W = pad_out * 2 + cell * len(halves)
    H = pad_out * 2 + ring_h + crop_h + label_h * 2
    out = QImage(W, H, QImage.Format_ARGB32)
    out.fill(QColor("#e9f1f8"))
    p = QPainter(out)
    p.setRenderHint(QPainter.SmoothPixmapTransform, False)

    for i, ((img, crop), (_pix, _pad, note)) in enumerate(zip(halves, CASES)):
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

    dest = ROOT / "docs" / "ring_pix_compare.png"
    out.save(str(dest))
    print("已生成:", dest, out.width(), "x", out.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
