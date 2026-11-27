"""Read-only desktop scan: decide what moves, what stays, and where each icon is."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from ..config import rules_fingerprint
from ..core.models import MoveItem, Plan, SkipItem
from .classify import classify, skip_reason_full
from .icons import DesktopIcons, DesktopUnavailable, IconItem
from .paths import assign_destinations
from .win32defs import desktop_dir


def display_candidates(path: Path, is_dir: bool) -> set[str]:
    if is_dir:
        return {path.name}
    out = {path.name, path.stem}
    if path.suffix.lower() == ".lnk":
        out.add(path.stem + " - 快捷方式")
        out.add(path.name + " - 快捷方式")
    return out


def map_icons(
    icons: list[IconItem], entries: list[Path]
) -> dict[int, Path]:
    """Map ListView rows to filesystem entries.

    A folder and a file may share the same shell label (e.g. folder
    `SplatRoom_汇报版` and `SplatRoom_汇报版.zip` both show up as
    `SplatRoom_汇报版`). Exact *folder* names win first, so the zip gets
    matched by its full `.zip` label on the next row.
    """
    folder_lookup: dict[str, list[Path]] = defaultdict(list)
    file_lookup: dict[str, list[Path]] = defaultdict(list)

    for p in entries:
        is_dir = p.is_dir()
        for label in display_candidates(p, is_dir):
            (folder_lookup if is_dir else file_lookup)[label].append(p)

    result: dict[int, Path] = {}
    used: set[Path] = set()

    for icon in icons:
        label = icon.name
        if folder_lookup.get(label):
            continue  # namespace / regular folder - never moves

        hits = [p for p in file_lookup.get(label, []) if p not in used]
        if not hits:
            continue
        exact = [p for p in hits if p.name == label]
        if len(exact) == 1:
            result[icon.index] = exact[0]
            used.add(exact[0])
        elif len(hits) == 1:
            result[icon.index] = hits[0]
            used.add(hits[0])
    return result


def scan(settings: dict, *, want_icons: bool = True) -> Plan:
    desktop = Path(desktop_dir())
    entries = list(desktop.iterdir())

    movable: list[tuple[Path, str]] = []
    skips: list[SkipItem] = []

    for path in entries:
        reason = skip_reason_full(path, settings)
        if reason:
            skips.append(SkipItem(path, reason))
            continue
        category = classify(path, settings)
        if category is None:
            skips.append(SkipItem(path, "未分类"))
            continue
        movable.append((path, category))

    icons: list[IconItem] = []
    if want_icons:
        try:
            with DesktopIcons() as reader:
                icons = reader.items()
        except DesktopUnavailable:
            icons = []

    mapping = map_icons(icons, entries)
    feet_by_path = {p: ic.foot for ic in icons for p in [mapping.get(ic.index)] if p}
    index_by_path = {p: idx for idx, p in mapping.items()}

    assigned = assign_destinations(movable, desktop, settings)
    moves = [
        MoveItem(
            src=src, dst=dst, category=cat,
            foot=feet_by_path.get(src),
            icon_level=1 if feet_by_path.get(src) else 3,
            category_label=settings["categories"][cat],
            icon_index=index_by_path.get(src),
        )
        for src, cat, dst in assigned
    ]

    return Plan(
        moves=moves, skips=skips,
        fingerprint=rules_fingerprint(settings), desktop=desktop,
    )
