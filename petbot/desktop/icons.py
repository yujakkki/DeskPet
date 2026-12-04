"""Read desktop icon names and rectangles from Explorer's SysListView32.

Cross-process approach: allocate one buffer in explorer.exe, reuse it for every
LVM_GETITEMTEXTW / LVM_GETITEMRECT call, and read results back with
ReadProcessMemory. No pywin32 needed.
"""
from __future__ import annotations

import ctypes
from collections import Counter
from ctypes import wintypes
from dataclasses import dataclass

from .win32defs import (
    LPARAM, LVIF_TEXT, LVIR_BOUNDS, LVIR_ICON, LVM_GETITEMCOUNT, LVM_GETITEMRECT,
    LVM_GETITEMSPACING, LVM_GETITEMTEXTW, LVM_GETITEMPOSITION,
    LVM_SETITEMPOSITION,
    MEM_COMMIT, MEM_RESERVE, PAGE_READWRITE,
    PROCESS_VM_OPERATION, PROCESS_VM_READ, PROCESS_VM_WRITE, RECT, SMTO_ABORTIFHUNG,
    RDW_ALLCHILDREN, RDW_ERASE, RDW_INVALIDATE, RDW_UPDATENOW,
    LVITEMW, POINT, WNDENUMPROC, WM_SETREDRAW, kernel32, user32,
)


class DesktopUnavailable(RuntimeError):
    """Raised when the desktop ListView cannot be reached."""


