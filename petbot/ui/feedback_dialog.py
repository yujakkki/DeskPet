# -*- coding: utf-8 -*-
"""反馈 bug 对话框：写一段描述 → 自动附上环境信息 → 发到作者邮箱。

视觉与设置窗口同源（小丑牌骨架 + 星露谷配色、像素字），所以直接复用
`settings_window` 里的常量与自绘控件，不另造一套。
输入框用 QTextEdit（中文输入法 / 光标 / 选区必须原生），只做了三件事：
换 Fusion Pixel 字体、关抗锯齿、把纸白底色和像素边框换成项目配色。
"""
from __future__ import annotations

import threading
import webbrowser

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QTextEdit, QWidget

from .. import feedback as fb
from ..convert import ring as _ring
from .settings_window import (CUT, DEEP, FRAME, G_BODY, G_TITLE, LINE, PAD,
                              PAPER, S_BODY, S_TITLE, TITLE_H, WOOD,
                              PixelButton, PxLabel, pixel_rect, text_image)

WIN_W, WIN_H = 560, 500
TEXT_TOP = FRAME + TITLE_H + PAD          # 76
INNER_X = FRAME + PAD
INNER_W = WIN_W - 2 * (FRAME + PAD)
EDIT_TOP = TEXT_TOP + 32
EDIT_H = 196


