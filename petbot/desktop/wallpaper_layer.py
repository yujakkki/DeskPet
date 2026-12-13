"""真正的桌面壁纸层窗口：挂在 `SHELLDLL_DefView` 正下方，图标压在我们上面。

## 为什么必须这样写

本机 Windows 11 25H2（build 26200）实测，只有**一种**写法能上屏：

    创建时就带 parent + WS_CHILD + WS_EX_LAYERED

    hwnd = CreateWindowExW(WS_EX_LAYERED, class, name,
                           WS_CHILD | WS_VISIBLE,
                           x, y, w, h, progman, ...)
    SetWindowPos(hwnd, defview, ...)      # 插到图标层正下方
    SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)

踩过的四种失败写法（都别再试）：

| 写法 | 结果 |
|---|---|
| 先建顶层窗口，再 `SetParent(progman)` | 不上屏 |
| 建成 `WS_CHILD` 但**不带** `WS_EX_LAYERED` | 不上屏 |
| 带 `WS_EX_LAYERED`，用 `UpdateLayeredWindow`（逐像素 alpha） | 不上屏 |
| 挂 `WorkerW`（系统壁纸层） | 不上屏 |

原因：`Progman` 带 `WS_EX_NOREDIRECTIONBITMAP`，没有 GDI 后备位图。分层子窗口走的是
DWM 的另一条合成路径，`SetLayeredWindowAttributes` 把它接进来；`UpdateLayeredWindow`
在这条链路上则不生效。

**以上只适用于 Raised 桌面。** 经典桌面的宿主（WorkerW / 有重定向表面的 Progman）
用普通子窗口 `WM_PAINT + BitBlt` 就能上屏；这时再加 `WS_EX_LAYERED`，
DWM 会把它当独立合成层，压到非分层的图标层上面（2026-12-11 实测）。
所以分层标志按 `layers.raised` 决定，不是所有桌面都加。

## 绘制方式

不交给 Qt 管这个 HWND（Qt 建窗时无法指定 `WS_EX_LAYERED`）。这里自己建窗，
调用方把一张 Pillow 图交进来，内部转换成 32bpp BGRA 写进 DIB，`WM_PAINT` 里
`BitBlt` 一次。1920×1080 一次约 3–5 ms。

Qt 仍然负责机器人窗口和所有 UI；这一层只认 Pillow 图。
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

from PIL import Image

from .win32defs import (
    GWL_EXSTYLE, GWL_STYLE, HWND_BOTTOM, HWND_TOP, POINT, SWP_NOACTIVATE,
    SWP_SHOWWINDOW, WS_CHILD, WS_VISIBLE, kernel32, user32,
)
from .host_probe import (
    EXPLORER, HostPlan, ensure_wallpaper_worker, insert_above_desktop,
    load_preference, plan_strategies, probe_desktop, record_event, record_plan,
    record_report, refresh_desktop_wallpaper, request_workerw, save_preference,
    top_level_windows,
)
from .window_host import (
    DesktopHostUnavailable, children_in_z_order, class_name,
    find_child, find_desktop_layers, process_image_name, screen_to_client,
    window_rect, WORKERW_CLASS,
)

# ---- 新增的 Win32 声明（只这个模块用，别散出去） ----
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.RegisterClassW.restype = wintypes.ATOM
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT), wintypes.BOOL]
user32.UpdateWindow.argtypes = [wintypes.HWND]
user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.BeginPaint.restype = wintypes.HDC
user32.EndPaint.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.SetLayeredWindowAttributes.argtypes = [
    wintypes.HWND, wintypes.COLORREF, ctypes.c_ubyte, wintypes.DWORD,
]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL

_gdi = ctypes.WinDLL("gdi32", use_last_error=True)
_gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi.CreateCompatibleDC.restype = wintypes.HDC
_gdi.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
_gdi.CreateDIBSection.restype = wintypes.HBITMAP
_gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi.SelectObject.restype = wintypes.HGDIOBJ
_gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi.DeleteDC.argtypes = [wintypes.HDC]
_gdi.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                        ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
_gdi.BitBlt.restype = wintypes.BOOL
_gdi.CreateSolidBrush.argtypes = [wintypes.COLORREF]
_gdi.CreateSolidBrush.restype = wintypes.HBRUSH
user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                            wintypes.HBRUSH]
user32.FillRect.restype = ctypes.c_int
_gdi.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_gdi.GetPixel.restype = wintypes.DWORD
"""可见性自检用：从屏幕 DC 读一个像素的 COLORREF。"""
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]

WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_CLIPSIBLINGS = 0x04000000
"""普通子窗口必须带它，否则 WM_PAINT 的整屏 BitBlt 会画到邻居窗口上。
但只加它还不够：经典桌面的 DefView 是不透明背景，挂在 host 下会被整块
裁掉（2026-12-11 实测：海景彻底消失），必须挂进 DefView 内部、插到
SysListView32 下方，让图标层成为唯一需要裁剪的兄弟窗口。"""
LWA_ALPHA = 0x02
WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_NCHITTEST = 0x0084
WM_DESTROY = 0x0002
HTTRANSPARENT = -1
SRCCOPY = 0x00CC0020
WS_POPUP = 0x80000000

CLASS_NAME = "SeaPetWallpaperLayer"
_hinst = kernel32.GetModuleHandleW(None)

VIS_MARK = 0x7F
"""可见性自检的测试色（灰 127）。四字节同值，memset 一次就能整屏刷上，
而且几乎不可能和真实壁纸/图标撞色。"""

VIS_CHECKED_KINDS = (
    "classic-workerw-behind-icons",
    "raised-under-defview",
    "classic-workerw-child",
    "classic-workerw-toplevel",
    "defview-inner",
)
"""这些挂载方式会出现「层级全对、屏幕零像素」，必须做像素级自检。

