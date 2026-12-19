"""桌面壁纸宿主的**探测**与**选路**：先看清这台机器长什么样，再决定挂哪一层。

## 为什么要有这个模块

2026-12-13 现场（Win10 22H2 19045，Classic 桌面）：

* 顶层有 14 个 `WorkerW`，其中 3 个属于第三方程序（360 系 / 桌面工具）；
* `find_desktop_layers()` 报 `wallpaper=0`，于是
  `find_classic_wallpaper_host()` 随手在顶层挑了一个没有 DefView 的 `WorkerW`
  当宿主——但它其实**不是** Explorer 的壁纸层；
* 43 秒后 Explorer 把那个 `WorkerW` 销毁重建，画布窗口的父窗口变成一个
  **僵尸句柄**（`IsWindow(parent) == False`）；
* `repair()` 只会 `SetParent(新宿主)`，而这个调用每次都失败、失败又**不打日志**
  （`wallpaper_layer.py` 里 `if not SetParent(...): return False`），
  于是主循环每 2 秒重试一次，壁纸永远不出现，日志里刷了几百行同样的话。

## 这个模块解决什么

1. **认结构 + 认归属**：只有「里面没有 DefView」且「属于 explorer.exe」的
   `WorkerW` 才配当壁纸宿主。第三方壁纸软件的 `WorkerW` 一律降权。
2. **排好序的选路表**：`plan_strategies()` 按「最稳 → 最保底」给出方案，
   最后一级是挂进 DefView 内部（会被裁剪）；**不做顶层挖洞兜底**
   （2026-12-17 用户明确否掉：洞周围会露出原系统壁纸）。
3. **可追溯**：`record_report()` 把每次探测写进 `logs/desktop-YYYYMMDD.jsonl`，
   以后遇到同类问题直接看这份记录就知道当时桌面是什么结构、选中了哪条路。

这个模块只读窗口树，不创建、不移动任何窗口。
"""
from __future__ import annotations

import ctypes
import json
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

from .win32defs import (HWND_BOTTOM, HWND_TOP, MONITORENUMPROC, MONITORINFO,
                        WNDENUMPROC, user32)
from .window_host import (
    DEFVIEW_CLASS, LISTVIEW_CLASS, SMTO_NORMAL, WM_SPAWN_WORKER, WORKERW_CLASS,
    DesktopHostUnavailable, class_name, find_child, find_desktop_layers,
    process_image_name,
)

EXPLORER = "explorer.exe"
"""唯一认可的壁纸层宿主进程。第三方壁纸软件也建 WorkerW，但它们的层会被
各自的程序随时重建/销毁，挂上去就是上面那个 2026-12-13 的坑。"""

# 选路等级：数值越小越优先。写进日志便于对照。
STRATEGY_RANK = {
    "classic-workerw-behind-icons": 5,
    "raised-under-defview": 10,
    "classic-workerw-child": 20,
    "classic-workerw-toplevel": 30,
    "spawn-workerw": 40,
    "defview-inner": 50,
}


# ---------------------------------------------------------------- 枚举工具

def _pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def top_level_windows() -> list[int]:
    """所有顶层窗口，0 号最上（最靠近用户）。"""
    out: list[int] = []

    @WNDENUMPROC
    def _cb(hwnd, _lparam):
        out.append(hwnd)
        return True

    user32.EnumWindows(_cb, 0)
    return out


def insert_above_desktop(progman: int) -> int:
    """返回一个 `hWndInsertAfter`，让窗口紧贴在桌面（Progman）之上。

    `SetWindowPos` 把窗口放在 `hWndInsertAfter` **之后**（更靠后 = 更靠下），
    所以想要「贴合桌面、又盖住别的壁纸」，得取 Progman 前面那个顶层窗口。
    """
    tops = top_level_windows()
    try:
        i = tops.index(progman)
    except ValueError:
        return HWND_TOP
    return tops[i - 1] if i > 0 else HWND_TOP


# ---------------------------------------------------------------- 数据结构

