"""从用户参考图量圆环各部位颜色（规矩：颜色只能量不能猜）。

Run: .venv\\Scripts\\python.exe tools\\probe_ring_colors.py
"""
from __future__ import annotations

import math
import sys
from collections import Counter
from pathlib import Path

from PySide6.QtGui import QImage

REF = Path(r"c:\Users\189\.trae-cn\attachments\f2f18410-3d12-465f-ad84-eb153290eafb_425359ca-d14f-4d78-9ced-2973b8e72598_63775658-73b4-4b4c-b76f-7cea4200f04b.png")

# 采样半径（参考图 1434x1097，显示 1024x781 的 1.4 倍；中心约 717,546）
CX, CY = 717, 546
RADII = [370, 395, 415, 430, 440, 450, 460, 470, 480]

img = QImage(str(REF))
print("尺寸:", img.width(), "x", img.height())


def hexof(c: int) -> str:
    return f"#{c & 0xffffff:06x}"


for r in RADII:
    cnt: Counter[int] = Counter()
    for k in range(360):
        a = math.radians(k)
        x = int(CX + r * math.cos(a))
        y = int(CY + r * math.sin(a))
        if 0 <= x < img.width() and 0 <= y < img.height():
            cnt[img.pixel(x, y) & 0xffffff] += 1
    top = ", ".join(f"{hexof(c)}({n})" for c, n in cnt.most_common(4))
    print(f"r={r}: {top}")

# 标签文字色：HTML 字样区域找最亮和最暗
box = (406, 238, 602, 301)  # x0,y0,x1,y1
vals: Counter[int] = Counter()
for x in range(box[0], box[2]):
    for y in range(box[1], box[3]):
        vals[img.pixel(x, y) & 0xffffff] += 1
bright = max(vals, key=lambda c: (c >> 16 & 255) + (c >> 8 & 255) + (c & 255))
dark = min(vals, key=lambda c: (c >> 16 & 255) + (c >> 8 & 255) + (c & 255))
print(f"标签区最亮(字): {hexof(bright)}  最暗(影): {hexof(dark)}")

# 缝线色：扇区带（r 270-330）里「不是蓝也不是奶油」的颜色
seam: Counter[int] = Counter()
for r in range(270, 331, 6):
    for k in range(720):
        a = math.radians(k / 2)
        x = int(CX + r * math.cos(a))
        y = int(CY + r * math.sin(a))
        c = img.pixel(x, y) & 0xffffff
        rr, gg, bb = c >> 16 & 255, c >> 8 & 255, c & 255
        if not (abs(rr - 0x13) < 40 and abs(gg - 0x5a) < 40 and abs(bb - 0xb2) < 40):
            seam[c] += 1
print("扇区带非蓝颜色 top8:", ", ".join(f"{hexof(c)}({n})" for c, n in seam.most_common(8)))
