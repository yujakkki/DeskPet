"""Atomic-ish file move: rename on the same volume, staged copy across volumes."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

CHUNK = 1024 * 1024


def same_volume(a: Path, b: Path) -> bool:
    """Compare volumes using the nearest existing path (dst may not exist yet)."""
    def anchor(p: Path) -> Path:
        q = p if p.exists() else p.parent
        while not q.exists():
            q = q.parent
        return q
    return anchor(a).stat().st_dev == anchor(b).stat().st_dev


def move_file(src: Path, dst: Path) -> str:
    """Move src to dst. Returns 'rename' or 'copy'. Never overwrites dst."""
    if dst.exists():
        raise FileExistsError(f"目标已存在，拒绝覆盖: {dst}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    if same_volume(src, dst):
        os.rename(src, dst)
        return "rename"

    # Cross-volume: stage into a .part file, then atomic replace.
    tmp = dst.with_name(dst.name + ".part")
    if tmp.exists():
        tmp.unlink()
    try:
        with src.open("rb") as fin, tmp.open("wb") as fout:
            shutil.copyfileobj(fin, fout, CHUNK)
            fout.flush()
            os.fsync(fout.fileno())
        if tmp.stat().st_size != src.stat().st_size:
            raise IOError("跨卷复制后大小不一致")
        os.replace(tmp, dst)
        src.unlink()
        return "copy"
    except BaseException:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def restore(dst: Path, src: Path) -> None:
    """Undo one move without overwriting anything that reappeared at src."""
    if not dst.exists():
        raise FileNotFoundError(f"撤销源不存在: {dst}")
    if src.exists():
        stem, ext = os.path.splitext(src.name)
        n = 1
        while True:
            candidate = src.with_name(f"{stem} (还原{n}){ext}")
            if not candidate.exists():
                src = candidate
                break
            n += 1
    os.rename(dst, src)
