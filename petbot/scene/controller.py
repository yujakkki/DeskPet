# -*- coding: utf-8 -*-
"""场景常驻服务：把滩岛 + 浪 + 海鸥 + 船 组装起来，按帧往壁纸层上推。

前面三个阶段（生成层 / 动态层 / 活物）各自都有预览工具，但**它们都只是「跑几秒
就撤」的验证脚本**。这个类是把三者收成一个能一直挂着的服务，也是以后接进桌宠
主程序的那个口子。

## 线程模型（这里有个硬坑）

`WallpaperLayer` 创建窗口之后，`InvalidateRect` + `UpdateWindow` 会**同步等窗口
所在线程处理 WM_PAINT**。所以：**创建和所有刷新调用必须在同一个线程里**，
而且那个线程不能是「被 Qt 事件循环占满」的主线程。

因此这里自己开一条线程：窗口在这条线程里创建，帧循环也在这条线程里跑，
关窗也在同一条线程里。外部只通过 `start()` / `stop()` / `rebuild()` 三个方法说话。

## 图标变了怎么办

图标一动，岛屿位置就变了，浪的等深线也全错位 —— 必须重算。
`_watch_icons()` 每隔几秒比对一次图标的「签名」（数量 + 坐标摘要），
不一致就重建一次地形和帧。一次重建约 100ms，会掉一两帧，可以接受。
"""
from __future__ import annotations

import ctypes
import threading
import time
from dataclasses import dataclass
from typing import Callable

from PIL import Image

from ..applog import log
from ..desktop.icons import DesktopIcons
from ..desktop.wallpaper_layer import WallpaperLayer
from ..desktop.win32defs import set_dpi_awareness
from . import creatures, seawaves, terrain, waves


@dataclass
class SceneConfig:
    fps: float = 16.0
    """渲染帧率。活物 12fps 就够，但浪想「慢而顺」就必须靠提高帧数，所以给 16。"""

    wave_fps: float = 16.0
    """浪的帧推进速率。**必须等于 fps**，这样每个渲染帧正好换一张浪帧。

    这里前后踩了两次，两次都是「帧数不够」的同一个病：
    1. 一开始 8 帧 / 12fps → 一个循环 0.67 秒，看着像在抖；
    2. 改成 8 帧 / 3.2fps → 循环慢了，但每张浪帧要**按住 4 个渲染帧**，
       画面变成一格一格地跳，看着更卡（用户原话「降速显得很卡」）。

    正解是**别降帧率，加帧数**：40 帧跑 16fps → 一个循环 2.5 秒，
    每帧只走 40/40 = 1 屏幕像素，既慢又顺。
    """

    block: int = 4
    palette: int = 40
    sea: str = "ocean-open-01.png"
    sand: str = "sand-warm-02.png"
    gulls: int = 3
    boats: int = 2
    wave_frames: int = 40
    wave_travel: int = 40
    """浪推进的总距离（屏幕像素）。40 帧摊下来每帧 1px —— 这就是「顺」的来源。"""
    wave_width: int = 8
    open_waves: int = 0
    """开阔海面浪脊的条数（0 = 关）。这是「海是活的」最主要的来源。"""
    icon_watch_s: float = 4.0
    """多久查一次图标。太勤会白耗 CPU，太懒会看到「岛和浪错位」好几秒。"""


