"""Which formats a dropped file offers, by category.

Pure data + pure functions: no Qt, no subprocess, so the扇区 table can be
unit-tested and read from settings without spinning up the app.

Rule (matches docs/转换圆环设计.md): the ring shows the category's target
list minus the source format itself - dropping a .jpg must never offer JPG.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Special pseudo-target: opens the merge/split/compress sub-ring.
PDF_OPS = "pdf-ops"


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    exts: frozenset[str]
    targets: tuple[str, ...]
    color: str
    # filee preset id for targets that are not plain formats
    op_presets: dict[str, str] = field(default_factory=dict)


def _c(key, label, exts, targets, color, ops=None) -> Category:
    return Category(key, label, frozenset(exts), tuple(targets), color, ops or {})


CATEGORIES: dict[str, Category] = {
    "image": _c("image", "图片",
                ["jpg", "jpeg", "png", "webp", "heic", "gif", "bmp", "tiff", "tif", "avif", "psd", "svg"],
                ["jpg", "png", "webp", "gif", "ico", "pdf"], "#1d9e75"),
    "doc": _c("doc", "文档",
              ["docx", "doc", "odt", "rtf", "txt", "md", "markdown", "html", "htm"],
              ["pdf", "docx", "md", "txt", "html"], "#185fa5"),
    "pdf": _c("pdf", "PDF", ["pdf"],
              ["docx", "png", "txt", "jpg", PDF_OPS], "#d85a30",
              ops={"合并 PDF": "merge-pdf", "拆分 PDF": "pdf-split", "压缩 PDF": "compress-pdf"}),
    "video": _c("video", "视频",
                ["mp4", "mkv", "mov", "avi", "webm", "flv", "wmv", "m4v"],
                ["mp4", "gif", "mp3", "webm"], "#534ab7"),
    "audio": _c("audio", "音频",
                ["mp3", "wav", "flac", "m4a", "aac", "ogg", "wma", "opus"],
                ["mp3", "wav", "flac", "m4a"], "#d4537e"),
    "model3d": _c("model3d", "3D 模型",
                  ["stl", "step", "stp", "obj", "3mf", "glb", "gltf", "fbx"],
                  ["stl", "3mf", "obj", "step"], "#ba7517"),
    "archive": _c("archive", "压缩包",
                  ["zip", "7z", "rar", "iso", "tar", "gz", "bz2", "xz"],
                  ["zip", "7z", "folder"], "#5f5e5a"),
}

# Display names for the special targets the CLI understands.
TARGET_LABELS = {"folder": "解压", PDF_OPS: "PDF 工具"}

_EXT_INDEX: dict[str, str] = {
    ext: key for key, cat in CATEGORIES.items() for ext in cat.exts
}


def ext_of(filename: str) -> str:
    """Lower-case extension without the dot; '' when there is none."""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[1].lower()


def resolve(filename: str) -> tuple[Category, str] | None:
    """(category, extension) for a dropped file, or None when unsupported."""
    ext = ext_of(filename)
    key = _EXT_INDEX.get(ext)
    if key is None:
        return None
    return CATEGORIES[key], ext


def targets_for(filename: str, overrides: dict[str, list[str]] | None = None) -> list[str]:
    """Ring slices for this file: category targets minus the source format."""
    found = resolve(filename)
    if found is None:
        return []
    cat, ext = found
    want = overrides.get(cat.key) if overrides else None
    pool = list(want) if want else list(cat.targets)
    return [t for t in pool if t != ext]


def label_of(target: str) -> str:
    return TARGET_LABELS.get(target, target.upper())


def op_preset(target: str) -> str | None:
    """Preset id for a PDF tool slice, e.g. '合并 PDF' -> 'merge-pdf'."""
    cat = CATEGORIES["pdf"]
    return cat.op_presets.get(target)


def color_of(filename: str) -> str:
    found = resolve(filename)
    return found[0].color if found else "#3b6d11"


def cli_args(filename: str, target: str) -> list[str]:
    """filee-cli arguments for one conversion.

    Plain formats use --to; the PDF tool slices use the matching --preset.
    """
    if target in CATEGORIES["pdf"].op_presets:
        return ["--preset", CATEGORIES["pdf"].op_presets[target]]
    return ["--to", target]