def _judge_worker(top_level: bool, has_defview: bool, owner: str) -> tuple[bool, str]:
    """一个 WorkerW 配不配当壁纸宿主。"""
    if has_defview:
        return False, "里面装着 DefView（图标层），不是壁纸宿主"
    if owner.lower() != EXPLORER:
        return False, f"属于 {owner or '?'}，不是 Explorer 的壁纸层"
    if top_level:
        return True, "顶层 WorkerW（Explorer 所有，无 DefView）"
    return True, "Progman 下的 WorkerW（Explorer 所有，无 DefView）"


@dataclass(frozen=True)
class WorkerWInfo:
    hwnd: int
    top_level: bool
    has_defview: bool
    owner_pid: int
    owner: str
    z: int
    """在顶层 z 序里的位置，0 最上；不是顶层时 -1。"""
    eligible: bool
    reason: str

    def to_dict(self) -> dict:
        return {
            "hwnd": f"0x{self.hwnd:X}",
            "top_level": self.top_level,
            "has_defview": self.has_defview,
            "owner_pid": self.owner_pid,
            "owner": self.owner,
            "z": self.z,
            "eligible": self.eligible,
            "reason": self.reason,
        }


@dataclass
class DesktopReport:
    """一次桌面结构快照。句柄只在 Explorer 重启前有效，别缓存跨会话。"""

    progman: int = 0
    progman_pid: int = 0
    progman_owner: str = ""
    defview: int = 0
    listview: int = 0
    raised: bool = False
    workers: tuple[WorkerWInfo, ...] = ()
    notes: tuple[str, ...] = ()
    error: str = ""
    icon_host: int = 0
    """装着 DefView 的顶层 WorkerW（发过 0x052C 才有）。"""
    wallpaper_worker: int = 0
    """图标宿主后面那个 WorkerW —— 真正的壁纸层，画布要挂进它。"""

    @property
    def usable(self) -> bool:
        return bool(self.progman and self.defview and user32.IsWindow(self.defview))

    @property
    def eligible_workers(self) -> list[WorkerWInfo]:
        return [w for w in self.workers if w.eligible]

    @property
    def foreign_owners(self) -> list[tuple[int, str]]:
        seen: dict[tuple[int, str], None] = {}
        for w in self.workers:
            if w.owner.lower() != EXPLORER:
                seen[(w.owner_pid, w.owner)] = None
        return list(seen)

    def describe(self) -> str:
        head = (
            f"progman=0x{self.progman:X}({self.progman_owner or '?'},pid={self.progman_pid}) "
            f"defview=0x{self.defview:X} listview=0x{self.listview:X} "
            f"mode={'raised' if self.raised else 'classic'} "
            f"workers={len(self.workers)} 可用={len(self.eligible_workers)}"
        )
        if self.error:
            return head + f" error={self.error}"
        parts = [head]
        for w in self.workers:
            flag = "OK " if w.eligible else "-- "
            parts.append(f"  {flag}0x{w.hwnd:X} z={w.z} owner={w.owner} — {w.reason}")
        for pid, name in self.foreign_owners:
            parts.append(f"  !! 第三方壁纸层：{name}(pid={pid})")
        return "\n".join(parts)

    def to_dict(self) -> dict:
        return {
            "progman": f"0x{self.progman:X}",
            "progman_pid": self.progman_pid,
            "progman_owner": self.progman_owner,
            "defview": f"0x{self.defview:X}",
            "listview": f"0x{self.listview:X}",
            "mode": "raised" if self.raised else "classic",
            "workers": [w.to_dict() for w in self.workers],
            "foreign": [{"pid": p, "owner": n} for p, n in self.foreign_owners],
            "notes": list(self.notes),
            "error": self.error,
        }


@dataclass(frozen=True)
class HostPlan:
    """一条挂载方案。`parent` 是 `CreateWindowEx` 的父窗口（spawn-workerw 为 0）。"""

    kind: str
    parent: int
    insert_after: int
    layered: bool
    note: str

    @property
    def rank(self) -> int:
        return STRATEGY_RANK.get(self.kind, 60)

    def key(self) -> tuple[str, int]:
        return (self.kind, self.parent)

    def describe(self) -> str:
        return (f"{self.kind}(rank={self.rank}) parent=0x{self.parent:X} "
                f"after=0x{self.insert_after:X} layered={int(self.layered)} — {self.note}")


