# -*- coding: utf-8 -*-
"""阶段一诊断：完整打印 Windows 桌面窗口树，判定 Classic / Raised 结构。

    .venv\\Scripts\\python.exe tools\\probe_raised_desktop.py            # 全量诊断 + 0x052C 测试
    .venv\\Scripts\\python.exe tools\\probe_raised_desktop.py --no-052c  # 跳过 0x052C（不改桌面）
    .venv\\Scripts\\python.exe tools\\probe_raised_desktop.py --json OUT.json

只读为主。唯一会动系统的动作是 0x052C 测试，跑完自动还原原壁纸。
输出同时写 logs/deskstructure-YYYYMMDD-HHMMSS.txt。

判定不看版本号，只看结构：
  Raised  = Progman 带 WS_EX_NOREDIRECTIONBITMAP 且 DefView 是 Progman 的直接子窗口
  Classic = Progman 不带 NOREDIRECTIONBITMAP，或 DefView 挂在顶层 WorkerW 下
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from petbot.desktop.win32defs import RECT, set_dpi_awareness, user32  # noqa: E402
from petbot.desktop.window_host import class_name, process_image_name  # noqa: E402

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
dwmapi = ctypes.WinDLL("dwmapi")

# ------------------------------------------------------------------ 常量
GWL_STYLE, GWL_EXSTYLE = -16, -20
GCL_STYLE = -26
GW_OWNER, GW_CHILD, GW_HWNDNEXT, GW_HWNDPREV = 4, 5, 2, 3

WS_EX_NOREDIRECTIONBITMAP = 0x00200000
WS_EX_LAYERED = 0x00080000

STYLE_FLAGS = [
    (0x80000000, "POPUP"), (0x40000000, "CHILD"), (0x20000000, "MINIMIZE"),
    (0x10000000, "VISIBLE"), (0x08000000, "DISABLED"), (0x04000000, "CLIPSIBLINGS"),
    (0x02000000, "CLIPCHILDREN"), (0x01000000, "MAXIMIZE"),
    (0x00C00000, "CAPTION"), (0x00800000, "BORDER"), (0x00400000, "DLGFRAME"),
    (0x00200000, "VSCROLL"), (0x00100000, "HSCROLL"), (0x00080000, "SYSMENU"),
    (0x00040000, "THICKFRAME"), (0x00020000, "MINIMIZEBOX"), (0x00010000, "MAXIMIZEBOX"),
]
EXSTYLE_FLAGS = [
    (0x00000001, "DLGMODALFRAME"), (0x00000004, "NOPARENTNOTIFY"),
    (0x00000008, "TOPMOST"), (0x00000010, "ACCEPTFILES"), (0x00000020, "TRANSPARENT"),
    (0x00000040, "MDICHILD"), (0x00000080, "TOOLWINDOW"), (0x00000100, "WINDOWEDGE"),
    (0x00000200, "CLIENTEDGE"), (0x00010000, "CONTROLPARENT"), (0x00020000, "STATICEDGE"),
    (0x00040000, "APPWINDOW"), (0x00080000, "LAYERED"), (0x00100000, "NOINHERITLAYOUT"),
    (0x00200000, "NOREDIRECTIONBITMAP"), (0x00400000, "LAYOUTRTL"),
    (0x02000000, "COMPOSITED"), (0x08000000, "NOACTIVATE"),
]
CLASS_STYLE_FLAGS = [
    (0x0001, "VREDRAW"), (0x0002, "HREDRAW"), (0x0020, "OWNDC"),
    (0x0800, "SAVEBITS"), (0x2000, "PARENTDC"), (0x4000, "CLIPCHILDREN"),
]

WM_SPAWN_WORKER = 0x052C
SMTO_NORMAL = 0x0000
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

# ------------------------------------------------------------------ 原型
user32.GetParent.argtypes = [wt.HWND]
user32.GetParent.restype = wt.HWND
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetClassLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetClassLongPtrW.restype = ctypes.c_size_t
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
user32.GetLayeredWindowAttributes.argtypes = [
    wt.HWND, ctypes.POINTER(wt.COLORREF), ctypes.POINTER(ctypes.c_ubyte),
    ctypes.POINTER(wt.DWORD),
]
user32.GetLayeredWindowAttributes.restype = wt.BOOL
user32.SendMessageTimeoutW.argtypes = [
    wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t,
    wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_ssize_t),
]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, ctypes.c_ssize_t), ctypes.c_ssize_t]
user32.GetDesktopWindow.restype = wt.HWND
user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, wt.LPCWSTR, wt.UINT]
user32.SystemParametersInfoW.restype = wt.BOOL
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


class OSVERSIONINFOW(ctypes.Structure):
    _fields_ = [
        ("dwOSVersionInfoSize", wt.ULONG), ("dwMajorVersion", wt.ULONG),
        ("dwMinorVersion", wt.ULONG), ("dwBuildNumber", wt.ULONG),
        ("dwPlatformId", wt.ULONG), ("szCSDVersion", wt.WCHAR * 128),
        ("wProductType", wt.WORD), ("wReserved", wt.WORD),
    ]


# ------------------------------------------------------------------ 小工具
def flag_text(value: int, table) -> str:
    names = [name for bit, name in table if value & bit]
    return f"0x{value & 0xFFFFFFFF:08X}" + (f" [{'|'.join(names)}]" if names else "")


def win_rect(hwnd: int) -> tuple[int, int, int, int]:
    rc = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rc))
    return rc.left, rc.top, rc.right, rc.bottom


def client_rect(hwnd: int) -> tuple[int, int, int, int]:
    rc = RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    return rc.left, rc.top, rc.right, rc.bottom


def title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value


def pid_of(hwnd: int) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def layered_attrs(hwnd: int) -> str:
    color = wt.COLORREF(0)
    alpha = ctypes.c_ubyte(0)
    flags = wt.DWORD(0)
    if user32.GetLayeredWindowAttributes(hwnd, ctypes.byref(color), ctypes.byref(alpha), ctypes.byref(flags)):
        return f"layered alpha={alpha.value} flags=0x{flags.value:X}"
    return "layered(读不到属性)"


def dwm_info(hwnd: int) -> str:
    cloaked = wt.DWORD(0)
    hr = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    rc = RECT()
    hr2 = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rc), ctypes.sizeof(rc))
    parts = []
    parts.append(f"cloaked={cloaked.value}" if hr == 0 else f"cloaked=hr0x{hr & 0xFFFFFFFF:X}")
    if hr2 == 0:
        parts.append(f"frame=({rc.left},{rc.top},{rc.right},{rc.bottom})")
    return " ".join(parts)


@dataclass
class WinInfo:
    hwnd: int
    cls: str
    text: str
    parent: int
    owner: int
    style: int
    exstyle: int
    rect: tuple[int, int, int, int]
    visible: bool
    pid: int
    proc: str
    depth: int = 0
    zindex: int = -1
    children: list["WinInfo"] = field(default_factory=list)

    def line(self) -> str:
        return (
            f"hwnd=0x{self.hwnd:X} class={self.cls!r} text={self.text!r} "
            f"parent=0x{self.parent:X} owner=0x{self.owner:X} "
            f"style={flag_text(self.style, STYLE_FLAGS)} "
            f"exstyle={flag_text(self.exstyle, EXSTYLE_FLAGS)} "
            f"rect={self.rect} client={client_rect(self.hwnd)} "
            f"visible={int(self.visible)} pid={self.pid}({self.proc})"
        )

    def to_json(self) -> dict:
        return {
            "hwnd": f"0x{self.hwnd:X}", "class": self.cls, "text": self.text,
            "parent": f"0x{self.parent:X}", "owner": f"0x{self.owner:X}",
            "style": f"0x{self.style & 0xFFFFFFFF:08X}",
            "exstyle": f"0x{self.exstyle & 0xFFFFFFFF:08X}",
            "rect": list(self.rect), "visible": self.visible,
            "pid": self.pid, "proc": self.proc, "z": self.zindex,
            "children": [c.to_json() for c in self.children],
        }


def snapshot(hwnd: int, depth: int = 0, max_depth: int = 4, zindex: int = -1) -> WinInfo:
    info = WinInfo(
        hwnd=hwnd, cls=class_name(hwnd), text=title(hwnd),
        parent=user32.GetParent(hwnd) or 0,
        owner=user32.GetWindow(hwnd, GW_OWNER) or 0,
        style=int(user32.GetWindowLongPtrW(hwnd, GWL_STYLE)),
        exstyle=int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)),
        rect=win_rect(hwnd), visible=bool(user32.IsWindowVisible(hwnd)),
        pid=pid_of(hwnd), proc="", depth=depth, zindex=zindex,
    )
    info.proc = process_image_name(info.pid)
    if depth < max_depth:
        child = user32.GetWindow(hwnd, GW_CHILD)
        i = 0
        while child and i < 128:
            info.children.append(snapshot(child, depth + 1, max_depth, i))
            child = user32.GetWindow(child, GW_HWNDNEXT)
            i += 1
    return info


def print_tree(info: WinInfo, out) -> None:
    pad = "  " * info.depth
    out(f"{pad}[z{info.zindex}] {info.line()}")
    for c in info.children:
        print_tree(c, out)


def top_level() -> list[WinInfo]:
    """顶层窗口，0 号最上。"""
    hwnds: list[int] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, ctypes.c_ssize_t)
    def cb(hwnd, _lp):
        hwnds.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return [snapshot(h, 0, 0, i) for i, h in enumerate(hwnds)]


def find_all(hwnd: int, cls: str, depth: int = 0, found: list | None = None) -> list[int]:
    found = found if found is not None else []
    child = user32.GetWindow(hwnd, GW_CHILD)
    i = 0
    while child and i < 256:
        if class_name(child) == cls:
            found.append(child)
        if depth < 5:
            find_all(child, cls, depth + 1, found)
        child = user32.GetWindow(child, GW_HWNDNEXT)
        i += 1
    return found


def wallpaper_path() -> str:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as key:
            return winreg.QueryValueEx(key, "WallPaper")[0]
    except OSError:
        return ""


def set_wallpaper(path: str) -> bool:
    if not path or not os.path.exists(path):
        return False
    SPI_SETDESKWALLPAPER = 0x0014
    SPIF_UPDATEINIFILE, SPIF_SENDCHANGE = 0x01, 0x02
    ok = user32.SystemParametersInfoW(SPI_SETDESKWALLPAPER, 0, path, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE)
    return bool(ok)


# ------------------------------------------------------------------ 主体
def main() -> int:
    ap = argparse.ArgumentParser(description="桌面窗口树完整诊断")
    ap.add_argument("--no-052c", action="store_true", help="跳过 0x052C 测试")
    ap.add_argument("--json", default="", help="把整棵树另存为 JSON")
    args = ap.parse_args()

    set_dpi_awareness()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = ROOT / "logs" / f"deskstructure-{stamp}.txt"
    log_path.parent.mkdir(exist_ok=True)
    lines: list[str] = []

    def out(msg: str = "") -> None:
        print(msg)
        lines.append(msg)

    # ---- 1. 系统版本
    osi = OSVERSIONINFOW()
    osi.dwOSVersionInfoSize = ctypes.sizeof(OSVERSIONINFOW)
    ntdll.RtlGetVersion(ctypes.byref(osi))
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            product = winreg.QueryValueEx(k, "ProductName")[0]
            display = winreg.QueryValueEx(k, "DisplayVersion")[0]
            ubr = winreg.QueryValueEx(k, "UBR")[0]
    except OSError:
        product, display, ubr = "?", "?", 0
    out("=" * 100)
    out("1. 系统版本")
    out(f"   {product}  {display}   kernel {osi.dwMajorVersion}.{osi.dwMinorVersion}"
        f".{osi.dwBuildNumber}.{ubr}   platform={osi.dwPlatformId} 产品类型={osi.wProductType}")
    out(f"   壁纸(注册表) = {wallpaper_path()}")

    # ---- 2. Progman 本体
    progman = user32.FindWindowW("Progman", None)
    out("")
    out("=" * 100)
    out("2. Progman")
    if not progman:
        out("   !! 找不到 Progman")
        return 1
    p_info = snapshot(progman, 0, 0)
    out(f"   HWND    = 0x{progman:X}")
    out(f"   title   = {p_info.text!r}   pid={p_info.pid}({p_info.proc})")
    out(f"   style   = {flag_text(p_info.style, STYLE_FLAGS)}")
    out(f"   exstyle = {flag_text(p_info.exstyle, EXSTYLE_FLAGS)}")
    out(f"   class   = {flag_text(int(user32.GetClassLongPtrW(progman, GCL_STYLE)) & 0xFFFF, CLASS_STYLE_FLAGS)}")
    out(f"   rect    = {p_info.rect}  client={client_rect(progman)}")
    out(f"   visible = {int(p_info.visible)}   {dwm_info(progman)}")
    has_noredir = bool(p_info.exstyle & WS_EX_NOREDIRECTIONBITMAP)
    out(f"   >>> WS_EX_NOREDIRECTIONBITMAP = {'YES （无 GDI 后备表面）' if has_noredir else 'NO'}")

    # ---- 3. Progman 完整子树
    out("")
    out("=" * 100)
    out("3. Progman 完整子窗口树（[z0] = 最上层）")
    tree = snapshot(progman, 0, 6)
    print_tree(tree, out)

    out("")
    out("   Progman 直接子窗口 Z 序明细：")
    direct: list[tuple[int, int, str]] = []
    child = user32.GetWindow(progman, GW_CHILD)
    i = 0
    while child and i < 64:
        direct.append((i, child, class_name(child)))
        alpha = layered_attrs(child) if int(user32.GetWindowLongPtrW(child, GWL_EXSTYLE)) & WS_EX_LAYERED else "not layered"
        out(f"   [{i}] 0x{child:X} {class_name(child):<20s} rect={win_rect(child)} "
            f"ex=0x{int(user32.GetWindowLongPtrW(child, GWL_EXSTYLE)) & 0xFFFFFFFF:08X} {alpha} "
            f"visible={int(bool(user32.IsWindowVisible(child)))}")
        child = user32.GetWindow(child, GW_HWNDNEXT)
        i += 1

    # ---- 4. DefView / ListView
    out("")
    out("=" * 100)
    out("4. SHELLDLL_DefView / SysListView32")
    defview = next((h for _, h, c in direct if c == "SHELLDLL_DefView"), 0)
    if not defview:
        defview = find_all(progman, "SHELLDLL_DefView")[0] if find_all(progman, "SHELLDLL_DefView") else 0
    if defview:
        dv = snapshot(defview, 0, 0)
        out(f"   DefView HWND    = 0x{defview:X}")
        out(f"   Parent          = 0x{dv.parent:X}({class_name(dv.parent) if dv.parent else '-'})")
        out(f"   Owner           = 0x{dv.owner:X}")
        out(f"   style           = {flag_text(dv.style, STYLE_FLAGS)}")
        out(f"   exstyle         = {flag_text(dv.exstyle, EXSTYLE_FLAGS)}")
        out(f"   rect            = {dv.rect} client={client_rect(defview)}")
        out(f"   visible         = {int(dv.visible)}   {dwm_info(defview)}")
        if dv.exstyle & WS_EX_LAYERED:
            out(f"   layered         = {layered_attrs(defview)}")
        else:
            out("   layered         = NO （非分层 → 它画的东西是不透明的）")
        listview = find_all(defview, "SysListView32")
        for lv in listview:
            lvi = snapshot(lv, 0, 0)
            out(f"   ListView 0x{lv:X}: parent=0x{lvi.parent:X}({class_name(lvi.parent)}) "
                f"rect={lvi.rect} style={flag_text(lvi.style, STYLE_FLAGS)} "
                f"exstyle={flag_text(lvi.exstyle, EXSTYLE_FLAGS)} visible={int(lvi.visible)}")
    else:
        out("   !! 找不到 DefView")

    # ---- 5. 全部顶层窗口
    out("")
    out("=" * 100)
    out("5. 全部顶层窗口（[z0] = 最上，只列可见 + 高 20px 以上的）")
    tops = top_level()
    for t in tops:
        if not t.visible:
            continue
        l, tp, r, b = t.rect
        if (r - l) < 20 or (b - tp) < 20:
            continue
        out(f"   [z{t.zindex:>3}] 0x{t.hwnd:X} {t.cls:<28s} {t.proc:<16s} rect={t.rect} "
            f"ex=0x{t.exstyle & 0xFFFFFFFF:08X}")

    # ---- 6. 全局 WorkerW
    out("")
    out("=" * 100)
    out("6. 全局 WorkerW 扫描（不限顶层）")
    top_workerw = []
    w = user32.FindWindowExW(None, None, "WorkerW", None)
    while w:
        top_workerw.append(w)
        w = user32.FindWindowExW(None, w, "WorkerW", None)
    all_workerw = find_all(user32.GetDesktopWindow(), "WorkerW")
    out(f"   顶层 WorkerW 数量 = {len(top_workerw)}   句柄 = {[hex(x) for x in top_workerw]}")
    out(f"   全树 WorkerW 数量 = {len(all_workerw)}   句柄 = {[hex(x) for x in all_workerw]}")
    for hw in all_workerw:
        wi = snapshot(hw, 0, 0)
        parent_cls = class_name(wi.parent) if wi.parent else "-"
        out(f"   0x{hw:X}: parent=0x{wi.parent:X}({parent_cls}) rect={wi.rect} "
            f"ex=0x{wi.exstyle & 0xFFFFFFFF:08X} visible={int(wi.visible)} "
            f"pid={wi.pid}({wi.proc})")
        out(f"        >>> 是 Progman 的子窗口吗？{'YES' if wi.parent == progman else 'NO'}")
    if not all_workerw:
        out("   （一个 WorkerW 都没有 —— 说明壁纸不经 WorkerW 承载）")

    # ---- 7. DefView / 我们 / WorkerW 的 Z 序
    out("")
    out("=" * 100)
    out("7. Z 序关系（Progman 直接子窗口，数值越小越靠上）")
    order = [(idx, h, c) for idx, h, c in direct]
    for idx, h, c in order:
        tag = "  ← 图标层" if c == "SHELLDLL_DefView" else ("  ← 系统壁纸层" if c == "WorkerW" else "")
        out(f"   z{idx}: {c} 0x{h:X}{tag}")
    if defview:
        below = [c for i, h, c in order if i > next(i for i, hh, c in order if hh == defview)]
        out(f"   DefView 下方的兄弟窗口：{below if below else '（没有）→ 我们无处可插'}")

    # ---- 8. 0x052C 独立测试
    if not args.no_052c:
        out("")
        out("=" * 100)
        out("8. 0x052C 独立测试（调用前后完整窗口树）")
        before_tree = [c for _, c, _ in [(i, class_name(h), h) for i, h, _c in direct]]
        out(f"   调用前 Progman 子窗口：{before_tree}    顶层 WorkerW={[hex(x) for x in top_workerw]}")
        for wparam, lparam in ((0, 0), (0x0D, 1)):
            res = ctypes.c_ssize_t(0)
            t0 = time.perf_counter()
            ok = user32.SendMessageTimeoutW(
                progman, WM_SPAWN_WORKER, wparam, lparam, SMTO_NORMAL, 2000, ctypes.byref(res)
            )
            err = ctypes.get_last_error()
            dt = (time.perf_counter() - t0) * 1000
            out(f"   SendMessageTimeout(0x052C, wparam=0x{wparam:X}, lparam=0x{lparam:X}) "
                f"→ 返回={ok} 输出值=0x{res.value:X} err={err} 耗时={dt:.1f}ms")
            time.sleep(0.6)
            after: list[str] = []
            child = user32.GetWindow(progman, GW_CHILD)
            while child:
                after.append(f"{class_name(child)}:0x{child:X}")
                child = user32.GetWindow(child, GW_HWNDNEXT)
            w2 = []
            hh = user32.FindWindowExW(None, None, "WorkerW", None)
            while hh:
                w2.append(f"0x{hh:X}")
                hh = user32.FindWindowExW(None, hh, "WorkerW", None)
            out(f"     调用后 Progman 子窗口：{after}")
            out(f"     调用后 顶层 WorkerW：{w2}")
        out("   还原壁纸…")
        wp = wallpaper_path()
        out(f"   SPI_SETDESKWALLPAPER({wp!r}) → {set_wallpaper(wp)}")
        time.sleep(0.6)

    # ---- 9. 结构判定
    out("")
    out("=" * 100)
    out("9. 结构判定（按结构，不看版本号）")
    raised = has_noredir and bool(defview) and user32.GetParent(defview) == progman
    out(f"   Progman.NOREDIRECTIONBITMAP = {int(has_noredir)}")
    out(f"   DefView 的父窗口 = {class_name(user32.GetParent(defview)) if defview else '-'}"
        f"（0x{user32.GetParent(defview):X}）" if defview else "   DefView 缺失")
    out(f"   DefView 是 Progman 直接子窗口 = {int(user32.GetParent(defview) == progman) if defview else 0}")
    out(f"   顶层 WorkerW 数量 = {len(top_workerw)}")
    if raised:
        out("   >>> 判定：RAISED DESKTOP（Progman 无重定向表面 + DefView 直挂 Progman）")
    elif top_workerw:
        out("   >>> 判定：CLASSIC DESKTOP（存在顶层 WorkerW 承载壁纸）")
    else:
        out("   >>> 判定：UNKNOWN（既不是 Raised 也没有顶层 WorkerW）")

    if args.json:
        Path(args.json).write_text(
            json.dumps(tree.to_json(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        out(f"   树已存 {args.json}")

    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n[已写入 {log_path}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
