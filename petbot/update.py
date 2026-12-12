# -*- coding: utf-8 -*-
"""更新推送：版本清单 + GitHub Releases 回退，比当前版本新就提醒。

国内直连 github.com / api.github.com 不通，所以主通道是仓库里的
`update/manifest.json`，经 jsDelivr / ghfast / raw 多源拉取；GitHub API
只作为「有代理的用户」的回退。

- 清单：`update/manifest.json`，由 `tools/release.py` 每次发版自动更新。
  里面写最新版本、增量包/代码包的下载地址、大小和 sha256。
- 下载地址写的是 GitHub 原始 URL，客户端按镜像前缀重写（ghfast 实测可通）；
  sha256 写在清单里，代理被换包会校验失败。
- 频率：启动 15 秒后一次，之后每 `update.check_hours` 小时一次。
- 隐私：只发版本号 UA，不带任何机器/用户标识；网络错误一律当没更新。

仓库查找顺序：`update.repo` → `feedback.repo` → 内置官方仓库。
想彻底不联网就把 `update.enabled` 设成 false；`update.manifest` 可以写一个
自定义清单地址（字符串或列表），调试用。
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import __version__

API = "https://api.github.com/repos/{repo}/releases/latest"
TIMEOUT = 8.0
MANIFEST_TIMEOUT = 5.0      # 每个清单源单独限时；四源并发，整体看最慢的那个
RAW = "https://raw.githubusercontent.com/{repo}/master/update/manifest.json"
DEFAULT_REPO = "yujakkki/DeskPet"     # 配置里没写仓库时的兜底

# 清单的多源顺序：国内可达优先，raw 直连放最后。
MANIFEST_URLS = (
    "https://cdn.jsdelivr.net/gh/{repo}@master/update/manifest.json",
    "https://ghfast.top/" + RAW,
    "https://ghproxy.net/" + RAW,
    RAW,
)

# 下载镜像前缀：清单里存原始 GitHub URL，这里按顺序重写。空串 = 直连。
MIRRORS = ("https://ghfast.top/", "https://ghproxy.net/", "")


@dataclass
class Pack:
    """一个更新包。kind: delta = 只含变化的文件；code = 全部主代码。"""

    kind: str
    url: str
    base: str = ""
    size: int = 0
    sha256: str = ""
    deletes: list[str] = field(default_factory=list)


@dataclass
class Update:
    version: str
    page: str
    notes: str = ""
    pan: str = ""
    mirrors: tuple[str, ...] = ()
    packs: list[Pack] = field(default_factory=list)


def repo_of(settings: dict) -> str:
    """`owner/name`；配置里没写就用内置官方仓库。接受完整 URL 写法。"""
    cfg = settings.get("update") or {}
    repo = str(cfg.get("repo") or "").strip()
    if not repo:
        repo = str((settings.get("feedback") or {}).get("repo") or "").strip()
    if not repo:
        repo = DEFAULT_REPO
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


def _get_json(url: str, timeout: float = TIMEOUT) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"DeskPet/{__version__}",
                 "Accept": "application/json",
                 # 清单要新鲜：别让 CDN 拿旧缓存糊弄
                 "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("manifest 不是对象")
    return data


def _urls(settings: dict, repo: str) -> list[str]:
    """清单候选地址；`update.manifest` 可覆盖（字符串或列表）。"""
    custom = (settings.get("update") or {}).get("manifest")
    if isinstance(custom, str) and custom.strip():
        return [custom.strip()]
    if isinstance(custom, list) and custom:
        return [str(u).strip() for u in custom if str(u).strip()]
    stamp = int(time.time() // 3600)          # 每小时换一次查询串，绕 CDN 缓存
    out = []
    for tpl in MANIFEST_URLS:
        url = tpl.format(repo=repo)
        if url.startswith("https://cdn.jsdelivr.net/"):
            url += f"?h={stamp}"
        out.append(url)
    return out


def _pack_of(raw: dict) -> Pack | None:
    url = str(raw.get("url") or "").strip()
    if not url:
        return None
    kind = str(raw.get("kind") or "code").strip()
    return Pack(
        kind=kind,
        url=url,
        base=str(raw.get("base") or "").strip(),
        size=int(raw.get("size") or 0),
        sha256=str(raw.get("sha256") or "").strip(),
        deletes=[str(d) for d in (raw.get("deletes") or [])],
    )


def manifest(settings: dict) -> Update | None:
    """拉版本清单；全源失败返回 None（不抛错）。

    每个源都试一遍，取**版本号最大**的那一份：CDN 缓存过期时（jsDelivr 的
    `@master` 会盯住 12 小时前的提交）第一个源可能还是旧版本，只认第一个
    成功源就会永远错过新版本，2026-12-12 实机踩过。
    """
    repo = repo_of(settings)
    if not repo:
        return None
    urls = _urls(settings, repo)

    def fetch(url: str) -> dict | None:
        try:
            return _get_json(url, timeout=MANIFEST_TIMEOUT)
        except Exception:                    # noqa: BLE001 - 单个源挂了不算错
            return None

    # 并发拉：四个源串行要 30 秒以上，桌面端会以为「检查更新卡住了」。
    with ThreadPoolExecutor(max_workers=len(urls)) as pool:
        datas = [d for d in pool.map(fetch, urls) if d is not None]

    best: Update | None = None
    best_ver: tuple[int, int, int] | None = None
    for data in datas:
        upd = _update_of(data, repo)
        if upd is None:
            continue
        ver = _ver(upd.version)
        if best is None or (ver is not None and (best_ver is None or ver > best_ver)):
            best, best_ver = upd, ver
    return best


def _update_of(data: dict, repo: str) -> Update | None:
    """把清单 dict 转成 Update；版本号缺失返回 None。"""
    version = str(data.get("version") or "").strip()
    if not version:
        return None
    packs = [p for p in (_pack_of(x) for x in (data.get("packs") or [])
                         if isinstance(x, dict)) if p is not None]
    return Update(
        version=version,
        page=str(data.get("page") or f"https://github.com/{repo}/releases"),
        notes=str(data.get("notes") or ""),
        pan=str(data.get("pan") or ""),
        mirrors=tuple(data.get("mirrors") or MIRRORS),
        packs=packs,
    )


def github_latest(repo: str, timeout: float = TIMEOUT) -> Update | None:
    """GitHub API 回退：拿 tag 和 zip 附件（有 digest 才带 sha256）。"""
    data = _get_json(API.format(repo=repo), timeout)
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return None
    page = str(data.get("html_url") or f"https://github.com/{repo}/releases")
    packs: list[Pack] = []
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if not url.endswith(".zip"):
            continue
        digest = str(asset.get("digest") or "")
        sha = digest.split("sha256:", 1)[1] if digest.startswith("sha256:") else ""
        packs.append(Pack(
            kind="code",
            url=url,
            size=int(asset.get("size") or 0),
            sha256=sha,
        ))
        if "code" in name or "portable" in name:
            packs.insert(0, packs.pop())     # 主代码包排前面
    return Update(version=tag.lstrip("vV"), page=page, packs=packs)


def check(settings: dict) -> Update | None:
    """有更新 → Update；否则 None。网络异常全部吞掉。"""
    upd = manifest(settings)
    if upd is None:
        repo = repo_of(settings)
        if not repo:
            return None
        try:
            upd = github_latest(repo)
        except Exception:                    # noqa: BLE001 - 网络/解析都算没更新
            return None
    if upd is None or not is_newer(upd.version):
        return None
    return upd


def pick_pack(upd: Update, current: str = __version__) -> Pack | None:
    """优先「基于当前版本」的增量包；否则退回全量代码包。"""
    for pack in upd.packs:
        if pack.kind == "delta" and pack.base == current and pack.sha256:
            return pack
    for pack in upd.packs:
        if pack.kind == "code" and pack.sha256:
            return pack
    return None


def _is_repo_base(prefix: str) -> bool:
    """镜像前缀是「仓库根」型（jsDelivr / raw）还是「host 代理」型。

    前者拼相对路径（`update/packs/x.zip`），后者拼完整 GitHub URL。
    两类型混拼出来的地址一定 404，白白多等一轮超时。
    """
    return "raw.githubusercontent.com" in prefix or "/gh/" in prefix


def pack_urls(pack: Pack, upd: Update) -> list[str]:
    """按镜像拼出候选下载地址，去重。"""
    base = (pack.url or "").strip()
    if not base:
        return []
    mirrors = list(upd.mirrors or MIRRORS)
    if "://" in base:                        # 绝对地址：host 前缀 + 直连
        candidates = [m + base for m in mirrors if not _is_repo_base(m)] + [base]
    else:                                    # 仓库内相对路径：只能拼仓库根
        candidates = [m + base for m in mirrors if _is_repo_base(m)]
    out: list[str] = []
    for url in candidates:
        if url not in out:
            out.append(url)
    return out