# ---------------------------------------------------------------- 探测

def _scan_workers(tops: list[int] | None = None) -> list[WorkerWInfo]:
    if tops is None:
        tops = top_level_windows()
    out: list[WorkerWInfo] = []
    for z, hwnd in enumerate(tops):
        if class_name(hwnd) != WORKERW_CLASS:
            continue
        parent = int(user32.GetParent(hwnd) or 0)
        top_level = parent == 0
        has_def = bool(find_child(hwnd, DEFVIEW_CLASS))
        pid = _pid_of(hwnd)
        owner = process_image_name(pid)
        eligible, reason = _judge_worker(top_level, has_def, owner)
        out.append(WorkerWInfo(
            hwnd=hwnd, top_level=top_level, has_defview=has_def,
            owner_pid=pid, owner=owner, z=z if top_level else -1,
            eligible=eligible, reason=reason,
        ))
    return out


def probe_desktop() -> DesktopReport:
    """探测当前桌面结构。**只读**，任何时候调用都安全。"""
    rep = DesktopReport()
    try:
        layers = find_desktop_layers()
    except DesktopHostUnavailable as exc:
        rep.error = str(exc)
        rep.notes = (f"桌面宿主不可用：{exc}",)
        rep.workers = tuple(_scan_workers())
        return rep

    rep.progman = layers.progman
    rep.defview = layers.defview
    rep.listview = layers.listview
    rep.raised = layers.raised
    rep.progman_pid = _pid_of(layers.progman)
    rep.progman_owner = process_image_name(rep.progman_pid)

    tops = top_level_windows()
    rep.workers = tuple(_scan_workers(tops))
    rep.icon_host, rep.wallpaper_worker = find_workerw_pair()

    notes: list[str] = []
    if rep.wallpaper_worker:
        notes.append(
            f"桌面已是动态壁纸结构：图标宿主=0x{rep.icon_host:X} "
            f"壁纸层=0x{rep.wallpaper_worker:X}（画布应挂进壁纸层）")
    notes.append("Raised 桌面：图标层直挂 Progman，画布要分层并插在 DefView 正下方"
                 if rep.raised else
                 "Classic 桌面：需要独立的壁纸 WorkerW，图标在另一棵子树里")
    if not rep.eligible_workers:
        notes.append("没有可用的 Explorer 壁纸 WorkerW —— 会尝试 0x052C 让 Explorer 建一个")
    if len(rep.workers) > 4:
        notes.append(f"本机顶层有 {len(rep.workers)} 个 WorkerW（正常一般 1~2 个），"
                     "多半有第三方壁纸/桌面工具在插手")
    for pid, name in rep.foreign_owners:
        notes.append(f"第三方 WorkerW：{name}(pid={pid}) —— 挂它上面迟早被它拆掉")
    rep.notes = tuple(notes)
    return rep


def request_workerw(progman: int, timeout: float = 1.2) -> int:
    """给 Progman 发 0x052C，让 Explorer 长出承载壁纸的 WorkerW。

    返回新宿主句柄；没长出来返回 0。只在真的没有可用宿主时才调。
    """
    if not progman:
        return 0
    for wparam, lparam in ((0, 0), (0x0D, 1)):
        res = ctypes.c_ssize_t(0)
        user32.SendMessageTimeoutW(
            progman, WM_SPAWN_WORKER, wparam, lparam, SMTO_NORMAL, 2000,
            ctypes.byref(res),
        )
        deadline = time.monotonic() + timeout / 2
        while time.monotonic() < deadline:
            for w in _scan_workers():
                if w.eligible:
                    return w.hwnd
            time.sleep(0.05)
    return 0


