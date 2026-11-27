"""阶段3验收：临时目录里造样本，验证移动/日志/撤销，不碰真实桌面。"""
from __future__ import annotations

import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from petbot.config import load_settings, rules_fingerprint
from petbot.core.models import MoveItem, Plan
from petbot.desktop.paths import assign_destinations
from petbot.fsops.journal import Journal
from petbot.fsops.transaction import execute_plan
from petbot.fsops.undo import batch_status, undo_batch

settings = load_settings()
tmp = Path(tempfile.mkdtemp(prefix="deskpet-test-"))
desktop = tmp / "Desktop"
desktop.mkdir()

samples = ["报告.docx", "截图.png", "压缩包.zip", "安装包.exe"]
for name in samples:
    p = desktop / name
    p.write_bytes(f"content of {name}".encode("utf-8"))

cats = ["word", "images", "archives", "installers"]
sources = [(desktop / n, c) for n, c in zip(samples, cats)]

# collision: an existing Word/报告.docx must become 报告 (1).docx
(doc_dir := desktop / "Word").mkdir()
(doc_dir / "报告.docx").write_bytes(b"old file that must not be overwritten")

assigned = assign_destinations(sources, desktop, settings)
print("=== 目标路径（含重名处理） ===")
for src, cat, dst in assigned:
    print(f"  {src.name} -> {dst.relative_to(desktop)}")

items = [MoveItem(src, dst, cat, foot=(100, 200), icon_level=1,
                  category_label=settings["categories"][cat])
         for src, cat, dst in assigned]
plan = Plan(moves=items, fingerprint=rules_fingerprint(settings), desktop=desktop)
journal = Journal(root=tmp)

print("\n=== 执行 ===")
result = execute_plan(plan, journal=journal)
print(result)
if result["failed"]:
    for r in journal.by_batch()[result["batch"]]:
        if r["event"] == "failed":
            print("  失败原因:", r.get("error"))
assert result["moved"] == 4 and result["failed"] == 0, "移动数量不对"
assert not (desktop / "报告.docx").exists(), "源文件还在桌面"
assert (doc_dir / "报告.docx").read_bytes() == b"old file that must not be overwritten", "覆盖了旧文件"
assert (doc_dir / "报告 (1).docx").read_bytes() == f"content of 报告.docx".encode(), "改名文件内容不对"
for name in samples[1:]:
    assert not (desktop / name).exists(), f"{name} 还在桌面"

print("\n=== 日志 ===")
recs = journal.by_batch()[result["batch"]]
from collections import Counter
print(Counter(r["event"] for r in recs))
assert sum(1 for r in recs if r["event"] == "done") == 4
assert sum(1 for r in recs if r["event"] == "planned") == 4
print(batch_status(journal))

print("\n=== 撤销 ===")
undo = undo_batch(result["batch"], journal)
print(undo)
assert undo["undone"] == 4 and undo["failed"] == 0, "撤销数量不对"
for name in samples:
    assert (desktop / name).exists(), f"{name} 没还原"
assert (desktop / "报告.docx").read_bytes() == f"content of 报告.docx".encode(), "还原内容不对"
assert (doc_dir / "报告.docx").read_bytes() == b"old file that must not be overwritten"

print("\n=== 干跑（真实桌面只读） ===")
print("（由 cli.py organize --dry-run --yes 单独验证）")

print(f"\n全部通过。测试目录: {tmp}")
