"""Transparent, never-activating robot window with right-button dragging.

Runs on a fixed 16ms tick so 144Hz and 60Hz monitors behave the same.
Coordinates are treated as physical pixels (PMv2 DPI awareness set at startup).

The window no longer uses WindowTransparentForInput: it must receive right
button events to be draggable. ``WS_EX_NOACTIVATE`` keeps that from stealing
focus from the desktop - clicking the robot must not bring anything forward.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QPointF, Qt, QTimer, QSize
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QWidget

if sys.platform == "win32":
    from ..desktop.win32defs import user32

from .animator import Animator
from .sprites import foot_px, frame_pixmap, sprite_size

TICK_MS = 16


class RobotWindow(QWidget):
    def __init__(self, scale: int = 3, speed: float = 420.0, frame_ms: int = 110,
                 idle_frame_ms: int = 260):
        super().__init__(None)
        self.scale = max(1, scale)
        self.speed = float(speed)
        self.anim = Animator(frame_ms, idle_frame_ms)
        w, h = sprite_size(self.scale)
        self._sprite_w, self._sprite_h = w, h
        # Icon sits directly on top of the head: no overlap, nothing hidden.
        self._sprite_y = self.HELD_SIZE
        self._foot_offset = self._sprite_y + foot_px(self.scale)  # icon strip + foot line
        win_w = max(w, self.HELD_SIZE)
        self.setFixedSize(win_w, h + self.HELD_SIZE + 8 * self.scale)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )

        self._foot = QPointF(0, 0)
        self._target: QPointF | None = None
        self._on_arrive = None
        self._held: QPixmap | None = None
        self._bubble = ""
        self._follow = None   # callback(foot_x, foot_y) - drags the real icon
        self._progress: float | None = None
        self._on_file_drop = None
        self.setAcceptDrops(True)

        # One right button, two gestures: click -> function menu,
        # move past the drag threshold -> reposition the pet.
        # A pending arrival callback means the orchestrator is mid-gesture:
        # dragging would strand it, so refuse (the menu still works).
        self.draggable = True
        self._press_global: QPointF | None = None
        self._dragging = False
        self._drag_moved = False
        self._drag_allowed = False
        self._drag_delta = QPointF(0, 0)
        self._on_drag_end = None
        self._on_context_menu = None
        self.setCursor(Qt.OpenHandCursor)

        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._update_mask()

    def _update_mask(self) -> None:
        """Only the robot's own pixels eat mouse clicks, not the empty strip
        below its feet - otherwise右键桌面 near the pet would grab it."""
        bottom = self.height() if self._bubble else self._foot_offset
        self.setMask(QRegion(0, 0, self.width(), min(bottom, self.height())))

    # ---------- geometry ----------
    def show_at(self, x: float, y: float) -> None:
        self._foot = QPointF(x, y)
        self._place()
        self.show()
        self._keep_no_activate()
        self._timer.start()

    def _keep_no_activate(self) -> None:
        """Clicking the pet must never focus/raise Explorer's desktop behind it."""
        if sys.platform != "win32":
            return
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x80
        hwnd = int(self.winId())
        style = int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
        if not style & WS_EX_NOACTIVATE:
            user32.SetWindowLongPtrW(
                hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
            )

    def _place(self) -> None:
        self.move(round(self._foot.x() - self._sprite_w / 2),
                  round(self._foot.y() - self._foot_offset))

    @property
    def foot(self) -> tuple[int, int]:
        return round(self._foot.x()), round(self._foot.y())

    @property
    def foot_offset(self) -> int:
        """Screen distance from the window's top edge down to the foot line."""
        return self._foot_offset

    # ---------- motion ----------
    def walk_to(self, x: float, y: float, on_arrive=None) -> None:
        target = QPointF(x, y)
        distance = ((target - self._foot).x() ** 2 + (target - self._foot).y() ** 2) ** 0.5
        if distance < 1.5:
            if on_arrive:
                on_arrive()
            return
        self._target = target
        self._on_arrive = on_arrive
        self.anim.set_state("walk")

    def is_walking(self) -> bool:
        return self._target is not None

    def play(self, state: str, duration_ms: int, after=None) -> None:
        self.anim.set_state(state, duration_ms, after)

    def _tick(self) -> None:
        dt = TICK_MS
        if self._target is not None:
            delta = self._target - self._foot
            distance = (delta.x() ** 2 + delta.y() ** 2) ** 0.5
            step = self.speed * dt / 1000.0
            if distance <= step:
                self._foot = self._target
                self._target = None
                self.anim.set_state("idle")
                self._place()
                callback, self._on_arrive = self._on_arrive, None
                if callback:
                    callback()
            else:
                self._foot += delta * (step / distance)
                self._place()
        if self._follow is not None:
            try:
                self._follow(self._foot.x(), self._foot.y())
            except Exception:
                self._follow = None
        self.anim.tick(dt)
        self.update()

    # ---------- right button: click = menu, drag = move ----------
    def set_drag_end_callback(self, callback) -> None:
        """callback(foot_x, foot_y) - called after a real (moved) drag."""
        self._on_drag_end = callback

    def set_context_menu_callback(self, callback) -> None:
        """callback(screen_x, screen_y) - a right-click without a real drag."""
        self._on_context_menu = callback

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.RightButton:
            event.ignore()
            return
        pos = event.globalPosition()
        self._press_global = QPointF(pos.x(), pos.y())
        self._drag_moved = False
        self._drag_delta = self._foot - self._press_global
        # Mid-cleanup drags are refused; the function menu is still available.
        self._drag_allowed = self.draggable and self._on_arrive is None
        self._dragging = self._drag_allowed
        if self._dragging:
            self._target = None
            self.grabMouse()
            self.setCursor(Qt.ClosedHandCursor)
            self.anim.set_state("idle")
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if not self._dragging or self._press_global is None:
            event.ignore()
            return
        pos = event.globalPosition()
        delta = QPointF(pos.x(), pos.y()) - self._press_global
        if not self._drag_moved:
            # A few pixels of hand tremor must still count as a click.
            if abs(delta.x()) + abs(delta.y()) < QApplication.startDragDistance():
                event.accept()
                return
            self._drag_moved = True
            self.set_bubble("")
        self._foot = QPointF(pos.x(), pos.y()) + self._drag_delta
        self._place()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.RightButton or self._press_global is None:
            event.ignore()
            return
        was_dragging = self._dragging
        self._press_global = None
        self._dragging = False
        if was_dragging:
            try:
                self.releaseMouse()
            except Exception:
                pass
        self.setCursor(Qt.OpenHandCursor)
        if was_dragging and self._drag_moved:
            if self._on_drag_end:
                self._on_drag_end(*self.foot)
        elif self._on_context_menu:
            pos = event.globalPosition()
            self._on_context_menu(int(pos.x()), int(pos.y()))
        event.accept()

    # ---------- visuals ----------
    HELD_SIZE = 52  # matches the real desktop icon height (76x52 from LVIR_ICON)

    def set_carry(self, icon: QIcon | None) -> None:
        """Real system icon: trim transparent padding, then scale to HELD_SIZE.

        QFileIconProvider returns a 256px canvas with large transparent margins;
        scaling the canvas keeps the glyph small. Trimming first makes the icon
        actually large on screen.
        """
        if icon is None:
            self._held = None
            return
        raw = icon.pixmap(QSize(256, 256)).toImage().convertToFormat(QImage.Format_ARGB32)
        trimmed = self._trim_transparent(raw)
        self._held = QPixmap.fromImage(trimmed).scaled(
            QSize(self.HELD_SIZE, self.HELD_SIZE),
            Qt.KeepAspectRatio, Qt.SmoothTransformation,
        )

    @staticmethod
    def _trim_transparent(img: QImage) -> QImage:
        """Crop the image to its non-transparent bounding box."""
        w, h = img.width(), img.height()
        bits = img.constBits()
        min_x, min_y, max_x, max_y = w, h, -1, -1
        for y in range(h):
            row = y * img.bytesPerLine()
            for x in range(w):
                if (bits[row + x * 4 + 3] & 0xFF) > 16:
                    if x < min_x:
                        min_x = x
                    if x > max_x:
                        max_x = x
                    if y < min_y:
                        min_y = y
                    if y > max_y:
                        max_y = y
        if max_x < 0:
            return img
        return img.copy(min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)

    def set_follow(self, callback) -> None:
        self._follow = callback

    def clear_follow(self) -> None:
        self._follow = None

    # ---------- drag a file onto the robot ----------
    def set_drop_callback(self, callback) -> None:
        """callback(path, screen_x, screen_y) when a local file is dropped on us."""
        self._on_file_drop = callback

    @staticmethod
    def _first_local_file(mime) -> str | None:
        if mime is None or not mime.hasUrls():
            return None
        for url in mime.urls():
            if url.isLocalFile():
                path = url.toLocalFile()
                if path:
                    return path
        return None

    def dragEnterEvent(self, event) -> None:
        if self._first_local_file(event.mimeData()):
            event.acceptProposedAction()
            self.set_bubble("放到我身上")
            self.play("peek", 900)
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._first_local_file(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self.set_bubble("")

    def dropEvent(self, event) -> None:
        path = self._first_local_file(event.mimeData())
        if not path:
            event.ignore()
            return
        event.acceptProposedAction()
        self.set_bubble("")
        # Qt6 has no globalPosition() on QDropEvent - map the local point.
        g = self.mapToGlobal(event.position().toPoint())
        if self._on_file_drop:
            self._on_file_drop(path, g.x(), g.y())

    # ---------- conversion progress ----------
    def set_progress(self, value: float | None) -> None:
        """0..1 draws a thin bar above the foot line; None hides it."""
        self._progress = None if value is None else max(0.0, min(1.0, float(value)))
        self.update()

    def set_bubble(self, text: str) -> None:
        if text != self._bubble:
            self._bubble = text
            self._update_mask()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        sprite_x = (self.width() - self._sprite_w) // 2
        painter.drawPixmap(sprite_x, self._sprite_y, frame_pixmap(self.anim.state, self.anim.phase, self.scale))

        if self._held is not None:
            # Bottom-align inside the strip so the icon always touches the head,
            # regardless of its aspect ratio.
            x = (self.width() - self._held.width()) // 2
            y = self.HELD_SIZE - self._held.height()
            painter.drawPixmap(x, y, self._held)

        if self._progress is not None:
            from PySide6.QtGui import QColor
            bar_w = max(32, self.width() - 12)
            bar_x = (self.width() - bar_w) // 2
            bar_y = self._foot_offset - 7
            painter.fillRect(bar_x, bar_y, bar_w, 4, QColor(255, 255, 255, 190))
            painter.fillRect(bar_x, bar_y, int(bar_w * self._progress), 4, QColor("#1d9e75"))

        if self._bubble:
            from PySide6.QtGui import QColor, QFont, QFontMetrics
            font = QFont("Microsoft YaHei", 9)
            painter.setFont(font)
            fm = QFontMetrics(font)
            tw = fm.horizontalAdvance(self._bubble)
            bx = max(0, (self.width() - tw) // 2 - 6)
            by = max(0, self.height() - 8 * self.scale)
            painter.fillRect(bx, by, tw + 12, fm.height() + 6, QColor(255, 255, 255, 220))
            painter.setPen(QColor("#3b3527"))
            painter.drawText(bx + 6, by + fm.ascent() + 3, self._bubble)

        painter.end()
