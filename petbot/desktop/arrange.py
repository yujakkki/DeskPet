"""Desktop geometry: where every icon *should* sit, and one tidy pass.

Category folders go to the centre 3x3 block; everything that stays on the
desktop (shortcuts, your own folders, recycle bin) is compacted into neat
columns *on whatever monitor it already sits on*, so nothing teleports
across screens.

Two consumers share the same target computation:

* ``arrange_desktop`` - silent batch pass (also the no-files-to-carry
  fallback). Painting is frozen for the whole batch so the desktop does not
  flicker, then released once.
* ``plan_tidy`` - a step list the robot walks through icon by icon, so the
  player actually sees the tidying happen instead of a refresh.
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from pathlib import Path

from .icons import DesktopIcons, DesktopUnavailable, IconItem
from .scan import display_candidates
from .stage import SLOT_COLS, SLOT_ROWS, active_order, is_real_desktop
from .win32defs import (
    FILE_ATTRIBUTE_HIDDEN, FILE_ATTRIBUTE_INVALID, FILE_ATTRIBUTE_SYSTEM,
    kernel32, monitor_work_areas,
)

MAX_PASSES = 2      # one real pass + one verification
SETTLE = 0.02       # let Explorer apply the batch before re-reading


@dataclass(frozen=True)
class TidyStep:
    """One icon the robot has to physically walk over and push into place."""

    index: int
    name: str
    path: Path
    foot: tuple[int, int]        # where the icon stands right now (bot's feet)
    cell: tuple[int, int]        # target grid cell, top-left in screen px
    target_foot: tuple[int, int]


def _hidden(path: Path) -> bool:
    attrs = int(kernel32.GetFileAttributesW(str(path)))
    if attrs < 0 or attrs == FILE_ATTRIBUTE_INVALID:
        return True
    return bool(attrs & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM))


def _label_map(desktop: Path) -> dict[str, Path]:
    """Shell label -> path, so hidden files can be recognised and skipped.

    The public desktop is included: shortcuts installed for all users show up
    here too and can be hidden just as well.
    """
    out: dict[str, Path] = {}
    roots = [desktop]
    public = os.environ.get("PUBLIC")
    if public:
        shared = Path(public) / "Desktop"
        if shared.is_dir():
            roots.append(shared)

    for root in roots:
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for p in entries:
            for label in display_candidates(p, p.is_dir()):
                out.setdefault(label, p)
            out[p.name] = p      # exact file name always wins
    return out


def _grid_xs(reader, left: int, right: int) -> list[int]:
    px, _ = reader.pitch()
    ox, _oy = reader.grid_origin()
    first = ox + math.ceil((left - ox) / px) * px
    return [x for x in range(first, right, px) if x + px <= right]


def _grid_ys(reader, top: int, bottom: int) -> list[int]:
    _, py = reader.pitch()
    _ox, oy = reader.grid_origin()
    first = oy + math.ceil((top - oy) / py) * py
    # An icon box (glyph + label) is nearly as tall as the cell pitch, so a
    # cell whose lower edge hangs past the bottom makes Explorer shove the
    # icon up a row - straight onto a neighbour, which then swaps places and
    # the layout never settles. Only keep rows that fully fit.
    return [y for y in range(first, bottom, py) if y + py <= bottom]


def _inside(cell: tuple[int, int], block, px: int, py: int) -> bool:
    if not block:
        return False
    x, y = cell
    return block[0] <= x < block[2] and block[1] <= y < block[3]


def _cells_for(reader, rect, block, px: int, py: int, pinned=frozenset()) -> list[tuple[int, int]]:
    left, top, right, bottom = rect
    out = []
    for x in _grid_xs(reader, left, right):
        for y in _grid_ys(reader, top, bottom):
            if (x, y) in pinned:
                continue
            if _inside((x, y), block, px, py):
                continue
            out.append((x, y))
    return out


def centre_block(reader, order: list[str]) -> tuple[int, int, int, int]:
    """Screen rect covering the 3x3 block the category folders live in."""
    px, py = reader.pitch()
    slots = max(SLOT_COLS * SLOT_ROWS, len(order))
    cells = [reader.centre_cell(s, SLOT_COLS, SLOT_ROWS) for s in range(slots)]
    return (
        min(c[0] for c in cells),
        min(c[1] for c in cells),
        max(c[0] for c in cells) + px,
        max(c[1] for c in cells) + py,
    )


def compute_targets(reader, items: list[IconItem], desktop: Path,
                    order: list[str], cat_labels: set[str]) -> dict[int, tuple[int, int]]:
    """Icon index -> target cell (screen top-left).

    Covers both the category folders (centre block) and every icon that has to
    stay on the desktop (neat columns, per monitor). Icons we are not allowed
    to touch - hidden, system - are simply absent from the result.
    """
    px, py = reader.pitch()
    by_name = {it.name: it for it in items}
    block = centre_block(reader, order)
    block_cells = [reader.centre_cell(s, SLOT_COLS, SLOT_ROWS)
                   for s in range(max(SLOT_COLS * SLOT_ROWS, len(order)))]

    targets: dict[int, tuple[int, int]] = {}

    # 1) category folders -> centre block
    for slot, label in enumerate(order):
        it = by_name.get(label)
        if it is not None:
            targets[it.index] = block_cells[slot]

    # 2) everything else -> tidy columns, per monitor
    mapping = _label_map(desktop)
    loose: list[IconItem] = []
    pinned: set[tuple[int, int]] = set()
    for it in items:
        if it.name in cat_labels:
            continue
        path = mapping.get(it.name)
        if path is None or _hidden(path):
            # Namespace entries (Recycle Bin, UWP tiles) and hidden/system
            # items cannot be moved. Reserve their cells, otherwise a column
            # slot gets assigned on top of them and leaves a visible hole.
            pinned.add((it.left, it.top))
            continue
        loose.append(it)
    if not loose:
        return targets

    # Sort by ListView index, never by current coordinates: the coordinates
    # move as we work, so a position-derived order would keep re-assigning
    # different targets and the desktop would oscillate forever.
    loose.sort(key=lambda i: i.index)
    areas = monitor_work_areas() or [(0, 0, 1920, 1080)]
    primary = max(areas, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    primary_index = areas.index(primary)

    buckets: dict[int, list[IconItem]] = {i: [] for i in range(len(areas))}
    for it in loose:
        cx, cy = it.center
        hit = next((i for i, r in enumerate(areas) if r[0] <= cx < r[2] and r[1] <= cy < r[3]), None)
        if hit is None:
            hit = primary_index
        buckets[hit].append(it)

    for mi, icons in buckets.items():
        if not icons:
            continue
        rect = areas[mi]
        # The centre block only exists on the primary monitor, so only there
        # do we need to keep those cells free.
        cells = _cells_for(reader, rect, block if mi == primary_index else None,
                           px, py, pinned)
        for it, cell in zip(icons, cells):
            targets[it.index] = cell
    return targets


def _scratch_cells(reader, area, blocked: set, count: int) -> list[tuple[int, int]]:
    """Free grid cells for the staging hop, taken from the bottom-right in.

    The staging positions only exist while painting is frozen, so they are
    never seen; all that matters is that they collide with nothing.
    """
    left, top, right, bottom = area
    out: list[tuple[int, int]] = []
    for x in reversed(_grid_xs(reader, left, right)):
        for y in reversed(_grid_ys(reader, top, bottom)):
            if (x, y) in blocked:
                continue
            out.append((x, y))
            if len(out) >= count:
                return out
    return out


def apply_targets(reader, items: list[IconItem], targets: dict[int, tuple[int, int]]) -> int:
    """Write every target position in one frozen batch.

    Explorer swaps two icons whenever LVM_SETITEMPOSITION lands on an occupied
    cell, which is why a naive shuffle never settles - icons keep trading
    places. So the moving icons take a detour through free staging cells first:
    by the time they land, every target cell is provably empty and no swap can
    happen.
    """
    px, py = reader.pitch()
    current = {it.index: (it.left, it.top) for it in items}

    todo = [
        idx for idx, (tx, ty) in targets.items()
        if idx in current
        and (abs(current[idx][0] - tx) >= px // 2 or abs(current[idx][1] - ty) >= py // 2)
    ]
    if not todo:
        return 0

    # Nothing may be staged onto a target cell or onto an icon that stays put.
    blocked = set(targets.values()) | set(current.values())
    areas = monitor_work_areas() or [(0, 0, 1920, 1080)]
    area = max(areas, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    scratch = _scratch_cells(reader, area, blocked, len(todo))
    if len(scratch) < len(todo):
        # Pathological desktop with no free cell left: fall back to direct
        # moves for the remainder rather than dropping icons.
        scratch += [targets[i] for i in todo[len(scratch):]]

    moved = 0
    reader.freeze_paint()
    try:
        for idx, (sx, sy) in zip(todo, scratch):
            if reader.set_position(idx, sx, sy):
                moved += 1
        for idx in todo:
            tx, ty = targets[idx]
            if reader.set_position(idx, tx, ty):
                moved += 1
    finally:
        reader.thaw_paint()
    return moved


def arrange_desktop(settings: dict, desktop: Path, reserved=()) -> int:
    """Tidy the whole desktop. Returns how many icons were repositioned.

    Painting is frozen while the positions are written, so the user sees one
    clean jump instead of dozens of individual repaints.

    `reserved` is the set of category labels the current batch is about to
    create, so their cells stay free even though the folders do not exist yet.
    """
    if not is_real_desktop(desktop):
        return 0

    order = active_order(settings, desktop, set(reserved))
    cat_labels = set(settings["categories"].values())
    moved = 0

    try:
        # One reader for every pass: keeps the measured grid phase cached, so
        # the origin cannot drift between passes and shift the whole layout.
        with DesktopIcons() as reader:
            for _pass in range(MAX_PASSES):
                items = reader.items()
                targets = compute_targets(reader, items, desktop, order, cat_labels)
                if not targets:
                    break
                applied = apply_targets(reader, items, targets)
                if not applied:
                    break
                moved += applied
                time.sleep(SETTLE)
    except DesktopUnavailable as exc:
        print(f"[DeskPet] 排列图标失败: {exc}")
    return moved


def plan_tidy(settings: dict, desktop: Path, reserved=()) -> list[TidyStep]:
    """Icons the robot should carry one by one, in a sensible walking order.

    Only icons that are actually out of place are listed, so a desktop that is
    already tidy costs no animation at all.
    """
    if not is_real_desktop(desktop):
        return []

    order = active_order(settings, desktop, set(reserved))
    cat_labels = set(settings["categories"].values())
    mapping = _label_map(desktop)
    steps: list[TidyStep] = []

    try:
        with DesktopIcons() as reader:
            items = reader.items()
            px, py = reader.pitch()
            targets = compute_targets(reader, items, desktop, order, cat_labels)
    except DesktopUnavailable as exc:
        print(f"[DeskPet] 规划图标排列失败: {exc}")
        return []

    for it in items:
        if it.name in cat_labels:
            continue                       # 文件夹已由 create_folder_at_centre 摆好
        cell = targets.get(it.index)
        if cell is None:
            continue
        if abs(it.left - cell[0]) < px // 2 and abs(it.top - cell[1]) < py // 2:
            continue                       # already parked, no theatre needed
        path = mapping.get(it.name)
        if path is None or _hidden(path):
            continue
        w, h = it.right - it.left, it.bottom - it.top
        steps.append(TidyStep(
            index=it.index, name=it.name, path=path,
            foot=it.foot, cell=cell,
            target_foot=(cell[0] + w // 2, cell[1] + max(h, 52)),
        ))

    # Walk the result top-to-bottom, left-to-right: the columns fill in order
    # instead of the bot ping-ponging across the screen.
    steps.sort(key=lambda s: (s.cell[1], s.cell[0]))
    return steps
