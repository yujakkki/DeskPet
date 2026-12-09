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

# 桌面图标分组：系统图标 | 软件快捷方式 | 用户文件夹 | 无法归类。
# 每组占自己的列，从左往右依次排；无法归类的贴屏幕最右一列。
SYS_ICON_NAMES = frozenset((
    "回收站", "recycle bin", "此电脑", "我的电脑", "this pc",
    "文档", "documents", "网络", "network", "控制面板", "control panel",
    "用户", "users",
))
SHORTCUT_SUFFIXES = frozenset((".lnk", ".url", ".appref-ms"))
SHORTCUT_LABEL_SUFFIXES = (" - 快捷方式", " - shortcut")


def icon_kind(name: str, path: Path | None) -> str:
    """按来源把桌面图标分成 sys / shortcut / folder / other。

    命名空间项（回收站、此电脑）在文件系统里没有对应路径，一律算 sys。
    快捷方式先按显示名去掉「 - 快捷方式」再比对系统名，这样桌面上手工建的
    「此电脑 - 快捷方式」也能排进第一列。
    """
    if path is None:
        return "sys"
    stem = name.lower()
    for suffix in SHORTCUT_LABEL_SUFFIXES:
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    if stem in SYS_ICON_NAMES:
        return "sys"
    if path.is_dir():
        return "folder"
    if path.suffix.lower() in SHORTCUT_SUFFIXES:
        return "shortcut"
    return "other"


@dataclass(frozen=True)
class TidyStep:
    """One icon the robot has to physically walk over and push into place."""

    index: int
    name: str
    path: Path
    foot: tuple[int, int]        # where the icon stands right now (bot's feet)
    cell: tuple[int, int]        # target grid cell, top-left in screen px
    target_foot: tuple[int, int]
    size: tuple[int, int] = (76, 77)   # icon box, used to cover the target cell
    from_cell: tuple[int, int] = (0, 0)  # where it stands now, top-left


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