def find_workerw_pair() -> tuple[int, int]:
    """返回 `(图标宿主 WorkerW, 壁纸 WorkerW)`。

    动态壁纸（Lively / Wallpaper Engine）的标准结构：发过 `0x052C` 之后
    Explorer 会把 `SHELLDLL_DefView` 搬进一个顶层 `WorkerW`，而**紧跟在它
    后面**的那个 `WorkerW` 才是承载壁纸的层。把画布挂进后者，图标天然压在
    我们上面 —— 不需要任何透明/挖洞技巧。

    没找到返回 `(0, 0)`。
    """
    for hwnd in top_level_windows():
        if class_name(hwnd) != WORKERW_CLASS:
            continue
        if not find_child(hwnd, DEFVIEW_CLASS):
            continue
        wallpaper = int(user32.FindWindowExW(None, hwnd, WORKERW_CLASS, None) or 0)
        return hwnd, wallpaper
    return 0, 0


def ensure_wallpaper_worker(raised: bool = False, logger=None,
                            timeout: float = 2.0) -> tuple[int, int]:
    """保证桌面处于「图标宿主 WorkerW + 壁纸 WorkerW」的结构，必要时发 0x052C。

    这是本模块最重要的一次环境改造：没做这一步时，图标层直接挂在 Progman 下，
    壁纸也由 Progman/DefView 自己画成不透明的，任何子窗口都会被盖死
    （2026-12-13 在这台 Win10 上实测：WorkerW / DefView / Progman 子窗口
    全部「挂载成功、屏幕零像素」）。

    返回 `(图标宿主, 壁纸 WorkerW)`；造不出来返回 `(0, 0)`。
    """
    def say(msg: str) -> None:
        if logger:
            logger("host", msg)

    icon_host, wallpaper = find_workerw_pair()
    if wallpaper:
        return icon_host, wallpaper
    if raised:
        return 0, 0

    progman = int(user32.FindWindowW("Progman", None) or 0)
    if not progman:
        return 0, 0

    # (0xD,1) 是 Win10 上动态壁纸工具用的参数组；(0,0) 是 24H2 实测有效的那组。
    for wparam, lparam in ((0x0D, 1), (0, 0)):
        res = ctypes.c_ssize_t(0)
        ok = user32.SendMessageTimeoutW(
            progman, WM_SPAWN_WORKER, wparam, lparam, SMTO_NORMAL, 2000,
            ctypes.byref(res),
        )
        say(f"0x052C(wparam=0x{wparam:X},lparam=0x{lparam:X}) → 返回={ok}")
        deadline = time.monotonic() + timeout / 2
        while time.monotonic() < deadline:
            icon_host, wallpaper = find_workerw_pair()
            if wallpaper:
                say(f"桌面已重排：图标宿主=0x{icon_host:X} 壁纸层=0x{wallpaper:X}")
                return icon_host, wallpaper
            time.sleep(0.05)
    say("0x052C 之后仍没有「图标宿主 + 壁纸 WorkerW」结构")
    return 0, 0


# ---------------------------------------------------------------- 选路

def plan_strategies(report: DesktopReport) -> list[HostPlan]:
    """把桌面结构翻译成一张**排好序**的挂载方案表。

    顺序就是「最稳 → 最保底」：前面的方案画质/层级最正确，调用方按顺序试，
    第一个成功的就用它。不做顶层挖洞兜底（用户 2026-12-17 已否）。
    """
    plans: list[HostPlan] = []

    # 首选：动态壁纸标准结构 —— 挂进「图标宿主后面那个 WorkerW」。
    # 这一条不透明、不挖洞，图标天然压在上面，是唯一「完全正确」的挂法。
    if report.wallpaper_worker:
        plans.append(HostPlan(
            "classic-workerw-behind-icons", report.wallpaper_worker, HWND_TOP, False,
            "图标宿主 WorkerW 后面的壁纸层（动态壁纸标准做法，图标压在我们上面）",
        ))

    if report.usable:
        if report.raised:
            plans.append(HostPlan(
                "raised-under-defview", report.progman, report.defview, True,
                "Raised 桌面：挂 Progman，插到 DefView 正下方（系统壁纸层之上）",
            ))

        # Classic 桌面才需要挑独立壁纸 WorkerW（Raised 的壁纸层是 Progman
        # 下的子 WorkerW，顶层 WorkerW 与桌面无关，别拿来试）。
        if not report.raised:
            # Progman 下的 WorkerW 比顶层更贴近图标层，优先；同级按 z 序。
            workers = sorted(report.eligible_workers, key=lambda w: (w.top_level, w.z))
            for w in workers:
                kind = ("classic-workerw-toplevel" if w.top_level
                        else "classic-workerw-child")
                plans.append(HostPlan(
                    kind, w.hwnd, HWND_TOP, False,
                    f"Classic 壁纸 WorkerW 0x{w.hwnd:X}（{w.reason}）",
                ))

            if not report.eligible_workers:
                plans.append(HostPlan(
                    "spawn-workerw", 0, 0, False,
                    "给 Progman 发 0x052C 让 Explorer 建出壁纸 WorkerW",
                ))

        if report.defview:
            plans.append(HostPlan(
                "defview-inner", report.defview,
                report.listview or HWND_BOTTOM, False,
                "兜底：挂进 DefView 内部，插到图标下方（会被 DefView 裁剪）",
            ))

    return plans


