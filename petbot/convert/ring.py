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

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen,
                           QPolygonF)
from PySide6.QtWidgets import QWidget

from . import categories

if sys.platform == "win32":
    from ..desktop.win32defs import user32

R_OUT = 130
R_IN = 74
PAD = 14
AUTO_CLOSE_MS = 12_000
HOVER_GROW = 7.0
HOVER_TICK_MS = 16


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

    # ---------- api ----------
    def open_at(self, gx: int, gy: int, filename: str, targets: list[str],
                color: str, note: str = "") -> None:
        self._title = _short(filename)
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
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = self._center
        span = self._slice_span()

        p.save()
        p.translate(c)
        p.scale(self._scale, self._scale)
        p.translate(-c)

        # backing disc
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(60, 52, 137, 216))
        p.drawEllipse(c, R_OUT + 2, R_OUT + 2)

        # every slice first, so no slice can paint over a neighbour's label
        for i, _target in enumerate(self._targets):
            grow = self._grow[i] if i < len(self._grow) else 0.0
            a0 = -90.0 + i * span + 1.2
            a1 = -90.0 + (i + 1) * span - 1.2
            path = self._slice_path(c, R_IN + grow, R_OUT + grow, a0, a1)
            p.setBrush(self._colors[i])
            hot = i == self._hover
            p.setPen(QPen(QColor("#fffdf8") if hot else QColor(60, 52, 137, 150),
                          2.2 if hot else 1.4))
            p.drawPath(path)

        # then the labels, on the slice mid-line
        p.setFont(self._font)
        for i, target in enumerate(self._targets):
            grow = self._grow[i] if i < len(self._grow) else 0.0
            mid = math.radians(-90.0 + (i + 0.5) * span)
            rm = (R_IN + R_OUT) / 2 + grow
            lx = c.x() + rm * math.cos(mid)
            ly = c.y() + rm * math.sin(mid)
            p.setPen(QColor("#ffffff"))
            p.drawText(QRectF(lx - 46, ly - 11, 92, 22), Qt.AlignCenter,
                       categories.label_of(target))

        # centre plate
        p.setPen(QPen(QColor("#3c3489"), 1.5))
        p.setBrush(QColor("#fffdf8"))
        p.drawEllipse(c, R_IN - 4, R_IN - 4)

        inner_w = (R_IN - 14) * 2
        p.setFont(self._title_font)
        p.setPen(QColor("#2c2c2a"))
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(c.x() - inner_w / 2, c.y() - 32, inner_w, 20), Qt.AlignCenter,
                   fm.elidedText(self._title, Qt.ElideMiddle, int(inner_w)))
        if self._sub:
            p.setFont(self._small)
            p.setPen(QColor("#993c1d"))
            p.drawText(QRectF(c.x() - inner_w / 2, c.y() - 10, inner_w, 18), Qt.AlignCenter, self._sub)
        p.setFont(self._small)
        p.setPen(QColor("#888780"))
        p.drawText(QRectF(c.x() - inner_w / 2, c.y() + 12, inner_w, 18), Qt.AlignCenter, "Esc 取消")
        p.restore()
        p.end()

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
