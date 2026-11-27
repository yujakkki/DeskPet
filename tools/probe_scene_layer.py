# -*- coding: utf-8 -*-
"""阶段 A 验收探针：把纯色画布挂到桌面图标下方，并持续核对层级。

    .venv\\Scripts\\python.exe tools\\probe_scene_layer.py                 # 非 layered，600 秒
    .venv\\Scripts\\python.exe tools\\probe_scene_layer.py --layered        # layered 对照
    .venv\\Scripts\\python.exe tools\\probe_scene_layer.py --seconds 1800   # 30 分钟稳定性
    .venv\\Scripts\\python.exe tools\\probe_scene_layer.py --check          # 只读一次当前层级

运行期间请照常操作桌面：单击/双击图标、框选、拖图标、开关开始菜单。
Ctrl+C 或 --seconds 到时结束；结束时会把窗口从 Progman 摘下来。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from petbot.applog import log  # noqa: E402
from petbot.desktop.win32defs import RECT, set_dpi_awareness, user32  # noqa: E402
from petbot.desktop.window_host import (  # noqa: E402
    children_in_z_order, class_name, explain_host, find_desktop_layers, window_rect,
)


def check() -> int:
    """只读诊断：宿主结构 + 每块 Progman 子窗口的 Z 序。"""
    print(explain_host())
    layers = find_desktop_layers()
    print("\nProgman 子窗口（0 = 最上）：")
    for i, h in enumerate(children_in_z_order(layers.host)):
        print(f"  [{i}] {class_name(h)!r:24s} hwnd=0x{h:X} rect={window_rect(h)}")
    print("\n屏幕矩形：")
    for left, top, right, bottom in primary_rects():
        print(f"  ({left},{top},{right},{bottom})  {right - left}x{bottom - top}")
    return 0


def primary_rects() -> list[tuple[int, int, int, int]]:
    """每块显示器的物理矩形（含负坐标）。"""
    from petbot.desktop.win32defs import MONITORENUMPROC, MONITORINFO

    out: list[tuple[int, int, int, int]] = []

    @MONITORENUMPROC
    def cb(hmon, _hdc, _rc, _data):
        info = MONITORINFO()
        info.cbSize = __import__("ctypes").sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, __import__("ctypes").byref(info)):
            r = info.rcMonitor
            out.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, cb, 0)
    return out


def run(args) -> int:
    from petbot.ui.desktop_scene_window import SceneLayer

    rects = primary_rects()
    if not rects:
        print("找不到显示器")
        return 1
    # 阶段 A 只做一块屏：挑包含屏幕原点 (0,0) 的那块，也就是主屏。
    primary = next((r for r in rects if r[0] <= 0 < r[2] and r[1] <= 0 < r[3]), rects[0])
    print(f"目标屏幕矩形 {primary}（共 {len(rects)} 块屏）")

    set_dpi_awareness()
    qapp = QApplication([])
    qapp.setQuitOnLastWindowClosed(False)

    layer = SceneLayer(primary, layered=args.layered, color=args.color)
    started = time.time()
    layer.lost.connect(lambda why: (log("probe", f"画布丢失：{why}"), qapp.quit()))
    ok = layer.start()
    print(f"挂载 {'成功' if ok else '失败'}    layered={args.layered}")

    def status() -> None:
        if layer.window is None:
            return
        healthy, reason = layer.host.verify()
        log("probe", f"t={int(time.time() - started)}s healthy={int(healthy)} {reason}")

    tick = QTimer()
    tick.setInterval(5000)
    tick.timeout.connect(status)
    tick.start()

    QTimer.singleShot(args.seconds * 1000, qapp.quit)

    def bye() -> None:
        layer.stop()

    qapp.aboutToQuit.connect(bye)
    code = qapp.exec()
    log("probe", f"退出，运行 {int(time.time() - started)} 秒")
    return code


def main() -> int:
    ap = argparse.ArgumentParser(description="阶段 A：桌面图标下方纯色画布")
    ap.add_argument("--check", action="store_true", help="只读打印层级，不建窗口")
    ap.add_argument("--layered", action="store_true", help="启用 WS_EX_LAYERED")
    ap.add_argument("--seconds", type=int, default=600)
    ap.add_argument("--color", default="#1d9e75")
    args = ap.parse_args()
    if args.check:
        set_dpi_awareness()
        return check()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
