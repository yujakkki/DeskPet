# -*- coding: utf-8 -*-
"""全屏检测探针：只读查询，不改窗口、不动文件。

目的：在真机上验证「全屏判定」准不准，再决定桌宠要不要按这个信号隐藏。
两条信号分开打印，方便分别判断：

  1. `SHQueryUserNotificationState` —— Windows 自己用的「别弹通知」状态机
     （全屏视频、D3D 全屏游戏、演示模式都会命中）
  2. 前台窗口矩形对屏幕的覆盖率 —— 兜底，抓无边框全屏游戏

判定规则（探针里写死，正式代码再调）：
    信号 1 命中（锁屏/BUSY/D3D 全屏/演示/UWP 全屏），
    或者「覆盖率 ≥ 阈值 且 前台窗口不是最大化」→ 判「全屏」。
    为什么必须排除最大化：任务栏设成自动隐藏时，最大化窗口也能占满整屏，
    只看覆盖率会把「用户最大化浏览器」误判成全屏。

用法：
    .venv\\Scripts\\python.exe tools\\probe_fullscreen.py
    .venv\\Scripts\\python.exe tools\\probe_fullscreen.py --seconds 180
    .venv\\Scripts\\python.exe tools\\probe_fullscreen.py --min-cover 0.99

默认 0.2 秒采样：切全屏的那一瞬间常常只有几百毫秒，0.5 秒的间隔容易漏掉。

建议的测试顺序（每步停 10 秒以上，方便对着日志看）：
    1. 正常桌面（应该是 不隐藏）
    2. 浏览器最大化（应该是 不隐藏）
    3. 浏览器里视频全屏（应该是 隐藏）
    4. 无边框窗口全屏的游戏（应该是 隐藏）
    5. 独占全屏的游戏（这条 Windows 自己会把桌上的窗口顶掉）

判定列：`HIDE` = 应当隐藏桌宠，`show` = 应当显示。
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from petbot.desktop.win32defs import (  # noqa: E402
    MONITORENUMPROC, MONITORINFO, RECT, set_dpi_awareness, user32,
)

# ---- SHQueryUserNotificationState ----
QUNS = {
    1: "NOT_PRESENT",           # 用户不在（锁屏/切换用户）
    2: "BUSY",                  # 全屏视频、演示、3D 应用等
    3: "D3D_FULL_SCREEN",       # D3D 全屏游戏
    4: "PRESENTATION_MODE",     # 演示模式（投影）
    5: "ACCEPTS_NOTIFICATIONS",  # 正常，可以弹通知
    6: "QUIET_TIME",            # 免打扰时段
    7: "APP",                   # 全屏 UWP 应用
}
HIDE_STATES = {1, 2, 3, 4, 7}

shell32 = ctypes.WinDLL("shell32", use_last_error=True)
shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
shell32.SHQueryUserNotificationState.restype = ctypes.c_long

dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
DWMWA_CLOAKED = 14

user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsZoomed.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND

SHELL_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "SHELLDLL_DefView", "SysListView32",
}


def monitors() -> list[tuple[int, int, int, int]]:
    out: list[tuple[int, int, int, int]] = []

    @MONITORENUMPROC
    def cb(hmon, _hdc, _rc, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            out.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, cb, 0)
    return out or [(0, 0, 1920, 1080)]


def pick_monitor(rect: tuple[int, int, int, int],
                 mons: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int]:
    """取与窗口相交面积最大的那块屏。多屏环境下别拿主屏硬算。"""
    best = mons[0]
    best_area = -1
    for m in mons:
        w = min(rect[2], m[2]) - max(rect[0], m[0])
        h = min(rect[3], m[3]) - max(rect[1], m[1])
        area = w * h if w > 0 and h > 0 else 0
        if area > best_area:
            best, best_area = m, area
    return best


def coverage(rect: tuple[int, int, int, int],
             mon: tuple[int, int, int, int]) -> float:
    w = min(rect[2], mon[2]) - max(rect[0], mon[0])
    h = min(rect[3], mon[3]) - max(rect[1], mon[1])
    if w <= 0 or h <= 0:
        return 0.0
    return (w * h) / float((mon[2] - mon[0]) * (mon[3] - mon[1]))


def quns_state() -> tuple[int, str]:
    st = ctypes.c_int(0)
    hr = shell32.SHQueryUserNotificationState(ctypes.byref(st))
    if hr < 0:
        return 0, f"ERR(0x{hr & 0xFFFFFFFF:08X})"
    return st.value, QUNS.get(st.value, f"UNKNOWN({st.value})")


def window_info(hwnd) -> tuple[str, str, float | None]:
    title = ctypes.create_unicode_buffer(256)
    cls = ctypes.create_unicode_buffer(128)
    user32.GetWindowTextW(hwnd, title, 256)
    user32.GetClassNameW(hwnd, cls, 128)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return title.value, cls.value, pid.value


def cloaked(hwnd) -> bool:
    val = ctypes.c_int(0)
    hr = dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return hr >= 0 and val.value != 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=0, help="跑多久，0 = 一直跑（Ctrl+C 停）")
    ap.add_argument("--interval", type=float, default=0.2, help="采样间隔秒，默认 0.2")
    ap.add_argument("--min-cover", type=float, default=0.98,
                    help="覆盖率阈值，默认 0.98（最大化窗口一般 ~0.93，留余量区分）")
    args = ap.parse_args()

    set_dpi_awareness()
    mons = monitors()
    print(f"[探针] 屏幕 {len(mons)} 块 {mons}  间隔 {args.interval}s  阈值 {args.min_cover}")
    print("[探针] 只读查询，不改任何窗口。建议依次测：桌面 → 浏览器最大化 → 视频全屏 → 游戏全屏")
    print("[探针] 列含义：QUNS=系统通知状态  cover=前台窗口占屏比  win=前台窗口类/标题")
    print("-" * 110)

    hits: dict[str, float] = {}
    start = time.time()
    deadline = start + args.seconds if args.seconds > 0 else 0
    try:
        while not deadline or time.time() < deadline:
            t0 = time.time()

            st, name = quns_state()
            fg = user32.GetForegroundWindow()
            cover = 0.0
            zoomed = False
            win = "-"
            reason = []
            if fg:
                title, cls, pid = window_info(fg)
                zoomed = bool(user32.IsZoomed(fg))
                rc = RECT()
                if user32.GetWindowRect(fg, ctypes.byref(rc)):
                    cover = coverage((rc.left, rc.top, rc.right, rc.bottom),
                                     pick_monitor((rc.left, rc.top, rc.right, rc.bottom), mons))
                if cls in SHELL_CLASSES:
                    win = f"<{cls}>"
                else:
                    short = title if len(title) <= 34 else title[:31] + "..."
                    win = f"{cls} pid={pid} \"{short}\""
                if cloaked(fg):
                    reason.append("cloaked")

            if st in HIDE_STATES:
                reason.append(f"QUNS={name}")
            # 最大化窗口在「任务栏自动隐藏」时也能占满整屏，必须用 IsZoomed 排除，
            # 否则用户一最大化浏览器，桌宠就消失了。
            if cover >= args.min_cover and not zoomed:
                reason.append(f"cover={cover:.2f}")
            verdict = "HIDE" if reason else "show"

            hits[verdict] = hits.get(verdict, 0.0) + 1
            print(f"{time.strftime('%H:%M:%S')}  QUNS={name:<20s} cover={cover:5.1%} "
                  f"max={'Y' if zoomed else 'n'}  "
                  f"{verdict:<4s}  {('/'.join(reason)) or '-':<28s} {win}")

            sleep = args.interval - (time.time() - t0)
            if sleep > 0:
                time.sleep(sleep)
    except KeyboardInterrupt:
        print("\n[探针] 手动停止")

    total = sum(hits.values()) or 1
    print("-" * 110)
    print(f"[探针] 采样 {int(total)} 次："
          f"HIDE {hits.get('HIDE', 0) / total:.0%} / show {hits.get('show', 0) / total:.0%}")
    print("[探针] 如果「浏览器最大化」被误判成 HIDE，把 --min-cover 提到 0.99 再测一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
