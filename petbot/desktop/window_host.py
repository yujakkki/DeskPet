"""把自建窗口挂进 Explorer 的桌面窗口树，位于图标层正下方。

本机实测的层级（2026-11-27，Win11 24H2+）::

    Progman                    rect=(-1920,0,1920,1080)  覆盖整个虚拟桌面
      ├─[0] SHELLDLL_DefView   ex 含 WS_EX_LAYERED      ← 图标层（DefView→SysListView32）
      └─[1] WorkerW            ex 无 layered            ← 系统壁纸层

所以唯一正确的位置是：**Progman 的子窗口，Z 序紧贴 DefView 下方**，
即 ``SetWindowPos(hwnd, defview, ...)``。这样图标和图标文字仍然由 Explorer
画在我们上面，而我们的画面盖住系统壁纸。

三件事必须做对，否则要么全黑、要么跑到图标上面：

1. ``SetParent`` 到 Progman 后把样式改成 ``WS_CHILD``，坐标才是父客户区的。
2. ``Progman`` 的原点在 (-1920, 0)，**屏幕矩形必须先 ScreenToClient**。
3. 挂载后不要再用 Qt 的 move()/setGeometry()，几何全部走 SetWindowPos。

这个模块只管窗口宿主，不碰任何绘制。Qt 依赖也只在注释里出现。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

from .win32defs import (
    GWL_EXSTYLE, GWL_STYLE, HWND_BOTTOM, HWND_TOP, POINT, RECT,
    SWP_HIDEWINDOW, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER,
    SWP_SHOWWINDOW, WS_CHILD, WS_EX_LAYERED,
    WS_POPUP, WNDENUMPROC, kernel32, user32,
)

GW_CHILD = 5
GW_HWNDNEXT = 2
LWA_ALPHA = 0x02

DEFVIEW_CLASS = "SHELLDLL_DefView"
LISTVIEW_CLASS = "SysListView32"
WORKERW_CLASS = "WorkerW"


def process_image_name(pid: int) -> str:
    """进程名（找不到返回 ?）。用来分辨是谁占着壁纸层。"""
    handle = kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
    if not handle:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1]
        return "?"
    finally:
        kernel32.CloseHandle(handle)


class DesktopHostUnavailable(RuntimeError):
    """找不到 Progman / SHELLDLL_DefView —— 壁纸宿主被接管或 Explorer 未运行。"""


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rc = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rc))
    return rc.left, rc.top, rc.right, rc.bottom


def children_in_z_order(hwnd: int) -> list[int]:
    """直接子窗口，0 号最上（最靠近用户）。"""
    out: list[int] = []
    child = user32.GetWindow(hwnd, GW_CHILD)
    while child:
        out.append(child)
        if len(out) > 256:            # 防御：Explorer 偶尔留下畸形链
            break
        child = user32.GetWindow(child, GW_HWNDNEXT)
    return out


def find_child(hwnd: int, name: str) -> int:
    for child in children_in_z_order(hwnd):
        if class_name(child) == name:
            return child
    return 0


@dataclass(frozen=True)
class DesktopLayers:
    """一次快照。句柄只在 Explorer 重启前有效。"""

    progman: int
    host: int          # 我们要挂进去的父窗口（通常就是 Progman）
    defview: int       # 图标层，插入点 = 它的正下方
    listview: int      # 图标本体，读矩形用
    wallpaper: int     # 系统壁纸层（Progman 下的 WorkerW），可能为 0

    @property
    def valid(self) -> bool:
        return bool(self.progman and self.defview and user32.IsWindow(self.defview))

    def describe(self) -> str:
        return (
            f"progman=0x{self.progman:X} host=0x{self.host:X}({class_name(self.host)}) "
            f"defview=0x{self.defview:X} listview=0x{self.listview:X} "
            f"wallpaper=0x{self.wallpaper:X} rect={window_rect(self.progman)}"
        )


def find_desktop_layers() -> DesktopLayers:
    """定位 Progman / DefView / SysListView32 / 壁纸 WorkerW。

    主路径按 Win11 24H2+ 的结构走；壁纸软件把 DefView 挪到 WorkerW 下的
    情况（Win10 及部分壁纸程序）走兜底路径。
    """
    progman = user32.FindWindowW("Progman", None)
    host = progman
    defview = find_child(progman, DEFVIEW_CLASS) if progman else 0

    if not defview:
        # 兜底：枚举顶层，找哪个窗口里有 SHELLDLL_DefView，它的父窗口就是宿主。
        found: list[int] = []

        @WNDENUMPROC
        def cb(hwnd, _lparam):
            if find_child(hwnd, DEFVIEW_CLASS):
                found.append(hwnd)
                return False
            return True

        user32.EnumWindows(cb, 0)
        for candidate in found:
            dev = find_child(candidate, DEFVIEW_CLASS)
            if dev:
                host, defview = candidate, dev
                if not progman:
                    progman = candidate
                break

    if not defview:
        raise DesktopHostUnavailable(
            "找不到 SHELLDLL_DefView。Explorer 可能未运行，或桌面被第三方壁纸程序独占。"
        )

    listview = find_child(defview, LISTVIEW_CLASS)
    if not listview:
        listview = user32.FindWindowExW(defview, None, LISTVIEW_CLASS, None)
    wallpaper = find_child(host, WORKERW_CLASS)
    return DesktopLayers(progman, host, defview, listview or 0, wallpaper)


def screen_to_client(hwnd: int, x: int, y: int) -> tuple[int, int]:
    pt = POINT(int(x), int(y))
    if not user32.ScreenToClient(hwnd, ctypes.byref(pt)):
        raise DesktopHostUnavailable(f"ScreenToClient 失败（hwnd=0x{hwnd:X}）")
    return pt.x, pt.y


def client_to_screen(hwnd: int, x: int, y: int) -> tuple[int, int]:
    pt = POINT(int(x), int(y))
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


@dataclass
class AttachResult:
    ok: bool
    layered: bool
    host: int
    insert_after: int
    local_rect: tuple[int, int, int, int]
    note: str = ""


class DesktopWindowHost:
    """把一个已存在的 HWND 挂到桌面图标层下方，并在层级被改动后修回来。

    只做窗口宿主：不创建窗口、不画任何东西、不依赖 Qt。
    """

    def __init__(self, layered: bool = False, logger=None):
        self.layered = layered
        self._log = logger
        self.hwnd = 0
        self.layers: DesktopLayers | None = None
        self._orig_parent = 0
        self._orig_style = 0
        self._orig_exstyle = 0
        self._target_screen: tuple[int, int, int, int] | None = None
        self.attached = False

    # ---------- 日志 ----------
    def _say(self, message: str) -> None:
        if self._log:
            self._log("host", message)

    # ---------- 生命周期 ----------
    def attach(self, hwnd: int, screen_rect: tuple[int, int, int, int]) -> AttachResult:
        """screen_rect 是物理屏幕坐标 (left, top, right, bottom)。"""
        if not user32.IsWindow(hwnd):
            return AttachResult(False, self.layered, 0, 0, (0, 0, 0, 0), "HWND 无效")

        left, top, right, bottom = (int(v) for v in screen_rect)
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            return AttachResult(False, self.layered, 0, 0, (0, 0, 0, 0), "矩形为空")

        layers = find_desktop_layers()
        self.layers = layers
        self.hwnd = hwnd
        self._target_screen = (left, top, right, bottom)

        if not self.attached:
            self._orig_parent = user32.GetParent(hwnd)
            self._orig_style = int(user32.GetWindowLongPtrW(hwnd, GWL_STYLE))
            self._orig_exstyle = int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))

        # 1) 改样式：WS_CHILD 才能让坐标相对父客户区
        style = int(user32.GetWindowLongPtrW(hwnd, GWL_STYLE))
        new_style = (style | WS_CHILD) & ~WS_POPUP
        if new_style != style:
            user32.SetWindowLongPtrW(hwnd, GWL_STYLE, new_style)

        ex = int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
        if self.layered:
            ex |= WS_EX_LAYERED
        else:
            ex &= ~WS_EX_LAYERED
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex)
        if self.layered:
            # 255 = 完全不透明，只是为了强制走 DWM 分层合成路径
            user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)

        # 2) 换父窗口
        user32.SetParent(hwnd, layers.host)

        # 3) 屏幕坐标 → 父客户区坐标（Progman 原点在 -1920，绝不能直接传负值）
        x, y = screen_to_client(layers.host, left, top)
        insert_after = layers.defview if user32.GetParent(layers.defview) == layers.host else 0
        if not insert_after:
            insert_after = HWND_TOP

        ok = bool(user32.SetWindowPos(
            hwnd, insert_after, x, y, width, height,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        ))
        self.attached = ok

        note = "" if ok else f"SetWindowPos 失败 err={ctypes.get_last_error()}"
        local = (x, y, x + width, y + height)
        self._say(
            f"attach hwnd=0x{hwnd:X} layered={int(self.layered)} ok={int(ok)} "
            f"local={local} host=0x{layers.host:X} after=0x{insert_after:X}"
        )
        return AttachResult(ok, self.layered, layers.host, insert_after, local, note)

    def verify(self) -> tuple[bool, str]:
        """返回 (健康, 原因)。每次调用都重新查找，能发现 Explorer 重启。"""
        if not self.hwnd or not user32.IsWindow(self.hwnd):
            return False, "hwnd 已失效（Explorer 重启会连带销毁子窗口）"
        if not self._target_screen:
            return False, "尚未 attach"

        parent = user32.GetParent(self.hwnd)
        if not parent:
            return False, "父窗口丢失"

        try:
            layers = find_desktop_layers()
        except DesktopHostUnavailable as exc:
            return False, f"找不到桌面宿主：{exc}"

        if parent != layers.host:
            return False, (
                f"父窗口变了：0x{parent:X}({class_name(parent)}) → 应为 0x{layers.host:X}"
            )

        kids = children_in_z_order(layers.host)
        try:
            mine = kids.index(self.hwnd)
        except ValueError:
            return False, "不在宿主的子窗口列表里"
        try:
            dev = kids.index(layers.defview)
        except ValueError:
            return False, "DefView 不在宿主的子窗口列表里"
        if mine < dev:
            return False, f"跑到图标层上面了（z={mine} < defview z={dev}）"

        # 位置校验：屏幕矩形必须和请求的一致（允许 1px 舍入）
        rect = window_rect(self.hwnd)
        want = self._target_screen
        if any(abs(a - b) > 1 for a, b in zip(rect, want)):
            return False, f"矩形偏移：{rect} ≠ {want}"

        return True, f"ok z={mine} (defview z={dev}) rect={rect}"

    def repair(self) -> bool:
        """层级或几何被改动后修回来。父窗口换了就整条重挂。"""
        if not self.hwnd or not self._target_screen:
            return False
        ok, reason = self.verify()
        if ok:
            return True
        self._say(f"repair 触发：{reason}")
        if "父窗口变了" in reason or "父窗口丢失" in reason or "不在宿主" in reason:
            return self.attach(self.hwnd, self._target_screen).ok

        # 只是 Z 序 / 位置漂了：原地重设一次，不动父窗口
        try:
            layers = find_desktop_layers()
        except DesktopHostUnavailable:
            return False
        left, top, right, bottom = self._target_screen
        x, y = screen_to_client(layers.host, left, top)
        return bool(user32.SetWindowPos(
            self.hwnd, layers.defview, x, y, right - left, bottom - top,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        ))

    def detach(self) -> None:
        """还原成独立顶层窗口，再交回调用方销毁。"""
        if not self.hwnd or not user32.IsWindow(self.hwnd):
            self.attached = False
            return
        user32.SetParent(self.hwnd, self._orig_parent or None)
        if self._orig_style:
            user32.SetWindowLongPtrW(self.hwnd, GWL_STYLE, self._orig_style)
        user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, self._orig_exstyle)
        user32.SetWindowPos(
            self.hwnd, HWND_BOTTOM, 0, 0, 0, 0,
            SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_HIDEWINDOW,
        )
        self.attached = False
        self._say(f"detach hwnd=0x{self.hwnd:X}")


def explain_host() -> str:
    """给探针用的一行诊断：谁占着壁纸层。"""
    try:
        layers = find_desktop_layers()
    except DesktopHostUnavailable as exc:
        return f"不可用：{exc}"
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(layers.host, ctypes.byref(pid))
    name = process_image_name(pid.value)
    return f"{layers.describe()} owner={name}(pid={pid.value})"
