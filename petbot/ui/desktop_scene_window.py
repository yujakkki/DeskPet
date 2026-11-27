"""【已废弃 2026-11-27】阶段 A 早期原型：Qt 版纯色桌面画布。

**不要再接这个模块。** Qt 建窗时无法指定 `WS_EX_LAYERED`，而这是本机能上屏的
唯一前提（理由见 `petbot/desktop/wallpaper_layer.py` 模块注释）。本文件保留
只为记录「Qt 这条路走不通」这一结论，以及 `SetWinEventHook` 守层级的写法可以借用。

替代品：`petbot/desktop/wallpaper_layer.py`（ctypes 自建窗口 + Pillow 图 + GDI BitBlt）。

--- 以下为原文 ---

阶段 A 原型：一块挂在桌面图标下方的纯色画布。

现在只验证一件事 —— **窗口能不能稳稳待在图标层下面**。所以它不读场、
不画沙滩，只填一块带明显标记的纯色，方便肉眼判断：

  · 图标和图标文字必须清楚压在这块色块上
  · 色块左上角的十字标记必须正好落在屏幕 (0,0)
  · 桌面右键菜单、框选、拖动图标全部照常

真正的场景绘制在阶段 B 接进来，那时只需要替换 ``paintEvent``。
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..applog import log
from ..desktop.win32defs import (
    EVENT_OBJECT_CREATE, EVENT_OBJECT_DESTROY, EVENT_OBJECT_REORDER,
    EVENT_OBJECT_SHOW, WINEVENTPROC, user32,
)
from ..desktop.window_host import DesktopWindowHost, explain_host

WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002


class DesktopSceneWindow(QWidget):
    """无边框、无任务栏入口、不抢焦点的整屏画布。"""

    def __init__(self, screen_rect: tuple[int, int, int, int], color: str = "#1d9e75"):
        super().__init__(None)
        self.screen_rect = screen_rect
        self._color = QColor(color)
        left, top, right, bottom = screen_rect
        self.setFixedSize(right - left, bottom - top)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        # 注意：绝不能设 WA_TranslucentBackground —— 这是一块不透明画布。
        self.move(left, top)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, self._color)

        # 网格：每 100px 一根细线，用来判断是否整体偏移
        pen = QPen(QColor(255, 255, 255, 46))
        pen.setWidth(1)
        painter.setPen(pen)
        for x in range(0, rect.width(), 100):
            painter.drawLine(x, 0, x, rect.height())
        for y in range(0, rect.height(), 100):
            painter.drawLine(0, y, rect.width(), y)

        # 左上角十字：必须正好在屏幕原点
        pen = QPen(QColor(255, 92, 92), 3)
        painter.setPen(pen)
        painter.drawLine(0, 0, 140, 0)
        painter.drawLine(0, 0, 0, 140)
        painter.drawLine(140, 0, 120, 20)
        painter.drawLine(0, 140, 20, 120)

        # 四角标记：判断窗口是否被裁掉
        pen = QPen(QColor(255, 214, 102), 4)
        painter.setPen(pen)
        for cx, cy, dx, dy in (
            (rect.width() - 1, 0, -1, 1),
            (rect.width() - 1, rect.height() - 1, -1, -1),
            (0, rect.height() - 1, 1, -1),
        ):
            painter.drawLine(cx, cy, cx + dx * 90, cy)
            painter.drawLine(cx, cy, cx, cy + dy * 90)

        painter.setPen(QColor(255, 255, 255, 210))
        painter.setFont(QFont("Microsoft YaHei", 15))
        painter.drawText(
            QRect(0, 0, rect.width(), rect.height()),
            Qt.AlignCenter,
            "SeaPet · 阶段 A 纯色原型\n图标应压在这块色块之上",
        )
        painter.end()


class SceneLayer(QObject):
    """管住这块画布：挂载、守层级、Explorer 重启后报告丢失。"""

    lost = Signal(str)

    VERIFY_EVERY_MS = 2000

    def __init__(self, screen_rect: tuple[int, int, int, int],
                 layered: bool = False, color: str = "#1d9e75"):
        super().__init__(None)
        self.screen_rect = screen_rect
        self.layered = layered
        self.color = color
        self.window: DesktopSceneWindow | None = None
        self.host = DesktopWindowHost(layered=layered, logger=log)
        self._hook = None
        self._proc = None
        self._dirty = False
        self._ticks = 0

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._tick)

    # ---------- 启动 / 停止 ----------
    def start(self) -> bool:
        log("scene", f"宿主快照：{explain_host()}")
        self.window = DesktopSceneWindow(self.screen_rect, self.color)
        self.window.show()
        # show() 之后再挂：先让 Qt 把 HWND 建好，避免它自己再改一次几何
        result = self.host.attach(int(self.window.winId()), self.screen_rect)
        log("scene", f"挂载结果 ok={int(result.ok)} layered={int(result.layered)} "
                     f"本地矩形={result.local_rect} {result.note}")
        ok, reason = self.host.verify()
        log("scene", f"挂载后校验 ok={int(ok)} {reason}")
        self._install_hook()
        self.timer.start()
        return result.ok and ok

    def stop(self) -> None:
        self.timer.stop()
        self._remove_hook()
        if self.window is not None:
            self.host.detach()
            self.window.hide()
            self.window.deleteLater()
            self.window = None
        log("scene", "已停止")

    # ---------- 层级监视 ----------
    def _install_hook(self) -> None:
        """Explorer 里窗口重排/新建时只置一个脏标记，别的什么都不做。

        SetWinEventHook 的回调跑在装钩子的线程消息循环里，这里绝不能在回调
        里调 Win32 —— 置位就好，真正处理交给定时器。
        """
        try:
            progman = self.host.layers.progman if self.host.layers else 0
            if not progman:
                return
            import ctypes
            from ctypes import wintypes

            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(progman, ctypes.byref(pid))

            def _on_event(_hook, _event, _hwnd, _id_obj, _id_child, _thread, _ms):
                self._dirty = True

            self._proc = WINEVENTPROC(_on_event)
            self._hook = user32.SetWinEventHook(
                EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW, None, self._proc,
                pid.value, 0, WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
            )
            # 顺手覆盖 reorder：CREATE..SHOW 不包含 0x8004
            self._hook2 = user32.SetWinEventHook(
                EVENT_OBJECT_REORDER, EVENT_OBJECT_REORDER, None, self._proc,
                pid.value, 0, WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
            )
            log("scene", f"事件钩子安装 hook=0x{(self._hook or 0):X} hook2=0x{(self._hook2 or 0):X}")
        except Exception as exc:      # 钩子只是加速器，失败不影响轮询兜底
            log("scene", f"事件钩子安装失败，回落到轮询：{type(exc).__name__}: {exc}")

    def _remove_hook(self) -> None:
        for attr in ("_hook", "_hook2"):
            handle = getattr(self, attr, None)
            if handle:
                user32.UnhookWinEvent(handle)
                setattr(self, attr, None)

    def _tick(self) -> None:
        self._ticks += 1
        if self.window is None:
            return
        hwnd = int(self.window.winId())
        if not user32.IsWindow(hwnd):
            log("scene", "画布 HWND 已失效——Explorer 重启会连带销毁子窗口")
            self.timer.stop()
            self._remove_hook()
            self.lost.emit("hwnd 失效")
            return

        if self._dirty:
            self._dirty = False
            self.host.repair()
            return

        if self._ticks % (self.VERIFY_EVERY_MS // 500) == 0:
            ok, reason = self.host.verify()
            if not ok:
                log("scene", f"校验失败：{reason}")
                self.host.repair()
                ok2, reason2 = self.host.verify()
                log("scene", f"修复后 ok={int(ok2)} {reason2}")
