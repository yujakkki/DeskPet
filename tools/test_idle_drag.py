"""Headless regression: idle frames, phase wrapping and right-button drag.

No desktop icons are touched. Run:
    .venv\\Scripts\\python.exe tools/test_idle_drag.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from petbot.ui.animator import Animator  # noqa: E402
from petbot.ui.robot_window import RobotWindow  # noqa: E402
from petbot.ui.sprites import STATE_FRAMES, frame_pixmap  # noqa: E402


def check_frames(app) -> None:
    assert STATE_FRAMES["idle"] == 3, "idle should have 3 frames"
    keys = [frame_pixmap("idle", i, 2).cacheKey() for i in range(6)]
    assert keys == [keys[0], keys[1], keys[2]] * 2, f"idle loop broken: {keys}"
    assert len(set(keys[:3])) == 3, "idle frames must be visibly different"
    walk_keys = [frame_pixmap("walk", i, 2).cacheKey() for i in (0, 1, 2, 3)]
    assert walk_keys == [walk_keys[0], walk_keys[1]] * 2, "walk must wrap to 0/1"
    for state in STATE_FRAMES:
        pm = frame_pixmap(state, 0, 2)
        assert pm.width() == 64 and pm.height() == 112, (state, pm.size())
    print("[OK] 帧循环：idle 3 帧 + walk 回卷正常")


def check_animator() -> None:
    a = Animator(frame_ms=90, idle_frame_ms=260)
    a.tick(540)
    assert a.phase == 2, f"idle 540ms should be frame 2, got {a.phase}"
    a.set_state("walk")
    assert a.phase == 0, "state switch must reset the frame clock"
    a.tick(270)
    assert a.phase == 3, f"walk 270ms should be frame 3, got {a.phase}"
    print("[OK] 状态切换重置相位，idle/walk 各自帧速")


def check_drag(app) -> None:
    bot = RobotWindow(scale=2, speed=900, frame_ms=90, idle_frame_ms=260)
    bot._keep_no_activate = lambda: None  # offscreen has no Win32 HWND
    saved, menus = [], []
    bot.set_drag_end_callback(lambda x, y: saved.append((x, y)))
    bot.set_context_menu_callback(lambda x, y: menus.append((x, y)))
    bot.show_at(500, 500)

    def send(kind, local, global_pos, button=Qt.RightButton, buttons=Qt.NoButton):
        ev = QMouseEvent(kind, QPointF(*local), QPointF(*global_pos),
                         button, buttons, Qt.NoModifier)
        QGuiApplication.sendEvent(bot, ev)

    def click(gpos, move_to=None):
        send(QEvent.MouseButtonPress, (32, 140), gpos, buttons=Qt.RightButton)
        if move_to:
            send(QEvent.MouseMove, (42, 150), move_to,
                 button=Qt.NoButton, buttons=Qt.RightButton)
        send(QEvent.MouseButtonRelease, (42, 150), move_to or gpos,
             button=Qt.RightButton, buttons=Qt.NoButton)

    # A real drag moves the pet but must not open the menu.
    click((500, 500), move_to=(510, 510))
    assert bot.foot == (510, 510), f"drag did not move foot: {bot.foot}"
    assert saved == [(510, 510)], f"drag-end callback: {saved}"
    assert menus == [], f"drag must not open menu: {menus}"

    # A plain right-click opens the menu at the cursor.
    click((510, 510))
    assert bot.foot == (510, 510), "click must not move the pet"
    assert menus == [(510, 510)], f"right-click menu: {menus}"

    # Hand tremor below the drag threshold still counts as a click.
    click((510, 510), move_to=(512, 511))
    assert bot.foot == (510, 510), "tremor must not move the pet"
    assert menus[-1] == (512, 511), "tremor must still open the menu"

    # Mid-cleanup the drag is refused, but the menu stays usable.
    bot.draggable = False
    before = bot.foot
    click((510, 510), move_to=(550, 510))
    assert bot.foot == before, "drag must be refused while cleaning"
    assert menus[-1] == (550, 510), "menu must work while cleaning"
    assert len(saved) == 1, "refused drag must not save a position"
    print("[OK] 右键单击弹菜单 / 抖动不误拖 / 拖动换位 / 整理中拒拖但可点菜单")


def main() -> None:
    app = QApplication([])
    check_frames(app)
    check_animator()
    check_drag(app)
    print("全部通过")


if __name__ == "__main__":
    main()
