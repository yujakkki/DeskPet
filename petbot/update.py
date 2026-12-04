# -*- coding: utf-8 -*-
"""更新推送：查 GitHub Releases 的最新 tag，比当前版本新就提醒。

只说三件事：查哪个仓库、多久查一次、什么时候不联网。

- 仓库：`update.repo`，留空回退 `feedback.repo`；两个都空就**完全不联网**。
- 频率：默认启动 15 秒后一次，之后每 `update.check_hours`（默认 24）小时一次。
- 请求：一个 GET `/releases/latest`，UA 只带版本号，不带任何机器/用户标识。

网络错误、限流、仓库不存在一律当作「没有更新」，不弹错误——更新是锦上添花，
不能因为查不到就打扰用户。
"""
from __future__ import annotations

import json
import re
import urllib.request

from . import __version__

API = "https://api.github.com/repos/{repo}/releases/latest"
TIMEOUT = 8.0


def repo_of(settings: dict) -> str:
    """`owner/name`；没配返回空串。接受完整 URL 写法。"""
    cfg = settings.get("update") or {}
    repo = str(cfg.get("repo") or "").strip()
    if not repo:
        repo = str((settings.get("feedback") or {}).get("repo") or "").strip()
    if "github.com" in repo:
        repo = repo.split("github.com", 1)[1]
    repo = repo.strip("/").removesuffix(".git")
    parts = [p for p in repo.split("/") if p]
    return f"{parts[0]}/{parts[1]}" if len(parts) >= 2 else ""


def _ver(text: str) -> tuple[int, int, int] | None:
    m = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text or "")
    if not m:
        return None
    return tuple(int(g or 0) for g in m.groups())     # type: ignore[return-value]


def is_newer(latest: str, current: str = __version__) -> bool:
    """`latest` 严格大于 `current` 才算新版本；解析不了就当没有更新。"""
    a, b = _ver(latest), _ver(current)
    if a is None or b is None:
        return False
    return a > b


def latest(repo: str, timeout: float = TIMEOUT) -> tuple[str, str] | None:
    """返回 (tag, 下载页)。仓库没有任何 release 时返回 None。"""
    req = urllib.request.Request(
        API.format(repo=repo),
        headers={"User-Agent": f"DeskPet/{__version__}",
                 "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    tag = str(data.get("tag_name") or "").strip()
    url = str(data.get("html_url") or f"https://github.com/{repo}/releases")
    return (tag, url) if tag else None


def check(settings: dict) -> tuple[str, str] | None:
    """有新版本 → (tag, 下载页)；否则 None。异常全部吞掉。"""
    repo = repo_of(settings)
    if not repo:
        return None
    try:
        info = latest(repo)
    except Exception:                                # noqa: BLE001 - 网络/解析都算没更新
        return None
    if info is None:
        return None
    tag, url = info
    return (tag, url) if is_newer(tag) else None
