"""Desktop destination folders and collision-safe target naming."""
from __future__ import annotations

import os
from pathlib import Path

from ..core.models import MoveItem


def category_folder(category: str, desktop: Path, settings: dict) -> Path:
    return desktop / settings["categories"][category]


def assign_destinations(
    sources: list[tuple[Path, str]], desktop: Path, settings: dict
) -> list[tuple[Path, str, Path]]:
    """Compute every final path up front; never overwrite, never collide in-batch.

    Returns [(src, category, dst), ...].
    """
    used: set[str] = set()
    out = []
    for src, category in sources:
        folder = category_folder(category, desktop, settings)
        name = src.name
        candidate = folder / name
        if candidate.exists() or str(candidate).lower() in used:
            stem, ext = os.path.splitext(name)
            n = 1
            while True:
                alt = f"{stem} ({n}){ext}"
                candidate = folder / alt
                if not candidate.exists() and str(candidate).lower() not in used:
                    name = alt
                    break
                n += 1
        used.add(str(candidate).lower())
        out.append((src, category, candidate))
    return out


def rebind_moves_with_destinations(
    items: list[MoveItem], desktop: Path, settings: dict
) -> list[MoveItem]:
    """Recompute dst for a list of moves (used after folders are created)."""
    assigned = assign_destinations([(m.src, m.category) for m in items], desktop, settings)
    new = []
    for original, (_src, _cat, dst) in zip(items, assigned):
        new.append(MoveItem(
            src=original.src, dst=dst, category=original.category,
            foot=original.foot, icon_level=original.icon_level,
            category_label=original.category_label,
        ))
    return new