@dataclass(frozen=True)
class IconItem:
    index: int
    name: str
    left: int
    top: int
    right: int
    bottom: int

    @property
    def center(self) -> tuple[int, int]:
        return ((self.left + self.right) // 2, (self.top + self.bottom) // 2)

    @property
    def foot(self) -> tuple[int, int]:
        """Bottom-centre of the icon's bounding box - where the bot should stand."""
        return ((self.left + self.right) // 2, self.bottom)


def _find_listview() -> wintypes.HWND:
    progman = user32.FindWindowW("Progman", None)
    if progman:
        defview = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
        if defview:
            listview = user32.FindWindowExW(defview, None, "SysListView32", None)
            if listview:
                return listview

    # Wallpaper engines / some Win11 builds move DefView under WorkerW.
    found: list[wintypes.HWND] = []

    @WNDENUMPROC
    def cb(hwnd, _lparam):
        defview = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if defview:
            found.append(defview)
            return False
        return True

    user32.EnumWindows(cb, 0)
    if found:
        listview = user32.FindWindowExW(found[0], None, "SysListView32", None)
        if listview:
            return listview
    return None


class DesktopIcons:
    """A live reader for desktop icon geometry. Call close() when done."""

    REMOTE_SIZE = 0x600  # LVITEMW(88) + text buffer(260 wchar = 520) + slack
    TEXT_CHARS = 260

    def __init__(self):
        self.hwnd = _find_listview()
        if not self.hwnd:
            raise DesktopUnavailable("找不到桌面 SysListView32（可能被壁纸软件接管或 Explorer 未运行）")

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(self.hwnd, ctypes.byref(pid))
        self.pid = pid.value
        self.hproc = kernel32.OpenProcess(
            PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE, False, self.pid
        )
        if not self.hproc:
            raise DesktopUnavailable(f"无法打开 Explorer 进程 {self.pid}（权限/杀软拦截）")

        self.remote = kernel32.VirtualAllocEx(
            self.hproc, None, self.REMOTE_SIZE, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE
        )
        if not self.remote:
            kernel32.CloseHandle(self.hproc)
            raise DesktopUnavailable("无法在 Explorer 进程中分配读取缓冲区")

        self._text_addr = self.remote + ctypes.sizeof(LVITEMW)
        self._local_text = ctypes.create_unicode_buffer(self.TEXT_CHARS)
        self._closed = False
        self._grid_origin: tuple[int, int] | None = None
        self._view_shift_cache: tuple[int, int] | None = None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.remote:
            kernel32.VirtualFreeEx(self.hproc, self.remote, 0, 0x8000)  # MEM_RELEASE
        kernel32.CloseHandle(self.hproc)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def _send(self, msg: int, wparam, lparam) -> None:
        result = ctypes.c_ssize_t(0)
        user32.SendMessageTimeoutW(
            self.hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG, 800, ctypes.byref(result)
        )

    @property
    def count(self) -> int:
        if not user32.IsWindow(self.hwnd):
            raise DesktopUnavailable("Explorer 窗口已重建，需要重新连接")
        out = ctypes.c_ssize_t(0)
        ok = user32.SendMessageTimeoutW(
            self.hwnd, LVM_GETITEMCOUNT, 0, 0, SMTO_ABORTIFHUNG, 800, ctypes.byref(out)
        )
        if not ok:
            raise DesktopUnavailable("LVM_GETITEMCOUNT 超时（Explorer 无响应）")
        return int(out.value)

    def name(self, index: int) -> str:
        item = LVITEMW()
        item.mask = LVIF_TEXT
        item.iItem = index
        item.iSubItem = 0
        item.pszText = self._text_addr
        item.cchTextMax = self.TEXT_CHARS

        if not kernel32.WriteProcessMemory(
            self.hproc, self.remote, ctypes.byref(item), ctypes.sizeof(item), None
        ):
            raise DesktopUnavailable("写入远程 LVITEM 失败")
        self._send(LVM_GETITEMTEXTW, index, self.remote)
        if not kernel32.ReadProcessMemory(
            self.hproc, self._text_addr, self._local_text, self.TEXT_CHARS * 2, None
        ):
            raise DesktopUnavailable("读取远程文本失败")
        return self._local_text.value

    def _to_screen(self, pt: POINT) -> tuple[int, int]:
        user32.ClientToScreen(self.hwnd, ctypes.byref(pt))
        return pt.x, pt.y

    def rect(self, index: int, lvir: int = LVIR_BOUNDS) -> tuple[int, int, int, int]:
        """Icon rectangle in *screen* coordinates.

        lvir=LVIR_BOUNDS 是整个格子（图标 + 文字标签，标签换行会变高）；
        lvir=LVIR_ICON 只含图标图形，大小恒定 —— 月球主题的坑必须用它，
        否则文件名一换行，坑就跟着变大变小。
        """
        rc = RECT()
        rc.left = lvir  # input flag, overwritten by LVM_GETITEMRECT
        if not kernel32.WriteProcessMemory(
            self.hproc, self.remote, ctypes.byref(rc), ctypes.sizeof(rc), None
        ):
            raise DesktopUnavailable("写入远程 RECT 失败")
        self._send(LVM_GETITEMRECT, index, self.remote)
        if not kernel32.ReadProcessMemory(
            self.hproc, self.remote, ctypes.byref(rc), ctypes.sizeof(rc), None
        ):
            raise DesktopUnavailable("读取远程 RECT 失败")

        lt = self._to_screen(POINT(rc.left, rc.top))
        rb = self._to_screen(POINT(rc.right, rc.bottom))
        return lt[0], lt[1], rb[0], rb[1]

    def spacing(self) -> tuple[int, int]:
        """Grid pitch (cx, cy) from LVM_GETITEMSPACING - useful for L2 fallback."""
        out = ctypes.c_ssize_t(0)
        user32.SendMessageTimeoutW(
            self.hwnd, LVM_GETITEMSPACING, 0, 0, SMTO_ABORTIFHUNG, 800, ctypes.byref(out)
        )
        raw = int(out.value)
        return raw & 0xFFFF, (raw >> 16) & 0xFFFF

    def index_by_name(self, name: str) -> int | None:
        for i in range(self.count):
            if self.name(i) == name:
                return i
        return None

    def grid_origin(self) -> tuple[int, int]:
        """Screen-space phase of the desktop icon grid, derived from live icons.

        The ListView spans the whole virtual desktop, so client (0,0) may sit on
        a secondary monitor at a negative X. Icons the user dropped freely can
        sit off-grid, so take the *most common* residue rather than the minimum
        - one stray icon must not redefine the whole grid.
        """
        if self._grid_origin is None:
            px, py = self.spacing()
            items = self.items()
            if items and px > 0 and py > 0:
                ox = Counter(i.left % px for i in items).most_common(1)[0][0]
                oy = Counter(i.top % py for i in items).most_common(1)[0][0]
                self._grid_origin = (ox, oy)
            else:
                self._grid_origin = (0, 0)
        return self._grid_origin

    def centre_cell(self, slot: int, cols: int = 3, rows: int = 3) -> tuple[int, int]:
        """Screen point of grid cell `slot` in a cols x rows block centred on the
        primary screen. Always grid-aligned, so Explorer will not shove the icon
        into a neighbouring cell."""
        px, py = self.spacing()
        px, py = max(76, px), max(100, py)
        ox, oy = self.grid_origin()
        cx = user32.GetSystemMetrics(0) // 2
        cy = user32.GetSystemMetrics(1) // 2
        col, row = slot % cols, slot // cols
        x = cx + (col - (cols - 1) / 2) * px - px / 2
        y = cy + (row - (rows - 1) / 2) * py - py / 2
        return (int(ox + round((x - ox) / px) * px),
                int(oy + round((y - oy) / py) * py))

    def pitch(self) -> tuple[int, int]:
        """Grid cell size, with the Windows defaults as a floor."""
        px, py = self.spacing()
        return max(76, px), max(100, py)

    def set_position(self, index: int, screen_x: int, screen_y: int) -> bool:
        """Move a desktop icon to a screen point (real Explorer icon movement).

        LVM_SETITEMPOSITION takes packed *view* coordinates in lParam, which are
        shifted from screen pixels by the ListView's client origin and scroll
        offset - see view_shift().
        """
        ox, oy = self.view_shift()
        vx, vy = int(screen_x) + ox, int(screen_y) + oy
        packed = ((vy & 0xFFFF) << 16) | (vx & 0xFFFF)
        ok = user32.SendMessageTimeoutW(
            self.hwnd, LVM_SETITEMPOSITION, index, packed,
            SMTO_ABORTIFHUNG, 800, ctypes.byref(ctypes.c_ssize_t(0)),
        )
        return bool(ok)

    def item_position(self, index: int) -> tuple[int, int]:
        """图标在 ListView 里的视图坐标（LVM_GETITEMPOSITION）。"""
        pt = POINT(0, 0)
        if not kernel32.WriteProcessMemory(
            self.hproc, self.remote, ctypes.byref(pt), ctypes.sizeof(pt), None
        ):
            raise DesktopUnavailable("写入远程 POINT 失败")
        self._send(LVM_GETITEMPOSITION, index, self.remote)
        if not kernel32.ReadProcessMemory(
            self.hproc, self.remote, ctypes.byref(pt), ctypes.sizeof(pt), None
        ):
            raise DesktopUnavailable("读取远程 POINT 失败")
        return pt.x, pt.y

    def view_shift(self) -> tuple[int, int]:
        """视图坐标 - 屏幕坐标。

        LVM_SETITEMPOSITION 收的是视图坐标，而桌面 ListView 的客户区原点并不
        落在屏幕原点（实测差 (+1934, -3)，含滚动偏移）。只把屏幕坐标丢给
        ScreenToClient 会让每个图标偏几个像素，再被吸附一次就串到邻格。
        """
        if self._view_shift_cache is None:
            try:
                vx, vy = self.item_position(0)
                left, top, _right, _bottom = self.rect(0)
                self._view_shift_cache = (vx - left, vy - top)
            except DesktopUnavailable:
                self._view_shift_cache = (0, 0)
        return self._view_shift_cache

    def freeze_paint(self) -> None:
        """Stop Explorer from repainting while a batch of positions is applied.

        Every LVM_SETITEMPOSITION on its own makes the ListView repaint the
        whole icon area. A few dozen in a row is what "the desktop keeps
        flickering and reshuffling" looks like. Hold the paint off, move
        everything, then release once.
        """
        self._send(WM_SETREDRAW, 0, 0)

    def thaw_paint(self) -> None:
        """Re-enable painting and force exactly one repaint of the icon area."""
        self._send(WM_SETREDRAW, 1, 0)
        user32.RedrawWindow(
            self.hwnd, None, None,
            RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_UPDATENOW,
        )


    def items(self, icon_only: bool = False) -> list[IconItem]:
        """icon_only=True 返回 LVIR_ICON（只含图形，不含文字标签）。"""
        result = []
        lvir = LVIR_ICON if icon_only else LVIR_BOUNDS
        for i in range(self.count):
            try:
                name = self.name(i)
                left, top, right, bottom = self.rect(i, lvir)
            except DesktopUnavailable:
                break
            result.append(IconItem(i, name, left, top, right, bottom))
        return result
