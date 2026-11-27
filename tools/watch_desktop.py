# -*- coding: utf-8 -*-
"""盯桌面窗口树的变化，把新出现的窗口连同样式全部记进日志。

用途：让用户手动启动一个能正常显示的动态壁纸程序（Wallpaper Engine / 小盒等），
由本脚本把“它是怎么把窗口挂进桌面”这件事记录下来。

    .venv\\Scripts\\python.exe tools\\watch_desktop.py --seconds 900

输出：`logs/desktop-watch.log`，同时在控制台打印。
"""
from __future__ import annotations

import argparse
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from petbot.desktop.win32defs import (  # noqa: E402
    GWL_EXSTYLE, GWL_STYLE, WNDENUMPROC, set_dpi_awareness, user32,
)
from petbot.desktop.window_host import (  # noqa: E402
    children_in_z_order, class_name, window_rect,
)

u = ctypes.WinDLL("user32", use_last_error=True)
u.GetParent.argtypes = [wintypes.HWND]
u.GetParent.restype = wintypes.HWND
u.IsWindowVisible.argtypes = [wintypes.HWND]
u.IsWindowVisible.restype = wintypes.BOOL

LOG = ROOT / "logs" / "desktop-watch.log"

EXPLORER = "explorer.exe"


def proc_names() -> dict[int, str]:
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, encoding="gbk",
                         errors="replace").stdout
    names = {}
    for line in out.splitlines():
        p = [x.strip('"') for x in line.split('","')]
        if len(p) >= 2 and p[1].isdigit():
            names[int(p[1])] = p[0]
    return names


def pid_of(h) -> int:
    p = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def describe(h, names) -> str:
    st = int(user32.GetWindowLongPtrW(h, GWL_STYLE))
    ex = int(user32.GetWindowLongPtrW(h, GWL_EXSTYLE))
    par = u.GetParent(h)
    bits = []
    if st & 0x40000000:
        bits.append("WS_CHILD")
    if st & 0x80000000:
        bits.append("WS_POPUP")
    if ex & 0x00080000:
        bits.append("LAYERED")
    if ex & 0x00200000:
        bits.append("NOREDIR")
    if ex & 0x00000020:
        bits.append("TRANSPARENT")
    if ex & 0x08000000:
        bits.append("NOACTIVATE")
    if ex & 0x00000080:
        bits.append("TOOLWIN")
    pid = pid_of(h)
    return (f"{class_name(h)!r} hwnd=0x{h:X} pid={pid}({names.get(pid, '?')}) "
            f"vis={int(bool(u.IsWindowVisible(h)))} rect={window_rect(h)} "
            f"parent=0x{(par or 0):X}({class_name(par) if par else '-'}) "
            f"style=0x{st & 0xFFFFFFFF:08X} ex=0x{ex & 0xFFFFFFFF:08X} [{'|'.join(bits)}]")


def snapshot() -> dict[int, str]:
    names = proc_names()
    progman = user32.FindWindowW("Progman", None)
    out: dict[int, str] = {}
    for h in children_in_z_order(progman):
        out[h] = describe(h, names)

    rows = []

    @WNDENUMPROC
    def top(h, _l):
        rows.append(h)
        return True

    user32.EnumWindows(top, 0)
    for h in rows:
        pid = pid_of(h)
        if names.get(pid) == EXPLORER:
            continue
        if not u.IsWindowVisible(h):
            continue
        out[h] = describe(h, names)
    return out


def emit(tag: str, line: str) -> None:
    text = f"{time.strftime('%H:%M:%S')} [{tag}] {line}"
    print(text, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=900)
    args = ap.parse_args()
    set_dpi_awareness()

    emit("watch", f"开始监视 {args.seconds} 秒，请现在启动动态壁纸程序")
    last = snapshot()
    end = time.time() + args.seconds
    while time.time() < end:
        time.sleep(0.5)
        now = snapshot()
        for h, line in now.items():
            if h not in last:
                emit("NEW", line)
        for h, line in last.items():
            if h not in now:
                emit("GONE", line)
        for h, line in now.items():
            if h in last and last[h] != line:
                emit("CHANGE", line)
                emit("  was", last[h])
        last = now
    emit("watch", "监视结束")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
