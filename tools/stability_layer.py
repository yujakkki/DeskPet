# -*- coding: utf-8 -*-
"""阶段 A 长稳测试：壁纸层挂上去之后，盯 30 分钟。

盯四件事（对应方案 §2.2 第 4 条）：
  1. **不静默退出** —— 每轮都写 `logs/stability-*.jsonl`，最后一行必须是 summary
  2. **不黑屏**     —— 屏幕采样点必须命中画布配色；全黑连续 3 轮才报警
  3. **层级不掉**   —— 每轮 `verify()`，掉了立刻 `repair()` 并记录修复耗时
  4. **资源不涨**   —— GDI / USER 对象数、Private Bytes、Working Set 逐轮采样

    .venv\\Scripts\\python.exe tools\\stability_layer.py --minutes 30
    .venv\\Scripts\\python.exe tools\\stability_layer.py --minutes 2 --interval 5

判读：跑完看 `verdict` 字段。`PASS` 才算过，`WARN` 要看 note。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from petbot.applog import log  # noqa: E402
from petbot.desktop.wallpaper_layer import WallpaperLayer  # noqa: E402
from petbot.desktop.win32defs import (  # noqa: E402
    MONITORENUMPROC, MONITORINFO, POINT, set_dpi_awareness, user32,
)
from petbot.desktop.window_host import explain_host  # noqa: E402

OUT_DIR = ROOT / "logs"

_gdi = ctypes.WinDLL("gdi32", use_last_error=True)
_gdi.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_gdi.GetPixel.restype = wintypes.DWORD
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.GetGuiResources.argtypes = [wintypes.HANDLE, wintypes.DWORD]
user32.GetGuiResources.restype = wintypes.DWORD


class _PMC(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.GetCurrentProcess.restype = wintypes.HANDLE
# GetProcessMemoryInfo 只在 psapi.dll 里有（kernel32 里没有这个名字）
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
_psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

# 测试图配色（和 classify 里的容差必须对得上）
BG = (24, 32, 46)
GRID = (44, 58, 78)
MARK = (255, 206, 84)
PALETTE = (BG, GRID, MARK)


def primary_rect() -> tuple[int, int, int, int]:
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
    return next((r for r in out if r[0] <= 0 < r[2] and r[1] <= 0 < r[3]),
                out[0] if out else (0, 0, 1920, 1080))


def test_pattern(size: tuple[int, int], stamp: str = "") -> Image.Image:
    w, h = size
    im = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(im)
    for x in range(0, w, 120):
        d.line([(x, 0), (x, h)], fill=GRID)
    for y in range(0, h, 120):
        d.line([(0, y), (w, y)], fill=GRID)
    for cx, cy, dx, dy in ((0, 0, 1, 1), (w - 1, 0, -1, 1),
                           (0, h - 1, 1, -1), (w - 1, h - 1, -1, -1)):
        d.line([(cx, cy), (cx + dx * 160, cy)], fill=MARK, width=5)
        d.line([(cx, cy), (cx, cy + dy * 160)], fill=MARK, width=5)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 30)
        small = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 17)
    except OSError:
        font = small = ImageFont.load_default()
    text = "SeaPet · 壁纸层长稳测试"
    bb = d.textbbox((0, 0), text, font=font)
    d.text(((w - bb[2] + bb[0]) / 2, h / 2 - 46), text, font=font, fill=(236, 240, 246))
    if stamp:
        bb2 = d.textbbox((0, 0), stamp, font=small)
        d.text(((w - bb2[2] + bb2[0]) / 2, h / 2 + 8), stamp, font=small,
               fill=(150, 168, 190))
    return im


# ---------- 采样 ----------

def _close(rgb, ref, tol: int = 8) -> bool:
    return all(abs(a - b) <= tol for a, b in zip(rgb, ref))


def canvas_coverage(rect: tuple[int, int, int, int]) -> dict:
    """离屏判读「画布到底在不在」。

    手段是 `PrintWindow(Progman, PW_RENDERFULLCONTENT)`——实测能渲染到分层子窗口，
    且不受用户窗口遮挡影响（`preview/pw-after.png` 里能看到四角标记）。
    画布配色命中率高 = 在屏；画布消失时壁纸是莫奈浅色，命中率立刻掉到接近 0。
    """
    from tools.desktop_shot import capture

    progman = user32.FindWindowW("Progman", None)
    if not progman:
        return {"err": 1, "cover": 0.0, "black": 0.0}
    img = capture(progman)                      # 整块虚拟桌面 3840×1080

    # Progman 的窗口矩形原点在 -1920，把它换成截图内的局部坐标
    from petbot.desktop.window_host import window_rect
    pl, pt, _, _ = window_rect(progman)
    box = (rect[0] - pl, rect[1] - pt, rect[2] - pl, rect[3] - pt)
    img = img.crop(box).resize(
        ((box[2] - box[0]) // 8, (box[3] - box[1]) // 8), Image.NEAREST)

    px = img.load()
    w, h = img.size
    hit = black = total = 0
    for y in range(h):
        for x in range(w):
            c = px[x, y]
            total += 1
            if c[0] + c[1] + c[2] <= 8:
                black += 1
            elif any(_close(c, ref) for ref in PALETTE):
                hit += 1
    return {"cover": round(hit / max(1, total), 4),
            "black": round(black / max(1, total), 4)}


def screen_truth(rect: tuple[int, int, int, int]) -> dict:
    """可选的真屏采样：只在桌面本身没被遮挡时有意义，遮挡点如实记 covered。"""
    pts = []
    left, top, right, bottom = rect
    w, h = right - left, bottom - top
    for fx in (0.10, 0.30, 0.50, 0.70, 0.90):
        for fy in (0.15, 0.50, 0.82):
            pts.append((left + int(w * fx), top + int(h * fy)))

    user32.WindowFromPoint.argtypes = [POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    hdc = user32.GetDC(None)
    hit = covered = 0
    try:
        for x, y in pts:
            # 该点上最顶层的窗口是不是桌面自己？不是就别怪我们
            class_buf = ctypes.create_unicode_buffer(64)
            hwnd = user32.WindowFromPoint(POINT(x, y))
            user32.GetClassNameW(hwnd, class_buf, 64)
            if class_buf.value not in ("SysListView32", "SHELLDLL_DefView", "Progman"):
                covered += 1
                continue
            c = _gdi.GetPixel(hdc, x, y)
            if c != 0xFFFFFFFF and any(
                    _close((c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF), ref)
                    for ref in PALETTE):
                hit += 1
    finally:
        user32.ReleaseDC(None, hdc)
    return {"truth_hit": hit, "truth_covered": covered, "truth_total": len(pts)}


def resources() -> dict:
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(_PMC)
    res = {"gdi": 0, "user": 0, "private_kb": 0, "ws_kb": 0}
    proc = _k32.GetCurrentProcess()
    if _psapi.GetProcessMemoryInfo(proc, ctypes.byref(pmc), pmc.cb):
        res["private_kb"] = pmc.PrivateUsage // 1024
        res["ws_kb"] = pmc.WorkingSetSize // 1024
    res["gdi"] = user32.GetGuiResources(proc, 0)     # GR_GDIOBJECTS
    res["user"] = user32.GetGuiResources(proc, 1)    # GR_USEROBJECTS
    return res


# ---------- Explorer 重启自愈 ----------

CREATE_NO_WINDOW = 0x08000000


def _explorer_pids() -> list[int]:
    import subprocess
    try:
        # tasklist 在中文系统上输出 GBK/OEM 编码，用 text=True 会 UnicodeDecodeError，
        # 且异常发生在读取线程里，会把 stdout 变成 None（2026-11-27 踩过）
        raw = subprocess.run(
            ["tasklist", "/fi", "imagename eq explorer.exe", "/fo", "csv", "/nh"],
            capture_output=True, timeout=15, creationflags=CREATE_NO_WINDOW,
        ).stdout or b""
    except (OSError, subprocess.SubprocessError):
        return []
    out = raw.decode("gbk", errors="replace")
    pids = []
    for line in out.splitlines():
        parts = line.strip().strip('"').split('","')
        if len(parts) >= 2 and parts[1].strip().isdigit():
            pids.append(int(parts[1].strip()))
    return pids


def _desktop_ready() -> bool:
    """Progman 回来了、SysListView32 也挂上了，才算桌面重建完。"""
    from petbot.desktop.window_host import (
        DesktopHostUnavailable, class_name, find_desktop_layers,
    )
    try:
        layers = find_desktop_layers()
    except DesktopHostUnavailable:
        return False
    return bool(layers.progman) and class_name(layers.listview) == "SysListView32"


def restart_explorer(logger, patience: float = 60.0) -> dict:
    """杀掉 Explorer 再拉起，然后等桌面重建完。返回整个过程的时间线。"""
    import subprocess

    before = _explorer_pids()
    t0 = time.perf_counter()
    logger("stab", f"重启测试：杀 explorer.exe（pid={before}）")
    subprocess.run(["taskkill", "/f", "/im", "explorer.exe"],
                   capture_output=True, creationflags=CREATE_NO_WINDOW)

    # Win11 一般会自动拉起 shell；8 秒还没回来就手动 start 一个
    t_auto = None
    t_ready = None
    killed_left = False
    while time.perf_counter() - t0 < patience:
        time.sleep(0.4)
        elapsed = time.perf_counter() - t0
        if not killed_left:
            if not _explorer_pids():
                killed_left = True
                logger("stab", f"已杀干净（{elapsed:.1f}s）")
        if t_auto is None and killed_left and _explorer_pids():
            t_auto = elapsed
            logger("stab", f"Explorer 自动回来（{elapsed:.1f}s）")
        if killed_left and not _explorer_pids() and elapsed > 8:
            logger("stab", "系统没自动拉起，手动启动 explorer.exe")
            subprocess.Popen(["explorer.exe"], creationflags=CREATE_NO_WINDOW)
            killed_left = False          # 允许再次进入等待回来分支
        if t_auto is not None and _desktop_ready():
            t_ready = elapsed
            break
    return {"killed": True, "auto_back_s": round(t_auto, 1) if t_auto else None,
            "desktop_ready_s": round(t_ready, 1) if t_ready else None,
            "patience_s": patience}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--interval", type=float, default=10)
    ap.add_argument("--shot-every", type=float, default=300,
                    help="每隔多少秒存一张截图（0 = 不存）")
    ap.add_argument("--restart-explorer-at", type=float, default=0,
                    help="【高风险，默认关闭】第几秒做一次 Explorer 重启测试。"
                         "2026-11-27 实测：本机 taskkill explorer 后 shell 可能起不来，"
                         "要连 sihost / ShellExperienceHost 一起重启才恢复。慎用。")
    ap.add_argument("--z-break-at", type=float, default=0,
                    help="第几秒故意把画布插到图标层上面，验证 verify() 能发现、repair() 能修回。"
                         "这是「层级被改动后能自己修回来」的安全替身测试，不碰 Explorer。")
    ap.add_argument("--tag", default="")
    args = ap.parse_args()

    set_dpi_awareness()
    rect = primary_rect()
    stamp = time.strftime("%m-%d %H:%M") + (f" {args.tag}" if args.tag else "")

    OUT_DIR.mkdir(exist_ok=True)
    jsonl = OUT_DIR / f"stability-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    shots = ROOT / "preview" / "stability"
    if args.shot_every > 0:
        shots.mkdir(parents=True, exist_ok=True)

    log("stab", f"宿主：{explain_host()}")
    log("stab", f"目标屏幕 {rect}  时长 {args.minutes} 分钟  采样间隔 {args.interval}s")
    log("stab", f"明细写入 {jsonl.relative_to(ROOT)}")

    layer = WallpaperLayer(rect, logger=log)
    if not layer.create():
        log("stab", "创建壁纸层失败，测试中止")
        return 1
    layer.set_image(test_pattern((rect[2] - rect[0], rect[3] - rect[1]), stamp))
    # 首次合成比 set_image 慢半拍，立刻采样会读到还没上屏的空画布（t=0 那次 0.0114 就是这么来的）
    time.sleep(0.8)

    rows: list[dict] = []
    repairs = 0
    repair_ms = 0
    black_streak = 0
    lost_streak = 0
    cov_min = 1.0
    baseline: dict | None = None
    next_shot = 0.0
    restart_done = args.restart_explorer_at <= 0
    zbroke_done = args.z_break_at <= 0
    zbreak_info: dict = {}
    restart_info: dict = {}

    start = time.time()
    deadline = start + args.minutes * 60
    verdict = "PASS"
    note = ""

    try:
        tick = 0
        while time.time() < deadline:
            tick += 1
            t = time.time() - start

            # ---- Explorer 重启自愈（只做一次） ----
            if not restart_done and t >= args.restart_explorer_at:
                restart_done = True
                hwnd_before = layer.hwnd
                info = restart_explorer(log)
                t1 = time.perf_counter()
                worst = ""
                recovered = False
                for _ in range(60):
                    ok2, why2 = layer.verify()
                    if ok2:
                        recovered = True
                        break
                    worst = why2
                    layer.repair()
                    time.sleep(0.5)
                restart_info = {
                    **info, "hwnd_before": f"0x{hwnd_before:X}",
                    "hwnd_after": f"0x{layer.hwnd:X}",
                    "recreated": layer.hwnd != hwnd_before,
                    "recovered": recovered,
                    "layer_recover_s": round(time.perf_counter() - t1, 1),
                    "last_err": worst,
                }
                log("stab", f"自愈结果：{'成功' if recovered else '失败'} "
                            f"hwnd {restart_info['hwnd_before']}→{restart_info['hwnd_after']} "
                            f"重建={int(restart_info['recreated'])} "
                            f"画布恢复耗时 {restart_info['layer_recover_s']}s"
                            + ("" if recovered else f" 最后错误：{worst}"))
                continue

            # ---- 层级破坏 / 自愈（安全替身，不碰 Explorer） ----
            if not zbroke_done and t >= args.z_break_at:
                zbroke_done = True
                from petbot.desktop.win32defs import SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE
                HWND_TOP = 0
                user32.SetWindowPos(layer.hwnd, HWND_TOP, 0, 0, 0, 0,
                                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                broken, why_broken = layer.verify()
                t0 = time.perf_counter()
                fixed = layer.repair()
                heal_ms = int((time.perf_counter() - t0) * 1000)
                healed, why_healed = layer.verify()
                zbreak_info = {"detected": not broken, "detect_note": why_broken,
                               "repair_ok": bool(fixed), "repair_ms": heal_ms,
                               "healed": healed, "heal_note": why_healed}
                log("stab", f"层级破坏测试：插到最顶层 → verify 发现={int(not broken)}"
                            f"（{why_broken}）→ repair={int(bool(fixed))} {heal_ms}ms "
                            f"→ 复检 ok={int(healed)}")
                continue

            ok, reason = layer.verify()
            fixed = False
            if not ok:
                t0 = time.perf_counter()
                fixed = layer.repair()
                repair_ms = int((time.perf_counter() - t0) * 1000)
                repairs += 1
                ok, reason = layer.verify()
                log("stab", f"t={int(t)}s 层级丢失：{reason} → repair={int(fixed)} "
                            f"{repair_ms}ms 复检 ok={int(ok)}")

            probe = canvas_coverage(rect)
            probe.update(screen_truth(rect))
            res = resources()
            if baseline is None:
                baseline = dict(res)

            cov = probe.get("cover", 0.0)
            cov_min = min(cov_min, cov)
            # 画布配色应该占满屏幕减去图标/文字；掉到 0.5 以下基本就是没上屏
            lost_streak = lost_streak + 1 if cov < 0.5 else 0
            black_streak = black_streak + 1 if probe.get("black", 0) >= 0.8 else 0

            row = {"t": round(t, 1), "ok": ok, "reason": reason, "repair": fixed,
                   "repair_ms": repair_ms, **probe, **res}
            rows.append(row)
            with jsonl.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

            # 5 分钟一行人类可读进度
            if tick % max(1, int(300 / args.interval)) == 0:
                log("stab", f"t={int(t)}s ok={int(ok)} 覆盖率={cov:.3f} 黑={probe.get('black', 0):.3f} "
                            f"真屏 {probe.get('truth_hit', 0)}/{probe.get('truth_total', 0)}"
                            f"（被挡 {probe.get('truth_covered', 0)}）| "
                            f"GDI={res['gdi']} USER={res['user']} "
                            f"priv={res['private_kb'] // 1024}MB ws={res['ws_kb'] // 1024}MB "
                            f"修复={repairs}次")

            if args.shot_every > 0 and t >= next_shot:
                next_shot = t + args.shot_every
                try:
                    from tools.desktop_shot import capture
                    p = shots / f"t{int(t):04d}.png"
                    capture(user32.FindWindowW("Progman", None)).save(p)
                    log("stab", f"存档截图 {p.relative_to(ROOT)}")
                except Exception as exc:                      # noqa: BLE001
                    log("stab", f"截图失败（不影响判定）：{exc}")

            if black_streak >= 3:
                verdict = "FAIL"
                note = f"t={int(t)}s 起连续 {black_streak} 轮画面近乎全黑"
                log("stab", "检测到黑屏，中止")
                break
            if lost_streak >= 3:
                verdict = "FAIL"
                note = f"t={int(t)}s 起连续 {lost_streak} 轮画布不在屏上（覆盖率 {cov:.3f}）"
                log("stab", "画布连续掉线，中止")
                break

            time.sleep(args.interval)
    except KeyboardInterrupt:
        verdict = "WARN"
        note = "手动中断，未跑满时长"
        log("stab", "手动中断")
    finally:
        ran = time.time() - start

        # ---- 判定 ----
        last = rows[-1] if rows else {}
        if rows and verdict == "PASS":
            if last.get("cover", 0) < 0.5:
                verdict, note = "WARN", f"结束时刻覆盖率只有 {last.get('cover', 0):.3f}"
            if cov_min < 0.5:
                verdict, note = "WARN", f"过程中最低覆盖率 {cov_min:.3f}（画布一度不在屏上）"
            growth = (last.get("private_kb", 0) - (baseline or {}).get("private_kb", 0))
            if growth > 40 * 1024:
                verdict, note = "WARN", f"Private Bytes 增长 {growth // 1024}MB"
            if last.get("gdi", 0) - (baseline or {}).get("gdi", 0) > 40:
                verdict, note = "WARN", "GDI 对象增长超过 40"
            if restart_info and not restart_info.get("recovered"):
                verdict, note = "FAIL", "Explorer 重启后画布没能自己长回来"
            if zbreak_info and not (zbreak_info.get("detected") and zbreak_info.get("healed")):
                verdict, note = "FAIL", "层级被人为破坏后没能自愈"

        summary = {
            "verdict": verdict, "note": note,
            "minutes": round(ran / 60, 1), "ticks": len(rows),
            "repairs": repairs, "last_repair_ms": repair_ms,
            "cover_min": round(cov_min, 4),
            "explorer_restart": restart_info or "未测",
            "z_break": zbreak_info or "未测",
            "baseline": baseline, "last": last,
            "layer_alive_at_end": layer.alive,
        }
        with jsonl.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"summary": summary}, ensure_ascii=False) + "\n")
        log("stab", f"结论 {verdict} 跑了 {ran / 60:.1f} 分钟 轮次 {len(rows)} "
                    f"修复 {repairs} 次 {note}")
        layer.close()
        log("stab", f"壁纸层已撤除。明细：{jsonl.name}")
    return 0 if verdict == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
