"""把自建窗口挂进 Explorer 的桌面窗口树，位于图标层正下方。

两种桌面结构，靠**结构**判断，不靠版本号（2026-11-28 实测）：

Raised Desktop（Win11 24H2+，本机 build 26200）::

    Progman                    ex 含 WS_EX_NOREDIRECTIONBITMAP（无 GDI 后备表面）
      ├─[0] SHELLDLL_DefView   WS_EX_LAYERED，图标层（→ SysListView32）
      ├─[1] <我们的层>          WS_CHILD | WS_EX_LAYERED
      └─[2] WorkerW            ← 系统壁纸层，**可能不存在**

Classic Desktop（Win10 / 23H2 及更早，或壁纸软件接管）::

    Progman
      ├─[0] SHELLDLL_DefView
      └─[1] <我们的层>

**Raised Desktop 的胜负手是那个 WorkerW**：它不存在时，Progman 自己的合成层
直接把壁纸画在自己身上，我们插在 DefView 下面的子窗口"挂载成功但一个像素都不出"。
解法是给 Progman 发 0x052C 让 Explorer 建出这个 WorkerW，然后把我们插回
DefView 正下方（WorkerW 之上）。2026-11-28 实测：0x052C(wparam=0,lparam=0)
在本机会立刻长出 `Progman → WorkerW`；插错位置（在 WorkerW 之下）会被壁纸盖死。

三件事必须做对，否则要么全黑、要么跑到图标上面：

1. ``CreateWindowExW`` 时**直接带 parent + WS_CHILD + WS_EX_LAYERED**。先建顶层再
   ``SetParent`` 不上屏；不带 LAYERED 也不上屏。
2. ``Progman`` 的原点在 (-1920, 0)，**屏幕矩形必须先 ScreenToClient**。
3. 挂载后不要再用 Qt 的 move()/setGeometry()，几何全部走 SetWindowPos。

这个模块只管窗口宿主，不碰任何绘制。Qt 依赖也只在注释里出现。
"""
from __future__ import annotations

import ctypes
import time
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

WS_EX_NOREDIRECTIONBITMAP = 0x00200000
"""Progman 在 24H2+ 带这个标志 —— 它没有 GDI 后备表面，挂在它下面的窗口
只能用分层/DComp 上屏。它也是判定 Raised Desktop 的第一个条件。"""

WM_SPAWN_WORKER = 0x052C
"""给 Progman 发这个消息，Explorer 会在 DefView 下方建出承载壁纸的 WorkerW。
24H2+ 上它不再"分离出顶层 WorkerW"，而是建 Progman 的子窗口。"""

SMTO_NORMAL = 0x0000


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
    raised: bool = False   # Raised Desktop：Progman 无重定向表面 + DefView 直挂 Progman

    @property
    def valid(self) -> bool:
        return bool(self.progman and self.defview and user32.IsWindow(self.defview))

    @property
    def insert_after(self) -> int:
        """唯一的正确插入点：DefView（图标层）正下方。

        注意**不是** WorkerW —— 插到 WorkerW 之后会被系统壁纸整块盖死
        （2026-11-28 实测：画面 0 像素可见）。
        """
        return self.defview

    def describe(self) -> str:
        return (
            f"progman=0x{self.progman:X} host=0x{self.host:X}({class_name(self.host)}) "
            f"defview=0x{self.defview:X} listview=0x{self.listview:X} "
            f"wallpaper=0x{self.wallpaper:X} raised={int(self.raised)} "
            f"rect={window_rect(self.progman)}"
        )


def detect_raised(progman: int, defview: int) -> bool:
    """按结构判定 Raised Desktop，不看版本号。

    两个条件同时成立：Progman 带 WS_EX_NOREDIRECTIONBITMAP（没有 GDI 后备表面），
    且 DefView 是 Progman 的直接子窗口（图标没被搬到顶层 WorkerW 里）。
    """
    if not progman or not defview:
        return False
    ex = int(user32.GetWindowLongPtrW(progman, GWL_EXSTYLE))
    return bool(ex & WS_EX_NOREDIRECTIONBITMAP) and user32.GetParent(defview) == progman


def ensure_wallpaper_host(layers: DesktopLayers, logger=None, timeout: float = 1.6) -> int:
    """Raised Desktop 必须有 Progman 下的 WorkerW 承载系统壁纸，没有就让 Explorer 建。

    为什么非它不可：没有 WorkerW 时，Progman 的合成层直接把壁纸画在自己身上，
    我们插在 DefView 下面的任何子窗口都不出像素（2026-11-28 实测，空转了两小时）。
    Classic Desktop 不需要这一步，原样返回。

    返回 WorkerW 句柄；建不出来返回 0（调用方继续挂，但画面大概率不可见）。
    """
    if not layers.raised:
        return layers.wallpaper
    if layers.wallpaper and user32.IsWindow(layers.wallpaper):
        return layers.wallpaper

    def say(msg: str) -> None:
        if logger:
            logger("host", msg)

    # (0,0) 是本机 build 26200 上实测有效的一组；(0xD,1) 是旧瓶装新酒的写法，兜底。
    for wparam, lparam in ((0, 0), (0x0D, 1)):
        res = ctypes.c_ssize_t(0)
        ok = user32.SendMessageTimeoutW(
            layers.progman, WM_SPAWN_WORKER, wparam, lparam, SMTO_NORMAL, 2000,
            ctypes.byref(res),
        )
        say(f"0x052C(wparam=0x{wparam:X},lparam=0x{lparam:X}) → 返回={ok}")
        deadline = time.monotonic() + timeout / 2
        while time.monotonic() < deadline:
            worker = find_child(layers.progman, WORKERW_CLASS)
            if worker:
                say(f"WorkerW 已生成 0x{worker:X}")
                return worker
            time.sleep(0.05)
    say("WorkerW 仍未出现 —— 桌面可能停在非 Raised 状态，画面会被 Progman 自己的合成层盖住")
    return 0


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
    return DesktopLayers(progman, host, defview, listview or 0, wallpaper,
                         detect_raised(progman, defview))


