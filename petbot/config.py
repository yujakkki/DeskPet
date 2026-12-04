"""Settings loader - defaults from config/settings.default.json, no external deps."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "settings.json"
DEFAULT_PATH = ROOT / "config" / "settings.default.json"


def load_settings(path: Path | None = None) -> dict:
    path = path or CONFIG_PATH
    if not path.exists():
        # 首次启动（或便携版解压后）：从脱敏模板复制一份用户配置
        if not DEFAULT_PATH.exists():
            raise FileNotFoundError(f"缺少配置文件：{path}（也没有 {DEFAULT_PATH}）")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(DEFAULT_PATH, path)
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if _migrate_scale(data):
        save_settings(data, path)      # 一次性迁移写回，避免每次启动重算
    return data


def _migrate_scale(data: dict) -> bool:
    """bot.scale 从旧的 1-4 整数倍率迁到百分比（2026-11-28）。

    旧语义：2 = 原尺寸 1:1（sprites.BASE_SCALE 曾经是 2）。
    新语义：100 = 原尺寸，于是旧值 ×50 就等价（2→100 / 3→150 / 1→50 / 4→200）。
    """
    bot = data.get("bot")
    if not isinstance(bot, dict):
        return False
    scale = bot.get("scale")
    if isinstance(scale, int) and 1 <= scale <= 4:
        bot["scale"] = scale * 50
        return True
    return False


def save_settings(settings: dict, path: Path | None = None) -> None:
    path = path or CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


def rules_fingerprint(settings: dict) -> str:
    """Changes to rules/categories invalidate the 'already previewed' flag."""
    import hashlib
    payload = json.dumps(
        {"categories": settings["categories"], "rules": settings["rules"],
         "never_move": settings["never_move"]},
        ensure_ascii=False, sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()
