"""Domain dataclasses shared by scanning, movement and UI (no Qt imports)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class MoveItem:
    src: Path
    dst: Path
    category: str
    foot: tuple[int, int] | None = None
    icon_level: int = 3          # 1=exact icon, 2=grid guess, 3=theatre
    category_label: str = ""
    icon_index: int | None = None   # ListView row, for real icon dragging

    @property
    def name(self) -> str:
        return self.src.name


@dataclass(frozen=True)
class SkipItem:
    path: Path
    reason: str


@dataclass
class Plan:
    moves: list[MoveItem] = field(default_factory=list)
    skips: list[SkipItem] = field(default_factory=list)
    fingerprint: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    desktop: Path = Path()

    @property
    def count(self) -> int:
        return len(self.moves)

    def by_category(self) -> dict[str, list[MoveItem]]:
        out: dict[str, list[MoveItem]] = {}
        for item in self.moves:
            out.setdefault(item.category, []).append(item)
        return out
