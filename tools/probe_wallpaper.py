# -*- coding: utf-8 -*-
"""验证“把画面做成系统壁纸”这条路线是否可靠。

如果 Progman 子窗口在新版 Windows 上已经无法合成（已实测），那壁纸层唯一稳的
落地方式就是：静态场景直接设为系统壁纸，图标天然在它上方。

本脚本：
  1. 读出当前壁纸路径（可还原）
  2. 生成一张洋红测试图并设为壁纸
  3. 抓屏统计洋红占比、测量设置耗时
  4. 还原原壁纸

    .venv\\Scripts\\python.exe tools\\probe_wallpaper.py
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageGrab  # noqa: E402

from petbot.desktop.win32defs import set_dpi_awareness, user32  # noqa: E402
from tools.shot_desktop import SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, covering_windows  # noqa: E402

u = ctypes.WinDLL("user32", use_last_error=True)
u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
u.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT,
                                    ctypes.c_void_p, wintypes.UINT]
u.SystemParametersInfoW.restype = wintypes.BOOL

SPI_GETDESKWALLPAPER = 0x0073
SPI_SETDESKWALLPAPER = 0x0014
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02

WALL = ROOT / "preview" / "wallpaper-test.png"


def get_wallpaper() -> str:
    buf = ctypes.create_unicode_buffer(1024)
    u.SystemParametersInfoW(SPI_GETDESKWALLPAPER, 1024, ctypes.byref(buf), 0)
    return buf.value


def set_wallpaper(path: Path) -> float:
    t0 = time.perf_counter()
    ok = u.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER, 0, ctypes.c_wchar_p(str(path)),
        SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
    )
    dt = (time.perf_counter() - t0) * 1000
    if not ok:
        print(f"  SystemParametersInfo 失败 err={ctypes.get_last_error()}")
    return dt


def magenta_ratio() -> float:
    im = ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).convert("RGB")
    small = im.resize((480, 270), 1)
    data = small.tobytes()
    hits = 0
    for i in range(0, len(data), 3):
        if data[i] > 180 and data[i + 1] < 90 and data[i + 2] > 180:
            hits += 1
    return hits / (480 * 270)


def main() -> int:
    set_dpi_awareness()
    original = get_wallpaper()
    print(f"当前壁纸：{original or '(纯色/无)'}")

    Image.new("RGB", (1920, 1080), (255, 0, 255)).save(WALL)

    targets = covering_windows(280, 200)
    print(f"临时最小化 {len(targets)} 个遮挡窗口")
    for h, _z in targets:
        u.ShowWindow(h, SW_MINIMIZE)
    time.sleep(1.2)

    before = magenta_ratio()

    ms = set_wallpaper(WALL)
    print(f"设置壁纸耗时 {ms:.1f} ms（含 SPIF_SENDCHANGE）")
    for wait in (0.4, 1.2, 2.4):
        time.sleep(wait)
        ratio = magenta_ratio()
        print(f"  +{wait:.1f}s 后 洋红占比={ratio:.4f}")

    ImageGrab.grab(bbox=(0, 0, 1920, 1080), all_screens=True).save("preview/_wallpaper_set.png")

    if original:
        ms = set_wallpaper(Path(original))
        print(f"还原壁纸耗时 {ms:.1f} ms")
        time.sleep(1.0)
        print(f"  还原后 洋红占比={magenta_ratio():.4f}")

    for h, zoomed in targets:
        u.ShowWindow(h, SW_MAXIMIZE if zoomed else SW_RESTORE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
