# -*- coding: utf-8 -*-
"""更新包落地：下载 → 校验 → 解压 → 原地应用（带备份与回滚）。

只替换主代码：`petbot/`、`assets/`、`run.py`、`cli.py`、`README.md`、
`config/settings.default.json`。**不碰 `python/` 与 `vendor/Filee`** ——
这两个目录体积大（合计数百 MB）且极少需要随版本变化，更新包因此能小到
几百 KB（增量包）或几十 MB（代码包）。

应用顺序：先把包装到 `state/update/stage/`，写 `pending.json`，再逐文件
「备份 → 写临时名 → os.replace 原子替换」。替换完核对
`petbot/__init__.py` 里的版本号，对不上就整体回滚。
进程中途崩溃时，下次启动 `recover_pending()` 会重放一遍（幂等）。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "state" / "update"
UA = f"DeskPet/{__version__}"
CHUNK = 256 * 1024

# 允许被更新包覆盖的路径（相对 ROOT）。白名单之外的条目一律忽略，
# 防止一个坏包（或代理篡改过的包）往任意位置写文件。
SAFE_DIRS = ("petbot", "assets")
SAFE_FILES = ("run.py", "cli.py", "README.md")
SAFE_EXACT = ("config/settings.default.json",)


class UpdateError(RuntimeError):
    pass


def _tell(progress, frac: float, text: str) -> None:
    if progress is None:
        return
    try:
        progress(max(0.0, min(1.0, frac)), text)
    except Exception:                        # noqa: BLE001 - 进度条不该影响更新
        pass


def _allowed(rel: str) -> bool:
    rel = rel.replace("\\", "/")
    if rel in SAFE_EXACT:
        return True
    parts = Path(rel).parts
    if not parts:
        return False
    if parts[0] in SAFE_DIRS and len(parts) > 1:
        return True
    return len(parts) == 1 and parts[0] in SAFE_FILES


# ------------------------------------------------------------------ 下载
def download(urls: list[str], dest: Path, size: int = 0, sha256: str = "",
             progress=None, span: tuple[float, float] = (0.0, 0.85)) -> Path:
    """按顺序试每个地址；大小/sha256 对不上就换下一个，全失败才抛错。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for url in urls:
        part = dest.with_name(dest.name + ".part")
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Cache-Control": "no-cache"})
            digest = hashlib.sha256()
            done = 0
            last = 0.0
            with urllib.request.urlopen(req, timeout=20) as resp:
                total = int(resp.headers.get("Content-Length") or 0) or size
                with part.open("wb") as fh:
                    while True:
                        chunk = resp.read(CHUNK)
                        if not chunk:
                            break
                        fh.write(chunk)
                        digest.update(chunk)
                        done += len(chunk)
                        now = time.monotonic()
                        if now - last > 0.15:
                            last = now
                            frac = (done / total) if total else 0.0
                            _tell(progress,
                                  span[0] + (span[1] - span[0]) * min(1.0, frac),
                                  f"下载 {int(min(1.0, frac) * 100)}%")
            if size and part.stat().st_size != size:
                raise UpdateError("大小对不上")
            if sha256 and digest.hexdigest().lower() != sha256.lower():
                raise UpdateError("sha256 对不上")
            part.replace(dest)
            return dest
        except Exception as exc:             # noqa: BLE001 - 换下一个源
            errors.append(str(exc) or type(exc).__name__)
            part.unlink(missing_ok=True)
    raise UpdateError("下载失败：" + "；".join(errors[:2]))


# ------------------------------------------------------------------ 解压
def extract(zip_path: Path, dest: Path) -> Path:
    """解压到空目录；拒绝绝对路径和 `..`，防路径穿越。"""
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            parts = Path(name).parts
            if name.startswith("/") or ".." in parts or not parts:
                continue
            zf.extract(info, dest)
    return dest


