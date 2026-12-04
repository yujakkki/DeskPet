"""圆环风格广域探索：8 种形式 × 平常/悬停，不改源码。

Run: .venv\\Scripts\\python.exe tools\\preview_ring_styles.py
Out: docs\\ring_styles_preview.png

配色只从 petbot/convert/categories.py 的类别色板 + 项目已有的
奶油底 #fffdf8 取，不新造色。用真实 RingMenu（行为/动效不变），
只换 paintEvent。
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
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetrics, QImage,  # noqa: E402
                           QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
                           QRadialGradient)
from PySide6.QtWidgets import QApplication  # noqa: E402

from petbot.convert.categories import CATEGORIES  # noqa: E402
from petbot.convert import categories  # noqa: E402
from petbot.convert.ring import R_IN, R_OUT, RingMenu  # noqa: E402

# 像素字体：Fusion Pixel 10px / 12px proportional（OFL，assets/fonts/）
# 必须在 QApplication 创建之后调用 _load_pixel_font()
PIXEL_FONT_PATH = ROOT / "assets" / "fonts" / "fusion-pixel-12px-proportional-zh_hans.ttf"
PIXEL_FONT_PATH_10 = ROOT / "assets" / "fonts" / "fusion-pixel-10px-proportional-zh_hans.ttf"
PIXEL_FAMILY: str | None = None
PIXEL_FAMILY_10: str | None = None


def _load_pixel_font() -> None:
    global PIXEL_FAMILY, PIXEL_FAMILY_10
    fid = QFontDatabase.addApplicationFont(str(PIXEL_FONT_PATH))
    fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    PIXEL_FAMILY = fams[0] if fams else None
    fid10 = QFontDatabase.addApplicationFont(str(PIXEL_FONT_PATH_10))
    fams10 = QFontDatabase.applicationFontFamilies(fid10) if fid10 >= 0 else []
    PIXEL_FAMILY_10 = fams10[0] if fams10 else None

CREAM = QColor("#fffdf8")
INK = QColor("#2c2c2a")

# 每种目标格式 -> 所属类别色（多色轮用）
EXT_COLOR: dict[str, str] = {}
for _cat in CATEGORIES.values():
    for _e in _cat.exts:
        EXT_COLOR[_e] = _cat.color
TARGET_COLOR = {"folder": "#5f5e5a", categories.PDF_OPS: CATEGORIES["pdf"].color}


def color_of_target(t: str, base: QColor) -> QColor:
    return QColor(TARGET_COLOR.get(t, EXT_COLOR.get(t, base.name())))


def slice_path(c: QPointF, r_in: float, r_out: float, a0: float, a1: float) -> QPainterPath:
    steps = max(6, int(abs(a1 - a0) / 2.5))
    pts: list[QPointF] = []
    for k in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * k / steps)
        pts.append(QPointF(c.x() + r_out * math.cos(a), c.y() + r_out * math.sin(a)))
    for k in range(steps + 1):
        a = math.radians(a1 - (a1 - a0) * k / steps)
        pts.append(QPointF(c.x() + r_in * math.cos(a), c.y() + r_in * math.sin(a)))
    path = QPainterPath()
    path.addPolygon(QPolygonF(pts))
    path.closeSubpath()
    return path


def arc_polyline(c: QPointF, r: float, a0: float, a1: float) -> QPainterPath:
    steps = max(8, int(abs(a1 - a0) / 2.0))
    path = QPainterPath()
    for k in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * k / steps)
        pt = QPointF(c.x() + r * math.cos(a), c.y() + r * math.sin(a))
        if k == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    return path


def fake_shadow(p: QPainter, c: QPointF, r: float, dy: float, rings: list[tuple[int, int]]) -> None:
    p.setPen(Qt.NoPen)
    for pad, alpha in rings:
        p.setBrush(QColor(20, 16, 8, alpha))
        p.drawEllipse(c + QPointF(0, dy), r + pad, r + pad)


def render_pixel_text(text: str, family: str, grid: int, color: QColor,
                      spacing: float = 0.0) -> QImage:
    """原生网格渲染文字 + alpha 二值化：像素字硬边，无抗锯齿糊边。

    调用方按整数倍放大（最近邻），得到干净的倍频像素字。
    """
    f = QFont(family)
    f.setPixelSize(grid)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    fm = QFontMetrics(f)
    w = max(1, fm.horizontalAdvance(text)) + grid // 2
    h = fm.height() + grid // 2
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(0)
    pp = QPainter(img)
    pp.setFont(f)
    pp.setPen(color)
    pp.drawText(grid // 4, grid // 4 + fm.ascent(), text)
    pp.end()
    solid = color.rgba() & 0x00FFFFFF
    for y in range(h):
        for x in range(w):
            if (img.pixel(x, y) >> 24) & 255 > 100:
                img.setPixel(x, y, solid | 0xFF000000)
    return img


class VariantRing(RingMenu):
    style = "v1"

    def __init__(self, parent=None):
        super().__init__(parent)
        if PIXEL_FAMILY:
            f = QFont(PIXEL_FAMILY)
            f.setPixelSize(12)
            self._font = f
            s = QFont(PIXEL_FAMILY)
            s.setPixelSize(12)
            self._small = s
            t = QFont(PIXEL_FAMILY)
            t.setPixelSize(24)   # 12px 网格的整数 2 倍，保持像素对齐
            self._title_font = t
            if PIXEL_FAMILY_10:
                lb = QFont(PIXEL_FAMILY_10)
                lb.setPixelSize(20)   # 10px 网格的整数 2 倍，比 24px 小一档
                self._label_font = lb

    def paintEvent(self, _event) -> None:
        if not self._targets:
            return
        getattr(self, "_paint_" + self.style)()

    # ---------- 共用小件 ----------
    def _transform(self, p: QPainter, c: QPointF) -> None:
        p.setRenderHint(QPainter.Antialiasing, True)
        p.save()
        p.translate(c)
        p.scale(self._scale, self._scale)
        p.translate(-c)

    def _grow_i(self, i: int) -> float:
        return self._grow[i] if i < len(self._grow) else 0.0

    def _slice_labels(self, p: QPainter, c: QPointF, color_fn, font=None) -> None:
        span = self._slice_span()
        p.setFont(font or self._font)
        for i, target in enumerate(self._targets):
            grow = self._grow_i(i)
            mid = math.radians(-90.0 + (i + 0.5) * span)
            rm = (R_IN + R_OUT) / 2 + grow
            lx = c.x() + rm * math.cos(mid)
            ly = c.y() + rm * math.sin(mid)
            p.setPen(color_fn(i, target))
            p.drawText(QRectF(lx - 46, ly - 11, 92, 22), Qt.AlignCenter,
                       categories.label_of(target))

    def _plate_texts(self, p: QPainter, c: QPointF, title: str, sub: str, esc: str) -> None:
        inner_w = (R_IN - 14) * 2
        p.setFont(self._title_font)
        p.setPen(QColor(title))
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(c.x() - inner_w / 2, c.y() - 32, inner_w, 20), Qt.AlignCenter,
                   fm.elidedText(self._title, Qt.ElideMiddle, int(inner_w)))
        if self._sub:
            p.setFont(self._small)
            p.setPen(QColor(sub))
            p.drawText(QRectF(c.x() - inner_w / 2, c.y() - 10, inner_w, 18), Qt.AlignCenter, self._sub)
        p.setFont(self._small)
        p.setPen(QColor(esc))
        p.drawText(QRectF(c.x() - inner_w / 2, c.y() + 12, inner_w, 18), Qt.AlignCenter, "Esc 取消")

    def _white_plate(self, p: QPainter, c: QPointF, r: float = R_IN - 4) -> None:
        fake_shadow(p, c, r, 3, [(8, 10), (6, 12), (4, 14), (2, 16)])
        p.setPen(Qt.NoPen)
        p.setBrush(CREAM)
        p.drawEllipse(c, r, r)

    # ---------- v1 圆头弧段：粗弧线 + 圆帽，分离感强 ----------
    def _paint_v1(self) -> None:
        p = QPainter(self)
        c = self._center
        span = self._slice_span()
        self._transform(p, c)
        rm0 = (R_IN + R_OUT) / 2
        w = R_OUT - R_IN - 8
        cap_trim = math.degrees((w / 2) / rm0)
        for i, target in enumerate(self._targets):
            grow = self._grow_i(i)
            col = color_of_target(target, self._colors[i])
            if i == self._hover:
                col = col.lighter(110)
            a0 = -90.0 + i * span + 1.6 + cap_trim
            a1 = -90.0 + (i + 1) * span - 1.6 - cap_trim
            pen = QPen(col, w + (grow if i == self._hover else 0),
                       Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(arc_polyline(c, rm0 + grow, a0, a1))
        self._white_plate(p, c)
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff"))
        p.restore()
        p.end()

    # ---------- v2 圆钮芯片：白底彩色描边小胶囊，居中散布 ----------
    def _paint_v2(self) -> None:
        p = QPainter(self)
        c = self._center
        span = self._slice_span()
        self._transform(p, c)
        rm0 = (R_IN + R_OUT) / 2
        for i, target in enumerate(self._targets):
            grow = self._grow_i(i)
            col = color_of_target(target, self._colors[i])
            hot = i == self._hover
            mid = math.radians(-90.0 + (i + 0.5) * span)
            rm = rm0 + grow
            cx = c.x() + rm * math.cos(mid)
            cy = c.y() + rm * math.sin(mid)
            rect = QRectF(cx - 34, cy - 16, 68, 32)
            if hot:
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(rect, 16, 16)
                text_col = QColor("#ffffff")
            else:
                p.setPen(QPen(col.darker(112), 1.6))
                p.setBrush(CREAM)
                p.drawRoundedRect(rect, 16, 16)
                text_col = col.darker(126)
            p.setFont(self._font)
            p.drawText(rect, Qt.AlignCenter, categories.label_of(target))
            p.setPen(text_col)
        self._white_plate(p, c)
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        p.restore()
        p.end()

    # ---------- v3 多色轮：每块扇区用它目标格式的类别色 ----------
    def _paint_v3(self) -> None:
        p = QPainter(self)
        c = self._center
        span = self._slice_span()
        self._transform(p, c)
        for i, target in enumerate(self._targets):
            grow = self._grow_i(i)
            col = color_of_target(target, self._colors[i])
            if i == self._hover:
                col = col.lighter(110)
            a0 = -90.0 + i * span + 2.2
            a1 = -90.0 + (i + 1) * span - 2.2
            path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
            p.setPen(QPen(col, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(col)
            p.drawPath(path)
        self._white_plate(p, c)
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff"))
        p.restore()
        p.end()

    # ---------- v4 深色玻璃：Win11 深色浮层，悬停提亮 ----------
    def _paint_v4(self) -> None:
        p = QPainter(self)
        c = self._center
        span = self._slice_span()
        self._transform(p, c)
        fake_shadow(p, c, R_OUT, 6, [(12, 14), (8, 18), (4, 22), (2, 24)])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(30, 30, 34, 235))
        p.drawEllipse(c, R_OUT, R_OUT)
        for i, _t in enumerate(self._targets):
            grow = self._grow_i(i)
            a0 = -90.0 + i * span + 1.2
            a1 = -90.0 + (i + 1) * span - 1.2
            path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
            hot = i == self._hover
            overlay = QColor(255, 255, 255, 46) if hot else QColor(255, 255, 255, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(overlay)
            p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(30, 30, 34, 235))
        p.drawEllipse(c, R_IN - 4, R_IN - 4)
        self._plate_texts(p, c, "#fbf2dc", "#d9c090", "#888780")
        self._slice_labels(p, c, lambda i, t: QColor("#fbf2dc"))
        p.restore()
        p.end()

    # ---------- v5 奶油纸感：奶油底 + 彩描边，悬停实心 ----------
    def _paint_v5(self) -> None:
        p = QPainter(self)
        c = self._center
        span = self._slice_span()
        self._transform(p, c)
        fake_shadow(p, c, R_OUT + 2, 6, [(12, 12), (8, 16), (4, 20), (2, 22)])
        for i, target in enumerate(self._targets):
            grow = self._grow_i(i)
            col = color_of_target(target, self._colors[i])
            hot = i == self._hover
            a0 = -90.0 + i * span + 2.0
            a1 = -90.0 + (i + 1) * span - 2.0
            path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
            if hot:
                p.setPen(QPen(col, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(col)
            else:
                p.setPen(QPen(col.darker(108), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(CREAM)
            p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(CREAM)
        p.drawEllipse(c, R_IN - 4, R_IN - 4)
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff") if i == self._hover
                           else color_of_target(t, self._colors[i]).darker(118))
        p.restore()
        p.end()

    # ---------- v6 同色深浅：一个色相由浅到深转一圈 ----------
    def _paint_v6(self) -> None:
        p = QPainter(self)
        c = self._center
        span = self._slice_span()
        self._transform(p, c)
        n = len(self._targets)
        for i, _t in enumerate(self._targets):
            grow = self._grow_i(i)
            h, s, v, _a = QColor(self._colors[i]).getHsvF()
            t = i / max(1, n - 1)
            col = QColor.fromHsvF(h, s, min(1.0, v * (1.34 - 0.62 * t)))
            if i == self._hover:
                col = col.lighter(112)
            a0 = -90.0 + i * span + 2.2
            a1 = -90.0 + (i + 1) * span - 2.2
            path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
            p.setPen(QPen(col, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(col)
            p.drawPath(path)
        self._white_plate(p, c)
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff"))
        p.restore()
        p.end()

    # ---------- v7 白瓷：全白扇区，悬停染色 ----------
    def _paint_v7(self) -> None:
        p = QPainter(self)
        c = self._center
        span = self._slice_span()
        self._transform(p, c)
        fake_shadow(p, c, R_OUT, 6, [(12, 12), (8, 16), (4, 20), (2, 22)])
        for i, target in enumerate(self._targets):
            grow = self._grow_i(i)
            col = color_of_target(target, self._colors[i])
            hot = i == self._hover
            a0 = -90.0 + i * span + 2.2
            a1 = -90.0 + (i + 1) * span - 2.2
            path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
            p.setPen(QPen(QColor(0, 0, 0, 26), 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(QColor(col) if hot else QColor(255, 255, 255, 244))
            p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 252))
        p.drawEllipse(c, R_IN - 4, R_IN - 4)
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff") if i == self._hover
                           else color_of_target(t, self._colors[i]).darker(112))
        p.restore()
        p.end()

    # ---------- v8 深底彩石：深棕托盘 + 高饱和彩扇区 ----------
    def _paint_v8(self) -> None:
        p = QPainter(self)
        c = self._center
        span = self._slice_span()
        self._transform(p, c)
        fake_shadow(p, c, R_OUT + 2, 6, [(12, 14), (8, 18), (4, 22), (2, 24)])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(46, 36, 21, 235))
        p.drawEllipse(c, R_OUT + 2, R_OUT + 2)
        for i, target in enumerate(self._targets):
            grow = self._grow_i(i)
            col = color_of_target(target, self._colors[i])
            if i == self._hover:
                col = col.lighter(112)
            a0 = -90.0 + i * span + 2.4
            a1 = -90.0 + (i + 1) * span - 2.4
            path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
            p.setPen(QPen(col, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(col)
            p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(CREAM)
        p.drawEllipse(c, R_IN - 4, R_IN - 4)
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff"))
        p.restore()
        p.end()


    # ---------- p5 白瓷像素·大块：同 p1，8px 大块 ----------
    def _paint_p5(self) -> None:
        self.pix = 8
        try:
            self._paint_p1()
        finally:
            self.pix = PIX

    # ---------- p6 星露谷木圈：颜色全部量自用户参考图 ----------
    # 扇区=类别色；木圈 #b4581c/#e88f28、描边 #4a0c14、缝线 #1a2a75、
    # 中心盘 #f9d888、字 #ffffcb、字影 #0d0435（probe_ring_colors.py 量得）
    def _stardew_labels(self, p: QPainter, c: QPointF) -> None:
        span = self._slice_span()
        fam = PIXEL_FAMILY_10 or PIXEL_FAMILY
        if not fam:
            return
        for i, target in enumerate(self._targets):
            grow = self._grow_i(i)
            mid = math.radians(-90.0 + (i + 0.5) * span)
            rm = 98 + grow
            lx = c.x() + rm * math.cos(mid)
            ly = c.y() + rm * math.sin(mid)
            text = categories.label_of(target)
            # 字距拉开：≤3 字母 3px，≥4 字母 2px（均为 10px 网格整数）
            spacing = 3.0 if len(text) <= 3 else 2.0
            img = render_pixel_text(text, fam, 10, QColor("#ffffcb"), spacing)
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)
            p.save()
            p.translate(lx, ly)
            p.scale(self._scale, self._scale)
            p.drawImage(QRectF(-img.width(), -img.height(), img.width() * 2, img.height() * 2), img)
            p.restore()

    def _paint_p6(self) -> None:
        def shapes(sp: QPainter, c: QPointF) -> None:
            span = self._slice_span()
            self._pixel_shadow(sp, c, R_OUT + 2)
            # 外圈木框：整盘涂木色 + 深色描边，扇区画在里层
            sp.setPen(QPen(QColor("#4a0c14"), self.pix))
            sp.setBrush(QColor("#b4581c"))
            sp.drawEllipse(c, R_OUT, R_OUT)
            # 木圈光影：上缘高光、下缘压暗（颜色量自参考图木色系）
            sp.setBrush(Qt.NoBrush)
            sp.setPen(QPen(QColor("#e88f28"), 6))
            sp.drawPath(arc_polyline(c, R_OUT - 5, 233.0, 307.0))
            sp.setPen(QPen(QColor("#7e2613"), 6))
            sp.drawPath(arc_polyline(c, R_OUT - 5, 53.0, 127.0))
            for i, target in enumerate(self._targets):
                grow = self._grow_i(i)
                col = QColor(self._colors[i])
                if i == self._hover:
                    col = col.lighter(115)
                a0 = -90.0 + i * span + 1.6
                a1 = -90.0 + (i + 1) * span - 1.6
                path = slice_path(c, R_IN + 4 + grow, R_OUT - 12 + grow, a0, a1)
                sp.setPen(Qt.NoPen)
                sp.setBrush(col)
                sp.drawPath(path)
                # 贴中心盘一圈凹进暗带、贴外圈一圈压暗带（像素式分层，不做渐变）
                sp.setBrush(col.darker(112))
                sp.drawPath(slice_path(c, R_IN + 4 + grow, R_IN + 11 + grow, a0, a1))
                sp.setBrush(col.darker(107))
                sp.drawPath(slice_path(c, R_OUT - 20 + grow, R_OUT - 12 + grow, a0, a1))
            # 缝线：只在扇区之间，深藏青直线（量自参考图 #1a2a75）
            n = len(self._targets)
            for i in range(n):
                ang = math.radians(-90.0 + i * span)
                sp.setPen(QPen(QColor("#1a2a75"), self.pix))
                sp.drawLine(QPointF(c.x() + (R_IN + 4) * math.cos(ang),
                                    c.y() + (R_IN + 4) * math.sin(ang)),
                            QPointF(c.x() + (R_OUT - 12) * math.cos(ang),
                                    c.y() + (R_OUT - 12) * math.sin(ang)))
            # 中心盘：深描边 + 木框 + 羊皮纸
            sp.setPen(QPen(QColor("#4a0c14"), self.pix))
            sp.setBrush(QColor("#cc6d1f"))
            sp.drawEllipse(c, R_IN + 4, R_IN + 4)
            sp.setPen(Qt.NoPen)
            sp.setBrush(QColor("#f9d888"))
            sp.drawEllipse(c, R_IN - 5, R_IN - 5)
            # 羊皮纸下缘微微压暗
            sp.setBrush(QColor("#f9d888").darker(106))
            sp.drawPath(slice_path(c, R_IN - 12, R_IN - 5, 45.0, 135.0))
        p = QPainter(self)
        self._paint_pixel(p, shapes)
        c = self._center
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        inner_w = (R_IN - 16) * 2
        if PIXEL_FAMILY:
            f12 = QFont(PIXEL_FAMILY)
            f12.setPixelSize(12)
            fm = QFontMetrics(f12)
            # 标题：12px 网格渲染，2 倍最近邻放大（显示宽减半做省略）
            elided = fm.elidedText(self._title, Qt.ElideMiddle, int(inner_w // 2))
            img = render_pixel_text(elided, PIXEL_FAMILY, 12, QColor("#2c2c2a"), 1.0)
            p.drawImage(QRectF(c.x() - img.width(), c.y() - 41,
                               img.width() * 2, img.height() * 2), img)
            if self._sub:
                img = render_pixel_text(self._sub, PIXEL_FAMILY, 12, QColor("#b4581c"), 1.0)
                p.drawImage(QRectF(c.x() - img.width() / 2, c.y() - 2 - img.height() / 2,
                                   img.width(), img.height()), img)
            img = render_pixel_text("Esc 取消", PIXEL_FAMILY, 12, QColor("#6f6e66"), 1.0)
            p.drawImage(QRectF(c.x() - img.width() / 2, c.y() + 22 - img.height() / 2,
                               img.width(), img.height()), img)
        self._stardew_labels(p, c)
        p.end()

    # ---------- p7 星露谷木圈·大块：同 p6，8px 大块 ----------
    def _paint_p7(self) -> None:
        self.pix = 8
        try:
            self._paint_p6()
        finally:
            self.pix = PIX

    # ---------- 像素化基底：小图渲染 + 最近邻放大 ----------
    def _paint_pixel(self, p: QPainter, draw_shapes) -> None:
        c = self._center
        ss = self.pix
        small = QImage(self.width() // ss, self.height() // ss, QImage.Format_ARGB32)
        small.fill(Qt.transparent)
        sp = QPainter(small)
        sp.setRenderHint(QPainter.Antialiasing, False)  # 硬边纯色块，才是像素味
        sp.scale(1 / ss, 1 / ss)
        draw_shapes(sp, c)
        sp.end()
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.save()
        p.translate(c)
        p.scale(self._scale, self._scale)
        p.translate(-c)
        p.drawImage(QRectF(0, 0, self.width(), self.height()), small)
        p.restore()

    def _pixel_shadow(self, sp: QPainter, c: QPointF, r: float) -> None:
        sp.setPen(Qt.NoPen)
        sp.setBrush(QColor(44, 44, 42, 55))
        sp.drawEllipse(c + QPointF(0, 7), r, r)

    # ---------- p1 白瓷像素：白块 + 墨线描边，悬停染色 ----------
    def _paint_p1(self) -> None:
        def shapes(sp: QPainter, c: QPointF) -> None:
            span = self._slice_span()
            self._pixel_shadow(sp, c, R_OUT)
            for i, target in enumerate(self._targets):
                grow = self._grow_i(i)
                col = color_of_target(target, self._colors[i])
                hot = i == self._hover
                a0 = -90.0 + i * span + 3.0
                a1 = -90.0 + (i + 1) * span - 3.0
                path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
                sp.setPen(QPen(INK, self.pix))
                sp.setBrush(QColor(col) if hot else QColor(255, 255, 255, 250))
                sp.drawPath(path)
            sp.setPen(QPen(INK, self.pix))
            sp.setBrush(CREAM)
            sp.drawEllipse(c, R_IN - 4, R_IN - 4)
        p = QPainter(self)
        self._paint_pixel(p, shapes)
        c = self._center
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff") if i == self._hover
                           else color_of_target(t, self._colors[i]).darker(112))
        p.end()

    # ---------- p2 深底彩石像素：深棕托盘 + 彩块 ----------
    def _paint_p2(self) -> None:
        def shapes(sp: QPainter, c: QPointF) -> None:
            span = self._slice_span()
            self._pixel_shadow(sp, c, R_OUT + 2)
            sp.setPen(Qt.NoPen)
            sp.setBrush(QColor(46, 36, 21, 240))
            sp.drawEllipse(c, R_OUT + 2, R_OUT + 2)
            for i, target in enumerate(self._targets):
                grow = self._grow_i(i)
                col = color_of_target(target, self._colors[i])
                if i == self._hover:
                    col = col.lighter(115)
                a0 = -90.0 + i * span + 3.2
                a1 = -90.0 + (i + 1) * span - 3.2
                path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
                sp.setPen(Qt.NoPen)
                sp.setBrush(col)
                sp.drawPath(path)
            sp.setPen(QPen(INK, self.pix))
            sp.setBrush(CREAM)
            sp.drawEllipse(c, R_IN - 4, R_IN - 4)
        p = QPainter(self)
        self._paint_pixel(p, shapes)
        c = self._center
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff"))
        p.end()

    # ---------- p3 奶油纸像素：奶油块 + 彩描边，悬停实心 ----------
    def _paint_p3(self) -> None:
        def shapes(sp: QPainter, c: QPointF) -> None:
            span = self._slice_span()
            self._pixel_shadow(sp, c, R_OUT + 2)
            for i, target in enumerate(self._targets):
                grow = self._grow_i(i)
                col = color_of_target(target, self._colors[i])
                hot = i == self._hover
                a0 = -90.0 + i * span + 3.0
                a1 = -90.0 + (i + 1) * span - 3.0
                path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
                sp.setPen(QPen(col.darker(108) if not hot else col, self.pix))
                sp.setBrush(QColor(col) if hot else CREAM)
                sp.drawPath(path)
            sp.setPen(QPen(INK, self.pix))
            sp.setBrush(CREAM)
            sp.drawEllipse(c, R_IN - 4, R_IN - 4)
        p = QPainter(self)
        self._paint_pixel(p, shapes)
        c = self._center
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff") if i == self._hover
                           else color_of_target(t, self._colors[i]).darker(118))
        p.end()

    # ---------- p4 多色像素：彩块 + 墨线，白心盘 ----------
    def _paint_p4(self) -> None:
        def shapes(sp: QPainter, c: QPointF) -> None:
            span = self._slice_span()
            self._pixel_shadow(sp, c, R_OUT)
            for i, target in enumerate(self._targets):
                grow = self._grow_i(i)
                col = color_of_target(target, self._colors[i])
                if i == self._hover:
                    col = col.lighter(115)
                a0 = -90.0 + i * span + 3.0
                a1 = -90.0 + (i + 1) * span - 3.0
                path = slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
                sp.setPen(QPen(INK, self.pix))
                sp.setBrush(col)
                sp.drawPath(path)
            sp.setPen(QPen(INK, self.pix))
            sp.setBrush(QColor(255, 255, 255, 252))
            sp.drawEllipse(c, R_IN - 4, R_IN - 4)
        p = QPainter(self)
        self._paint_pixel(p, shapes)
        c = self._center
        self._plate_texts(p, c, "#2c2c2a", "#6f6e66", "#7a786d")
        self._slice_labels(p, c, lambda i, t: QColor("#ffffff"))
        p.end()


PIX = 4  # 像素块大小（屏上一个大像素 = 4px）
VariantRing.pix = PIX


CASES = [
    ("瑶海区墙绘.docx", ["pdf", "md", "txt", "html"], "#185fa5", "源格式 DOCX 已排除"),
    ("PixPin_2026-11-23.png", ["jpg", "webp", "gif", "ico", "pdf"], "#1d9e75", "源格式 PNG 已排除"),
]

STYLES = [
    ("p6", "p6 星露谷木圈·4px"),
    ("p7", "p7 星露谷木圈·8px"),
]


def main() -> int:
    app = QApplication.instance() or QApplication([])
    _load_pixel_font()
    print("像素字体:", PIXEL_FAMILY)
    cell = 288
    pad = 18
    label_h = 34
    cols = len(STYLES)
    W = pad * 2 + cell * cols
    rows = len(CASES) * 2
    H = pad * 2 + rows * (cell + label_h + 8)
    out = QImage(W, H, QImage.Format_ARGB32)
    bg = QLinearGradient(0, 0, 0, H)
    bg.setColorAt(0.0, QColor("#cfe3f5"))
    bg.setColorAt(0.6, QColor("#e9f1f8"))
    bg.setColorAt(1.0, QColor("#f2ede2"))
    p = QPainter(out)
    p.fillRect(0, 0, W, H, bg)

    for row, (case, hover) in enumerate([(c, h) for c in CASES for h in (False, True)]):
        name, targets, color, note = case
        for col_i, (style, note_style) in enumerate(STYLES):
            ring: RingMenu = VariantRing()
            ring.style = style
            ring.setAttribute(Qt.WA_DontShowOnScreen, True)
            ring.open_at(400, 400, name, targets, color, note=note)
            ring._scale = 1.0
            if hover:
                ring._hover = 0
                ring._grow = [7.0 if i == 0 else 0.0 for i in range(len(targets))]
            ring.update()
            img = ring.grab().toImage()
            x = pad + col_i * cell
            y = pad + row * (cell + label_h + 8)
            p.drawImage(x, y, img)
            p.setPen(QColor("#2c2c2a"))
            p.setFont(QFont("Microsoft YaHei", 9))
            p.drawText(x, y + cell + 4, cell, 24, 0x0081, note_style)
            ring.close()
    p.end()

    dest = ROOT / "docs" / "ring_styles_preview.png"
    out.save(str(dest))
    print("已生成:", dest, out.width(), "x", out.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
