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

from PIL import Image, ImageDraw

from .win32defs import (
    GWL_EXSTYLE, GWL_STYLE, HWND_BOTTOM, HWND_TOP, POINT, SWP_NOACTIVATE,
    SWP_SHOWWINDOW, WS_CHILD, WS_VISIBLE, kernel32, user32,
)
from .host_probe import (
    HostPlan, ensure_wallpaper_worker, load_preference, plan_strategies,
    probe_desktop, record_event, record_plan, record_report,
    refresh_desktop_wallpaper, request_workerw, save_preference,
)
from .window_host import (
    DesktopHostUnavailable, children_in_z_order, class_name,
    ensure_wallpaper_host,
    find_child, find_desktop_layers, screen_to_client, window_rect, WORKERW_CLASS,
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
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
_gdi.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_gdi.GetPixel.restype = wintypes.DWORD

PROBE_RGB = (255, 0, 255)      # 自检色：品红，桌面上不会有这个颜色

WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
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

DESKTOP_CLASSES = {"Progman", "WorkerW", "SHELLDLL_DefView", "SysListView32",
                   CLASS_NAME}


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

    def __init__(self, screen_rect: tuple[int, int, int, int], logger=None):
        self.screen_rect = tuple(int(v) for v in screen_rect)
        self._log = logger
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
        self._said: dict[str, tuple[float, int]] = {}
        """日志去重：(上次时间, 被压掉的重复次数)。同一条 30 秒只记一次。"""
        self._layered = False
        """只在 Raised 桌面用 WS_EX_LAYERED；经典桌面用普通子窗口。"""
        self._parent_kind = "raised"
        """raised / wallpaper / defview —— verify 和 repair 按这个走。"""
        self._plan: HostPlan | None = None
        """这次成功挂上去用的是哪条方案（见 host_probe.plan_strategies）。"""
        self._report = None
        """create() 时的桌面探测结果。"""
        self._bad_kinds: set[str] = set()
        """最近把宿主搞丢的挂载方式，下次选路时压到最后。"""
        self._wallpaper_host = 0
        """Classic 桌面的独立壁纸 WorkerW（没有 DefView 的那一层）。"""
        self.generation = 0
        """每 create() 一次 +1。调用方据此判断「窗口换过、DIB 是空的」，
        需要整帧重推，不能只推差异条带。"""

    # ---------- 生命周期 ----------
    def create(self) -> bool:
        """先探测桌面结构，再按 `host_probe.plan_strategies()` 逐条试挂。

        只允许「真壁纸层」形态（Raised 子窗口 / Classic 独立 WorkerW
        或 DefView 内部）。**没有顶层挖洞兜底**——挖洞会在图标周围露出
        原来的系统壁纸（2026-12-17 用户明确否掉）。
        每条方案建完都用像素验一次，验不过换下一条；成功方案记进
        `state/host_strategy.json`，下次优先。
        """
        if not _ensure_class():
            self._error = f"RegisterClass 失败 err={ctypes.get_last_error()}"
            self._say(self._error)
            return False

        report = probe_desktop()
        if not report.raised and not report.wallpaper_worker:
            # 桌面还停在「图标层直挂 Progman」的老结构：先按动态壁纸的做法发
            # 0x052C，让 Explorer 把图标宿主和壁纸拆成两棵子树。
            icon_host, wallpaper = ensure_wallpaper_worker(False, self._log)
            record_event("ensure_workerw", icon_host=f"0x{icon_host:X}",
                         wallpaper=f"0x{wallpaper:X}")
            if wallpaper:
                report = probe_desktop()
        self._report = report
        record_report(report, layer="create")
        self._say(f"桌面结构：mode={'raised' if report.raised else 'classic'} "
                  f"progman=0x{report.progman:X} defview=0x{report.defview:X} "
                  f"workers={len(report.workers)} 可用={len(report.eligible_workers)}")

        plans = [p for p in plan_strategies(report) if p.kind != "toplevel"]
        if not plans:
            self._error = self._error or "找不到桌面宿主"
            self._say(self._error)
            return False

        # 上次成功的路先试；最近把宿主搞丢过的路排到最后。
        # 但记忆不能压过更优的新路：出现 rank 更小的方案时优先走新路。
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
            # 同类宿主最多试 3 个，避免被十几个 WorkerW 候选吃光预算
            if per_kind.get(plan.kind, 0) >= 3:
                continue
            tried.add(plan.key())
            per_kind[plan.kind] = per_kind.get(plan.kind, 0) + 1
            attempts += 1

            if plan.kind == "spawn-workerw":
                host = request_workerw(report.progman)
                self._say("plan spawn-workerw → "
                          + (f"0x{host:X}" if host else "仍没有可用 WorkerW"))
                if host:
                    report = probe_desktop()
                    self._report = report
                    plans = [p for p in plan_strategies(report)
                             if p.kind != "toplevel"] + plans
                continue

            self._say(f"尝试挂载方案 {plan.kind}")
            if self._build(plan) and self._probe_visible():
                self._plan = plan
                self._bad_kinds.discard(plan.kind)
                save_preference(plan.kind,
                                class_name(plan.parent) if plan.parent else "")
                record_plan(plan.kind, True, plan.note, hwnd=f"0x{self.hwnd:X}")
                self._say(f"方案 {plan.kind} 通过像素校验")
                return True
            if self.hwnd:
                self._error = "挂上了但屏幕读不到我们的画布（像素自检未通过）"
            record_plan(plan.kind, False, self._error)
            self.close()

        self._error = "所有挂载方案都验不过：屏幕上读不到我们的画布"
        self._say(self._error)
        return False

    def _build(self, plan: HostPlan) -> bool:
        """按一条方案建窗。不在这里做像素校验，调用方验完再决定去留。"""
        kind = plan.kind
        try:
            layers = find_desktop_layers()
        except DesktopHostUnavailable as exc:
            self._error = str(exc)
            return False
        if kind == "raised-under-defview" and not layers.raised:
            self._error = "桌面已不是 Raised 结构"
            return False

        # Raised Desktop（Win11 24H2+）：Progman 没有 GDI 后备表面，壁纸由
        # Progman 下的 WorkerW 承载。这个 WorkerW 不存在时，Progman 会自己把
        # 壁纸画在身上，把我们整块盖死 —— 挂载成功、层级正确、屏幕零像素。
        # 所以先让 Explorer 把它生成出来（0x052C），再建窗插到 DefView 正下方。
        if kind == "raised-under-defview":
            worker = ensure_wallpaper_host(layers, self._log)
            self._say(f"raised desktop，WorkerW=0x{worker:X}")
            layers = find_desktop_layers()

        left, top, right, bottom = self.screen_rect
        w, h = right - left, bottom - top
        if w <= 0 or h <= 0:
            self._error = f"屏幕矩形为空 {self.screen_rect}"
            return False

        wallpaper_host = 0
        if kind == "raised-under-defview":
            parent = layers.host
            insert_after = layers.defview
            self._parent_kind = "raised"
            layered = True
            wallpaper_host = layers.wallpaper
        elif kind.startswith("classic-workerw"):
            parent = int(plan.parent or 0)
            if not parent or not user32.IsWindow(parent):
                self._error = f"宿主 0x{parent:X} 不是活窗口"
                return False
            # 壁纸 WorkerW 里可能还有系统壁纸子窗口；我们必须是它的最上层
            # 子窗口（仍然在图标层后面，因为图标在另一棵子树）。
            insert_after = HWND_TOP
            self._parent_kind = "wallpaper"
            layered = False
            wallpaper_host = parent
        else:                                   # defview-inner
            parent = layers.defview
            insert_after = layers.listview or HWND_BOTTOM
            self._parent_kind = "defview"
            layered = False
            wallpaper_host = 0

        self._wallpaper_host = wallpaper_host
        self._layered = layered
        try:
            x, y = screen_to_client(parent, left, top)
        except (DesktopHostUnavailable, OSError) as exc:
            self._error = f"ScreenToClient 失败：{exc}"
            return False

        # 分层只对 Raised 桌面是必需的。经典桌面用普通子窗口；再加
        # WS_EX_LAYERED 会被 DWM 当成独立合成层压到非分层图标层上面。
        ex = WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        if layered:
            ex |= WS_EX_LAYERED
        style = WS_CHILD | WS_VISIBLE
        if not layered:
            style |= WS_CLIPSIBLINGS
        ctypes.set_last_error(0)
        hwnd = user32.CreateWindowExW(
            ex, CLASS_NAME, "SeaPet", style,
            x, y, w, h, parent, None, _hinst, None,
        )
        if not hwnd:
            self._error = f"CreateWindowEx 失败 err={ctypes.get_last_error()}"
            self._say(self._error)
            return False

        self.hwnd = hwnd
        _instances[hwnd] = self

        ctypes.set_last_error(0)
        if not user32.SetWindowPos(hwnd, insert_after, x, y, w, h,
                                   SWP_NOACTIVATE | SWP_SHOWWINDOW):
            self._error = f"SetWindowPos 失败 err={ctypes.get_last_error()}"
            self.close()
            return False
        if layered:
            # 255 = 完全不透明。分层标志本身就是上屏的前提，透明度只是副产品。
            user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
        self._init_surface(w, h)
        self.generation += 1
        insert_name = ("BOTTOM" if insert_after == HWND_BOTTOM
                       else "TOP" if insert_after == HWND_TOP
                       else class_name(insert_after))
        dv_ex = int(user32.GetWindowLongPtrW(layers.defview, GWL_EXSTYLE))
        lv_ex = (int(user32.GetWindowLongPtrW(layers.listview, GWL_EXSTYLE))
                 if layers.listview else 0)
        self._say(f"create hwnd=0x{hwnd:X} 屏幕矩形={self.screen_rect} "
                  f"本地=({x},{y},{x + w},{y + h}) kind={kind} "
                  f"parent=0x{parent:X}({class_name(parent)}) "
                  f"insert=0x{insert_after:X}({insert_name}) "
                  f"layered={int(layered)} "
                  f"raised={int(layers.raised)} wallpaper=0x{layers.wallpaper:X} "
                  f"defview_ex=0x{dv_ex:X} listview_ex=0x{lv_ex:X}")
        return True

    # ---------- 像素自检 ----------
    def _probe_visible(self) -> bool:
        """在桌面空处画一小块品红，读屏确认「真的上屏了」。

        层级、句柄、IsWindowVisible 全对但屏幕零像素的情况真实存在
        （2026-12-17 用户机器），只有像素能识破。桌面被窗口挡满、
        找不到空处时返回 True，交给结构校验。

        采样点必须避开桌面图标：SysListView32 铺满整块桌面，WindowFromPoint
        分不出「空桌面」和「图标」；点落在图标上时品红被图标盖住，自检会
        永远失败（2026-12-19 实测：整理后中点压到图标，海景每 2 秒重建一次）。
        所以候选点按图标矩形排除，并依次多试几个，任一个读到品红就算通过。
        """
        if not self._size[0] or not self._screen_dc:
            return False
        pts = self._sample_points()
        if not pts:
            return True
        w, h = self._size
        checks = ((0, 0), (10, 10), (-10, -10), (0, 14), (14, 0))
        # 均匀取最多 3 个候选点：避免都落在同一小块被遮挡区域
        step = max(1, len(pts) // 3)
        candidates = [pts[i] for i in range(0, len(pts), step)][:3]
        ok = False
        for sx, sy in candidates:
            lx, ly = sx - self.screen_rect[0], sy - self.screen_rect[1]
            img = Image.new("RGB", (w, h), (0, 0, 0))
            ImageDraw.Draw(img).rectangle([lx - 30, ly - 30, lx + 30, ly + 30],
                                          fill=PROBE_RGB)
            self.set_image(img, repaint=True)
            time.sleep(0.15)
            hit = sum(1 for dx, dy in checks
                      if self._screen_is(sx + dx, sy + dy, PROBE_RGB))
            if hit >= 3:
                ok = True
                break
        self.set_image(Image.new("RGB", (w, h), (0, 0, 0)), repaint=True)
        return ok

    def _screen_is(self, x: int, y: int, rgb: tuple[int, int, int]) -> bool:
        if not self._screen_dc:
            return False
        c = int(_gdi.GetPixel(self._screen_dc, int(x), int(y)))
        r, g, b = c & 255, (c >> 8) & 255, (c >> 16) & 255
        return (abs(r - rgb[0]) <= 24 and abs(g - rgb[1]) <= 24
                and abs(b - rgb[2]) <= 24)

    def _sample_points(self) -> list[tuple[int, int]]:
        left, top, right, bottom = self.screen_rect
        icons = self._icon_rects()
        pad = 18
        out: list[tuple[int, int]] = []
        y = top + 60
        while y < bottom - 60 and len(out) < 24:
            x = left + 60
            while x < right - 60 and len(out) < 24:
                if (self._is_desktop_point(x, y)
                        and not any(r[0] - pad <= x <= r[2] + pad
                                    and r[1] - pad <= y <= r[3] + pad
                                    for r in icons)):
                    out.append((x, y))
                x += 120
            y += 120
        return out

    def _icon_rects(self) -> list[tuple[int, int, int, int]]:
        """桌面图标占的屏幕矩形（含文字标签）。读不到就当没有图标。"""
        try:
            from .icons import DesktopIcons
            with DesktopIcons() as icons:
                return [(i.left, i.top, i.right, i.bottom) for i in icons.items()]
        except Exception:                            # noqa: BLE001
            return []

    @staticmethod
    def _is_desktop_point(x: int, y: int) -> bool:
        h = user32.WindowFromPoint(POINT(x, y))
        for _ in range(8):
            if not h:
                return False
            if class_name(h) in DESKTOP_CLASSES:
                return True
            h = user32.GetParent(h)
        return False

    def close(self, repaint_desktop: bool = False) -> None:
        """销毁画布。`repaint_desktop=True` 时再让 Explorer 把壁纸重画一遍。

        为什么需要：画布窗口销毁后，Explorer 的壁纸层会保留我们的最后一帧，
        不主动重设壁纸的话桌面就一直挂着桌宠的画面（2026-12-13 实测）。
        只有场景真正结束（退出/关闭海景/换主题）才传 True；内部换方案不传。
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
            except Exception:                        # noqa: BLE001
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
            _gdi.BitBlt(hdc, 0, 0, w, h, self._mem_dc, 0, 0, SRCCOPY)

    # ---------- 层级 ----------
    def verify(self) -> tuple[bool, str]:
        if not self.alive:
            return False, f"hwnd 失效（0x{self.hwnd:X}）—— Explorer 重启会连带销毁子窗口"
        try:
            layers = find_desktop_layers()
        except DesktopHostUnavailable as exc:
            return False, f"找不到桌面宿主：{exc}"

        parent = user32.GetParent(self.hwnd)

        if self._parent_kind == "wallpaper":
            if not self._wallpaper_host or not user32.IsWindow(self._wallpaper_host):
                return False, "壁纸宿主 WorkerW 已失效"
            if parent != self._wallpaper_host:
                return False, (
                    f"父窗口变了：0x{(parent or 0):X}"
                    f"({class_name(parent) if parent else '-'}) → 应为 "
                    f"0x{self._wallpaper_host:X}({class_name(self._wallpaper_host)})"
                )
            rect = window_rect(self.hwnd)
            want = self.screen_rect
            if any(abs(a - b) > 1 for a, b in zip(rect, want)):
                return False, f"矩形偏移 {rect} ≠ {want}"
            return True, f"ok wallpaper_host=0x{self._wallpaper_host:X} rect={rect}"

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
            # Raised Desktop 的成败就在这一条：必须在 WorkerW（系统壁纸层）之上、
            # DefView（图标层）之下。插到 WorkerW 后面会被壁纸整块盖死。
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

    def _rebuild_after_loss(self) -> bool:
        """宿主丢了/换了：记下这条方案失败，整块销毁并重新探测选路。"""
        if self._plan is not None:
            self._bad_kinds.add(self._plan.kind)
        self.close()
        return self.create()

    def repair(self) -> bool:
        ok, reason = self.verify()
        if ok:
            return True
        self._say(f"repair 触发：{reason}")
        if not self.alive:
            return self._rebuild_after_loss()
        try:
            layers = find_desktop_layers()
        except DesktopHostUnavailable:
            return self._rebuild_after_loss()
        # WorkerW 可能比我们晚生成（Explorer 重启后、换壁纸后都有可能），
        # 它一出现就会插到 DefView 下面把我们挤下去 —— 先补它，再抢回位置。
        if layers.raised:
            ensure_wallpaper_host(layers, self._log)
            try:
                layers = find_desktop_layers()
            except DesktopHostUnavailable:
                return self._rebuild_after_loss()
        parent = user32.GetParent(self.hwnd)
        left, top, right, bottom = self.screen_rect
        if self._parent_kind == "wallpaper":
            host = self._wallpaper_host
            if not host or not user32.IsWindow(host) or parent != host:
                return self._rebuild_after_loss()
            parent_target = host
            insert_after = HWND_TOP
        elif self._parent_kind == "raised":
            if not layers.raised:
                return self._rebuild_after_loss()
            parent_target = layers.host
            insert_after = layers.defview
        else:
            parent_target = layers.defview
            insert_after = layers.listview or HWND_BOTTOM
        if parent != parent_target:
            # verify 里父窗口不对时只会报错；这里必须真正换回来，否则永远修不好。
            ctypes.set_last_error(0)
            if not user32.SetParent(self.hwnd, parent_target):
                self._say(f"repair SetParent 失败 err={ctypes.get_last_error()}")
                return self._rebuild_after_loss()
            self._say(f"repair 换父窗口 0x{(parent or 0):X} → 0x{parent_target:X}")
        try:
            x, y = screen_to_client(parent_target, left, top)
        except (DesktopHostUnavailable, OSError):
            return self._rebuild_after_loss()
        ok = bool(user32.SetWindowPos(
            self.hwnd, insert_after, x, y, right - left, bottom - top,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        ))
        if not ok:
            return False
        ok2, why2 = self.verify()
        if not ok2:
            self._say(f"repair 后仍异常：{why2} → 整块重建")
            return self._rebuild_after_loss()
        self.repaint()
        return True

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

    def _say(self, message: str) -> None:
        if not self._log:
            return
        now = time.monotonic()
        last, dropped = self._said.get(message, (0.0, 0))
        if last and now - last < 30.0:
            self._said[message] = (last, dropped + 1)
            return
        self._said[message] = (now, 0)
        if dropped:
            message = f"{message}（同日志已省略 {dropped} 次）"
        self._log("layer", message)