# ------------------------------------------------------------------ 应用
def _read_version() -> str:
    try:
        text = (ROOT / "petbot" / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    marker = "__version__"
    for line in text.splitlines():
        if line.strip().startswith(marker):
            return line.split("=", 1)[-1].strip().strip("\"'")
    return ""


def _copy_over(src: Path, rel: Path, backup: Path) -> None:
    dst = ROOT / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        kept = backup / rel
        kept.parent.mkdir(parents=True, exist_ok=True)
        if not kept.exists():
            shutil.copy2(dst, kept)
    tmp = dst.with_name(dst.name + ".new")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _rollback(stage: Path, backup: Path) -> None:
    """还原备份，并删掉这次新加的文件。删除的旧文件也在备份里，一并回填。"""
    for src in stage.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(stage)
        if not _allowed(str(rel)):
            continue
        if not (backup / rel).exists():
            (ROOT / rel).unlink(missing_ok=True)      # 新文件，回滚就删掉
    for kept in backup.rglob("*"):
        if kept.is_file():
            rel = kept.relative_to(backup)
            dst = ROOT / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(kept, dst)


def _prune(keep: Path) -> None:
    """只留最近一份备份，其余删掉。"""
    for child in STATE.glob("backup-*"):
        if child != keep and child.is_dir():
            shutil.rmtree(child, ignore_errors=True)


def _apply_pending(progress=None) -> str:
    """重放 pending.json。返回装好的版本；没有待装内容返回空串。"""
    pending = STATE / "pending.json"
    if not pending.is_file():
        return ""
    try:
        info = json.loads(pending.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pending.unlink(missing_ok=True)
        return ""
    version = str(info.get("version") or "")
    deletes = [str(d) for d in (info.get("deletes") or [])]
    stage = STATE / "stage"
    if not stage.is_dir() or not version:
        pending.unlink(missing_ok=True)
        return ""

    backup = STATE / f"backup-{version}"
    backup.mkdir(parents=True, exist_ok=True)
    try:
        files = [p for p in stage.rglob("*")
                 if p.is_file() and _allowed(str(p.relative_to(stage)))]
        for i, src in enumerate(files):
            _copy_over(src, src.relative_to(stage), backup)
            if files:
                _tell(progress, 0.92 + 0.07 * (i + 1) / len(files), "安装中")
        for rel in deletes:
            if not _allowed(rel):
                continue
            dst = ROOT / rel
            if dst.is_file():
                kept = backup / rel
                kept.parent.mkdir(parents=True, exist_ok=True)
                if not kept.exists():
                    shutil.copy2(dst, kept)
                dst.unlink(missing_ok=True)
        if _read_version() != version:
            raise UpdateError("版本号没对上")
    except Exception as exc:                 # noqa: BLE001 - 失败就整体回滚
        _rollback(stage, backup)
        pending.unlink(missing_ok=True)
        shutil.rmtree(stage, ignore_errors=True)
        raise UpdateError(f"安装失败已回滚：{exc}") from exc

    pending.unlink(missing_ok=True)
    shutil.rmtree(stage, ignore_errors=True)
    _prune(backup)            # 备份留着，新版要是跑不动还能手动翻回去
    (STATE / "applied.json").write_text(
        json.dumps({"version": version, "ts": int(time.time())}),
        encoding="utf-8")
    return version


def install(pack, urls: list[str], version: str, progress=None) -> str:
    """完整流程：下载 → 校验 → 解压 → 应用。返回装好的版本号。"""
    STATE.mkdir(parents=True, exist_ok=True)
    zip_path = STATE / "pack.zip"
    _tell(progress, 0.0, "连接中")
    download(urls, zip_path, pack.size, pack.sha256, progress, (0.0, 0.85))
    _tell(progress, 0.86, "解压中")
    stage = extract(zip_path, STATE / "stage")
    zip_path.unlink(missing_ok=True)
    # 先记意图再动文件：中途断电，下次启动能接着装
    (STATE / "pending.json").write_text(json.dumps({
        "version": version, "deletes": list(pack.deletes)}, ensure_ascii=False),
        encoding="utf-8")
    return _apply_pending(progress)


def recover_pending() -> str:
    """启动时调用：有半截更新就接着装完。异常一律吞掉，不拦启动。"""
    try:
        return _apply_pending(None)
    except Exception:                        # noqa: BLE001
        return ""


def restart_args() -> list[str]:
    """重启命令：等旧进程放掉单实例锁（run.py --restart 自己重试）。"""
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.is_file():
        exe = pyw
    return [str(exe), str(ROOT / "run.py"), "--restart"]


def schedule_restart() -> bool:
    """拉起新版进程（旧进程随后退出并释放互斥量）。"""
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(restart_args(), cwd=str(ROOT), close_fds=True,
                         creationflags=flags)
        return True
    except OSError:
        return False
