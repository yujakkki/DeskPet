# -*- coding: utf-8 -*-
"""更新装好后的像素小窗：现在重启 / 稍后。

视觉与设置窗口同源（小丑牌骨架 + 星露谷配色、像素字），直接复用
`settings_window` 的常量与自绘控件，不另造一套。

预览（不启动桌宠、不碰真实更新）：
    .venv\\Scripts\\python.exe -m petbot.ui.update_dialog 1.2
    .venv\\Scripts\\python.exe -m petbot.ui.update_dialog 1.2 --shot out.png
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QDialog

from .settings_window import (CUT, DEEP, FRAME, G_BODY, G_TITLE, LINE, PAD, PAPER,
                              S_BODY, S_TITLE, TITLE_H, WOOD, PixelButton, PxLabel,
                              pixel_rect, text_image)

WIN_W, WIN_H = 560, 330
INNER_X = FRAME + PAD
INNER_W = WIN_W - 2 * (FRAME + PAD)
TEXT_TOP = FRAME + TITLE_H + PAD + 10


class UpdateDialog(QDialog):
    """`exec()` 后读对应标志：

    - `mode="restart"`：`restart=True` 表示用户选了现在重启。
    - `mode="download"`：`download=True` 表示用户选了现在下载。
    """

    def __init__(self, version: str, mode: str = "restart", parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(WIN_W, WIN_H)
        self._drag: QPoint | None = None
        self._mode = mode
        self.restart = False
        self.download = False

        if mode == "download":
            line1, line2, line3 = (f"发现新版本 {version}", "要现在下载吗？",
                                   "下载完会问你是否重启")
            go_text = "下载"
        else:
            line1, line2, line3 = ("新版 %s 已装好" % version, "重启后生效",
                                   "被替换的旧文件留在 state/update/ 下")
            go_text = "现在重启"

        self._line1 = PxLabel(line1, DEEP, G_BODY, S_BODY)
        self._line1.move(INNER_X, TEXT_TOP)
        self._line1.setParent(self)

        self._line2 = PxLabel(line2, WOOD, G_BODY, S_BODY)
        self._line2.move(INNER_X, TEXT_TOP + 46)
        self._line2.setParent(self)

        self._line3 = PxLabel(line3, WOOD, 12, 1)
        self._line3.move(INNER_X, TEXT_TOP + 92)
        self._line3.setParent(self)

        by = WIN_H - FRAME - PAD - 46
        self._go = PixelButton(go_text, fill=True)
        self._go.setFixedSize(150, 44)
        self._go.move(INNER_X, by)
        self._go.setParent(self)
        self._go.clicked.connect(self._on_go)

        self._later = PixelButton("稍后")
        self._later.setFixedSize(110, 44)
        self._later.move(INNER_X + 162, by)
        self._later.setParent(self)
        self._later.clicked.connect(self.reject)

    def _on_go(self) -> None:
        if self._mode == "download":
            self.download = True
        else:
            self.restart = True
        self.accept()

    # ------------------------------------------------------------ 窗口
    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.reject()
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
        img_sh = text_image("更新", DEEP, G_TITLE, S_TITLE)
        img = text_image("更新", PAPER, G_TITLE, S_TITLE)
        x0 = tr.center().x() - img.width() // 2
        y0 = tr.center().y() - img.height() // 2
        for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3)):
            p.drawImage(x0 + dx, y0 + dy, img_sh)
        p.drawImage(x0, y0, img)


def ask_restart(version: str) -> bool:
    """弹窗问一句；True = 现在重启。"""
    dlg = UpdateDialog(version)
    dlg.exec()
    return bool(dlg.restart)


def ask_download(version: str) -> bool:
    """发现新版本时弹窗；True = 现在下载。"""
    dlg = UpdateDialog(version, mode="download")
    dlg.exec()
    return bool(dlg.download)


def main() -> None:
    import sys
    from pathlib import Path

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    version = next((a for a in sys.argv[1:] if not a.startswith("-")), "1.2")
    mode = "download" if "--download" in sys.argv else "restart"
    if "--shot" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--shot") + 1])
        dlg = UpdateDialog(version, mode=mode)
        dlg.show()

        def snap():
            dlg.grab().save(str(out))
            app.quit()

        QTimer.singleShot(300, snap)
        app.exec()
        print(f"截图已存 {out}")
        return
    dlg = UpdateDialog(version, mode=mode)
    dlg.show()
    app.exec()


if __name__ == "__main__":
    main()
