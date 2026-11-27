"""One-off migration: re-file the contents of a previous folder layout.

Earlier versions grouped everything into a single 「文档」 folder. Those files
never get picked up by the scanner (it only looks at the desktop itself), so
they sit in a stale folder while the new per-type folders grow around them.

Usage::

    python tools/migrate_legacy.py            # dry run, prints the plan
    python tools/migrate_legacy.py --yes      # executes, journaled + undoable
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from petbot.config import load_settings
from petbot.desktop.classify import classify
from petbot.desktop.paths import assign_destinations
from petbot.desktop.win32defs import desktop_dir, notify_item_removed
from petbot.fsops.journal import Journal
from petbot.fsops.mover import move_file
from petbot.fsops.transaction import new_batch_id

# Folder names shipped by the older 4-category layout.
LEGACY_FOLDERS = ("文档", "Documents", "其他")


def collect(desktop: Path, settings: dict) -> tuple[list[tuple], list[tuple]]:
    movable: list[tuple[Path, str]] = []
    skipped: list[tuple[Path, str]] = []
    for name in LEGACY_FOLDERS:
        folder = desktop / name
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if not path.is_file():
                skipped.append((path, "文件夹，跳过"))
                continue
            category = classify(path, settings)
            if category is None:
                skipped.append((path, "没有匹配的分类规则"))
                continue
            movable.append((path, category))
    return movable, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把旧分类文件夹里的内容按新规则重新归类")
    parser.add_argument("--yes", action="store_true", help="真的执行（默认只打印计划）")
    args = parser.parse_args(argv)

    settings = load_settings()
    desktop = Path(desktop_dir())
    movable, skipped = collect(desktop, settings)

    print(f"桌面: {desktop}\n")
    if not movable and not skipped:
        print("没有发现旧版分类文件夹，无需迁移。")
        return 0

    assigned = assign_destinations(movable, desktop, settings)
    for src, category, dst in assigned:
        print(f"[{settings['categories'][category]}] {src.name}  →  {dst.parent.name}/")
    for path, reason in skipped:
        print(f"[留下] {path.name}  — {reason}")

    if not args.yes:
        print(f"\n共 {len(assigned)} 项待迁移。加 --yes 执行。")
        return 0
    if not assigned:
        return 0

    journal = Journal()
    batch = new_batch_id()
    journal.append(batch, "begin", count=len(assigned), desktop=str(desktop),
                   source="migrate_legacy")
    moved = failed = 0
    for src, _category, dst in assigned:
        stat = src.stat()
        journal.append(batch, "planned", src=str(src), dst=str(dst),
                       size=stat.st_size, mtime_ns=stat.st_mtime_ns)
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            how = move_file(src, dst)
        except Exception as exc:
            journal.append(batch, "failed", src=str(src), dst=str(dst),
                           error=f"{type(exc).__name__}: {exc}")
            failed += 1
            print(f"  失败 {src.name}: {exc}")
            continue
        journal.append(batch, "done", src=str(src), dst=str(dst), how=how)
        notify_item_removed(str(src))
        moved += 1

    # Only ever remove a folder we emptied ourselves; rmdir refuses non-empty.
    for name in LEGACY_FOLDERS:
        folder = desktop / name
        if folder.is_dir() and not any(folder.iterdir()):
            try:
                folder.rmdir()
                print(f"  已删除空文件夹 {name}/")
            except OSError as exc:
                print(f"  删除 {name}/ 失败: {exc}")

    journal.append(batch, "end", moved=moved, failed=failed, stopped=False)
    print(f"\n批次 {batch}：迁移 {moved}，失败 {failed}")
    print(f"要撤销：python cli.py undo --batch {batch}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
