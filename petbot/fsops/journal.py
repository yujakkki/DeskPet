"""Append-only JSONL journal. Every move is planned before it happens."""
from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Journal:
    def __init__(self, root: Path | None = None):
        self.root = root or ROOT
        self.dir = self.root / "logs"
        self.undo_dir = self.root / "state" / "undo"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.undo_dir.mkdir(parents=True, exist_ok=True)

    def path(self, batch: str) -> Path:
        return self.dir / f"moves-{batch[:8]}.jsonl"

    def append(self, batch: str, event: str, **fields) -> None:
        record = {"batch": batch, "event": event,
                  "ts": datetime.now().isoformat(timespec="seconds"), **fields}
        with self.path(batch).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def records(self) -> list[dict]:
        out = []
        for path in sorted(self.dir.glob("moves-*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    out.append(json.loads(line))
        return out

    def by_batch(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = defaultdict(list)
        for rec in self.records():
            out[rec["batch"]].append(rec)
        return dict(out)

    def batch_header(self, batch: str, payload: dict) -> None:
        path = self.undo_dir / f"{batch}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def batches(self) -> dict[str, list[dict]]:
        return self.by_batch()
