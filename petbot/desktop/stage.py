"""Create / adopt category folders and park them on a 3x3 block at screen centre."""
from __future__ import annotations

import time
from pathlib import Path

from .icons import DesktopIcons, DesktopUnavailable
from .win32defs import desktop_dir, notify_item_added

SLOT_COLS = 3
SLOT_ROWS = 3


def is_real_desktop(desktop: Path) -> bool:
    """Only touch live icon geometry when we are looking at the real desktop.

    Tests and dry runs use temporary directories; moving the user's real
    folders because a temp plan mentioned 「PDF」 would be a nasty surprise.
    """
    try:
        return desktop.resolve() == Path(desktop_dir()).resolve()
    except OSError:
        return False


def category_order(settings: dict) -> list[str]:
    """Category folder labels in display order, de-duplicated."""
    seen: set[str] = set()
    order: list[str] = []
    for label in settings["categories"].values():
        if label not in seen:
            seen.add(label)
            order.append(label)
    return order


def active_order(settings: dict, desktop: Path, extra: set[str] | None = None) -> list[str]:
    """Categories that actually have a folder (or are about to get one).

    Compacting to the active set keeps the block solid: a category with no
    files must not leave a hole in the middle of the 3x3.
    """
    wanted = set(extra or ())
    labels = [l for l in category_order(settings) if (desktop / l).is_dir()]
    return [l for l in category_order(settings) if l in wanted or l in labels]


def category_feet(settings: dict) -> dict[str, tuple[int, int]]:
    """Map desktop category folder labels to their icon foot points."""
    labels = set(settings["categories"].values())
    try:
        with DesktopIcons() as reader:
            icons = reader.items()
    except DesktopUnavailable:
        return {}
    return {icon.name: icon.foot for icon in icons if icon.name in labels}


def create_folder_at_centre(label: str, desktop: Path, slot: int) -> tuple[int, int]:
    """Make sure one category folder exists *and* sits on its centre cell.

    Returns a usable foot point either way; never leaves the folder parked in
    whatever cell Explorer happened to pick.
    """
    folder = desktop / label
    already = folder.exists()
    if not already:
        folder.mkdir(parents=True, exist_ok=True)
        if is_real_desktop(desktop):
            # Without this Explorer only shows the new icon seconds later, long
            # after our wait loop gave up on finding it.
            notify_item_added(str(folder))

    if not is_real_desktop(desktop):
        try:
            with DesktopIcons() as reader:
                x, y = reader.centre_cell(slot, SLOT_COLS, SLOT_ROWS)
        except DesktopUnavailable:
            x, y = 0, 0
        return x + 38, y + 72

    deadline = time.monotonic() + (1.2 if already else 3.5)
    fallback: tuple[int, int] | None = None

    while time.monotonic() < deadline:
        try:
            with DesktopIcons() as reader:
                index = reader.index_by_name(label)
                if index is not None:
                    target = reader.centre_cell(slot, SLOT_COLS, SLOT_ROWS)
                    fallback = (target[0], target[1])
                    px, py = reader.pitch()
                    left, top, right, bottom = reader.rect(index)
                    # Half a cell of slack: Explorer's own snapping is coarser
                    # than one pixel, so exact equality would loop forever.
                    if abs(left - target[0]) >= px // 2 or abs(top - target[1]) >= py // 2:
                        if not reader.set_position(index, target[0], target[1]):
                            time.sleep(0.08)
                            continue
                        time.sleep(0.07)
                        left, top, right, bottom = reader.rect(index)
                    return (left + right) // 2, bottom
        except DesktopUnavailable:
            pass
        time.sleep(0.08)

    if fallback is None:
        try:
            with DesktopIcons() as reader:
                fallback = reader.centre_cell(slot, SLOT_COLS, SLOT_ROWS)
        except DesktopUnavailable:
            fallback = (0, 0)
    return fallback[0] + 38, fallback[1] + 72