# ---------------------------------------------------------------- 记录

def log_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "logs"


def record_event(event: str, **payload) -> Path | None:
    """往 `logs/desktop-YYYYMMDD.jsonl` 追加一条结构化记录。"""
    try:
        d = log_dir()
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"desktop-{time.strftime('%Y%m%d')}.jsonl"
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event}
        rec.update(payload)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return path
    except OSError:
        return None


def record_report(report: DesktopReport, **payload) -> Path | None:
    """把一次探测结果落盘。以后遇到同类问题，直接 grep 这份日志。"""
    return record_event("probe", report=report.to_dict(), **payload)


def record_plan(kind: str, ok: bool, reason: str = "", **payload) -> Path | None:
    return record_event("attach", kind=kind, ok=ok, reason=reason, **payload)


# ---------------------------------------------------------------- 记住成功的路

def preference_path() -> Path:
    return Path(__file__).resolve().parents[2] / "state" / "host_strategy.json"


def load_preference() -> str:
    """上次在这台机器上真正上屏的挂载方式。没有/坏了返回空串。"""
    try:
        data = json.loads(preference_path().read_text(encoding="utf-8"))
        kind = str(data.get("kind", ""))
    except (OSError, ValueError):
        return ""
    return kind if kind in STRATEGY_RANK else ""


def save_preference(kind: str, host_class: str = "") -> None:
    """记下这次成功的路，下次启动先试它 —— 少闪几下、也更快上屏。"""
    try:
        path = preference_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"kind": kind, "host_class": host_class,
                 "ts": time.strftime("%Y-%m-%dT%H:%M:%S")},
                ensure_ascii=False, indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


# ---------------------------------------------------------------- 撤除后恢复桌面

