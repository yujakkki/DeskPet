"""极简进程内日志。

`pythonw.exe` 下 `print()` 全部丢失，没有日志就没法验证“30 分钟稳定”和
“卡顿发生在哪一层”。这里只做两件事：追加一行到 `logs/scene-YYYYMMDD.log`，
同时在有控制台时打到 stdout。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "logs"

_current: Path | None = None


def _path() -> Path:
    global _current
    day = time.strftime("%Y%m%d")
    target = LOG_DIR / f"scene-{day}.log"
    if _current != target:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _current = target
    return target


def log(tag: str, message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} [{tag}] {message}"
    try:
        with _path().open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    if sys.stderr is not None:
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass


def field(name: str, **values) -> None:
    """一行 key=value，便于直接 grep 出场景构建的性能记录。"""
    body = "  ".join(f"{k}={v}" for k, v in values.items())
    log(name, body)
