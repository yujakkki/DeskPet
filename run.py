"""DeskPet entry point.

  run.py --walk-demo          walk to the first desktop icon and act (no files moved)
  run.py --walk-demo --x 500 --y 300
  run.py                      full tray app (stage 6)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 上次更新装到一半就退出了？这里接着装完（异常一律吞掉，不拦启动）。
# 必须在导入 petbot.config / petbot.ui 之前跑：那些模块可能正处在半替换状态。
try:
    from petbot.updater import recover_pending
    recover_pending()
except Exception:                     # noqa: BLE001
    pass

from PySide6.QtWidgets import QApplication

from petbot.config import load_settings
from petbot.desktop.win32defs import set_dpi_awareness, user32
from petbot.ui.robot_window import RobotWindow


def demo(settings: dict, args) -> int:
    if args.x is None or args.y is None:
        from petbot.desktop.scan import scan
        plan = scan(settings, want_icons=True)
        feet = [m.foot for m in plan.moves if m.foot]
        if not feet:
            print("桌面上找不到可定位的图标，请用 --x --y 指定目标")
            return 1
        tx, ty = feet[0]
    else:
        tx, ty = args.x, args.y

    fg_before = user32.GetForegroundWindow()
    app = QApplication([])
    bot = RobotWindow(
        scale=settings["bot"]["scale"],
        speed=settings["bot"]["speed_px_per_sec"],
        frame_ms=settings["bot"]["frame_ms"],
    )
    start_x = max(80, tx - 500)
    bot.show_at(start_x, ty)
    ex_style = int(user32.GetWindowLongPtrW(int(bot.winId()), -20))
    print(f"目标脚点=({tx},{ty})  起点=({start_x},{ty})  设备像素比={app.primaryScreen().devicePixelRatio()}")
    print(f"WS_EX_TRANSPARENT(鼠标穿透)={bool(ex_style & 0x20)}  WS_EX_NOACTIVATE={bool(ex_style & 0x08000000)}")

    bot.walk_to(tx, ty, on_arrive=lambda: (
        bot.play("pick", 420, lambda: bot.play("put", 360, app.quit))
    ))
    from PySide6.QtCore import QTimer
    QTimer.singleShot(15000, app.quit)
    app.exec()
    fg_after = user32.GetForegroundWindow()
    print(f"前台窗口 前=0x{fg_before:X} 后=0x{fg_after:X}  "
          f"{'未抢焦点 OK' if fg_before == fg_after else '焦点发生变化'}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="DeskPet")
    parser.add_argument("--walk-demo", action="store_true", help="只走路表演，不移动文件")
    parser.add_argument("--x", type=int)
    parser.add_argument("--y", type=int)
    parser.add_argument("--smoke", action="store_true", help="启动托盘 2.5 秒后自动退出，用于验收")
    parser.add_argument("--restart", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    settings = load_settings()
    if args.walk_demo:
        return demo(settings, args)
    if args.smoke:
        from PySide6.QtCore import QTimer
        from petbot.app import DeskPetApp
        set_dpi_awareness()
        qapp = QApplication([])
        qapp.setQuitOnLastWindowClosed(False)
        app = DeskPetApp(qapp)
        QTimer.singleShot(2500, app.quit)
        return qapp.exec()
    from petbot.app import main as tray_main
    # --restart：旧进程还在退出，单实例锁要等它放掉（最多 10 秒）
    return tray_main(retries=100 if args.restart else 0)


if __name__ == "__main__":
    raise SystemExit(main())