class PixelEdit(QTextEdit):
    """纸白底 + 像素边框的输入框；文字走 Fusion Pixel，关抗锯齿。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QTextEdit.NoFrame)
        self.setStyleSheet("background: transparent;")
        self.setViewportMargins(10, 8, 10, 8)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setPlaceholderText(
            "例：整理到一半，机器人停在屏幕中间不动了。\n"
            "再补一句怎么操作的、你看到什么。")
        pal = self.palette()
        pal.setColor(QPalette.Base, QColor(PAPER))
        pal.setColor(QPalette.Text, QColor(DEEP))
        pal.setColor(QPalette.PlaceholderText, QColor(LINE))
        pal.setColor(QPalette.Highlight, QColor(LINE))
        pal.setColor(QPalette.HighlightedText, QColor(DEEP))
        self.setPalette(pal)
        _ring._load_pixel_fonts()
        fam = _ring.PIXEL_FAMILY_10 or _ring.PIXEL_FAMILY
        if fam:
            f = QFont(fam)
            f.setPixelSize(16)
            f.setStyleStrategy(QFont.NoAntialias)
            self.setFont(f)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        r = self.rect()
        pixel_rect(p, r.x(), r.y(), r.width(), r.height(),
                   [(0, DEEP), (2, WOOD), (4, PAPER)], 8)
        p.end()
        super().paintEvent(e)


class FeedbackDialog(QWidget):
    """单例对话框：描述 + 自动环境信息 + 发送。"""

    _done = Signal(bool, str)

    def __init__(self, app):
        super().__init__(None, Qt.Window)
        self._app = app
        self._drag: QPoint | None = None
        self._sending = False
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(WIN_W, WIN_H)

        close = PixelButton("×")
        close.setFixedSize(28, 28)
        close.move(WIN_W - FRAME - 38, FRAME + 9)
        close.setParent(self)
        close.clicked.connect(self.close)

        self._label = PxLabel("发生了什么 / 怎么复现", DEEP, G_BODY, S_BODY)
        self._label.move(INNER_X, TEXT_TOP)
        self._label.setParent(self)

        self._edit = PixelEdit(self)
        self._edit.setGeometry(INNER_X, EDIT_TOP, INNER_W, EDIT_H)

        self._hint = PxLabel("", WOOD, 12, 1)
        self._hint.move(INNER_X, EDIT_TOP + EDIT_H + 12)
        self._hint.setParent(self)

        self._hint2 = PxLabel("", WOOD, 12, 1)
        self._hint2.move(INNER_X, EDIT_TOP + EDIT_H + 34)
        self._hint2.setParent(self)

        by = WIN_H - FRAME - PAD - 46
        self._send = PixelButton("发送到邮箱", fill=True)
        self._send.setFixedSize(150, 44)
        self._send.move(INNER_X, by)
        self._send.setParent(self)
        self._send.clicked.connect(self._on_send)

        copy = PixelButton("复制信息")
        copy.setFixedSize(110, 44)
        copy.move(INNER_X + 162, by)
        copy.setParent(self)
        copy.clicked.connect(self._on_copy)

        self._github = PixelButton("去 GitHub")
        self._github.setFixedSize(118, 44)
        self._github.move(INNER_X + 284, by)
        self._github.setParent(self)
        self._github.clicked.connect(self._on_github)

        self._status = PxLabel("", DEEP, 12, 1)
        self._status.move(INNER_X, by + 52)
        self._status.setParent(self)

        self._done.connect(self._on_done)

    # ------------------------------------------------------------ 外部
    def refresh(self) -> None:
        """每次打开重新采集：版本/系统/日志可能都变了。"""
        stats = getattr(getattr(self._app, "scene", None), "stats", None)
        env = fb.collect(getattr(self._app, "settings", {}), stats)
        self._text = env
        addr = fb.email_of(getattr(self._app, "settings", {}))
        self._hint.setText(f"自动附带：{env.splitlines()[1][2:]}")
        self._hint2.setText(f"还会带上系统与场景日志尾巴，不含文件名 → {addr}"
                            if addr else "还没配置收件邮箱（config/settings.json）")
        self._github.setVisible(bool(fb.issue_url(getattr(self._app, "settings", {}))))
        self._status.setText("")
        self._sending = False
        self._send.setEnabled(True)

    def showEvent(self, e):
        super().showEvent(e)
        self._edit.setFocus()

    # ------------------------------------------------------------ 动作
    def _draft(self) -> str:
        return self._edit.toPlainText().strip()

    def _env(self) -> str:
        stats = getattr(getattr(self._app, "scene", None), "stats", None)
        return fb.collect(getattr(self._app, "settings", {}), stats)

    def _on_send(self) -> None:
        if self._sending:
            return
        settings = getattr(self._app, "settings", {})
        stats = getattr(getattr(self._app, "scene", None), "stats", None)

        if fb.smtp_config() is None:
            # 分发版没有 .env：退回复制 + 打开邮件客户端，别让按钮变哑巴
            QApplication.clipboard().setText(fb.compose(self._draft(), settings, stats))
            url = fb.mailto_url(settings, self._env())
            if url:
                webbrowser.open(url)
            self._status.setText("已复制，粘进邮件里发送")
            return

        self._sending = True
        self._send.setEnabled(False)
        self._status.setText("正在发送…")
        draft = self._draft()

        def work():
            ok, msg = fb.send_report(draft, settings, stats)
            self._done.emit(ok, msg)

        threading.Thread(target=work, daemon=True).start()

    def _on_done(self, ok: bool, msg: str) -> None:
        self._sending = False
        self._send.setEnabled(True)
        self._status.setText(msg if len(msg) <= 30 else msg[:30])
        if ok:
            self._edit.clear()

    def _on_copy(self) -> None:
        settings = getattr(self._app, "settings", {})
        stats = getattr(getattr(self._app, "scene", None), "stats", None)
        QApplication.clipboard().setText(fb.compose(self._draft(), settings, stats))
        self._status.setText("已复制，可粘到任意地方")

    def _on_github(self) -> None:
        url = fb.issue_url(getattr(self._app, "settings", {}))
        if url:
            webbrowser.open(url)

    # ------------------------------------------------------------ 窗口
    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < FRAME + TITLE_H:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        w, h = self.width(), self.height()
        pixel_rect(p, 0, 0, w, h,
                   [(0, DEEP), (4, WOOD), (14, LINE), (FRAME, PAPER)], CUT)
        pixel_rect(p, FRAME, FRAME, w - 2 * FRAME, TITLE_H,
                   [(0, WOOD)], CUT - 8)
        p.fillRect(FRAME, FRAME + TITLE_H - 3, w - 2 * FRAME, 3, QColor(DEEP))
        for x0 in (FRAME + 6, w - FRAME - 16):
            p.fillRect(x0, FRAME + 8, 10, 3, QColor(PAPER))
            p.fillRect(x0, FRAME + 8, 3, 16, QColor(PAPER))
        tr = QRect(FRAME, FRAME, w - 2 * FRAME, TITLE_H - 3)
        img_sh = text_image("反馈 bug", DEEP, G_TITLE, S_TITLE)
        img = text_image("反馈 bug", PAPER, G_TITLE, S_TITLE)
        x0 = tr.center().x() - img.width() // 2
        y0 = tr.center().y() - img.height() // 2
        for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3)):
            p.drawImage(x0 + dx, y0 + dy, img_sh)
        p.drawImage(x0, y0, img)