def current_wallpaper_path() -> str:
    """注册表里当前的壁纸文件路径（Windows 聚焦 / 幻灯片下也是真实文件）。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Control Panel\Desktop") as key:
            return str(winreg.QueryValueEx(key, "WallPaper")[0] or "")
    except (OSError, ImportError):
        return ""


def refresh_desktop_wallpaper(logger=None) -> bool:
    """让 Explorer 把桌面壁纸重画一遍。

    为什么必须做：2026-12-13 实测，画布窗口销毁之后，壁纸 WorkerW 的重定向
    表面仍然保留着桌宠的最后一帧，屏幕也照旧显示它 —— `RedrawWindow`、
    `InvalidateRect` + `UpdateWindow`、`SetWindowPos(FRAMECHANGED)` 全都无效，
    **只有重新应用一次当前壁纸才会触发重画**。

    不这么做的话，用户「退出桌宠」之后桌面会一直挂着最后那一帧。
    """
    path = current_wallpaper_path()
    if not path or not Path(path).is_file():
        if logger:
            logger("host", f"撤除后无法重画壁纸（壁纸路径={path or '空'}）")
        return False

    SPI_SETDESKWALLPAPER = 0x0014
    SPIF_UPDATEINIFILE = 0x01
    SPIF_SENDCHANGE = 0x02
    user32.SystemParametersInfoW.argtypes = [
        wintypes.UINT, wintypes.UINT, wintypes.LPCWSTR, wintypes.UINT]
    user32.SystemParametersInfoW.restype = wintypes.BOOL
    ok = bool(user32.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER, 0, path,
        SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
    ))
    if logger:
        logger("host", f"撤除后重设壁纸以恢复桌面：ok={ok} path={path}")
    return ok


# ---------------------------------------------------------------- 环境指纹

def _monitors() -> list[dict]:
    """每块屏的物理矩形 + 工作区 + 各自的 DPI。

    2026-12-13 的 `-1920` 事件说明：只看一块屏会漏掉「壁纸层被算到另一块屏」
    这种错位，所以这里把**每块**屏都记下来，主屏放第一个。
    """
    out: list[dict] = []
    shcore = None
    try:
        shcore = ctypes.windll.shcore
        shcore.GetDpiForMonitor.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                            ctypes.POINTER(wintypes.UINT),
                                            ctypes.POINTER(wintypes.UINT)]
    except Exception:                              # noqa: BLE001
        shcore = None

    @MONITORENUMPROC
    def cb(hmon, _hdc, _rc, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return True
        m, w = info.rcMonitor, info.rcWork
        dpi = 0
        if shcore is not None:
            x, y = wintypes.UINT(0), wintypes.UINT(0)
            try:
                if shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(x),
                                           ctypes.byref(y)) == 0:
                    dpi = int(x.value)
            except Exception:                      # noqa: BLE001
                dpi = 0
        out.append({
            "rect": [m.left, m.top, m.right, m.bottom],
            "work": [w.left, w.top, w.right, w.bottom],
            "primary": bool(info.dwFlags & 1),
            "dpi": dpi,
            "scale": round(dpi / 96.0, 2) if dpi else 0,
        })
        return True

    try:
        user32.EnumDisplayMonitors(None, None, cb, 0)
    except Exception:                              # noqa: BLE001
        return out
    out.sort(key=lambda d: (not d["primary"], d["rect"][0]))
    return out


def _windows() -> dict:
    info: dict = {"platform": "", "build": "", "edition": "", "display": ""}
    try:
        import platform as _pf
        info["platform"] = _pf.platform()
    except Exception:                              # noqa: BLE001
        pass
    try:
        v = sys.getwindowsversion()
        info["build"] = f"{v.major}.{v.minor}.{v.build}"
    except Exception:                              # noqa: BLE001
        pass
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
            for name, field_ in (("ProductName", "edition"),
                                 ("DisplayVersion", "display"),
                                 ("CurrentBuildNumber", "build")):
                try:
                    info[field_] = str(winreg.QueryValueEx(key, name)[0])
                except OSError:
                    pass
    except OSError:
        pass
    return info


def _shell() -> dict:
    out: dict = {"explorer_pid": 0, "taskbar": False, "taskbar_rect": [],
                 "progman_owner": ""}
    try:
        tray = user32.FindWindowW("Shell_TrayWnd", None)
        if tray:
            out["taskbar"] = True
            out["explorer_pid"] = _pid_of(tray)
            r = wintypes.RECT()
            if user32.GetWindowRect(tray, ctypes.byref(r)):
                out["taskbar_rect"] = [r.left, r.top, r.right, r.bottom]
    except Exception:                              # noqa: BLE001
        pass
    return out


def _wallpaper() -> dict:
    """当前壁纸与显示方式：幻灯片/聚焦会让「重设壁纸」的行为不一样。"""
    out: dict = {"path": current_wallpaper_path(), "style": "", "tile": "",
                 "background_type": ""}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Control Panel\Desktop") as key:
            for name, field_ in (("WallpaperStyle", "style"),
                                 ("TileWallpaper", "tile")):
                try:
                    out[field_] = str(winreg.QueryValueEx(key, name)[0])
                except OSError:
                    pass
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Wallpapers") as key:
            try:
                bt = int(winreg.QueryValueEx(key, "BackgroundType")[0])
                out["background_type"] = {0: "image", 1: "solid", 2: "slideshow",
                                          3: "spotlight"}.get(bt, str(bt))
            except OSError:
                pass
    except OSError:
        pass
    return out


def _app() -> dict:
    try:
        from .. import __version__ as ver
    except Exception:                              # noqa: BLE001
        ver = ""
    return {
        "version": ver,
        "python": getattr(sys, "version", "").split()[0],
        "exe": sys.executable,
        "frozen": bool(getattr(sys, "frozen", False)),
        "cwd": str(Path.cwd()),
        "admin": _is_admin(),
    }


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:                              # noqa: BLE001
        return False


def fingerprint(extra: dict | None = None) -> dict:
    """这台机器的一次「环境身份证」。

    目的：以后有人报「我这儿没有海景」，只要发这一行，就能区分是
    桌面树不同、第三方壁纸软件抢层、多屏偏移，还是 DPI/缩放问题，
    不用来回要截图。任何一项失败都不抛异常。
    """
    data: dict = {"app": _app(), "os": _windows()}
    try:
        data["monitors"] = _monitors()
    except Exception:                              # noqa: BLE001
        data["monitors"] = []
    try:
        rep = probe_desktop()
        data["desktop"] = {
            "mode": "raised" if rep.raised else "classic",
            "progman": f"0x{rep.progman:X}",
            "defview": f"0x{rep.defview:X}",
            "workers": len(rep.workers),
            "eligible": len(rep.eligible_workers),
            "foreign": [f"{name}(pid={pid})" for pid, name in rep.foreign_owners],
            "list": [w.to_dict() for w in rep.workers[:12]],
            "pref": load_preference(),
        }
    except Exception as exc:                       # noqa: BLE001
        data["desktop"] = {"error": repr(exc)}
    try:
        data["shell"] = _shell()
    except Exception:                              # noqa: BLE001
        data["shell"] = {}
    try:
        data["wallpaper"] = _wallpaper()
    except Exception:                              # noqa: BLE001
        data["wallpaper"] = {}
    if extra:
        data["scene"] = dict(extra)
    return data


def describe_fingerprint(fp: dict) -> str:
    """压成一行，塞进场景日志 / 反馈报告。"""
    app = fp.get("app") or {}
    os_ = fp.get("os") or {}
    desks = fp.get("desktop") or {}
    shell = fp.get("shell") or {}
    wall = fp.get("wallpaper") or {}
    mons = fp.get("monitors") or []
    mon_s = " ".join(
        f"[{','.join(str(v) for v in m['rect'])}]{'*' if m.get('primary') else ''}"
        f"@{m.get('scale') or '?'}x" for m in mons) or "?"
    foreign = ",".join(desks.get("foreign") or []) or "-"
    name = Path(wall.get("path", "")).name or "-"
    return (
        f"{os_.get('edition') or 'Windows'} {os_.get('display', '')} "
        f"build={os_.get('build', '?')} | v{app.get('version') or '?'} "
        f"py{app.get('python', '?')} admin={int(bool(app.get('admin')))} | "
        f"屏 {len(mons)} {mon_s} | mode={desks.get('mode', '?')} "
        f"workers={desks.get('workers', '?')}/{desks.get('eligible', '?')} "
        f"foreign={foreign} pref={desks.get('pref') or '-'} | "
        f"壁纸={name}({wall.get('background_type') or '?'}) "
        f"taskbar={int(bool(shell.get('taskbar')))}"
    )


def record_fingerprint(extra: dict | None = None) -> dict:
    """落盘：`state/env.json`（覆盖）+ `logs/desktop-*.jsonl` 追加一条。"""
    fp = fingerprint(extra)
    try:
        path = Path(__file__).resolve().parents[2] / "state" / "env.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(fp, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    except OSError:
        pass
    record_event("fingerprint", env=fp)
    return fp


__all__ = [
    "DesktopReport", "HostPlan", "WorkerWInfo", "current_wallpaper_path",
    "describe_fingerprint", "ensure_wallpaper_worker", "fingerprint",
    "find_workerw_pair", "insert_above_desktop",
    "load_preference", "plan_strategies", "preference_path", "probe_desktop",
    "record_event", "record_fingerprint", "record_plan", "record_report",
    "refresh_desktop_wallpaper", "request_workerw", "save_preference",
    "top_level_windows",
]
