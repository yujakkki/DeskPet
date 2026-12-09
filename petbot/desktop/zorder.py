"""桌面层级：把窗口停成「比图标高、比所有应用都低」。

非 TOPMOST 的顶层窗口 show 之后的落点是**不确定的**（2026-11-30 实测：同一个
窗口两次运行，一次插在最上面压住浏览器，一次落在桌面上面）。所以不能靠默认
行为，只能自己插：

    取当前 z 序里「桌面窗口上面那个窗口」，把目标窗口插在它下面

插完就刚好是普通窗口带的最底层 = 紧贴桌面之上。所有应用窗口都在它上面，
点桌面也不会被顶掉（下一拍校准时会补回）。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from .win32defs import (
    SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, WNDENUMPROC, kernel32, user32,
)

DEFVIEW_CLASS = "SHELLDLL_DefView"
DESKTOP_CLASSES = ("Progman", "WorkerW")


def _pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def visible_top_level() -> list[int]:
    """可见的顶层窗口，0 号最上（最靠近用户）。"""
    out: list[int] = []

    @WNDENUMPROC
    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            out.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return out


def desktop_window() -> int:
    """承载图标与壁纸的顶层桌面窗口；找不到返回 0。"""
    progman = user32.FindWindowW("Progman", None)
    if progman and user32.IsWindow(progman):
        return progman
    # Classic / 壁纸软件接管时图标层被搬到顶层 WorkerW，兜底找它。
    for hwnd in visible_top_level():
        if (class_name(hwnd) in DESKTOP_CLASSES
                and user32.FindWindowExW(hwnd, None, DEFVIEW_CLASS, None)):
            return hwnd
    return 0


def place_directly_above(hwnd: int, anchor: int) -> bool:
    """把 hwnd 插到 anchor 正上方，锚点跳过本进程自己的窗口。

    宠物、气泡、补丁是同一进程的三个顶层窗口，都抢「桌面正上方」这一格。
    不跳过的话，后来者会被当成锚点，把先前那个顶到自己下面
    （2026-12-09 实机：补丁盖在机器人身上，浅色机身透出背后的图标）。
    """
    if not hwnd or not anchor:
        return False
    order = visible_top_level()
    try:
        index = order.index(anchor)
    except ValueError:
        return False
    own = kernel32.GetCurrentProcessId()
    target = 0
    for w in reversed(order[:index]):   # 从桌面往上找第一个非本进程窗口
        if _pid_of(w) == own:
            continue
        target = w
        break
    if not target:                      # 桌面上全是自己的窗口，别动
        return True
    ti = order.index(target)
    if ti + 1 < len(order) and order[ti + 1] == hwnd:
        return True                     # 已经在位，别重复 SetWindowPos
    return bool(user32.SetWindowPos(
        hwnd, target, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
    ))


def ensure_above_desktop(hwnd: int) -> bool:
    """让 hwnd 停在桌面正上方；隐藏/失效时什么都不做。"""
    if not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
        return False
    return place_directly_above(hwnd, desktop_window())
