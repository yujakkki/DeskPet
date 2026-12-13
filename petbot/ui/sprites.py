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


def _alias(state: str) -> str:
    """引擎状态名 -> 素材名：skin.json 的 aliases，未声明就同名。

    鳄鱼战士把 angry / tap / idle_b 分别挂在 bump / pick / peek 后面，
    状态机（bump、pick、peek）不用改，素材不必改名。
    """
    aliases = skin_meta().get("aliases") or {}
    return str(aliases.get(state, state))


def idle_alt() -> str:
    """第二个待机状态（skin.json 的 idle_alt），没有就返回空串。"""
    return str(skin_meta().get("idle_alt") or "")


def state_ms(state: str) -> int:
    """皮肤对该状态要求的最短播放时长（毫秒，0 = 用调用方给的）。"""
    ms = skin_meta().get("state_ms") or {}
    return int(ms.get(state) or ms.get(_alias(state)) or 0)


def has_state(state: str) -> bool:
    """该皮肤有没有这个状态的素材（没有就不触发 tap 这类反应）。"""
    return (skin_dir() / f"{_alias(state)}_0.png").is_file()


def skin_scale() -> float:
    """皮肤要求的显示倍率（skin.json 的 render_scale，默认 1.0）。

    Not Gwen 是 1.5：素材按原像素存，渲染时放大，避免二次采样。
    """
    try:
        return float(skin_meta().get("render_scale") or 1.0)
    except (TypeError, ValueError):
        return 1.0


def frame_ms(state: str) -> int:
    """皮肤声明的帧间隔（毫秒，0 = 用全局设置）。"""
    meta = skin_meta()
    if state.startswith("idle"):
        return int(meta.get("idle_frame_ms") or 0)
    return int(meta.get("frame_ms") or 0)


def is_static(state: str) -> bool:
    """该状态只画最后一帧。

    Not Gwen 的 carry 是「抱起」的一次性动作，末帧才是持物姿势；
    搬着东西走路时若还循环它，就等于边走边反复抓空气。
    """
    return state in (skin_meta().get("static_states") or [])


def to_walk_frames() -> int:
    """起步过渡播到第几帧（skin.json 的 to_walk_frames，默认整段）。"""
    meta = skin_meta()
    want = int(meta.get("to_walk_frames") or 0)
    return min(want, state_frames("to_walk")) if want else state_frames("to_walk")


def state_frame_ms(state: str) -> int:
    """个别状态的专属帧间隔（skin.json 的 state_frame_ms，0 = 用全局）。

    Not Gwen 的 carry / put 走 45ms，比走路的 87ms 快，抓取放下不拖沓。
    """
    per = skin_meta().get("state_frame_ms") or {}
    return int(per.get(state) or per.get(_alias(state)) or 0)


def idle_alt_ms() -> tuple[int, int] | None:
    """待机轮播间隔区间（毫秒，skin.json 的 idle_alt_ms），None = 用全局默认。"""
    v = skin_meta().get("idle_alt_ms")
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return int(v[0]), int(v[1])
    return None


def no_mirror(state: str) -> bool:
    """该状态永不镜像（skin.json 的 no_mirror_states，按状态名精确匹配）。

    正面 idle / 正面 tap 是左右对称的正面像，翻过来只会把不对称的细节（发旋、
    蝴蝶结）翻个面（2026-12-12 用户定）。只匹本状态，不吞 idle_b。
    """
    return state in (skin_meta().get("no_mirror_states") or [])


def mirror_always(state: str) -> bool:
    """该状态强制头朝左（skin.json 的 mirror_states）。

    正面待机 / tap / anger 这类原地动作统一朝左，和走路时的朝向规则脱钩；
    以前 tap 跟着上次移动方向走，站着点一下就会突然翻面（2026-12-12 用户报的 bug）。
    """
    for s in skin_meta().get("mirror_states") or []:
        if state == s or state.startswith(f"{s}_"):
            return True
    return False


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
    """帧数：皮肤 skin.json 的 frames 优先（鳄鱼的 put/pick/bump/peek 都是 8 帧）。"""
    meta = skin_meta()
    key = _alias(state)
    frames = meta.get("frames") or {}
    if key in frames:
        return max(1, int(frames[key]))
    if state.startswith("idle"):
        return int(meta.get("idle_frames") or STATE_FRAMES["idle"])
    return STATE_FRAMES.get(key, 1)


def skin_preview(name: str, w: int = 64, h: int = 88) -> QPixmap | None:
    """设置页卡片用：先裁到角色内容框，再缩进给定框内。

    128×224 画布里角色只占中间 ~90×122，整张缩到 88 高（0.39 倍）细节会糊成
    一团（Not Gwen 的细线最明显）。裁掉透明边再按内容框缩放，角色更大更清楚。
    """
    src = skin_dir(name) / "idle_0.png"
    pm = QPixmap(str(src)) if src.is_file() else QPixmap()
    if pm.isNull():
        return None
    img = pm.toImage()
    x0, y0, x1, y1 = img.width(), img.height(), -1, -1
    for y in range(img.height()):
        for x in range(img.width()):
            if (img.pixel(x, y) >> 24) > 8:      # ARGB 高位是 alpha
                x0, y0 = min(x0, x), min(y0, y)
                x1, y1 = max(x1, x), max(y1, y)
    if x1 < 0:
        return None
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    f = min(w / bw, h / bh)
    return pm.copy(x0, y0, bw, bh).scaled(
        max(1, round(bw * f)), max(1, round(bh * f)),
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
    st = _alias(state)
    for name in (f"{st}_{phase}.png", f"{st}_0.png"):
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
    if is_static(state):           # carry 这类一次性动作：走路时冻结末帧（持物姿势）
        phase = count - 1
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


@lru_cache(maxsize=32)
def _content_half(skin: str, state: str) -> int:
    path = skin_dir(skin) / f"{_alias(state)}_0.png"
    if not path.is_file():
        return CANVAS_W // 2
    from PIL import Image
    bbox = Image.open(path).getchannel("A").getbbox()
    return (bbox[2] - bbox[0]) // 2 if bbox else CANVAS_W // 2


def content_half_width(state: str = "idle") -> int:
    """精灵内容（非透明像素）半宽，素材像素单位。

    站位偏移要用它：宠物脚点挪到图标旁边时，要让她的身体边缘刚好越过图标，
    不能靠写死的数字（不同皮肤宽窄差别很大）。缓存按皮肤名做键，换装不串图。
    """
    return _content_half(_skin, state)


@lru_cache(maxsize=32)
def _content_top_px(skin: str, state: str) -> int:
    path = skin_dir(skin) / f"{_alias(state)}_0.png"
    if not path.is_file():
        return 0
    from PIL import Image
    bbox = Image.open(path).getchannel("A").getbbox()
    return bbox[1] if bbox else 0


def content_top(state: str = "idle") -> int:
    """精灵内容（头顶）距画布顶边的像素数，素材像素单位。

    气泡挂点用它：画布顶部有一大截透明区（Not Gwen 约 54px，150% 后 81px），
    挂窗口顶边会让气泡离脑袋很远（2026-12-13 用户报）。
    """
    return _content_top_px(_skin, state)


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