def _is_wallpaper_workerw(hwnd: int) -> bool:
    """WorkerW 且里面没有 DefView —— 才是真正承载壁纸的那一层。"""
    return class_name(hwnd) == WORKERW_CLASS and not find_child(hwnd, DEFVIEW_CLASS)


def find_classic_wallpaper_host(layers: DesktopLayers) -> int:
    """Classic 桌面的独立壁纸 WorkerW（没有 DefView 的那个）。

    优先 host 下的子 WorkerW；否则枚举顶层，从图标宿主之后开始找
    （z 序更靠后 = 更底下），避免抓到别的前台 WorkerW。
    """
    # 先看 host / Progman 的子 WorkerW（0x052C 可能建在他们下面）。
    # 只在 DefView 之后（更底下）找，避免抓到图标层上面的 WorkerW。
    for parent in (layers.host, layers.progman):
        kids = children_in_z_order(parent)
        try:
            dv = kids.index(layers.defview)
        except ValueError:
            dv = -1
        scan = kids[dv + 1:] if dv >= 0 else kids
        for child in scan:
            if _is_wallpaper_workerw(child):
                return child

    tops: list[int] = []

    @WNDENUMPROC
    def collect(hwnd, _lparam):
        tops.append(hwnd)
        return True

    user32.EnumWindows(collect, 0)
    start = tops.index(layers.host) + 1 if layers.host in tops else 0
    for hwnd in tops[start:] + tops[:start]:
        if _is_wallpaper_workerw(hwnd):
            return hwnd
    return 0


def ensure_classic_wallpaper_host(layers: DesktopLayers, logger=None,
                                  timeout: float = 1.2) -> int:
    """Classic 桌面也需要独立的壁纸 WorkerW，不能和图标层抢同一棵子树。

    1.2.1/1.2.2 把层挂在图标宿主下，结果只能二选一：不带裁剪就盖住图标，
    带 WS_CLIPSIBLINGS 就被 DefView 整块裁掉。正确做法和 Raised 一样：
    找/建一个没有 DefView 的 WorkerW，把层挂进去，图标在另一棵子树里。
    """
    if layers.raised:
        return ensure_wallpaper_host(layers, logger, timeout)

    host = find_classic_wallpaper_host(layers)
    if host:
        return host

    def say(msg: str) -> None:
        if logger:
            logger("host", msg)

    for wparam, lparam in ((0, 0), (0x0D, 1)):
        res = ctypes.c_ssize_t(0)
        ok = user32.SendMessageTimeoutW(
            layers.progman, WM_SPAWN_WORKER, wparam, lparam, SMTO_NORMAL, 2000,
            ctypes.byref(res),
        )
        say(f"Classic 0x052C(wparam=0x{wparam:X},lparam=0x{lparam:X}) → 返回={ok}")
        deadline = time.monotonic() + timeout / 2
        while time.monotonic() < deadline:
            try:
                fresh = find_desktop_layers()
            except DesktopHostUnavailable:
                break
            host = find_classic_wallpaper_host(fresh)
            if host:
                say(f"Classic 壁纸宿主 WorkerW=0x{host:X}")
                return host
            time.sleep(0.05)
    say("Classic 壁纸 WorkerW 仍未出现")
    return 0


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

        # Raised Desktop：没有承载壁纸的 WorkerW 时，Progman 会自己把壁纸画在
        # 身上并盖死我们 —— 先让它生成，再挂。
        if layers.raised:
            ensure_wallpaper_host(layers, self._log)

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
        insert_after = layers.insert_after
        if not insert_after or user32.GetParent(insert_after) != layers.host:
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

        # Raised Desktop：还必须在系统壁纸层（WorkerW）之上，否则被壁纸盖死
        if layers.raised:
            worker = find_child(layers.host, WORKERW_CLASS)
            if not worker:
                return False, "Raised Desktop 缺少承载壁纸的 WorkerW"
            if worker in kids and mine > kids.index(worker):
                return False, (
                    f"被系统壁纸层盖住了（z={mine} > workerw z={kids.index(worker)}）"
                )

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

        # 只是 Z 序 / 位置漂了（含 WorkerW 后来才生成、把我们挤到壁纸下面）：
        # 先把 WorkerW 补出来，再原地重设一次，不动父窗口。
        try:
            layers = find_desktop_layers()
        except DesktopHostUnavailable:
            return False
        if layers.raised:
            ensure_wallpaper_host(layers, self._log)
        left, top, right, bottom = self._target_screen
        x, y = screen_to_client(layers.host, left, top)
        return bool(user32.SetWindowPos(
            self.hwnd, layers.insert_after, x, y, right - left, bottom - top,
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
