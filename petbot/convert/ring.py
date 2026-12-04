"""The format donut that pops next to the robot after a file is dropped.

Same idea as Filee's ring, scaled down to what the pet needs: N slices,
the source format never among them, one click converts.

Geometry matches docs/preview_ring.html: outer 130px, inner 74px, slices
start at 12 o'clock and fan clockwise, hovered slices grow 7px outward.

Angles are plain math (y grows downward), and slices are built from sampled
arc points - Qt's QPainterPath.arcTo() uses the opposite sweep direction,
which silently produced overlapping blobs instead of slices.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetrics, QImage, QPainter,
                           QPainterPath, QPen, QPolygonF)
from PySide6.QtWidgets import QWidget

from . import categories

if sys.platform == "win32":
    import ctypes
    from ..desktop.win32defs import (MOUSEHOOKPROC, MSLLHOOKSTRUCT, RECT, WH_MOUSE_LL,
                                     WM_LBUTTONDOWN, WM_MBUTTONDOWN, WM_RBUTTONDOWN,
                                     user32)

R_OUT = 130   # 2026-11-27 用户定稿：环缩回 130，可读性靠「悬停放大 + 网格加粗」
R_IN = 74
PAD = 77           # 窗体留白：要容下悬停放大的宽标签；半宽 207 是 3 的倍数（配 PIX=3）
AUTO_CLOSE_MS = 12_000
HOVER_GROW = 7.0
HOVER_TICK_MS = 16
PIX = 3            # 星露谷像素块：屏上一个大像素 = 3px
                   # （2026-11-28 用户定稿：PIX=4 时中心盘台阶太粗，细一档）

# —— 星露谷样式颜色，全部量自用户参考图（tools/probe_ring_colors.py）——
WOOD = QColor("#b4581c")     # 外圈木框
WOOD_HI = QColor("#e88f28")  # 木框上缘高光
WOOD_DK = QColor("#7e2613")  # 木框下缘压暗
OUTLINE = QColor("#4a0c14")  # 深棕描边
SEAM = QColor("#1a2a75")     # 扇区缝线（深藏青）
PARCH = QColor("#f9d888")    # 中心羊皮纸盘
LABEL = QColor("#ffffcb")    # 扇区标签奶油色
INK = QColor("#2c2c2a")      # 中心标题

_FONT_12 = "fusion-pixel-12px-proportional-zh_hans.ttf"
_FONT_10 = "fusion-pixel-10px-proportional-zh_hans.ttf"
PIXEL_FAMILY: str | None = None      # 12px 网格族：标题/小字
PIXEL_FAMILY_10: str | None = None   # 10px 网格族：扇区标签
_fonts_loaded = False


def _load_pixel_fonts() -> None:
    """懒加载 Fusion Pixel（OFL，assets/fonts/）。必须在 QApplication 之后；
    失败则保持 None，文字回退雅黑，不影响功能。"""
    global PIXEL_FAMILY, PIXEL_FAMILY_10, _fonts_loaded
    if _fonts_loaded:
        return
    _fonts_loaded = True
    base = Path(__file__).resolve().parents[2] / "assets" / "fonts"
    for name, slot in ((_FONT_12, "fam12"), (_FONT_10, "fam10")):
        try:
            fid = QFontDatabase.addApplicationFont(str(base / name))
        except Exception:
            continue
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if fams:
            if slot == "fam12":
                PIXEL_FAMILY = fams[0]
            else:
                PIXEL_FAMILY_10 = fams[0]


def render_pixel_text(text: str, family: str, grid: int, color: QColor,
                      spacing: float = 0.0, bold: bool = False) -> QImage:
    """原生像素网格渲染文字 + alpha 二值化：硬边无抗锯齿。

    bold=True 用网格级加粗（横移 1 原生像素双画），不是描边，不会糊。
    调用方按整数倍最近邻放大，得到干净的倍频像素字。
    """
    f = QFont(family)
    f.setPixelSize(grid)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    fm = QFontMetrics(f)
    w = max(1, fm.horizontalAdvance(text)) + grid // 2 + (1 if bold else 0)
    h = fm.height() + grid // 2
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(0)
    pp = QPainter(img)
    pp.setFont(f)
    pp.setPen(color)
    pp.drawText(grid // 4, grid // 4 + fm.ascent(), text)
    if bold:
        pp.drawText(grid // 4 + 1, grid // 4 + fm.ascent(), text)
    pp.end()
    solid = color.rgba() & 0x00FFFFFF
    for y in range(h):
        for x in range(w):
            if (img.pixel(x, y) >> 24) & 255 > 100:
                img.setPixel(x, y, solid | 0xFF000000)
    return img


class RingMenu(QWidget):
    """Frameless, never-activating donut. Emits picked(target) on a left click."""

    picked = Signal(str)     # target id, or one of the PDF tool labels
    dismissed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._targets: list[str] = []
        self._colors: list[QColor] = []
        self._grow: list[float] = []
        self._hover = -1
        self._scale = 1.0
        self._pop: QVariantAnimation | None = None
        self._title = ""
        self._stem = ""     # 中心盘第一行：文件名（去后缀）
        self._ext = ""      # 中心盘第二行：格式，大写
        self._sub = ""
        self._font = QFont("Microsoft YaHei", 9)
        self._font.setBold(True)
        self._small = QFont("Microsoft YaHei", 8)
        self._title_font = QFont("Microsoft YaHei", 10)
        size = (R_OUT + PAD) * 2
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setMouseTracking(True)
        self._auto = QTimer(self)
        self._auto.setSingleShot(True)
        self._auto.timeout.connect(self.close_ring)
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(HOVER_TICK_MS)
        self._hover_timer.timeout.connect(self._tick_hover)
        self._hook = None        # WH_MOUSE_LL 句柄
        self._hook_proc = None   # 持引用防 GC

    # ---------- api ----------
    def open_at(self, gx: int, gy: int, filename: str, targets: list[str],
                color: str, note: str = "") -> None:
        self._title = _short(filename)
        stem, ext = Path(filename).stem, Path(filename).suffix.lstrip(".")
        self._stem = stem or filename
        self._ext = ext.upper()
        self._sub = note
        self._targets = list(targets)
        self._hover = -1
        self._grow = [0.0] * len(self._targets)
        base = QColor(color)
        self._colors = []
        for t in self._targets:
            if t in categories.CATEGORIES["pdf"].op_presets:
                self._colors.append(QColor("#993c1d"))
            elif t == "folder":
                self._colors.append(QColor("#5f5e5a"))
            else:
                self._colors.append(base)

        half = self.width() // 2
        screen = self.screen()
        geo = screen.availableGeometry() if screen else None
        x, y = gx - half, gy - half
        if geo is not None:
            x = max(geo.left() - 6, min(x, geo.right() - self.width() + 6))
            y = max(geo.top() - 6, min(y, geo.bottom() - self.height() + 6))
        self.move(x, y)
        self.show()
        self.raise_()
        self._keep_no_activate()
        self._auto.start(AUTO_CLOSE_MS)
        self._pop_in()

    def close_ring(self) -> None:
        self._auto.stop()
        self._hover_timer.stop()
        if self._pop is not None:
            self._pop.stop()
        self.hide()
        self.dismissed.emit()

    # ---------- animation ----------
    def _pop_in(self) -> None:
        """Same 0.78 -> 1.0 elastic scale as the HTML prototype."""
        if self._pop is not None:
            self._pop.stop()
        anim = QVariantAnimation(self)
        anim.setStartValue(0.76)
        anim.setEndValue(1.0)
        anim.setDuration(190)
        anim.setEasingCurve(QEasingCurve.OutBack)
        anim.valueChanged.connect(self._on_scale)
        anim.start()
        self._pop = anim

    def _on_scale(self, value) -> None:
        self._scale = float(value)
        self.update()

    def _tick_hover(self) -> None:
        """Ease every slice toward its target growth; stop when settled."""
        moving = False
        for i in range(len(self._grow)):
            target = HOVER_GROW if i == self._hover else 0.0
            cur = self._grow[i]
            if abs(target - cur) < 0.25:
                if cur != target:
                    self._grow[i] = target
                    moving = True
            else:
                self._grow[i] = cur + (target - cur) * 0.4
                moving = True
        self.update()
        if not moving:
            self._hover_timer.stop()

    # ---------- geometry ----------
    @property
    def _center(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() / 2)

    def _slice_span(self) -> float:
        n = max(1, len(self._targets))
        return 360.0 / n

    def _slice_of_point(self, pos: QPointF) -> int:
        if not self._targets:
            return -1
        d = pos - self._center
        if self._scale > 0:
            d = QPointF(d.x() / self._scale, d.y() / self._scale)
        r = math.hypot(d.x(), d.y())
        if r < R_IN - 2 or r > R_OUT + HOVER_GROW + 6:
            return -1
        # atan2 with y down: 0deg is 3 o'clock, -90deg is 12; the ring starts at 12.
        deg = math.degrees(math.atan2(d.y(), d.x()))
        offset = (deg + 90.0) % 360.0
        idx = int(offset // self._slice_span())
        return max(0, min(len(self._targets) - 1, idx))

    # ---------- events ----------
    def mouseMoveEvent(self, event) -> None:
        idx = self._slice_of_point(event.position())
        if idx != self._hover:
            self._hover = idx
            if not self._hover_timer.isActive():
                self._hover_timer.start()
            self.update()
        event.accept()

    def leaveEvent(self, event) -> None:
        if self._hover != -1:
            self._hover = -1
            if not self._hover_timer.isActive():
                self._hover_timer.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self._auto.stop()
        if event.button() != Qt.LeftButton:
            self.close_ring()
            return
        idx = self._slice_of_point(event.position())
        if idx < 0:
            self.close_ring()
            return
        target = self._targets[idx]
        self.hide()
        self.picked.emit(target)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_ring()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._install_click_hook()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._remove_click_hook()

    # ---------- 点屏幕任意处取消（低级鼠标钩子）----------
    def _install_click_hook(self) -> None:
        """环外任意点击 = 取消（吃掉该次点击）；环内点击放行给 Qt 选扇区。"""
        if sys.platform != "win32" or self._hook is not None:
            return

        @MOUSEHOOKPROC
        def proc(n_code, w_param, l_param):
            if n_code >= 0 and w_param in (WM_LBUTTONDOWN, WM_MBUTTONDOWN, WM_RBUTTONDOWN):
                ms = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                rect = RECT()
                user32.GetWindowRect(int(self.winId()), ctypes.byref(rect))
                if not (rect.left <= ms.pt.x < rect.right
                        and rect.top <= ms.pt.y < rect.bottom):
                    self._outside_clicked()
                    return 1  # 吃掉环外点击
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        self._hook_proc = proc
        self._hook = user32.SetWindowsHookExW(WH_MOUSE_LL, proc, None, 0)

    def _remove_click_hook(self) -> None:
        if self._hook is not None:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
            self._hook_proc = None

    def _outside_clicked(self) -> None:
        # 钩子回调里不直接动窗口，丢回 Qt 事件队列再关
        QTimer.singleShot(0, self._dismiss_if_visible)

    def _dismiss_if_visible(self) -> None:
        if self.isVisible():
            self.close_ring()

    def _keep_no_activate(self) -> None:
        if sys.platform != "win32":
            return
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x80
        hwnd = int(self.winId())
        style = int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
        if not style & WS_EX_NOACTIVATE:
            user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)

    # ---------- painting ----------
    def paintEvent(self, _event) -> None:
        if not self._targets:
            return
        _load_pixel_fonts()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = self._center
        span = self._slice_span()

        # 几何画进小图再最近邻放大：屏上一个大像素 = PIX px
        ss = PIX
        small = QImage(self.width() // ss, self.height() // ss, QImage.Format_ARGB32)
        small.fill(0)
        sp = QPainter(small)
        sp.setRenderHint(QPainter.Antialiasing, False)  # 硬边纯色块，才是像素味
        sp.scale(1 / ss, 1 / ss)
        self._paint_stardew_shapes(sp, c, span)
        sp.end()

        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.save()
        p.translate(c)
        p.scale(self._scale, self._scale)
        p.translate(-c)
        p.drawImage(QRectF(0, 0, self.width(), self.height()), small)
        p.restore()
        self._paint_texts(p, c, span)
        p.end()

    def _pixel_shadow(self, sp: QPainter, c: QPointF, r: float) -> None:
        sp.setPen(Qt.NoPen)
        sp.setBrush(QColor(44, 44, 42, 55))
        sp.drawEllipse(c + QPointF(0, 7), r, r)

    def _paint_stardew_shapes(self, sp: QPainter, c: QPointF, span: float) -> None:
        """星露谷样式几何：颜色全部量自用户参考图，见文件头注释。

        木框不整圈画死，而是每块扇区画自己那截：悬停外扩时木框、描边、
        木纹光影都跟着走（2026-11-27 用户反馈「扇区动了边框没动」）。
        静息态各段拼起来与整圈画法一致，看不出差别。
        """
        gmax = max(self._grow) if self._grow else 0.0
        self._pixel_shadow(sp, c, R_OUT + 2 + gmax)
        # 静息木盘：撑住扇区之间的缝
        sp.setPen(QPen(OUTLINE, PIX))
        sp.setBrush(WOOD)
        sp.drawEllipse(c, R_OUT, R_OUT)

        for i, _target in enumerate(self._targets):
            grow = self._grow[i] if i < len(self._grow) else 0.0
            col = QColor(self._colors[i])
            if i == self._hover:
                col = col.lighter(115)
            a0 = -90.0 + i * span + 1.6
            a1 = -90.0 + (i + 1) * span - 1.6
            r_in = R_IN + 4 + grow
            r_mid = R_OUT - 12 + grow
            r_out = R_OUT + grow
            # 木框那一截跟着外扩，补深色描边把外缘闭合
            if grow > 0.1:
                sp.setPen(QPen(OUTLINE, PIX))
                sp.setBrush(WOOD)
                sp.drawPath(self._slice_path(c, r_mid, r_out, a0, a1))
            # 木纹光影按扇区切段，跟着木框半径走
            for lo, hi, color in ((233.0, 307.0, WOOD_HI), (53.0, 127.0, WOOD_DK)):
                for s, e in self._arc_hits(a0, a1, lo, hi):
                    sp.setPen(QPen(color, 6))
                    sp.setBrush(Qt.NoBrush)
                    sp.drawPath(self._arc_polyline(c, r_out - 5, s, e))
            # 扇区填色 + 内外两条明暗带（像素式分层，不做渐变）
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
            rg = R_OUT - 12 + min(gl, gr)
            sp.setPen(QPen(SEAM, PIX))
            sp.drawLine(QPointF(c.x() + (R_IN + 4) * math.cos(ang),
                                c.y() + (R_IN + 4) * math.sin(ang)),
                        QPointF(c.x() + rg * math.cos(ang),
                                c.y() + rg * math.sin(ang)))
        # 中心盘：深描边 + 木框 + 羊皮纸
        sp.setPen(QPen(OUTLINE, PIX))
        sp.setBrush(QColor("#cc6d1f"))
        sp.drawEllipse(c, R_IN + 4, R_IN + 4)
        sp.setPen(Qt.NoPen)
        sp.setBrush(PARCH)
        sp.drawEllipse(c, R_IN - 5, R_IN - 5)
        # 羊皮纸下缘微微压暗
        sp.setBrush(PARCH.darker(106))
        sp.drawPath(self._slice_path(c, R_IN - 12, R_IN - 5, 45.0, 135.0))

    @staticmethod
    def _arc_hits(a0: float, a1: float, lo: float, hi: float) -> list[tuple[float, float]]:
        """[a0,a1] 与 [lo,hi] 按 360 环绕求交，返回若干段。"""
        out = []
        for k in (-1, 0, 1):
            s = max(a0, lo + 360 * k)
            e = min(a1, hi + 360 * k)
            if e - s > 0.5:
                out.append((s, e))
        return out

    def _draw_scaled_image(self, p: QPainter, img: QImage, cx: float, cy: float,
                           scale: int) -> None:
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.save()
        p.translate(cx, cy)
        p.scale(self._scale, self._scale)
        p.drawImage(QRectF(-img.width() * scale / 2, -img.height() * scale / 2,
                           img.width() * scale, img.height() * scale), img)
        p.restore()

    def _paint_texts(self, p: QPainter, c: QPointF, span: float) -> None:
        inner_w = (R_IN - 16) * 2
        band_mid = (R_IN + 4 + R_OUT - 12) / 2  # 标签半径随圆环尺寸自适应
        if PIXEL_FAMILY:
            fam = PIXEL_FAMILY_10 or PIXEL_FAMILY
            f10 = QFont(fam)
            f10.setPixelSize(10)
            fm = QFontMetrics(f10)
            # 中心盘两行（2026-11-28 用户定稿）：上行文件名、下行格式。
            # 都用 10px 网格渲染 + 2 倍最近邻放大（20px），比原来单行 24px 小一号。
            avail = (R_IN - 5) * 2 - 20          # 纸盘内可用宽（屏 px）
            elided = fm.elidedText(self._stem, Qt.ElideMiddle, int(avail // 2))
            img_top = render_pixel_text(elided, fam, 10, INK, 1.0)
            img_bot = render_pixel_text(self._ext, fam, 10, INK, 1.0) if self._ext else None
            h1 = img_top.height() * 2
            h2 = img_bot.height() * 2 if img_bot else 0
            gap = 8 if img_bot else 0
            top = c.y() - (h1 + gap + h2) / 2
            self._draw_scaled_image(p, img_top, c.x(), top + h1 / 2, 2)
            if img_bot:
                self._draw_scaled_image(p, img_bot, c.x(), top + h1 + gap + h2 / 2, 2)
            # 扇区标签：10px 网格加粗常态 2 倍（20px），悬停那块 3 倍（30px）。
            # 字距 ≤3 字母 3px / ≥4 字母 2px
            for i, target in enumerate(self._targets):
                grow = self._grow[i] if i < len(self._grow) else 0.0
                mid = math.radians(-90.0 + (i + 0.5) * span)
                rm = band_mid + grow
                lx = c.x() + rm * math.cos(mid)
                ly = c.y() + rm * math.sin(mid)
                text = categories.label_of(target)
                spacing = 3.0 if len(text) <= 3 else 2.0
                img = render_pixel_text(text, fam, 10, LABEL, spacing, bold=True)
                self._draw_scaled_image(p, img, lx, ly, 3 if i == self._hover else 2)
            return
        # 回退：无像素字体时沿用雅黑排版
        p.setFont(self._title_font)
        p.setPen(INK)
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(c.x() - inner_w / 2, c.y() - 10, inner_w, 20), Qt.AlignCenter,
                   fm.elidedText(self._title, Qt.ElideMiddle, int(inner_w)))
        p.setFont(self._font)
        for i, target in enumerate(self._targets):
            grow = self._grow[i] if i < len(self._grow) else 0.0
            mid = math.radians(-90.0 + (i + 0.5) * span)
            rm = band_mid + grow
            lx = c.x() + rm * math.cos(mid)
            ly = c.y() + rm * math.sin(mid)
            p.setPen(LABEL)
            p.drawText(QRectF(lx - 46, ly - 11, 92, 22), Qt.AlignCenter,
                       categories.label_of(target))

    @staticmethod
    def _arc_polyline(c: QPointF, r: float, a0: float, a1: float) -> QPainterPath:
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

    @staticmethod
    def _slice_path(c: QPointF, r_in: float, r_out: float, a0: float, a1: float) -> QPainterPath:
        """Donut slice between two angles in degrees, built from sampled arcs.

        Sampling instead of QPainterPath.arcTo keeps the sweep direction under
        our control: with screen coordinates (y down) an increasing angle runs
        clockwise, which is what the label positions assume.
        """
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


def _short(name: str, limit: int = 18) -> str:
    return name if len(name) <= limit else name[: limit - 1] + "…"
