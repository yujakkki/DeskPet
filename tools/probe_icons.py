"""阶段1验收工具：打印桌面图标的真实名字和屏幕矩形，不改动任何文件。

用法： .venv\\Scripts\\python.exe tools/probe_icons.py
"""
from __future__ import annotations

import ctypes
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from petbot.desktop.icons import DesktopIcons, DesktopUnavailable
from petbot.desktop.win32defs import RECT, desktop_dir, set_dpi_awareness, user32


def display_candidates(path: Path) -> set[str]:
    """The shell may hide extensions and adds ' - 快捷方式' to .lnk labels."""
    out = {path.name, path.stem}
    if path.suffix.lower() == ".lnk":
        out.add(path.stem + " - 快捷方式")
        out.add(path.name + " - 快捷方式")
    return out


def main() -> int:
    set_dpi_awareness()
    desktop = Path(desktop_dir())
    files = [p for p in desktop.iterdir() if p.is_file()]

    lookup: dict[str, list[Path]] = defaultdict(list)
    for p in files:
        for name in display_candidates(p):
            lookup[name].append(p)

    try:
        reader = DesktopIcons()
    except DesktopUnavailable as exc:
        print(f"[失败] {exc}")
        return 2

    with reader:
        rc = RECT()
        user32.GetWindowRect(reader.hwnd, ctypes.byref(rc))
        print(f"ListView hwnd=0x{reader.hwnd:X} pid={reader.pid}")
        print(f"ListView 窗口矩形 (物理像素): ({rc.left},{rc.top}) - ({rc.right},{rc.bottom})")
        print(f"网格间距 spacing={reader.spacing()}")
        print(f"文件系统顶层文件数 = {len(files)}；ListView 项数 = {reader.count}\n")

        icons = reader.items()
        matched: dict[int, Path] = {}
        used: set[Path] = set()
        namespace: list[str] = []

        for icon in icons:
            paths = [p for p in lookup.get(icon.name, []) if p not in used]
            if len(paths) == 1:
                matched[icon.index] = paths[0]
                used.add(paths[0])
            elif len(paths) > 1:
                namespace.append(f"{icon.name} (重名候选 {len(paths)})")
            else:
                namespace.append(icon.name)

            foot = icon.foot
            mark = "文件" if icon.index in matched else "系统项"
            print(
                f"[{icon.index:02d}] {mark:4s} ({icon.left:5d},{icon.top:4d})"
                f"-({icon.right:5d},{icon.bottom:4d}) foot={foot}  {icon.name}"
            )

        missing = [p.name for p in files if p not in used]
        print(f"\n匹配: {len(matched)}/{len(files)}")
        print(f"未匹配文件: {missing}")
        print(f"命名空间项 ({len(namespace)}): {namespace}")
        return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
