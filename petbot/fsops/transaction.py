"""Execute a whole plan, step by step, with a durable journal."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from ..core.models import MoveItem, Plan
from ..desktop.win32defs import notify_desktop_changed
from .journal import Journal
from .mover import move_file


def new_batch_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"


def execute_plan(
    plan: Plan,
    *,
    journal: Journal | None = None,
    dry_run: bool = False,
    stop_flag=None,
    on_step=None,
    batch: str | None = None,
) -> dict:
    """Move files one at a time. A stop request takes effect at a safe point."""
    journal = journal or Journal()
    batch = batch or new_batch_id()
    moved, failed, skipped = 0, 0, 0

    journal.append(batch, "begin", count=plan.count, desktop=str(plan.desktop),
                   dry_run=bool(dry_run))
    journal.batch_header(batch, {
        "batch": batch, "count": plan.count, "created_at": plan.created_at,
        "moves": [{"src": str(m.src), "dst": str(m.dst), "category": m.category,
                   "lv": m.icon_level, "foot": m.foot} for m in plan.moves],
    })

    for index, item in enumerate(plan.moves, 1):
        if stop_flag is not None and stop_flag():
            journal.append(batch, "stopped", at=index)
            break

        if dry_run:
            journal.append(batch, "dry_run", src=str(item.src), dst=str(item.dst))
            skipped += 1
            if on_step:
                on_step(index, item, "dry_run")
            continue

        item.dst.parent.mkdir(parents=True, exist_ok=True)
        if not item.src.exists():
            journal.append(batch, "failed", src=str(item.src), dst=str(item.dst),
                           error="源文件不存在")
            failed += 1
            if on_step:
                on_step(index, item, "failed")
            continue
        if item.dst.exists():
            journal.append(batch, "failed", src=str(item.src), dst=str(item.dst),
                           error="目标已存在，拒绝覆盖")
            failed += 1
            if on_step:
                on_step(index, item, "failed")
            continue

        stat = item.src.stat()
        journal.append(batch, "planned", src=str(item.src), dst=str(item.dst),
                       size=stat.st_size, mtime_ns=stat.st_mtime_ns, lv=item.icon_level,
                       step=index)
        try:
            how = move_file(item.src, item.dst)
        except Exception as exc:
            journal.append(batch, "failed", src=str(item.src), dst=str(item.dst),
                           error=f"{type(exc).__name__}: {exc}")
            failed += 1
            if on_step:
                on_step(index, item, "failed")
            continue

        journal.append(batch, "done", src=str(item.src), dst=str(item.dst),
                       how=how, step=index)
        notify_desktop_changed()
        moved += 1
        if on_step:
            on_step(index, item, "moved")

    journal.append(batch, "end", moved=moved, failed=failed, dry_run=dry_run)
    return {"batch": batch, "moved": moved, "failed": failed, "skipped": skipped}
