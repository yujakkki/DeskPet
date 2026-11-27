# -*- coding: utf-8 -*-
"""阶段 A 关键实验：Progman 子窗口到底怎么才能画出来。

同一块画布依次试四种组合，每种都真实抓屏并读中心像素，判断“有没有画上去”：

  plain        普通 WS_CHILD 子窗口（理想方案）
  plain+redraw 普通子窗口 + 强制 RedrawWindow
  layered      WS_EX_LAYERED + SetLayeredWindowAttributes(255)
  layered+redraw

    .venv\\Scripts\\python.exe tools\\probe_paint_modes.py
"""
from __future__ import annotations

import ctypes
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import ImageGrab  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from petbot.applog import log  # noqa: E402
from petbot.desktop.win32defs import (  # noqa: E402
    RDW_ALLCHILDREN, RDW_ERASE, RDW_INVALIDATE, RDW_UPDATENOW, RECT,
    set_dpi_awareness, user32,
)
from petbot.desktop.window_host import DesktopWindowHost, children_in_z_order, class_name  # noqa: E402
from tools.shot_desktop import SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, covering_windows, u  # noqa: E402

MAGENTA = "#ff00ff"
CX, CY = 960, 540


class Block(QWidget):
    def __init__(self):
        super().__init__(None)
        self.setFixedSize(1920, 1080)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.paints = 0

    def paintEvent(self, _event):
        from PySide6.QtGui import QColor, QPainter
        self.paints += 1
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(MAGENTA))
        p.end()


def center_pixel(path: Path) -> tuple[int, int, int]:
    im = ImageGrab.grab(bbox=(CX - 3, CY - 3, CX + 3, CY + 3), all_screens=True).convert("RGB")
    return im.getpixel((3, 3))


def printwindow(hwnd: int) -> tuple[int, int, int]:
    """读窗口自己的表面（不经合成器）。用来区分“没画”和“被盖住”。"""
    import ctypes
    from ctypes import wintypes

    gdi = ctypes.WinDLL("gdi32")
    uu = ctypes.WinDLL("user32")
    hdc_win = uu.GetWindowDC(hwnd)
    if not hdc_win:
        return (-1, -1, -1)
    hdc = gdi.CreateCompatibleDC(hdc_win)
    bmp = gdi.CreateCompatibleBitmap(hdc_win, 8, 8)
    gdi.SelectObject(hdc, bmp)
    uu.PrintWindow(hwnd, hdc, 2)  # PW_RENDERFULLCONTENT
    px = gdi.GetPixel(hdc, 4, 4)
    gdi.DeleteObject(bmp)
    gdi.DeleteDC(hdc)
    uu.ReleaseDC(hwnd, hdc_win)
    return (px & 0xFF, (px >> 8) & 0xFF, (px >> 16) & 0xFF)


def sample(name: str, layered: bool, redraw: bool) -> dict:
    block = Block()
    block.show()
    app = QApplication.instance()
    app.processEvents()

    hwnd = int(block.winId())
    host = DesktopWindowHost(layered=layered, logger=log)
    res = host.attach(hwnd, (0, 0, 1920, 1080))
    app.processEvents()
    time.sleep(0.6)
    app.processEvents()

    before = center_pixel(Path("preview/_probe.png"))

    if redraw:
        user32.RedrawWindow(
            hwnd, None, None,
            RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_UPDATENOW,
        )
        block.update()
        app.processEvents()
        time.sleep(0.4)
        app.processEvents()

    rgb = center_pixel(Path("preview/_probe.png"))
    ok, reason = host.verify()
    order = " / ".join(f"{class_name(h)}" for h in children_in_z_order(host.layers.host))
    painted = rgb[0] > 200 and rgb[1] < 60 and rgb[2] > 200

    out = {
        "mode": name,
        "attach": res.ok,
        "healthy": ok,
        "reason": reason,
        "paints": block.paints,
        "center_before": before,
        "center_after": rgb,
        "painted": painted,
        "zstack": order,
    }
    surface = printwindow(hwnd)
    print(f"{name:14s} attach={int(res.ok)} healthy={int(ok)} paints={block.paints:3d} "
          f"屏幕前={before} 屏幕后={rgb} 窗口表面={surface} -> "
          f"屏幕{'有' if painted else '无'} / 表面{'有' if surface[0] > 200 and surface[1] < 60 else '无'}")

    host.detach()
    block.hide()
    block.deleteLater()
    app.processEvents()
    time.sleep(0.3)
    return out


def main() -> int:
    set_dpi_awareness()
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)

    targets = covering_windows(280, 200)
    print(f"临时最小化 {len(targets)} 个遮挡窗口")
    for hwnd, _z in targets:
        u.ShowWindow(hwnd, SW_MINIMIZE)
    time.sleep(1.2)

    results = []
    for name, layered, redraw in (
        ("plain", False, False),
        ("plain+redraw", False, True),
        ("layered", True, False),
        ("layered+redraw", True, True),
    ):
        try:
            results.append(sample(name, layered, redraw))
        except Exception as exc:
            print(f"{name}: 失败 {type(exc).__name__}: {exc}")
        time.sleep(0.5)

    for hwnd, zoomed in targets:
        u.ShowWindow(hwnd, SW_MAXIMIZE if zoomed else SW_RESTORE)

    print("\n=== 汇总 ===")
    for r in results:
        print(f"{r['mode']:14s} painted={int(r['painted'])} paints={r['paints']} z={r['zstack']}")

    ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).save("preview/_probe_end.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
