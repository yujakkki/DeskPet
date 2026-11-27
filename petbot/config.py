"""Settings loader - defaults from config/settings.json, no external deps."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "settings.json"


def load_settings(path: Path | None = None) -> dict:
    path = path or CONFIG_PATH
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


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
