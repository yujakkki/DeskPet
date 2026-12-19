"""Win32 definitions for reading Explorer's desktop SysListView32.

All prototypes are declared explicitly: ctypes.wintypes on some Python builds
still exposes 32-bit LPARAM/LRESULT, which silently truncates 64-bit handles
and message payloads.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

# Pointer-sized message types (wintypes may be 32-bit on Windows/x64).
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
LRESULT = ctypes.c_ssize_t

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

# ListView messages
LVM_FIRST = 0x1000
LVM_GETITEMCOUNT = LVM_FIRST + 4           # 0x1004
LVM_GETITEMRECT = LVM_FIRST + 14           # 0x100E
LVM_GETITEMPOSITION = LVM_FIRST + 16       # 0x1010
LVM_SETITEMPOSITION = LVM_FIRST + 15       # 0x100F
LVM_GETORIGIN = LVM_FIRST + 41             # 0x1029
LVM_GETITEMSPACING = LVM_FIRST + 51        # 0x1033
LVM_GETEXTENDEDLISTVIEWSTYLE = LVM_FIRST + 55  # 0x1037
LVM_GETITEMTEXTW = LVM_FIRST + 115         # 0x1073

LVIR_BOUNDS = 0
LVIR_ICON = 1
LVIR_LABEL = 2
LVIF_TEXT = 0x0001

SMTO_ABORTIFHUNG = 0x0002

# Freeze Explorer's icon painting while a whole batch of positions is applied.
# Without this each LVM_SETITEMPOSITION repaints the entire icon area and the
# desktop looks like it is flickering and reshuffling itself.
WM_SETREDRAW = 0x000B
RDW_INVALIDATE = 0x0001
RDW_ERASE = 0x0004
RDW_ALLCHILDREN = 0x0080
RDW_UPDATENOW = 0x0100

PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
MEM_COMMIT = 0x00001000
MEM_RESERVE = 0x00002000
MEM_RELEASE = 0x00008000
PAGE_READWRITE = 0x04

SHCNE_CREATE = 0x00000002
SHCNE_DELETE = 0x00000004
SHCNE_UPDATEDIR = 0x00001000
SHCNF_PATHW = 0x0005

CSIDL_DESKTOPDIRECTORY = 0x0010

FILE_ATTRIBUTE_HIDDEN = 0x00000002
FILE_ATTRIBUTE_SYSTEM = 0x00000004
FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
FILE_ATTRIBUTE_OFFLINE = 0x00001000
FILE_ATTRIBUTE_INVALID = 0xFFFFFFFF

DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class LVITEMW(ctypes.Structure):
    """LVITEMW, 88 bytes on x64. pszText is c_void_p to avoid auto-deref."""
    _fields_ = [
        ("mask", wintypes.UINT),
        ("iItem", ctypes.c_int),
        ("iSubItem", ctypes.c_int),
        ("state", wintypes.UINT),
        ("stateMask", wintypes.UINT),
        ("pszText", ctypes.c_void_p),
        ("cchTextMax", ctypes.c_int),
        ("iImage", ctypes.c_int),
        ("lParam", LPARAM),
        ("iIndent", ctypes.c_int),
        ("iGroupId", ctypes.c_int),
        ("cColumns", wintypes.UINT),
        ("puColumns", ctypes.c_void_p),
        ("piColFmt", ctypes.c_void_p),
        ("iGroup", ctypes.c_int),
    ]


assert ctypes.sizeof(LVITEMW) == (88 if ctypes.sizeof(ctypes.c_void_p) == 8 else 60)


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), LPARAM
)

# ---- prototypes ----
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.EnumWindows.argtypes = [WNDENUMPROC, LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ScreenToClient.restype = wintypes.BOOL
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, WPARAM, LPARAM,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(LRESULT),
]
user32.SendMessageTimeoutW.restype = LRESULT
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = LPARAM
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, LPARAM]
user32.SetWindowLongPtrW.restype = LPARAM
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.RedrawWindow.argtypes = [
    wintypes.HWND, ctypes.POINTER(RECT), wintypes.HANDLE, wintypes.UINT,
]
user32.RedrawWindow.restype = wintypes.BOOL

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.VirtualAllocEx.argtypes = [
    wintypes.HANDLE, wintypes.LPVOID, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD,
]
kernel32.VirtualAllocEx.restype = wintypes.LPVOID
kernel32.VirtualFreeEx.argtypes = [wintypes.HANDLE, wintypes.LPVOID, ctypes.c_size_t, wintypes.DWORD]
kernel32.VirtualFreeEx.restype = wintypes.BOOL
kernel32.ReadProcessMemory.argtypes = [
    wintypes.HANDLE, wintypes.LPCVOID, wintypes.LPVOID,
    ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
]
kernel32.ReadProcessMemory.restype = wintypes.BOOL
kernel32.WriteProcessMemory.argtypes = [
    wintypes.HANDLE, wintypes.LPVOID, wintypes.LPCVOID,
    ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
]
kernel32.WriteProcessMemory.restype = wintypes.BOOL

shell32.SHChangeNotify.argtypes = [wintypes.LONG, wintypes.UINT, wintypes.LPCVOID, wintypes.LPCVOID]
shell32.SHChangeNotify.restype = None
shell32.SHGetFolderPathW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR]
shell32.SHGetFolderPathW.restype = ctypes.c_long
kernel32.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
kernel32.GetFileAttributesW.restype = wintypes.DWORD
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CreateMutexW.argtypes = [wintypes.LPCVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE

try:
    # SetProcessDpiAwarenessContext lives in user32.dll, not shcore.dll.
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
except AttributeError:  # older Windows
    _shcore_set = None
else:
    _shcore_set = user32.SetProcessDpiAwarenessContext


def set_dpi_awareness() -> bool:
    """Per-monitor v2 so physical pixels stay physical on mixed-DPI setups."""
    if _shcore_set is None:
        return False
    return bool(_shcore_set(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))


def desktop_dir() -> str:
    """Resolve the real desktop path, including OneDrive redirection."""
    buf = ctypes.create_unicode_buffer(1024)
    hr = shell32.SHGetFolderPathW(None, CSIDL_DESKTOPDIRECTORY, None, 0, buf)
    if hr == 0 and buf.value:
        return buf.value
    return os.path.join(os.environ.get("USERPROFILE", ""), "Desktop")


def notify_item_removed(path: str) -> None:
    """Tell Explorer a specific file is gone - desktop icon vanishes immediately.

    SHCNE_UPDATEDIR alone is only a hint; Explorer's own async watcher may take
    a second or more. SHCNE_DELETE with the exact path is handled at once.
    """
    buf = ctypes.create_unicode_buffer(str(path))
    shell32.SHChangeNotify(SHCNE_DELETE, SHCNF_PATHW, buf, None)


def notify_item_added(path: str) -> None:
    """Tell Explorer a file appeared (used by undo)."""
    buf = ctypes.create_unicode_buffer(str(path))
    shell32.SHChangeNotify(SHCNE_CREATE, SHCNF_PATHW, buf, None)


def notify_desktop_changed() -> None:
    """Ask Explorer to refresh the desktop without simulating F5 (no focus steal)."""
    shell32.SHChangeNotify(SHCNE_UPDATEDIR, SHCNF_PATHW, desktop_dir(), None)


# ---------------------------------------------------------------- 窗口宿主
#
# 把自建窗口挂进 Explorer 的桌面窗口树（Progman → DefView → WorkerW），需要的
# 就是下面这一组。Deskland 的配方同理：SetParent 挂到 Progman，再用
# SetWindowPos(insertAfter=DefView) 插到图标层正下方。

GWL_STYLE = -16
GWL_EXSTYLE = -20

WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080

HWND_TOP = 0
HWND_BOTTOM = 1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOREDRAW = 0x0008
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_HIDEWINDOW = 0x0080
SWP_NOOWNERZORDER = 0x0200
SWP_NOSENDCHANGING = 0x0400

SW_SHOWNOACTIVATE = 4
SW_HIDE = 0

GA_PARENT = 1
GA_ROOT = 2
GA_ROOTOWNER = 3

EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_REORDER = 0x8004
EVENT_OBJECT_SHOW = 0x8002
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

# 进程/窗口归属查询
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
user32.SetParent.restype = wintypes.HWND
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, LPARAM]
user32.EnumChildWindows.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.SetLayeredWindowAttributes.argtypes = [
    wintypes.HWND, wintypes.COLORREF, ctypes.c_ubyte, wintypes.DWORD,
]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL

# 前景窗口 / 全屏判定（阶段 E 的暂停逻辑会用到，先声明好）
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR

# ---- 全屏应用检测（阶段 F 待办 #1）----
# 全屏游戏 / 全屏视频 / PPT 演示期间，壁纸层和桌宠继续重绘只会掉帧、抢 GPU，
# 用户能直接感觉到。shell32 这个查询是系统自己维护的状态，比自己拼
# 「前景窗口矩形 == 屏幕矩形」可靠：它认得出 D3D 独占全屏和演示设置。
QUNS_NOT_PRESENT = 1
QUNS_BUSY = 2                       # 有全屏应用，或开了演示设置
QUNS_RUNNING_D3D_FULL_SCREEN = 3    # 独占全屏游戏
QUNS_PRESENTATION_MODE = 4
QUNS_ACCEPTS_NOTIFICATIONS = 5      # 正常桌面
QUNS_QUIET_TIME = 6
QUNS_APP = 7

FULLSCREEN_STATES = (QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN,
                     QUNS_PRESENTATION_MODE)

shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
shell32.SHQueryUserNotificationState.restype = ctypes.c_long   # HRESULT


def query_notification_state() -> int:
    """当前 QUNS_* 状态；查不到返回 0（当作「没有全屏」）。"""
    state = ctypes.c_int(0)
    hr = shell32.SHQueryUserNotificationState(ctypes.byref(state))
    return state.value if hr == 0 else 0


def is_fullscreen_active() -> bool:
    """有全屏应用在跑（游戏 / 视频 / 演示）→ 场景和桌宠都该停。

    2026-12-10 起只认「前台窗口真的铺满某块屏」：有机器在没有任何全屏应用时
    `SHQueryUserNotificationState` 也返回全屏状态，场景会永久停帧。
    真正的独占/无边框全屏、F11 视频、PPT 放映，前台窗口都会铺满屏幕，不会漏。
    QUNS 保留在 `fullscreen_reason()` 里做诊断，不再单独决定暂停。
    """
    return foreground_covers_monitor()


user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsZoomed.restype = wintypes.BOOL
kernel32.GetCurrentProcessId.restype = wintypes.DWORD

SHELL_WINDOW_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "SHELLDLL_DefView", "SysListView32",
}


def monitor_rects() -> list[tuple[int, int, int, int]]:
    """每块屏的完整矩形（rcMonitor，含任务栏）。

    全屏判定必须用整块屏：工作区被任务栏吃掉一条，永远到不了 100%。
    """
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
    return out


def foreground_fullscreen_info(min_cover: float = 0.98) -> tuple[bool, str]:
    """一次判定 + 诊断描述，用**同一份**前台窗口快照。

    旧写法先调 `is_fullscreen_active()` 再调 `fullscreen_reason()`，两次查询
    之间前台窗口可能已经变了，日志会打出「前台铺满 rect=(0,0,1,1)」这种
    自相矛盾的行（2026-12-18 实测）。这里一次取完，判定与日志必然一致。

    只报前台窗口类名/矩形，不读窗口标题，避免把文件名写进日志。
    """
    fg = user32.GetForegroundWindow()
    if not fg or user32.IsZoomed(fg):
        return False, ""
    cls = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(fg, cls, 128)
    cls_name = cls.value
    if cls_name in SHELL_WINDOW_CLASSES:
        return False, ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
    if pid.value == kernel32.GetCurrentProcessId():
        return False, ""
    rc = RECT()
    if not user32.GetWindowRect(fg, ctypes.byref(rc)):
        return False, ""

    best = 0.0
    for m in monitor_rects():
        w = min(rc.right, m[2]) - max(rc.left, m[0])
        h = min(rc.bottom, m[3]) - max(rc.top, m[1])
        if w > 0 and h > 0:
            best = max(best, (w * h) / float((m[2] - m[0]) * (m[3] - m[1])))
    if best >= min_cover:
        return True, (f"前台铺满 cls={cls_name or '-'} "
                      f"rect=({rc.left},{rc.top},{rc.right},{rc.bottom})")
    return False, ""


def foreground_covers_monitor(min_cover: float = 0.98) -> bool:
    """前台窗口是否铺满它所在的那块屏，且**不是最大化**。

    为什么需要这条兜底：`SHQueryUserNotificationState` 对部分无边框全屏游戏
    不翻转，只查 QUNS 会漏。
    为什么排除最大化：任务栏设成自动隐藏时，最大化窗口也能铺满整屏。
    实测（2026-11-29 本机 1080p）：Chrome 最大化 96.3%，无边框全屏 100.0%。
    """
    return foreground_fullscreen_info(min_cover)[0]


def fullscreen_reason() -> str:
    """诊断用：命中的是哪条判据，未命中返回空串。"""
    active, why = foreground_fullscreen_info()
    if active:
        return why
    quns = query_notification_state()
    return f"QUNS={quns}（未采信）" if quns in FULLSCREEN_STATES else ""

WINEVENTPROC = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
    wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD,
)
user32.SetWinEventHook.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE,
    WINEVENTPROC, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
]
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.UnhookWinEvent.restype = wintypes.BOOL


user32.EnumDisplayMonitors.argtypes = [
    wintypes.HDC, ctypes.POINTER(RECT), MONITORENUMPROC, LPARAM
]
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL


# ---- 低级鼠标钩子（转换圆环「点屏幕任意处取消」用）----
WH_MOUSE_LL = 14
WM_LBUTTONDOWN = 0x0201
WM_MBUTTONDOWN = 0x0203
WM_RBUTTONDOWN = 0x0204

# dwExtraInfo 是 ULONG_PTR，wintypes 没有对应项，用指针尺寸的 c_size_t
ULONG_PTR = WPARAM  # c_size_t


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


MOUSEHOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, MOUSEHOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, WPARAM, LPARAM]
user32.CallNextHookEx.restype = LRESULT


def monitor_work_areas() -> list[tuple[int, int, int, int]]:
    """Every monitor's work area as (left, top, right, bottom) in screen coords.

    rcWork rather than rcMonitor: the taskbar eats a strip at the bottom, and
    icons parked under it would be unreachable.
    """
    out: list[tuple[int, int, int, int]] = []

    @MONITORENUMPROC
    def cb(hmon, _hdc, _rc, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            w = info.rcWork
            out.append((w.left, w.top, w.right, w.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, cb, 0)
    return out
