"""Batch undo and interrupted-batch recovery."""
from __future__ import annotations

from pathlib import Path

from ..desktop.win32defs import notify_desktop_changed
from .journal import Journal
from .mover import restore


def undo_batch(batch: str, journal: Journal | None = None) -> dict:
    journal = journal or Journal()
    records = journal.by_batch().get(batch, [])
    if not records:
        raise ValueError(f"找不到批次 {batch}")
    dones = [r for r in records if r["event"] == "done"]
    undone, missing = 0, 0

    for rec in reversed(dones):
        dst, src = Path(rec["dst"]), Path(rec["src"])
        try:
            restore(dst, src)
            undone += 1
            journal.append(batch, "undone", src=rec["src"], dst=rec["dst"])
            notify_desktop_changed()
        except Exception as exc:
            missing += 1
            journal.append(batch, "undo_failed", src=rec["src"], dst=rec["dst"],
                           error=f"{type(exc).__name__}: {exc}")

    journal.append(batch, "undo_end", undone=undone, failed=missing)
    return {"batch": batch, "undone": undone, "failed": missing}


def undo_last(journal: Journal | None = None) -> dict:
    journal = journal or Journal()
    batches = journal.by_batch()
    candidates = [b for b, recs in batches.items()
                  if any(r["event"] == "done" for r in recs)
                  and not any(r["event"] == "undo_end" for r in recs)]
    if not candidates:
        raise ValueError("没有可撤销的批次")
    return undo_batch(sorted(candidates)[-1], journal)


def batch_status(journal: Journal | None = None) -> list[dict]:
    journal = journal or Journal()
    out = []
    for batch, recs in sorted(journal.by_batch().items()):
        events = [r["event"] for r in recs]
        planned = events.count("planned")
        done = events.count("done")
        out.append({
            "batch": batch,
            "begin": "begin" in events,
            "end": "end" in events,
            "interrupted": "begin" in events and "end" not in events,
            "planned": planned,
            "done": done,
            "failed": events.count("failed"),
            "undone": events.count("undone"),
            "undone_full": "undo_end" in events,
        })
    return out
