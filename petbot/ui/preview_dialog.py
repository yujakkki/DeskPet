"""First-run preview: show exactly what will move, including renamed targets."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout,
)

from ..core.models import Plan


def preview_text(plan: Plan) -> str:
    lines = [f"桌面整理预览 — 共 {plan.count} 项\n"]
    for category, items in plan.by_category().items():
        lines.append(f"【{items[0].category_label}】 → {items[0].dst.parent}")
        for item in items:
            suffix = "" if item.dst.name == item.src.name else f"   → {item.dst.name}"
            lines.append(f"   {item.src.name}{suffix}")
        lines.append("")
    lines.append("留在桌面：快捷方式、脚本、临时文件、隐藏文件、文件夹")
    return "\n".join(lines)


def confirm_plan(plan: Plan, parent=None) -> bool:
    dialog = QDialog(parent)
    dialog.setWindowTitle(" DeskPet — 整理预览")
    dialog.setMinimumSize(620, 480)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("机器人准备搬运这些文件，确认后开始："))
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setPlainText(preview_text(plan))
    layout.addWidget(text)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText("开始整理")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog.exec() == QDialog.Accepted