2026-12-13 实测：本机上 WorkerW 和 DefView-内挂都能建出窗口、层级也"对"，
但屏幕上一个像素都没有（桌面壁纸完全遮住了我们）。只有真正读到屏幕像素
才能区分「挂上了」和「看得见」。toplevel 本身就是可见层，不必自检。"""

DESKTOP_CLASSES = ("SHELLDLL_DefView", "SysListView32", "WorkerW", "Progman",
                   CLASS_NAME)

HOLE_KEY = 0x00FF00FF
"""顶层兜底模式用来「挖洞」的透明色（品红）。取色键而不是逐像素 alpha，
是因为这条链路本来就走 GDI BitBlt + SetLayeredWindowAttributes。"""
LWA_COLORKEY = 0x01
HOLE_PAD_SIDE = 6
HOLE_PAD_BOTTOM = 28
"""洞要比图标本身大一圈：Explorer 会给图标画选中框和下面的文字。"""


class _PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC), ("fErase", wintypes.BOOL), ("rcPaint", wintypes.RECT),
        ("fRestore", wintypes.BOOL), ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)

_instances: dict[int, "WallpaperLayer"] = {}
_proc_ref: list = []


def current_layer() -> "WallpaperLayer | None":
    """返回当前活着的那块海景画布；海景没开时返回 None。"""
    for layer in list(_instances.values()):
        if layer.alive:
            return layer
    return None


def _wnd_proc(hwnd, msg, wparam, lparam):
    layer = _instances.get(hwnd)
    if msg == WM_PAINT:
        ps = _PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        if layer is not None and hdc:
            layer._blit(hdc)
        user32.EndPaint(hwnd, ctypes.byref(ps))
        return 0
    if msg == WM_ERASEBKGND:
        return 1
    if msg == WM_NCHITTEST:
        # 鼠标穿透：图标层在我们上面，正常点击本来也到不了这里，
        # 但桌面空白处右键也不该被我们吃掉。
        return HTTRANSPARENT
    if msg == WM_DESTROY:
        _instances.pop(hwnd, None)
        return 0
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def _ensure_class() -> bool:
    if _proc_ref:
        return True
    proc = WNDPROC(_wnd_proc)
    cls = _WNDCLASSW()
    cls.lpfnWndProc = ctypes.cast(proc, ctypes.c_void_p)
    cls.hInstance = _hinst
    cls.lpszClassName = CLASS_NAME
    atom = user32.RegisterClassW(ctypes.byref(cls))
    if not atom and ctypes.get_last_error() not in (0, 1410):  # 1410 = 已注册
        return False
    _proc_ref.append(proc)          # 必须保活，否则回调被 GC 掉会直接崩
    return True


@dataclass
class LayerState:
    ok: bool
    hwnd: int
    z_index: int
    defview_z: int
    rect: tuple[int, int, int, int]
    note: str = ""


class WallpaperLayer:
    """一块挂在图标下方的整屏画布。只认 Pillow 图，不依赖 Qt。"""

    def __init__(self, screen_rect: tuple[int, int, int, int], logger=None,
                 allow_toplevel: bool = True):
        self.screen_rect = tuple(int(v) for v in screen_rect)
        self._log = logger
        self.allow_toplevel = allow_toplevel
        """是否允许最后一级兜底（独立顶层窗口 + 图标挖洞）。"""
        self.hwnd = 0
        self._mem_dc = 0
        self._bmp = 0
        self._bits = ctypes.c_void_p()
        self._size = (0, 0)
        self._img: Image.Image | None = None
        self._screen_dc = 0
        self._lock = threading.Lock()
        """场景线程写 DIB、主线程读小块（`snapshot`），必须互斥。"""
        self._error = ""
        self._layered = False
        """只在 Raised 桌面用 WS_EX_LAYERED；经典桌面用普通子窗口。"""
        self._parent_kind = "raised"
        """raised / wallpaper / defview —— verify 和 repair 按这个走。"""
        self._wallpaper_host = 0
        """Classic 桌面的独立壁纸 WorkerW（没有 DefView 的那一层）。"""
        self.generation = 0
        """每 create() 一次 +1。调用方据此判断「窗口换过、DIB 是空的」，
        需要整帧重推，不能只推差异条带。"""
        self._plan: HostPlan | None = None
        """这次成功挂上去用的是哪条方案（见 host_probe.plan_strategies）。"""
        self._report = None
        """create() 时的桌面探测结果，repair 复用其中的 progman 句柄。"""
        self._bad_kinds: set[str] = set()
        """最近把宿主搞丢的挂载方式。下次选路时压到最后，先试别的路。"""
        self._repairs = 0
        self._said: dict[str, tuple[float, int]] = {}
        """日志去重：(上次时间, 被压掉的重复次数)。"""
        self._colorkey = False
        """顶层兜底模式：用色键在图标格子处挖透明洞，让桌面图标透出来。"""
        self._holes_source = None
        """返回图标矩形列表的回调（屏幕坐标），由调用方注入。"""
        self._holes: list[tuple[int, int, int, int]] = []
        self._holes_ts = 0.0

    # ---------- 生命周期 ----------
    def create(self) -> bool:
        """按探测结果挑最合适的挂载路径；失败自动降级到下一级。

        为什么要「先探测再挂」：2026-12-13 现场，本机顶层有 14 个 WorkerW、
        其中 3 个属于第三方程序。旧代码随手挑一个没有 DefView 的顶层 WorkerW
        就当壁纸宿主，Explorer 一重建那个窗口就再也挂不回去，壁纸永远不显示。
        现在只有「无 DefView + 属于 explorer.exe」的 WorkerW 才算候选，
        而且每一条方案失败都会记下原因、换下一条路。
        """
        if not _ensure_class():
            self._error = f"RegisterClass 失败 err={ctypes.get_last_error()}"
            self._say(self._error)
            return False

        report = probe_desktop()
        if not report.raised and not report.wallpaper_worker:
            # 桌面还停在「图标层直挂 Progman」的老结构：先按动态壁纸的做法发
            # 0x052C 让 Explorer 把图标和壁纸分成两棵子树。不做这一步的话，
            # 图标层会把壁纸画成不透明的，挂什么都是「挂载成功、屏幕零像素」。
            icon_host, wallpaper = ensure_wallpaper_worker(False, self._log)
            record_event("ensure_workerw", icon_host=f"0x{icon_host:X}",
                         wallpaper=f"0x{wallpaper:X}")
            if wallpaper:
                report = probe_desktop()
        self._report = report
        record_report(report, layer="create")
        for line in report.describe().splitlines():
            self._say(line)

        plans = plan_strategies(report)
        if not self.allow_toplevel:
            # 顶层兜底会盖住桌面图标（靠色键挖洞弥补），个别机器上观感不好，
            # 允许用户在设置里关掉它。
            plans = [p for p in plans if p.kind != "toplevel"]
        # 上次成功的路先试；最近把宿主搞丢过的路排到最后。
        # 但记忆不能压过更优的新路：如果这次出现了 rank 更小的方案（比如桌面
        # 已经被 0x052C 改造成动态壁纸结构），就该走新路，而不是回到旧兜底。
        pref = load_preference()
        if pref and pref in self._bad_kinds:
            pref = ""
        if pref:
            best_rank = min((p.rank for p in plans), default=0)
            pref_ranks = [p.rank for p in plans if p.kind == pref]
            if not pref_ranks or min(pref_ranks) > best_rank:
                pref = ""
        plans.sort(key=lambda p: (p.kind in self._bad_kinds,
                                  bool(pref) and p.kind != pref,
                                  p.rank))

        tried: set[tuple[str, int]] = set()
        per_kind: dict[str, int] = {}
        attempts = 0
        while plans and attempts < 24:
            plan = plans.pop(0)
            if plan.key() in tried:
                continue
            # 同类宿主最多试 3 个。本机实测有 12 个「合格」的 WorkerW 候选，
            # 不按类限量的话预算会被它们吃光，永远走不到 defview-inner /
            # toplevel 这两级真正能上屏的兜底。
            if per_kind.get(plan.kind, 0) >= 3:
                continue
            tried.add(plan.key())
            per_kind[plan.kind] = per_kind.get(plan.kind, 0) + 1
            attempts += 1

            if plan.kind == "spawn-workerw":
                # 让 Explorer 长出壁纸 WorkerW，然后重新探测、重新排方案
                host = request_workerw(report.progman)
                self._say("plan spawn-workerw → "
                          + (f"0x{host:X}" if host else "仍没有可用 WorkerW"))
                if host:
                    report = probe_desktop()
                    self._report = report
                    plans = plan_strategies(report) + plans
                continue

            if self._try_plan(plan):
                self._plan = plan
                self._bad_kinds.discard(plan.kind)
                save_preference(
                    plan.kind,
                    class_name(plan.parent) if plan.parent else "",
                )
                record_plan(plan.kind, True, plan.note, hwnd=f"0x{self.hwnd:X}")
                return True
            record_plan(plan.kind, False, self._error)

        self._error = "所有挂载方案都失败"
        self._say(self._error)
        return False

    def _try_plan(self, plan: HostPlan) -> bool:
        """按一条方案建窗，并确认它真的挂住了。失败返回 False（原因在 _error）。"""
        left, top, right, bottom = self.screen_rect
        w, h = right - left, bottom - top
        if w <= 0 or h <= 0:
            self._error = f"屏幕矩形为空 {self.screen_rect}"
            return False

        parent = int(plan.parent or 0)
        if plan.kind == "toplevel":
            # 最终兜底：不挂桌面树，独立分层窗口贴在桌面之上。
            # 图标会压在上面 → 用色键在图标格子处挖洞让它透出来。
            x, y = left, top
            style = WS_POPUP | WS_VISIBLE
            ex = (WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
                  | WS_EX_TRANSPARENT)
            # 不能依赖 self._report（可能没走过 create），现场重新取 Progman
            progman = int(user32.FindWindowW("Progman", None) or 0)
            insert = insert_above_desktop(progman)
        else:
            if not parent or not user32.IsWindow(parent):
                self._error = f"宿主 0x{parent:X} 不是活窗口"
                self._say(f"plan {plan.kind} 跳过：{self._error}")
                return False
            try:
                x, y = screen_to_client(parent, left, top)
            except (DesktopHostUnavailable, OSError) as exc:
                self._error = f"ScreenToClient 失败：{exc}"
                self._say(f"plan {plan.kind} 跳过：{self._error}")
                return False
            style = WS_CHILD | WS_VISIBLE
            if not plan.layered:
                style |= WS_CLIPSIBLINGS
            ex = WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
            if plan.layered:
                ex |= WS_EX_LAYERED
            insert = plan.insert_after

        ctypes.set_last_error(0)
        hwnd = user32.CreateWindowExW(
            ex, CLASS_NAME, "SeaPet", style, x, y, w, h,
            parent if parent else None, None, _hinst, None,
        )
        if not hwnd:
            self._error = f"CreateWindowEx err={ctypes.get_last_error()}"
            self._say(f"plan {plan.kind} 失败：{self._error}")
            return False

        ctypes.set_last_error(0)
        if not user32.SetWindowPos(hwnd, insert, x, y, w, h,
                                   SWP_NOACTIVATE | SWP_SHOWWINDOW):
            err = ctypes.get_last_error()
            user32.DestroyWindow(hwnd)
            self._error = f"SetWindowPos err={err}"
            self._say(f"plan {plan.kind} 失败：{self._error}")
            return False

        if plan.kind != "toplevel":
            parent_now = int(user32.GetParent(hwnd) or 0)
            if parent_now != parent:
                user32.DestroyWindow(hwnd)
                self._error = (f"挂载后父窗口是 0x{parent_now:X}，"
                               f"没挂到 0x{parent:X}")
                self._say(f"plan {plan.kind} 失败：{self._error}")
                return False

        self.hwnd = hwnd
        _instances[hwnd] = self
        self._layered = bool(plan.layered)
        self._parent_kind = plan.kind
        self._wallpaper_host = parent
        self._colorkey = plan.kind == "toplevel"
        if plan.layered:
            if self._colorkey:
                # 色键 + 不透明：洞让图标透出来，其余地方完全不透明。
                user32.SetLayeredWindowAttributes(
                    hwnd, HOLE_KEY, 255, LWA_COLORKEY | LWA_ALPHA)
            else:
                # 255 = 完全不透明。分层标志本身就是上屏的前提。
                user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
        self._init_surface(w, h)
        self.generation += 1

        if plan.kind in VIS_CHECKED_KINDS and not (self._report and self._report.raised):
            # 挂上了不等于看得见。像素自检失败就换下一条路，
            # 而不是像旧版那样「层级全对、屏幕零像素」地继续跑。
            # Raised 桌面不做这一步：它要先把整屏刷成测试灰再读回屏幕，
            # 用户会看到启动时闪一下灰（2026-12-13 本机复测）；
            # 而 Raised 的零像素问题早在 2026-11-28 就修掉并稳定至今，
            # 靠 verify() 的 z 序检查足够。像素自检只留给经典桌面。
            visible, why = self._probe_visible()
            if not visible:
                # 带上宿主句柄：否则同类方案连着失败时，去重日志会把
                # 「试了 3 个不同宿主」压成一行，看起来像只试了一次。
                self._say(f"plan {plan.kind} 0x{parent:X} 挂上了但屏幕没像素："
                          f"{why} → 换下一条")
                self._error = f"不可见：{why}"
                self.close()
                return False

        self._say(
            f"create hwnd=0x{hwnd:X} kind={plan.kind}(rank={plan.rank}) "
            f"parent=0x{parent:X}({class_name(parent) if parent else '-'}) "
            f"insert=0x{int(insert or 0):X} layered={int(self._layered)} "
            f"rect={self.screen_rect} — {plan.note}"
        )
        return True

    # ---------- 可见性自检 ----------
    def _is_desktop_window(self, hwnd: int) -> bool:
        """这个窗口是不是「桌面那棵树」里的（含我们自己）。

        用来把「被别的应用窗口挡住的采样点」排除掉，避免误判成不可见。
        """
        h = int(hwnd or 0)
        for _ in range(8):
            if not h:
                return False
            if h == self.hwnd or class_name(h) in DESKTOP_CLASSES:
                return True
            h = int(user32.GetParent(h) or 0)
        return False

    def _probe_visible(self) -> tuple[bool, str]:
        """把画布填成测试灰，再从**屏幕像素**读回来，确认真的上屏了。

        证据链必须是像素：2026-11-28 在 Raised 桌面上实测过「层级全对、
        屏幕零像素」；2026-12-13 又见到「窗口建好、父窗口是僵尸」。
        只查句柄/层级查不出这两种。桌面被应用窗口挡住时无法判定，放行。
        """
        if not self._bits or not self._mem_dc:
            return True, "DIB 未就绪，跳过自检"
        left, top, right, bottom = self.screen_rect
        w, h = right - left, bottom - top
        if w <= 0 or h <= 0:
            return True, "矩形为空，跳过自检"

        ctypes.memset(self._bits, VIS_MARK, w * h * 4)
        user32.InvalidateRect(self.hwnd, None, False)
        user32.UpdateWindow(self.hwnd)
        time.sleep(0.06)

        hdc = user32.GetDC(None)
        if not hdc:
            return True, "拿不到屏幕 DC，跳过自检"
        try:
            want = VIS_MARK
            good = total = 0
            for fy in (0.30, 0.50, 0.70):
                for fx in (0.15, 0.35, 0.55, 0.75, 0.90):
                    px = left + int(w * fx)
                    py = top + int(h * fy)
                    hw = user32.WindowFromPoint(POINT(px, py))
                    if not self._is_desktop_window(hw):
                        continue        # 被别的窗口挡着，这个点不算数
                    total += 1
                    c = int(_gdi.GetPixel(hdc, px, py))
                    if (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF) == (want, want, want):
                        good += 1
        finally:
            user32.ReleaseDC(None, hdc)
            ctypes.memset(self._bits, 0, w * h * 4)   # 还原，下一帧整帧推
            # 立刻重画一次：否则窗口一直停在测试灰上，直到第一帧才被覆盖，
            # 实机上表现为「启动先闪一片灰」。
            user32.InvalidateRect(self.hwnd, None, False)
            user32.UpdateWindow(self.hwnd)

        if total < 4:
            return True, f"只有 {total} 个采样点在桌面上，不足以判定，放行"
        if good / total >= 0.6:
            return True, f"屏幕已确认（{good}/{total} 个采样点）"
        return False, f"只有 {good}/{total} 个采样点是我们的颜色"

    def close(self, repaint_desktop: bool = False) -> None:
        """销毁画布。`repaint_desktop=True` 时再让 Explorer 把壁纸重画一遍。

        只有场景**真正结束**（退出桌宠、关掉壁纸）才传 True；内部换方案时不能传，
        否则每次降级都会重载一遍壁纸。

        为什么需要：画布窗口销毁后，Explorer 的壁纸层会保留我们的最后一帧，
        不主动重设壁纸的话桌面就一直挂着桌宠的画面（2026-12-13 实测）。
        """
        had_window = bool(self.hwnd and user32.IsWindow(self.hwnd))
        self._release_surface()
        if self.hwnd and user32.IsWindow(self.hwnd):
            _instances.pop(self.hwnd, None)
            user32.DestroyWindow(self.hwnd)
        self.hwnd = 0
        if repaint_desktop and had_window:
            try:
                refresh_desktop_wallpaper(self._log)
            except Exception:                       # noqa: BLE001
                pass

    @property
    def alive(self) -> bool:
        return bool(self.hwnd) and bool(user32.IsWindow(self.hwnd))

    # ---------- 画面 ----------
    def _init_surface(self, w: int, h: int) -> None:
        self._release_surface()
        self._screen_dc = user32.GetDC(None)
        bi = _BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.biWidth = w
        bi.biHeight = -h                 # 负值 = 自上而下，和 Pillow 行序一致
        bi.biPlanes = 1
        bi.biBitCount = 32
        bi.biCompression = 0             # BI_RGB
        self._bmp = _gdi.CreateDIBSection(
            self._screen_dc, ctypes.byref(bi), 0, ctypes.byref(self._bits), None, 0
        )
        self._mem_dc = _gdi.CreateCompatibleDC(self._screen_dc)
        _gdi.SelectObject(self._mem_dc, self._bmp)
        self._size = (w, h)
        # 建面时先填黑，避免第一帧出现未初始化内存的花屏
        if self._bits:
            ctypes.memset(self._bits, 0, w * h * 4)

    def _release_surface(self) -> None:
        if self._mem_dc:
            _gdi.DeleteDC(self._mem_dc)
            self._mem_dc = 0
        if self._bmp:
            _gdi.DeleteObject(self._bmp)
            self._bmp = 0
        if self._screen_dc:
            user32.ReleaseDC(None, self._screen_dc)
            self._screen_dc = 0
        self._bits = ctypes.c_void_p()

    def set_image(self, img: Image.Image, repaint: bool = True) -> None:
        """交一张图进来。尺寸不符会先缩放到画布尺寸。"""
        w, h = self._size
        if not w or not h:
            return
        if img.size != (w, h):
            img = img.resize((w, h), Image.LANCZOS)
        if img.mode != "RGB":
            img = img.convert("RGB")
        self._img = img
        if not self._bits:
            return
        raw = img.convert("RGBA").tobytes("raw", "BGRA")
        with self._lock:
            if self._bits:
                ctypes.memmove(self._bits, raw, w * h * 4)
        if repaint:
            self.repaint()

    def set_region(self, img: Image.Image, box: tuple[int, int, int, int],
                   repaint: bool = True) -> None:
        """只更新屏幕矩形 `box`（屏幕坐标）那一块，并只让那块重画。

        动画层的整条性能命脉都在这：1920×1080 整屏 memmove 是 12.4MB，
        而一条沿岸的浪带通常只有 1920×80 = 0.6MB，差 20 倍。
        `InvalidateRect` 也只标记这一条，Explorer 不会去重画整片图标区。

        注意 DIB 是自上而下的 32bpp，行跨距 = 宽×4，不是紧凑排布，
        所以必须逐行拷贝，不能一次 memmove 整块。
        """
        w, h = self._size
        if not w or not h or not self._bits:
            return
        left, top, right, bottom = box
        # 裁到画布内（浪跑到屏幕外是正常的）
        l = max(0, min(w, left))
        t = max(0, min(h, top))
        r = max(l, min(w, right))
        b = max(t, min(h, bottom))
        if r <= l or b <= t:
            return
        bw, bh = r - l, b - t
        if img.size != (bw, bh):
            img = img.resize((bw, bh), Image.NEAREST)
        if img.mode != "RGB":
            img = img.convert("RGB")

        raw = img.convert("RGBA").tobytes("raw", "BGRA")
        stride = w * 4
        base = self._bits.value if isinstance(self._bits, ctypes.c_void_p) else self._bits
        with self._lock:
            if not self._bits:
                return
            src = 0
            row_bytes = bw * 4
            for y in range(t, b):
                dst = base + y * stride + l * 4
                ctypes.memmove(dst, raw[src:src + row_bytes], row_bytes)
                src += row_bytes

        if repaint and self.alive:
            rc = wintypes.RECT(l, t, r, b)
            user32.InvalidateRect(self.hwnd, ctypes.byref(rc), False)
            user32.UpdateWindow(self.hwnd)

    def snapshot(self, rect: tuple[int, int, int, int]) -> bytes | None:
        """按屏幕矩形取一块当前画布像素（BGRA，自上而下）。

        给搬运补丁用：地形在变形时补丁必须跟着变，不能再拿一张死图。
        必须在锁里拷贝，否则会读到场景线程写到一半的行。
        """
        with self._lock:
            w, h = self._size
            if not self._bits or not w or not h:
                return None
            left, top = self.screen_rect[0], self.screen_rect[1]
            l, t = rect[0] - left, rect[1] - top
            r, b = rect[2] - left, rect[3] - top
            if l < 0 or t < 0 or r > w or b > h:
                return None
            bw, bh = r - l, b - t
            if bw <= 0 or bh <= 0:
                return None
            stride = w * 4
            base = self._bits.value if isinstance(self._bits, ctypes.c_void_p) else self._bits
            out = bytearray(bw * bh * 4)
            for y in range(bh):
                start = (t + y) * stride + l * 4
                out[y * bw * 4:(y + 1) * bw * 4] = ctypes.string_at(base + start, bw * 4)
            return bytes(out)

    def set_regions(self, patches, repaint: bool = True) -> None:
        """一次写多块，最后只触发一次重绘。

        为什么会需要：海鸥和船是**若干个分散的小块**，一块一块 `set_region`
        会让每次调用都走一遍 `InvalidateRect` + `UpdateWindow`，
        几秒钟就是几百次 WM_PAINT。这里先写完所有块，再统一 invalidate。
        `WM_PAINT` 里的 `_blit` 本来就是整屏 BitBlt，所以合并成一次反而更省。

        patches: [(img, box), ...]，box 是屏幕坐标。
        """
        if not patches:
            return
        rects = []
        for img, box in patches:
            self.set_region(img, box, repaint=False)
            rects.append(box)
        if repaint and self.alive:
            w, h = self._size
            for left, top, right, bottom in rects:
                l = max(0, min(w, left))
                t = max(0, min(h, top))
                r = max(l, min(w, right))
                b = max(t, min(h, bottom))
                if r <= l or b <= t:
                    continue
                rc = wintypes.RECT(l, t, r, b)
                user32.InvalidateRect(self.hwnd, ctypes.byref(rc), False)
            user32.UpdateWindow(self.hwnd)

    def repaint(self) -> None:
        if not self.alive:
            return
        user32.InvalidateRect(self.hwnd, None, False)
        user32.UpdateWindow(self.hwnd)

    def _blit(self, hdc) -> None:
        w, h = self._size
        if self._mem_dc and w and h:
            # 先往内存 DIB 上挖洞（画成品红），再整体 BitBlt。
            # 在窗口 DC 上直接 FillRect 会留下白块残影（实测）。
            if self._colorkey:
                self._punch_holes(self._mem_dc)
            _gdi.BitBlt(hdc, 0, 0, w, h, self._mem_dc, 0, 0, SRCCOPY)

    # ---------- 图标挖洞（顶层兜底模式） ----------
    def set_holes_source(self, fn) -> None:
        """注入「图标格子」来源（返回屏幕坐标矩形列表）。

        为什么需要它：某些机器的桌面图标层自己把壁纸画成不透明的，任何挂在
        桌面树里的窗口都被盖死；只有顶层窗口能看到，但它会盖住图标。
        折中办法就是顶层窗口 + 色键在图标格子处挖洞。
        """
        self._holes_source = fn

    def _punch_holes(self, hdc) -> None:
        now = time.monotonic()
        if self._holes_source and now - self._holes_ts > 0.3:
            try:
                self._holes = [tuple(int(v) for v in r)
                               for r in (self._holes_source() or ())]
            except Exception:                       # noqa: BLE001
                self._holes = []
            self._holes_ts = now
        if not self._holes:
            return
        brush = _gdi.CreateSolidBrush(HOLE_KEY)
        if not brush:
            return
        try:
            for l, t, r, b in self._holes:
                rc = wintypes.RECT(l - HOLE_PAD_SIDE, t - HOLE_PAD_SIDE,
                                   r + HOLE_PAD_SIDE, b + HOLE_PAD_BOTTOM)
                user32.FillRect(hdc, ctypes.byref(rc), brush)
        finally:
            _gdi.DeleteObject(brush)

    # ---------- 层级 ----------
    def verify(self) -> tuple[bool, str]:
        if not self.alive:
            return False, f"hwnd 失效（0x{self.hwnd:X}）—— Explorer 重启会连带销毁子窗口"

        parent = int(user32.GetParent(self.hwnd) or 0)

        # 最要命的一条：父窗口已经不存在了。2026-12-13 现场就是它 ——
        # 宿主 WorkerW 被 Explorer 销毁，我们的孩子窗口还活着，父句柄成了僵尸。
        # 旧版只比对「父窗口是不是期望的句柄」，报的是「父窗口变了」，看不出
        # 父窗口其实已经死了，repair 于是永远在做无效的 SetParent。
        if self._parent_kind != "toplevel":
            if not parent:
                return False, "父窗口丢失（0x0）"
            if not user32.IsWindow(parent):
                return False, f"父窗口已销毁（僵尸句柄 0x{parent:X}）"

        if self._parent_kind == "toplevel":
            if not user32.IsWindowVisible(self.hwnd):
                return False, "顶层兜底窗口被隐藏"
            tops = top_level_windows()
            if self.hwnd not in tops:
                return False, "不在顶层窗口列表里"
            progman = int(user32.FindWindowW("Progman", None) or 0)
            if progman and progman in tops:
                if tops.index(self.hwnd) > tops.index(progman):
                    # z 序更靠后 = 更靠下，掉到桌面下面就等于被壁纸盖死
                    return False, "掉到桌面下面了（会被系统壁纸盖死）"
            rect = window_rect(self.hwnd)
            want = self.screen_rect
            if any(abs(a - b) > 1 for a, b in zip(rect, want)):
                return False, f"矩形偏移 {rect} ≠ {want}"
            return True, f"ok toplevel z={tops.index(self.hwnd)} rect={rect}"

        style = int(user32.GetWindowLongPtrW(self.hwnd, GWL_STYLE))
        if not style & WS_VISIBLE:
            return False, "窗口被隐藏（WS_VISIBLE 被清）"

        try:
            layers = find_desktop_layers()
        except DesktopHostUnavailable as exc:
            return False, f"找不到桌面宿主：{exc}"

        if self._parent_kind.startswith("classic-workerw"):
            # 宿主必须仍然是「Explorer 的、没有 DefView 的 WorkerW」
            cls = class_name(parent)
            if cls != WORKERW_CLASS:
                return False, f"父窗口不再是 WorkerW（{cls}）"
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(parent, ctypes.byref(pid))
            owner = process_image_name(int(pid.value))
            if owner.lower() != EXPLORER:
                return False, f"父窗口已易主：{owner or '?'}"
            if find_child(parent, "SHELLDLL_DefView"):
                return False, "宿主里长出 DefView 了（它变成图标层了）"
            if parent != self._wallpaper_host:
                return False, (
                    f"父窗口变了：0x{parent:X} → 应为 0x{self._wallpaper_host:X}"
                )
            rect = window_rect(self.hwnd)
            want = self.screen_rect
            if any(abs(a - b) > 1 for a, b in zip(rect, want)):
                return False, f"矩形偏移 {rect} ≠ {want}"
            return True, (f"ok kind={self._parent_kind} "
                          f"host=0x{parent:X}({owner}) rect={rect}")

        if self._parent_kind == "defview-inner":
            if parent != layers.defview:
                return False, (
                    f"父窗口变了：0x{parent:X} → 应为 0x{layers.defview:X}(DefView)"
                )
            rect = window_rect(self.hwnd)
            want = self.screen_rect
            if any(abs(a - b) > 1 for a, b in zip(rect, want)):
                return False, f"矩形偏移 {rect} ≠ {want}"
            return True, f"ok kind=defview-inner rect={rect}"

        # raised-under-defview：Progman / DefView 结构，按 z 序判定
        target = layers.host if layers.raised else layers.defview
        if parent != target:
            return False, (
                f"父窗口变了：0x{(parent or 0):X}"
                f"({class_name(parent) if parent else '-'}) → 应为 "
                f"0x{target:X}({class_name(target)})"
            )

        kids = children_in_z_order(target)
        try:
            mine = kids.index(self.hwnd)
        except ValueError:
            return False, "不在宿主的子窗口列表里"

        if layers.raised:
            try:
                dev = kids.index(layers.defview)
            except ValueError:
                return False, "图标层不在宿主的子窗口列表里"
            if mine < dev:
                return False, f"跑到图标层上面了（z={mine} < defview z={dev}）"
            worker = find_child(parent, WORKERW_CLASS)
            if not worker:
                return False, "Raised Desktop 缺少承载壁纸的 WorkerW（画面会被 Progman 盖住）"
            wz = kids.index(worker) if worker in kids else -1
            if wz >= 0 and mine > wz:
                return False, f"被系统壁纸层盖住了（z={mine} > workerw z={wz}）"
        elif layers.listview and layers.listview in kids:
            lv = kids.index(layers.listview)
            if mine < lv:
                return False, f"跑到图标层上面了（z={mine} < listview z={lv}）"

        rect = window_rect(self.hwnd)
        want = self.screen_rect
        if any(abs(a - b) > 1 for a, b in zip(rect, want)):
            return False, f"矩形偏移 {rect} ≠ {want}"
        return True, f"ok z={mine} (parent={class_name(parent)}) rect={rect}"

    def repair(self) -> bool:
        ok, reason = self.verify()
        if ok:
            return True
        self._say(f"repair 触发：{reason}")

        if not self.alive:
            self.close()
            return self.create()

        parent = int(user32.GetParent(self.hwnd) or 0)
        dangling = (self._parent_kind != "toplevel"
                    and (not parent or not user32.IsWindow(parent)))
        wrong_host = (self._parent_kind.startswith("classic-workerw")
                      and parent != self._wallpaper_host)

        if dangling or wrong_host:
            # 父窗口没了/易主了，SetParent 救不回来（2026-12-13 实测：每次都
            # 返回 0 且不写日志，主循环空转几百次）。销毁重建，让 create()
            # 重新探测、重新选路；这一条的 kind 会被降权，下次先试别的。
            self._bad_kinds.add(self._parent_kind)
            self._repairs += 1
            record_event_kind(self._parent_kind, reason)
            self._say(f"repair：宿主 0x{parent:X} 不可用 → 销毁重建并重新选路")
            self.close()
            return self.create()

        if self._parent_kind == "toplevel":
            self.close()
            return self.create()

        try:
            layers = find_desktop_layers()
        except DesktopHostUnavailable:
            return False

        left, top, right, bottom = self.screen_rect
        if self._parent_kind.startswith("classic-workerw"):
            parent_target = self._wallpaper_host
            insert_after = HWND_TOP
        elif self._parent_kind == "raised-under-defview":
            parent_target = layers.host
            insert_after = layers.defview
        else:                                   # defview-inner
            parent_target = layers.defview
            insert_after = layers.listview or HWND_BOTTOM

        if parent != parent_target:
            ctypes.set_last_error(0)
            if not user32.SetParent(self.hwnd, parent_target):
                err = ctypes.get_last_error()
                self._say(f"repair：SetParent err={err} → 销毁重建")
                self.close()
                return self.create()
            self._say(f"repair 换父窗口 0x{parent:X} → 0x{parent_target:X}")

        try:
            x, y = screen_to_client(parent_target, left, top)
        except (DesktopHostUnavailable, OSError) as exc:
            self._say(f"repair：ScreenToClient 失败：{exc} → 销毁重建")
            self.close()
            return self.create()

        ok = bool(user32.SetWindowPos(
            self.hwnd, insert_after, x, y, right - left, bottom - top,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        ))
        if ok:
            self.repaint()
        else:
            self._say(f"repair：SetWindowPos err={ctypes.get_last_error()}")
        return ok

    # ---------- 诊断 ----------
    def state(self) -> LayerState:
        ok, note = self.verify()
        z = dev = -1
        rect = (0, 0, 0, 0)
        if self.alive:
            parent = user32.GetParent(self.hwnd) or 0
            kids = children_in_z_order(parent)
            if self.hwnd in kids:
                z = kids.index(self.hwnd)
            try:
                d = find_desktop_layers()
                ref = d.defview if d.raised else d.listview
                if self._parent_kind == "wallpaper":
                    dev = -1          # 图标在另一棵子树里，没有可比的兄弟索引
                else:
                    dev = kids.index(ref)
            except (ValueError, DesktopHostUnavailable):
                dev = -1
            rect = window_rect(self.hwnd)
        return LayerState(ok, self.hwnd, z, dev, rect, note)

    def record_event_kind(self, kind: str, reason: str) -> None:
        """把「宿主丢了」这件事连原因一起落盘，方便事后复查。"""
        record_plan(kind, False, reason)

    def _say(self, message: str) -> None:
        if not self._log:
            return
        # 去重：同一条消息 30 秒内不再刷屏。2026-12-13 现场日志被同一条
        # 「壁纸层层级异常」刷了 200+ 行，真正的信息全被淹了。
        now = time.monotonic()
        prev = self._said.get(message)
        if prev and now - prev[0] < 30.0:
            self._said[message] = (prev[0], prev[1] + 1)
            return
        if prev and prev[1]:
            self._log("layer", f"（上一条同类日志 30 秒内重复了 {prev[1]} 次）")
        self._said[message] = (now, 0)
        self._log("layer", message)