def _icon_rects(rect: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    l0, t0, r0, b0 = rect
    with DesktopIcons() as icons:
        items = icons.items()
    return [(i.left, i.top, i.right, i.bottom) for i in items
            if l0 <= i.left < r0 and t0 <= i.top < b0]


def _signature(rects: list[tuple[int, int, int, int]]) -> tuple:
    return (len(rects), hash(tuple(rects)))


class SceneRunner:
    """常驻线程。用法：

        runner = SceneRunner(rect, SceneConfig())
        runner.start()
        ...
        runner.stop()
    """

    def __init__(self, rect: tuple[int, int, int, int],
                 cfg: SceneConfig | None = None,
                 on_error: Callable[[str], None] | None = None):
        self.rect = rect
        self.cfg = cfg or SceneConfig()
        self.on_error = on_error
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._dirty = threading.Event()      # 外部要求重建
        self._live = threading.Event()       # 首次成功上屏
        self._lock = threading.Lock()
        self._frames: list[Image.Image] = []
        self._strips: list[tuple[int, int, int, int]] = []
        self._cre: creatures.CreatureLayer | None = None
        self._ow: seawaves.OpenWaves | None = None
        self._t = 0.0
        self.stats: dict = {}

    # ------------------------------------------------------------ 外部接口
    def start(self, wait_ready: float = 6.0) -> bool:
        if self._thread and self._thread.is_alive():
            return self._live.is_set()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="SeaScene",
                                        daemon=True)
        self._thread.start()
        self._live.wait(timeout=wait_ready)
        return self._live.is_set()

    def stop(self, timeout: float = 0.0) -> None:
        self._stop.set()
        t = self._thread
        if t and t.is_alive() and timeout > 0:
            t.join(timeout=timeout)

    def rebuild(self) -> None:
        """图标变了/用户手动要求时调用，下一帧重建地形与帧。"""
        self._dirty.set()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive()
                    and not self._stop.is_set())

    # ------------------------------------------------------------ 内部
    def _fail(self, msg: str) -> None:
        log("scene", msg)
        if self.on_error:
            self.on_error(msg)

    def _compose(self) -> tuple[terrain.Terrain, float]:
        cfg = self.cfg
        tcfg = terrain.TerrainConfig()
        tcfg.block = cfg.block
        tcfg.palette = cfg.palette
        rects = _icon_rects(self.rect)
        t0 = time.perf_counter()
        t = terrain.compose(terrain.load_sea(cfg.sea), rects, tcfg,
                            terrain.load_sand(cfg.sand),
                            origin=(self.rect[0], self.rect[1]),
                            size=(self.rect[2] - self.rect[0],
                                  self.rect[3] - self.rect[1]))
        return t, (time.perf_counter() - t0) * 1000

    def _run(self) -> None:
        set_dpi_awareness()
        # Windows 默认的定时器精度是 15.6ms，`time.sleep(0.0625)` 实际睡 ~68ms，
        # 16fps 会被拖到 12fps 左右，浪就又开始一顿一顿。
        # timeBeginPeriod(1) 把精度提到 1ms —— 这是唯一有效的办法。
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:                            # noqa: BLE001
            pass
        layer = WallpaperLayer(self.rect, logger=log)
        if not layer.create():
            self._fail("壁纸层创建失败")
            return
        try:
            t, ms = self._compose()
            layer.set_image(t.image)
            self._cre = creatures.CreatureLayer(t.small.size, t.field_,
                                                creatures.CreatureConfig(
                                                    gulls=self.cfg.gulls,
                                                    boats=self.cfg.boats))
            self._rebuild_frames(t)
            self.stats["terrain_ms"] = round(ms, 1)
            self.stats["strips"] = len(self._strips)
            log("scene", f"就绪 地形 {ms:.0f}ms 脏区 {len(self._strips)} 条 "
                         f"活物 {len(self._cre.entities)}")
            self._live.set()

            t_start = time.perf_counter()
            next_tick = t_start
            next_icon_check = next_tick + self.cfg.icon_watch_s
            sig = self._signature_now()
            cost: list[float] = []
            while not self._stop.is_set():
                # ---- 外部要求重建（图标变化 / 手动） ----
                if self._dirty.is_set():
                    self._dirty.clear()
                    t, ms = self._compose()
                    layer.set_image(t.image)
                    self._rebuild_frames(t)
                    sig = self._signature_now()
                    cost.clear()
                    continue

                # ---- 定时查图标 ----
                if time.perf_counter() >= next_icon_check:
                    next_icon_check = time.perf_counter() + self.cfg.icon_watch_s
                    now_sig = self._signature_now()
                    if now_sig != sig:
                        sig = now_sig
                        t, ms = self._compose()
                        layer.set_image(t.image)
                        self._rebuild_frames(t)
                        cost.clear()
                        continue

                if not self._frames:
                    time.sleep(0.1)
                    continue

                a = time.perf_counter()
                # 浪的帧号按真实时间算，不按渲染帧号 —— 两者脱钩之后，
                # 提高活物帧率不会把浪一起带快。
                wave_i = int((a - t_start) * self.cfg.wave_fps)
                self._tick(layer, wave_i)
                cost.append((time.perf_counter() - a) * 1000)
                if len(cost) > 120:
                    cost.pop(0)
                self.stats["frame_ms"] = round(sum(cost) / len(cost), 1)
                self.stats["frames"] = self.stats.get("frames", 0) + 1

                next_tick += 1.0 / self.cfg.fps
                sleep = next_tick - time.perf_counter()
                if sleep > 0:
                    time.sleep(sleep)
                else:
                    # 落后了就重设节拍，别追帧
                    next_tick = time.perf_counter()
        except Exception as exc:                     # noqa: BLE001
            self._fail(f"场景线程异常：{exc!r}")
        finally:
            try:
                ctypes.windll.winmm.timeEndPeriod(1)
            except Exception:                        # noqa: BLE001
                pass
            try:
                layer.close()
            except Exception:                        # noqa: BLE001
                pass
            self._live.clear()
            log("scene", "已撤除")

    def _signature_now(self) -> tuple:
        try:
            return _signature(_icon_rects(self.rect))
        except Exception:                            # noqa: BLE001
            return (0, 0)

    def _rebuild_frames(self, t: terrain.Terrain) -> None:
        cfg = self.cfg
        wcfg = waves.WaveConfig(frames=cfg.wave_frames,
                                travel_px=cfg.wave_travel,
                                width_px=cfg.wave_width)
        frames, strips = waves.build_frames(t.small, t.field_, wcfg, cfg.block)
        if frames:
            self._frames, self._strips = frames, strips
        else:
            # 没有陆地（图标还没整理过）→ 至少让海鸥和船动起来
            self._frames, self._strips = [t.small.copy()], []
        self._cre = creatures.CreatureLayer(t.small.size, t.field_,
                                            creatures.CreatureConfig(
                                                gulls=cfg.gulls,
                                                boats=cfg.boats))
        self._ow = (seawaves.OpenWaves(t.small.size, t.field_,
                                       seawaves.SeaWaveConfig(
                                           count=cfg.open_waves), cfg.block)
                    if cfg.open_waves else None)

    def _tick(self, layer: WallpaperLayer, i: int) -> None:
        blk = self.cfg.block
        frame = self._frames[i % len(self._frames)].copy()
        # 顺序很重要：开阔浪脊压在背景帧上，活物再压在浪脊上
        boxes = self._ow.draw(frame, self._t, self.cfg.fps,
                              blk) if self._ow else []
        if self._cre:
            boxes += self._cre.draw(frame)
            self._cre.update(1.0 / self.cfg.fps)
        self._t += 1.0 / self.cfg.fps

        patches = []
        for l, t, r, b in self._strips:
            patches.append((
                frame.crop((l, t, r, b)).resize(
                    ((r - l) * blk, (b - t) * blk), Image.NEAREST),
                (l * blk, t * blk, r * blk, b * blk)))
        for l, t, r, b in boxes:
            l2, t2 = max(0, l), max(0, t)
            r2, b2 = min(frame.width, r), min(frame.height, b)
            if r2 <= l2 or b2 <= t2:
                continue
            patches.append((
                frame.crop((l2, t2, r2, b2)).resize(
                    ((r2 - l2) * blk, (b2 - t2) * blk), Image.NEAREST),
                (l2 * blk, t2 * blk, r2 * blk, b2 * blk)))
        layer.set_regions(patches)


__all__ = ["SceneConfig", "SceneRunner"]
