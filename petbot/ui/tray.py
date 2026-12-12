"""System tray entry point for summon / stop / undo / quit."""
from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .sprites import tray_icon


class TrayController:
    def __init__(self, app, actions: dict[str, callable]):
        self.tray = QSystemTrayIcon(tray_icon(), app)
        self.tray.setToolTip("DeskPet — 桌面清道夫")
        menu = QMenu()
        self._actions: dict[str, QAction] = {}
        for label, key in (
            ("整理桌面…", "summon"), ("停止整理", "stop"),
            ("设置…", "settings"), ("反馈 bug", "feedback"),
            ("检查更新", "update"), ("网页下载", "pan"),
            ("撤销上一批", "undo"), ("回到默认位置", "reset_home"),
            ("开启海景", "scene_toggle"), ("退出", "quit"),
        ):
            action = QAction(label, menu)
            action.triggered.connect(actions[key])
            menu.addAction(action)
            self._actions[key] = action
        self._actions["pan"].setVisible(False)   # 只有用户明确选择才露出
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: actions["summon"]()
            if reason == QSystemTrayIcon.Trigger else None
        )
        self.tray.show()

    def set_label(self, key: str, text: str) -> None:
        action = self._actions.get(key)
        if action is not None:
            action.setText(text)

    def set_visible(self, key: str, visible: bool) -> None:
        action = self._actions.get(key)
        if action is not None:
            action.setVisible(visible)

    def set_icon(self) -> None:
        """换皮肤后刷新托盘图标。"""
        self.tray.setIcon(tray_icon())

    def hide(self) -> None:
        self.tray.hide()
