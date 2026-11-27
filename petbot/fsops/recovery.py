"""Crash recovery helpers: surface half-finished batches instead of silent loss."""
from __future__ import annotations

from pathlib import Path

from .journal import Journal
from .undo import batch_status


def interrupted_batches(journal: Journal | None = None) -> list[str]:
    return [b["batch"] for b in batch_status(journal) if b["interrupted"]]


def orphan_report(journal: Journal | None = None) -> list[dict]:
    """For each planned-but-not-done step, say whether src/dst still exist."""
    journal = journal or Journal()
    seen: dict[tuple[str, str], dict] = {}
    for rec in journal.records():
        if rec["event"] not in ("planned", "done", "undo_end"):
            continue
        key = (rec.get("src", ""), rec.get("dst", ""))
        entry = seen.setdefault(key, {"src": key[0], "dst": key[1],
                                      "planned": False, "done": False, "undone": False})
        entry[{"planned": "planned", "done": "done", "undo_end": "undone"}[rec["event"]]] = True

    out = []
    for entry in seen.values():
        if entry["planned"] and not entry["done"] and not entry["undone"]:
            src, dst = Path(entry["src"]), Path(entry["dst"])
            out.append({**entry, "src_exists": src.exists(), "dst_exists": dst.exists()})
    return out
