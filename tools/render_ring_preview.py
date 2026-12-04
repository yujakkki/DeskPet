"""Render the ring to a PNG so it can be eyeballed without launching the pet.

Uses the real Windows platform plugin (the offscreen one has no CJK fonts and
renders every label as tofu boxes), but keeps the window off-screen.

Run:  .venv\\Scripts\\python.exe tools\\render_ring_preview.py
Out:  docs/ring_preview.png
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.pop("QT_QPA_PLATFORM", None)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from petbot.convert import categories  # noqa: E402
from petbot.convert.ring import RingMenu  # noqa: E402

CASES = [
    ("瑶海区墙绘.docx", ["pdf", "md", "txt", "html"], "#185fa5", "源格式 DOCX 已排除", None),
    ("PixPin_2026-11-23.png", ["jpg", "webp", "gif", "ico", "pdf"], "#1d9e75",
     "源格式 PNG 已排除", None),
    ("扫描件.pdf", ["docx", "png", "txt", "jpg", "pdf-ops"], "#d85a30",
     "源格式 PDF 已排除", 4),                     # hover 最后一个扇区
    ("素材包.zip", ["zip", "7z", "folder"], "#5f5e5a", "源格式 ZIP 已排除", None),
]


def main() -> int:
    app = QApplication.instance() or QApplication([])
    shots = []
    for name, targets, color, note, hover in CASES:
        ring = RingMenu()
        ring.setAttribute(Qt.WA_DontShowOnScreen, True)   # grab without flashing
        ring.open_at(400, 400, name, targets, color, note=note)
        ring._scale = 1.0
        if hover is not None:
            ring._hover = hover
            ring._grow = [7.0 if i == hover else 0.0 for i in range(len(targets))]
        ring.update()
        shots.append(ring.grab().toImage())
        ring.close()

    w = RingMenu().size().width() or 380  # 窗体尺寸随 ring.py 常量走
    out = QImage(w * len(shots), w + 34, QImage.Format_ARGB32)
    out.fill(QColor("#242430"))
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    for i, img in enumerate(shots):
        p.drawImage(i * w, 0, img)
        p.setPen(QColor("#b9b4a5"))
        p.setFont(QFont("Microsoft YaHei", 9))
        p.drawText(i * w, w + 4, w, 26, 0x0084,
                   f"{CASES[i][0]}  →  {len(CASES[i][1])} 个扇区")
    p.end()
    dest = ROOT / "docs" / "ring_preview.png"
    out.save(str(dest))
    print("已生成:", dest, out.width(), "x", out.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
