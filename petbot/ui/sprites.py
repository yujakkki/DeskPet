"""Robot sprites loaded from pixel-art PNGs.

Art pipeline: see tools/build_cream_sprites.py. Every frame is derived from one
base image so the silhouette never changes between animation states.

Geometry
    body        128 x 176 px, drawn 1:1 when bot.scale == 2
    canvas      128 x 224 px; rows 176..223 below the feet are transparent
    foot line   FOOT_ROW = 176 -> the bottom of the body, where it touches an icon

The old character-matrix renderer is kept as a fallback so a missing/corrupt
assets directory cannot stop the app from starting.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap

ASSETS = Path(__file__).resolve().parents[2] / "assets" / "sprites"
SKIN_ROOT = ASSETS.parent / "skins"     # assets/skins/<id>/，默认皮肤仍走 assets/sprites

BODY_W, BODY_H = 128, 176
CANVAS_W, CANVAS_H = 128, 224
FOOT_ROW = 176
BASE_SCALE = 100        # bot.scale 是百分比：100 = 原尺寸（128×176 画 1:1）

STATE_FRAMES = {
    "idle": 8, "walk": 8, "pick": 1, "carry": 8,
    "put": 1, "bump": 1, "peek": 1,
}

# ------------------------------------------------------------------ skins
_skin = "saucer"


def skins() -> list[tuple[str, Path]]:
    """可选皮肤：assets/skins/<id>/（含 skin.json）优先，最后兜底 assets/sprites。"""
    out: list[tuple[str, Path]] = []
    if SKIN_ROOT.is_dir():
        for sub in sorted(p for p in SKIN_ROOT.iterdir() if p.is_dir()):
            if (sub / "skin.json").is_file() and any(sub.glob("idle_*.png")):
                out.append((sub.name, sub))
    if not out:
        out.append(("default", ASSETS))
    return out


def skin_meta(name: str | None = None) -> dict:
    name = name or _skin
    for sid, path in skins():
        if sid == name:
            try:
                return json.loads((path / "skin.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
    return {}


def skin_dir(name: str | None = None) -> Path:
    name = name or _skin
    for sid, path in skins():
        if sid == name:
            return path
    return ASSETS


def set_skin(name: str) -> None:
    global _skin
    _skin = name or "saucer"
    _png.cache_clear()
    frame_pixmap.cache_clear()
    tray_pixmap.cache_clear()
    tray_icon.cache_clear()


def current_skin() -> str:
    return _skin


def state_frames(state: str) -> int:
    meta = skin_meta()
    if state == "idle":
        return int(meta.get("idle_frames") or STATE_FRAMES["idle"])
    return STATE_FRAMES.get(state, 1)


def skin_preview(name: str, w: int = 64, h: int = 88) -> QPixmap | None:
    """设置页卡片用：取 idle_0 原图整数倍缩到给定框内。"""
    src = skin_dir(name) / "idle_0.png"
    pm = QPixmap(str(src)) if src.is_file() else QPixmap()
    if pm.isNull():
        return None
    f = min(w / pm.width(), h / pm.height())
    return pm.scaled(max(1, round(pm.width() * f)), max(1, round(pm.height() * f)),
                     Qt.KeepAspectRatio, Qt.FastTransformation)


def top_row(name: str | None = None) -> int:
    """idle_0 里最上面一行非透明像素（头顶行），供"举头顶"皮肤算图标位置。"""
    path = skin_dir(name) / "idle_0.png"
    im = QImage(str(path)).convertToFormat(QImage.Format_ARGB32)
    if im.isNull():
        return 0
    for y in range(im.height()):
        for x in range(im.width()):
            if (im.pixel(x, y) >> 24) & 0xFF > 8:
                return y
    return 0

# 飞碟：没有手，靠机腹下的引力光束吸东西，所以图标挂在光束下方而不是头顶。
# 164 是图标上缘行，正好盖住光束被截断的那条平缝；216 是图标下缘。
HELD_TOP = 164
HELD_BOTTOM = 216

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
    """scale 现在是百分比（100 = 原尺寸 1:1，见 BASE_SCALE）。"""
    return max(10, scale) / BASE_SCALE


@lru_cache(maxsize=64)
def _png(state: str, phase: int) -> QPixmap | None:
    base = skin_dir()
    for name in (f"{state}_{phase}.png", f"{state}_0.png"):
        path = base / name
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
    count = state_frames(state)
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
    path = skin_dir() / "tray.png"
    pm = QPixmap(str(path)) if path.is_file() else QPixmap()
    return pm if not pm.isNull() else frame_pixmap("idle", 0, BASE_SCALE)


@lru_cache(maxsize=4)
def tray_icon() -> QIcon:
    """托盘图标：优先多尺寸 tray.ico（16/24/32/48 各自原生），
    单张 tray.png 被 Qt 缩到 16px 会糊（整只角色缩成一小坨）。"""
    ico = skin_dir() / "tray.ico"
    if ico.is_file():
        return QIcon(str(ico))
    return QIcon(tray_pixmap())