def _columns(reader, rect, block, px: int, py: int,
             pinned=frozenset()) -> list[list[tuple[int, int]]]:
    """按列切分可用格子：外层是列（从左到右），内层是该列从上到下的格子。"""
    left, top, right, bottom = rect
    ys = _grid_ys(reader, top, bottom)
    out: list[list[tuple[int, int]]] = []
    for x in _grid_xs(reader, left, right):
        out.append([(x, y) for y in ys
                    if (x, y) not in pinned and not _inside((x, y), block, px, py)])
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

    # 2) 其余图标按来源分列：系统 | 快捷方式 | 文件夹 从左往右，
    #    无法归类的贴屏幕最右一列（多列时向左延展）。
    mapping = _label_map(desktop)
    buckets: dict[str, list[IconItem]] = {"sys": [], "shortcut": [], "folder": [], "other": []}
    pinned: set[tuple[int, int]] = set()
    for it in items:
        if it.name in cat_labels:
            continue
        path = mapping.get(it.name)
        if path is not None and _hidden(path):
            # 隐藏/系统属性项不移动，占住格子，否则别的图标会被排上去留下黑洞。
            pinned.add((it.left, it.top))
            continue
        buckets[icon_kind(it.name, path)].append(it)
    if not any(buckets.values()):
        return targets

    # 按 ListView 索引排序，绝不按当前坐标：坐标会随整理变化，位置派生的顺序
    # 会反复给出不同目标，桌面永远在震荡。
    for bucket in buckets.values():
        bucket.sort(key=lambda i: i.index)

    areas = monitor_work_areas() or [(0, 0, 1920, 1080)]
    primary = max(areas, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    primary_index = areas.index(primary)

    per_monitor: dict[int, dict[str, list[IconItem]]] = {}
    for kind, icons in buckets.items():
        for it in icons:
            cx, cy = it.center
            hit = next((i for i, r in enumerate(areas) if r[0] <= cx < r[2] and r[1] <= cy < r[3]), None)
            if hit is None:
                hit = primary_index
            per_monitor.setdefault(hit, {}).setdefault(kind, []).append(it)

    for mi, kinds in per_monitor.items():
        rect = areas[mi]
        # 中心分类夹块只存在于主屏，只有主屏需要留空。
        cols = _columns(reader, rect, block if mi == primary_index else None, px, py, pinned)
        taken: set[tuple[int, int]] = set()

        # 系统 + 快捷方式共用一段连续列：系统排完，快捷方式接着往下填满同一列，
        # 填满再续下一列；文件夹仍然另起一列。
        ci = 0
        lead = (kinds.get("sys") or []) + (kinds.get("shortcut") or [])
        while lead and ci < len(cols):
            free = [c for c in cols[ci] if c not in taken]
            if not free:
                ci += 1
                continue
            take = lead[:len(free)]
            lead = lead[len(free):]
            for it, cell in zip(take, free):
                targets[it.index] = cell
                taken.add(cell)
            ci += 1

        folders = kinds.get("folder") or []
        while folders and ci < len(cols):
            free = [c for c in cols[ci] if c not in taken]
            if not free:
                ci += 1
                continue
            take = folders[:len(free)]
            folders = folders[len(free):]
            for it, cell in zip(take, free):
                targets[it.index] = cell
                taken.add(cell)
            ci += 1

        # 无法归类：从最右一列往左填，避开前面组已占的格子。
        others = kinds.get("other") or []
        ci = len(cols) - 1
        while others and ci >= 0:
            free = [c for c in cols[ci] if c not in taken]
            ci -= 1
            if not free:
                continue
            take = others[:len(free)]
            others = others[len(free):]
            for it, cell in zip(take, free):
                targets[it.index] = cell
                taken.add(cell)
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
            size=(w, h),
            from_cell=(it.left, it.top),
        ))

    # 先从上到下排，保证同一层内的搬动方向稳定；再按「先腾后放」拆层。
    steps.sort(key=lambda s: (s.cell[1], s.cell[0]))
    return _order_clear_first(steps)


def _order_clear_first(steps: list[TidyStep]) -> list[TidyStep]:
    """目标格被别人占着的，等那个人搬走再搬（2026-12-09 图三事故）。

    旧实现按目标格从上到下一路搬：最右列的快捷方式目标落在第 2 列第 1 格，
    而那格还站着启动浮窗，先搬过去就把整列顶下去一格，Explorer 自动重排，
    计划里剩下的位置全对不上，于是每个图标被反复拿起又放下。
    """
    if len(steps) < 2:
        return steps
    # 用格子而不是像素做键，避免图标落位差 1~2px 就匹配不上
    xs = sorted({s.cell[0] for s in steps} | {s.from_cell[0] for s in steps})
    ys = sorted({s.cell[1] for s in steps} | {s.from_cell[1] for s in steps})
    px = max(1, min((b - a for a, b in zip(xs, xs[1:])), default=1))
    py = max(1, min((b - a for a, b in zip(ys, ys[1:])), default=1))

    def key(cell: tuple[int, int]) -> tuple[int, int]:
        return (round(cell[0] / px), round(cell[1] / py))

    holder = {key(s.from_cell): s for s in steps}
    blocker: dict[int, TidyStep | None] = {}
    for s in steps:
        b = holder.get(key(s.cell))
        blocker[id(s)] = b if b is not None and b is not s else None

    out: list[TidyStep] = []
    done: set[int] = set()
    pending = list(steps)
    while pending:
        ready = [s for s in pending
                 if blocker[id(s)] is None or id(blocker[id(s)]) in done]
        if not ready:                 # 环形依赖：硬搬第一个打破僵局
            ready = [pending[0]]
        for s in ready:
            done.add(id(s))
            out.append(s)
        pending = [s for s in pending if id(s) not in done]
    return out
