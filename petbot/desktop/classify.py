"""Extension rules + skip reasons. Pure logic, no OS/Qt side effects."""
from __future__ import annotations

import os
from pathlib import Path

from ..core.models import SkipItem

# Candidate category keys; 'never_move' is checked first. This order is the
# folder layout order on screen, so keep it from most-used to least-used.
CATEGORY_ORDER = (
    "word", "pdf", "ppt", "excel", "text",
    "images", "archives", "installers", "media",
)


def _ext(path: Path) -> str:
    return path.suffix.lower()


def skip_reason(path: Path, settings: dict) -> str | None:
    """Return a human-readable reason when this item must stay on the desktop."""
    nm = settings["never_move"]
    name = path.name
    ext = _ext(path)

    if name in nm["names"]:
        return "系统文件"
    if any(name.startswith(p) for p in nm["name_prefixes"]):
        return "Office 临时锁文件"
    if ext in [e.lower() for e in nm["extensions"]]:
        return f"受保护类型 {ext}"
    if nm["unknown_extensions"] and ext not in _all_rule_exts(settings):
        return f"未知类型 {ext or '(无扩展名)'}"
    return None


def file_attributes(path: Path) -> int:
    from ..desktop.win32defs import FILE_ATTRIBUTE_INVALID, kernel32
    return int(kernel32.GetFileAttributesW(str(path)))


def skip_reason_full(path: Path, settings: dict) -> str | None:
    """fs-level skip reasons (hidden/system/reparse/folder) plus name rules."""
    from ..desktop.win32defs import (
        FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_HIDDEN, FILE_ATTRIBUTE_INVALID,
        FILE_ATTRIBUTE_OFFLINE, FILE_ATTRIBUTE_REPARSE_POINT, FILE_ATTRIBUTE_SYSTEM,
    )
    attrs = file_attributes(path)
    if attrs == FILE_ATTRIBUTE_INVALID:
        return "无法读取属性"
    if attrs & FILE_ATTRIBUTE_DIRECTORY:
        return "文件夹"
    if attrs & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM):
        return "隐藏/系统文件"
    if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
        return "链接/重解析点"
    if attrs & FILE_ATTRIBUTE_OFFLINE:
        return "离线云占位文件"
    return skip_reason(path, settings)


def _all_rule_exts(settings: dict) -> set[str]:
    out: set[str] = set()
    for exts in settings["rules"].values():
        out.update(e.lower() for e in exts)
    return out


def classify(path: Path, settings: dict) -> str | None:
    ext = _ext(path)
    for key in CATEGORY_ORDER:
        if ext in [e.lower() for e in settings["rules"].get(key, [])]:
            return key
    return None


def describe_skip(path: Path, settings: dict) -> SkipItem:
    return SkipItem(path, skip_reason_full(path, settings) or "未分类")
