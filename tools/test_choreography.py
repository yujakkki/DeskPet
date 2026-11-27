"""阶段5验收：用临时目录的 2 个样本跑完整演出链路，不碰真实桌面。"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from petbot.config import load_settings, rules_fingerprint
from petbot.core.models import MoveItem, Plan
from petbot.core.orchestrator import Orchestrator
from petbot.fsops.journal import Journal

settings = load_settings()
tmp = Path(tempfile.mkdtemp(prefix="deskpet-choreo-"))
desktop = tmp / "Desktop"
desktop.mkdir()
src1 = desktop / "测试文档.docx"
src2 = desktop / "测试图片.png"
src1.write_bytes(b"doc")
src2.write_bytes(b"png")

plan = Plan(
    moves=[
        MoveItem(src1, desktop / "Word" / "测试文档.docx", "word", (400, 400), 1, "Word"),
        MoveItem(src2, desktop / "图片" / "测试图片.png", "images", (600, 400), 1, "图片"),
    ],
    fingerprint=rules_fingerprint(settings), desktop=desktop,
)
journal = Journal(root=tmp)
app = QApplication([])

from petbot.ui.robot_window import RobotWindow
bot = RobotWindow(scale=2, speed=1200, frame_ms=60)
result = {}


def done(info):
    result.update(info)
    app.quit()


orch = Orchestrator(settings, bot, journal)
orch.run(plan, on_done=done)
QTimer.singleShot(30000, app.quit)
app.exec()

print("演出结果:", result)
assert result.get("moved") == 2 and result.get("failed") == 0, "演出未完成全部移动"
assert not src1.exists() and not src2.exists(), "源文件还在"
assert (desktop / "Word" / "测试文档.docx").read_bytes() == b"doc"
assert (desktop / "图片" / "测试图片.png").read_bytes() == b"png"
recs = journal.by_batch()[result["batch"]]
from collections import Counter
print("日志事件:", Counter(r["event"] for r in recs))
assert sum(1 for r in recs if r["event"] == "done") == 2
print("全部通过。测试目录:", tmp)
