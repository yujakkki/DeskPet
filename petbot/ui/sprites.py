"""Robot sprites loaded from pixel-art PNGs.

Art pipeline: see tools/build_cream_sprites.py. Every frame is derived from one
base image so the silhouette never changes between animation states.

Geometry
    body        64 x 88 px, drawn 1:1 when bot.scale == 2
    canvas      64 x 112 px; rows 88..111 below the feet are transparent
    foot line   FOOT_ROW = 88 -> the bottom of the body, where it touches an icon

The old character-matrix renderer is kept as a fallback so a missing/corrupt
assets directory cannot stop the app from starting.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

ASSETS = Path(__file__).resolve().parents[2] / "assets" / "sprites"

BODY_W, BODY_H = 64, 88
CANVAS_W, CANVAS_H = 64, 112
FOOT_ROW = 88
BASE_SCALE = 2          # config bot.scale == 2 means no scaling

STATE_FRAMES = {
    "idle": 3, "walk": 2, "pick": 1, "carry": 2,
    "put": 1, "bump": 1, "peek": 1,
}

# ------------------------------------------------------------------ fallback
LEGACY_GRID = 16
LEGACY_PALETTE = {
    "o": QColor("#3b3527"), "m": QColor("#d9a441"), "e": QColor("#f7f2df"),
    "g": QColor("#5c5a50"), "x": QColor("#b5533b"),
}
LEGACY_BASE = [
    "..oooooooo..", ".ommmmmmmmo.", "ommemmmmemmo", "ommemmmmemmo",
    "ommmmmmmmmmo", ".ommmmmmmmo.", "..oooooooo..", ".oggggggggo.",
    "oggggggggggo", "oggggggggggo", ".oooooooooo.", "............",
]


def _legacy_frame(state: str, phase: int, scale: int) -> QPixmap:
    grid = max(4, scale // 2)
    rows = [r.center(LEGACY_GRID, ".") for r in LEGACY_BASE]
    rows = ["." * LEGACY_GRID] + rows
    rows += ["." * LEGACY_GRID] * (LEGACY_GRID - len(rows))
    if state == "bump":
        rows = [r.replace("e", "x") for r in rows]
    image = QImage(LEGACY_GRID * grid, LEGACY_GRID * grid, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setPen(Qt.NoPen)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch in LEGACY_PALETTE:
                p.fillRect(x * grid, y * grid, grid, grid, LEGACY_PALETTE[ch])
    p.end()
    return QPixmap.fromImage(image)


# ------------------------------------------------------------------ png path
def _factor(scale: int) -> float:
    return max(1, scale) / BASE_SCALE


@lru_cache(maxsize=64)
def _png(state: str, phase: int) -> QPixmap | None:
    for name in (f"{state}_{phase}.png", f"{state}_0.png"):
        path = ASSETS / name
        if path.is_file():
            pm = QPixmap(str(path))
            if not pm.isNull():
                return pm
    return None


@lru_cache(maxsize=128)
def frame_pixmap(state: str, phase: int, scale: int) -> QPixmap:
    """Nearest-neighbour scaling only - smooth scaling destroys pixel edges.

    Wrap the phase by the state's real frame count. Without this, phase 2+
    silently falls back to frame 0 in ``_png`` and every loop freezes after
    its second frame (walk/carry used to stop animating after 180ms).
    """
    count = STATE_FRAMES.get(state, 1)
    pm = _png(state, phase % count)
    if pm is not None:
        f = _factor(scale)
        if abs(f - 1.0) < 1e-6:
            return pm
        return pm.scaled(round(pm.width() * f), round(pm.height() * f),
                         Qt.IgnoreAspectRatio, Qt.FastTransformation)
    return _legacy_frame(state, phase, scale)


def sprite_size(scale: int) -> tuple[int, int]:
    f = _factor(scale)
    return round(CANVAS_W * f), round(CANVAS_H * f)


def foot_px(scale: int) -> int:
    """Distance from the sprite's top edge to the foot line, in screen pixels."""
    return round(FOOT_ROW * _factor(scale))


@lru_cache(maxsize=4)
def tray_pixmap() -> QPixmap:
    path = ASSETS / "tray.png"
    pm = QPixmap(str(path)) if path.is_file() else QPixmap()
    return pm if not pm.isNull() else frame_pixmap("idle", 0, BASE_SCALE)
