# -*- coding: utf-8 -*-
"""主题定义：`assets/themes/<id>/theme.json` → 配置对象。

只做参数装载，不含渲染逻辑 —— 海岛仍走 `terrain.compose`，月球仍走
`moonterrain.compose`，帧调度与脏区推送全在 controller。加主题不用碰引擎。

纪律：缺字段一律继承 dataclass 默认值，**不改任何默认值**（交接文档 §9），
所以 `theme.json` 只写「这个主题显式要的值」，不是全量快照。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..applog import log
from . import moonterrain, terrain

ROOT = Path(__file__).resolve().parents[2]
THEMES_DIR = ROOT / "assets" / "themes"

# 旧命令行/配置里的别名（--theme sea|moon）→ 主题目录名
ALIASES = {"sea": "open-01", "moon": "moon-01"}


@dataclass
class ThemeDef:
    id: str
    kind: str = "sea"                     # "sea" | "moon"
    label: str = ""
    scene: dict = field(default_factory=dict)
    """覆盖 SceneConfig 里与主题相关的字段（素材名、浪参数）。"""
    terrain: dict = field(default_factory=dict)
    """覆盖 TerrainConfig（海岛生成层）。"""
    moon: dict = field(default_factory=dict)
    """覆盖 MoonConfig（月球环形山）。"""

    def terrain_config(self) -> terrain.TerrainConfig:
        return _apply(terrain.TerrainConfig(), self.terrain)

    def moon_config(self) -> moonterrain.MoonConfig:
        return _apply(moonterrain.MoonConfig(), self.moon)


def _apply(obj, data: dict):
    for key, val in data.items():
        if not hasattr(obj, key):
            raise KeyError(f"{type(obj).__name__} 没有字段 {key!r}")
        if isinstance(getattr(obj, key), tuple):
            val = tuple(val)
        setattr(obj, key, val)
    return obj


def available() -> list[str]:
    if not THEMES_DIR.is_dir():
        return []
    return sorted(p.parent.name for p in THEMES_DIR.glob("*/theme.json"))


def load(theme_id: str) -> ThemeDef:
    tid = ALIASES.get(theme_id, theme_id)
    path = THEMES_DIR / tid / "theme.json"
    if not path.is_file():
        log("scene", f"主题 {theme_id!r} 缺 theme.json，回退 dataclass 默认值")
        return ThemeDef(id=tid)
    data = json.loads(path.read_text(encoding="utf-8"))
    return ThemeDef(
        id=tid,
        kind=data.get("kind", "sea"),
        label=data.get("label", ""),
        scene=dict(data.get("scene") or {}),
        terrain=dict(data.get("terrain") or {}),
        moon=dict(data.get("moon") or {}),
    )


__all__ = ["ThemeDef", "available", "load", "THEMES_DIR", "ALIASES"]
