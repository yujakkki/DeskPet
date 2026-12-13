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
import math
import threading
import time
import zlib

import numpy as np
from dataclasses import dataclass
from typing import Callable

from PIL import Image, ImageChops

from ..applog import log
from ..desktop import host_probe
from ..desktop.icons import DesktopIcons
from ..desktop.wallpaper_layer import WallpaperLayer
from ..desktop.win32defs import fullscreen_reason, is_fullscreen_active, set_dpi_awareness
from ..overlay.field import Field
from . import creatures, moonactors, moonprops, moonterrain, seawaves, terrain, waves
from . import theme as themes


@dataclass
class SceneConfig:
    theme_id: str = "open-01"
    """主题目录名，参数读 `assets/themes/<id>/theme.json`（见 `theme.py`）。

    "open-01" = 海岛（滩涂+浪+活物），"moon-01" = 月球（环形山，v1 静帧）。
    旧写法 "sea" / "moon" 仍认（`theme.ALIASES`）。

    月球路径不走场插值液态变形（坑的方位角不在场图里，混帧会把坑周
    方位搅乱），图标变化直接整帧重建、仍走同一条差异条带推送。
    """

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
    wave_travel: int = 24
    """浪推进的总距离（屏幕像素）。24px 让浪只在内滩（薄荷绿档）里滚，
    不再横穿四档浅滩把色环剁碎（2026-11-27 撕裂 bug，用户拍板方案 A）。
    旧值 40px 是浅滩只有 26px 单色时代定的；浅滩加宽到 64px 四档后，
    40px 行程的浪正好压在多色档中间，读起来像撕裂。"""

    wave_width: int = 4
    """浪带宽度（屏幕像素）。细线才像浪；8px 厚带 + 双相位在行程两端
    合并成一圈厚白环，是撕裂 bug 的元凶之一（2026-11-27 实测）。"""
    open_waves: int = 0
    """开阔海面浪脊的条数（0 = 关）。这是「海是活的」最主要的来源。"""
    icon_watch_s: float = 0.5
    """多久查一次图标。实测读一次全部图标 3.7ms，0.5s 一查 ≈ 0.7% CPU；
    旧值 4.0s 会让拖动后的岛迟到最多 4 秒（2026-11-27 用户指出不跟手）。"""

    morph_s: float = 1.0
    """液态变形过渡时长（秒）。图标变了之后，地形从旧场逐帧插值到新场，
    约 1 秒连续流变到位 —— 不是整块突现。预览 GIF 定稿值。"""

    morph_fps: float = 30.0
    """变形期的渲染帧率。稳态是 16fps（浪的帧率），但 1 秒变形只切 16 个画面
    看起来会一格一格跳（2026-11-27 用户反馈「动画卡顿不丝滑」）。
    实测变形单帧 13.7ms，30fps 的 33ms 预算余量充足。
    对比预览：preview/morph-fps-16.gif 与 morph-fps-30.gif。"""

    fullscreen_check_s: float = 0.5
    """多久查一次「有全屏应用在跑」。命中就整段停帧，一帧都不画。

    `SHQueryUserNotificationState` 是系统维护的状态，独占全屏游戏
    （QUNS_RUNNING_D3D_FULL_SCREEN）、F11 全屏视频（QUNS_BUSY）、
    PPT 演示都能认出来。停帧期间只保留一个 0.5s 的查询，CPU 归零；
    壁纸窗口不撤，退出全屏直接接着画（DIB 内容一直在，见 `_blit`）。"""

    host_fallback: bool = True
    """桌面树挂不上时，是否允许最后一级兜底（独立顶层窗口 + 图标挖洞）。

    2026-12-13 实测：部分 Win10 机器上桌面图标层自己把壁纸画成不透明的，
    WorkerW / DefView 里挂什么都是「挂载成功、屏幕零像素」，只有顶层窗口
    能看见。打开这个开关会牺牲一点观感（图标那一格是挖出来的洞），换来
    「自适应壁纸确实显示」；关掉则只挂桌面树，挂不上就不显示壁纸层，
    宠物本体不受影响。
    """

    watchdog_s: float = 2.0
    """稳态下每隔几秒强制整屏 repaint 一次。

    DIB 内容已被无头验证永远正确（画布==帧==底图+浪），但实机上
    Explorer/DWM 在图标拖动时会和我们抢重绘区域，屏幕上偶发矩形残留
    （用户 2026-11-27 截到竖直断层）。DIB 是对的，整屏 InvalidateRect +
    UpdateWindow 重推一遍就能治愈任何来源的屏幕级残留，代价可忽略。"""


def _icon_items(rect: tuple[int, int, int, int], icon_only: bool = False):
    l0, t0, r0, b0 = rect
    with DesktopIcons() as icons:
        items = icons.items(icon_only=icon_only)
    return [i for i in items if l0 <= i.left < r0 and t0 <= i.top < b0]


def _icon_rects(rect: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    return [(i.left, i.top, i.right, i.bottom) for i in _icon_items(rect)]


def _icon_seed(name: str) -> int:
    """图标名 → 坑种子。种子只决定**形态**，与大小、位置无关。"""
    return zlib.crc32(name.encode("utf-8")) % 100000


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
                 on_error: Callable[[str], None] | None = None,
                 tcfg: terrain.TerrainConfig | None = None):
        self.rect = rect
        self.cfg = cfg or SceneConfig()
        self.on_error = on_error
        # 主题参数（theme.json）先落到 cfg，再让外部显式注入的 tcfg 优先
        self.theme = themes.load(self.cfg.theme_id)
        for key, val in self.theme.scene.items():
            if not hasattr(self.cfg, key):
                raise KeyError(f"SceneConfig 没有字段 {key!r}（theme.json scene 段）")
            setattr(self.cfg, key, val)
        self._tcfg_in = tcfg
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
        # ---- 液态变形状态（详见 _tick_morph） ----
        self._ocean: Image.Image | None = None
        self._sand: Image.Image | None = None
        self._prep: dict = {}                    # compose 的可缓存中间产物
        self._tcfg: terrain.TerrainConfig | None = tcfg
        self._wcfg: waves.WaveConfig | None = None
        self._bayer: Image.Image | None = None   # 浪尾噪声，变形/预生成共用一张
        self._fld_view: Image.Image | None = None  # 当前画面上的场图
        self._fld_from: Image.Image | None = None
        self._fld_to: Image.Image | None = None
        self._morph_t0 = 0.0
        self._pending: tuple[terrain.Terrain, list] | None = None
        self._prev_small: Image.Image | None = None  # 屏幕上当前内容的逻辑分辨率快照
        self._layer_gen = 0                          # 壁纸层窗口代数（重建后要整帧重推）
        self._t_start = 0.0
        self._paused = False                         # 全屏应用期间整段停帧
        self._mcfg: moonterrain.MoonConfig | None = None
        # ---- 月球出场动画：预生成的「像素程序」（见 _moon_begin_anim）----
        self._moon_frame: Image.Image | None = None
        self._moon_state: dict[str, tuple[int, int, int, int]] = {}
        self._moon_anim: dict | None = None
        self._moon_phys: Image.Image | None = None
        self._moon_props: moonprops.Props | None = None
        self._moon_stones: moonprops.Props | None = None
        self._moon_geo_cache: list[tuple[float, float, float, float]] = []
        self._moon_base: Image.Image | None = None      # 纯地形帧（不带活物）
        self._moon_actors: moonactors.MoonActors | None = None
        self._moon_t = 0.0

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

    def _compose(self, rects: list | None = None) -> tuple[terrain.Terrain, float]:
        cfg = self.cfg
        if self._tcfg is None:
            tcfg = self.theme.terrain_config()
            tcfg.block = cfg.block
            tcfg.palette = cfg.palette
            self._tcfg = tcfg
        if rects is None:
            rects = _icon_rects(self.rect)
        t0 = time.perf_counter()
        t = terrain.compose(self._ocean, rects, self._tcfg, self._sand,
                            origin=(self.rect[0], self.rect[1]),
                            size=(self.rect[2] - self.rect[0],
                                  self.rect[3] - self.rect[1]),
                            prep=self._prep)
        return t, (time.perf_counter() - t0) * 1000

    def _run(self) -> None:
        """外层壳：Explorer 重启、壁纸宿主暂时消失时不许整个场景死掉。

        2026-11-28 实测：`taskkill explorer.exe` 之后 Progman/DefView 全部重建，
        内层会抛 `DesktopUnavailable`。旧写法直接把线程结束了，桌面从此没海。
        现在改成 2 秒后重建，直到 `stop()` 被调用。
        """
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:                            # noqa: BLE001
            pass
        announced = False
        try:
            while not self._stop.is_set():
                try:
                    self._run_once()
                    return                           # stop() 之后正常退出
                except Exception as exc:             # noqa: BLE001
                    log("scene", f"场景中断：{exc!r} —— 2 秒后重建")
                    if not announced:
                        announced = True
                        if self.on_error:
                            self.on_error(f"场景中断：{exc}")
                    self._reset_for_rebuild()
                    if self._stop.wait(2.0):
                        break
        finally:
            try:
                ctypes.windll.winmm.timeEndPeriod(1)
            except Exception:                        # noqa: BLE001
                pass
            self._live.clear()
            log("scene", "已撤除")

    def _reset_for_rebuild(self) -> None:
        """重建前把缓存清掉：旧帧/旧场对应的是已经不存在的桌面。"""
        self._frames.clear()
        self._prev_small = None
        self._pending = None
        self._fld_view = None
        self._fld_from = None
        self._fld_to = None
        self._cre = None
        self._ow = None
        self._prep = {}
        self._tcfg = self._tcfg_in
        self._mcfg = None
        self._moon_frame = None
        self._moon_state = {}
        self._moon_anim = None
        self._moon_base = None
        self._moon_actors = None      # 桌面换了（Explorer 重启）→ 重新找出生点
        self._moon_t = 0.0
        self._layer_gen = 0
        # 暂停状态必须清掉：新窗口还没落首帧（_live 未置），
        # 留着 True 会卡在暂停里永远等不到 _live 去复查全屏。
        self._paused = False

    def _run_once(self) -> None:
        set_dpi_awareness()
        # 每次上屏前留一份环境指纹：桌面树/多屏/DPI/壁纸软件都在这一行里，
        # 以后「某台机器没有海景」只发这行就能定位方向（state/env.json 同内容）。
        try:
            fp = host_probe.record_fingerprint(
                {"rect": list(self.rect), "sea": self.cfg.sea,
                 "sand": self.cfg.sand, "fps": self.cfg.fps,
                 "host_fallback": self.cfg.host_fallback})
            log("env", host_probe.describe_fingerprint(fp))
        except Exception:                          # noqa: BLE001
            pass
        # Windows 默认的定时器精度是 15.6ms，`time.sleep(0.0625)` 实际睡 ~68ms，
        # 16fps 会被拖到 12fps 左右，浪就又开始一顿一顿。
        # timeBeginPeriod(1) 把精度提到 1ms —— 这是唯一有效的办法。（在外层 _run 里）
        layer = WallpaperLayer(self.rect, logger=log,
                               allow_toplevel=self.cfg.host_fallback)
        if not layer.create():
            raise RuntimeError("壁纸层创建失败")
        # 顶层兜底模式要在图标格子处挖洞，否则会把桌面图标整片盖住。
        layer.set_holes_source(lambda: _icon_rects(self.rect))
        self._layer_gen = layer.generation
        try:
            if self.theme.kind == "moon":
                self._moon_loop(layer)
                return
            # 海面 / 沙纹理只加载一次；量化海面等重活在 _prep 里缓存，
            # 变形期逐帧现算不再重复（2026-11-27 液态变形）
            self._ocean = terrain.load_sea(self.cfg.sea)
            self._sand = terrain.load_sand(self.cfg.sand)
            t, ms = self._compose()
            self._pending = (t, _icon_rects(self.rect))
            self._t_start = time.perf_counter()

            next_tick = self._t_start
            next_icon_check = next_tick + self.cfg.icon_watch_s
            next_watchdog = next_tick + self.cfg.watchdog_s
            next_pause_check = next_tick
            sig = self._signature_now()
            cost: list[float] = []
            while not self._stop.is_set():
                # ---- 全屏应用（游戏 / 视频 / 演示）→ 整段停帧 ----
                # 首帧必须先落定（_live），否则在游戏里启动会一直黑着。
                now = time.perf_counter()
                if self._live.is_set() and now >= next_pause_check:
                    next_pause_check = now + self.cfg.fullscreen_check_s
                    paused = is_fullscreen_active()
                    if paused != self._paused:
                        self._paused = paused
                        self.stats["paused"] = paused
                        if paused:
                            log("scene", f"检测到全屏应用，暂停渲染（{fullscreen_reason()}）")
                        else:
                            # 恢复第一拍就把图标比对和看门狗都补齐：
                            # 全屏期间桌面可能被改过、层级也可能被动过。
                            log("scene", "全屏结束，恢复渲染")
                            next_icon_check = time.perf_counter()
                            next_watchdog = time.perf_counter()
                if self._paused:
                    # 不画、不查图标、不跑看门狗；屏上保留最后一帧，
                    # 壁纸窗口不动（退出全屏后 DIB 原样还在）。
                    next_tick = time.perf_counter()
                    time.sleep(0.25)
                    continue

                # ---- 外部要求重建（图标变化 / 手动） ----
                if self._dirty.is_set():
                    self._dirty.clear()
                    rects = _icon_rects(self.rect)
                    t, ms = self._compose(rects)
                    self._begin_morph(t, rects)
                    sig = self._signature_now()
                    next_watchdog = time.perf_counter() + self.cfg.watchdog_s
                    cost.clear()
                    continue

                # ---- 定时查图标 ----
                if time.perf_counter() >= next_icon_check:
                    next_icon_check = time.perf_counter() + self.cfg.icon_watch_s
                    rects = _icon_rects(self.rect)
                    now_sig = _signature(rects)
                    if now_sig != sig:
                        sig = now_sig
                        t, ms = self._compose(rects)
                        self._begin_morph(t, rects)
                        next_watchdog = time.perf_counter() + self.cfg.watchdog_s
                        cost.clear()
                        continue

                # ---- 看门狗：治愈屏幕级残留 + 守住桌面层级 ----
                if (self._pending is None and self._frames
                        and time.perf_counter() >= next_watchdog):
                    next_watchdog = time.perf_counter() + self.cfg.watchdog_s
                    ok, why = layer.verify()
                    if not ok:
                        log("scene", f"壁纸层层级异常：{why}")
                        layer.repair()
                    if layer.generation != self._layer_gen:
                        # 窗口被重建过 → DIB 是空的，下一帧必须整帧推
                        self._layer_gen = layer.generation
                        self._prev_small = None
                    layer.repaint()
                    continue

                # ---- 液态变形过渡：逐帧向目标场插值 ----
                if self._pending is not None:
                    self._tick_morph(layer)
                    step = 1.0 / self.cfg.morph_fps
                elif not self._frames:
                    time.sleep(0.1)
                    continue
                else:
                    a = time.perf_counter()
                    # 浪的帧号按真实时间算，不按渲染帧号 —— 两者脱钩之后，
                    # 提高活物帧率不会把浪一起带快。
                    wave_i = int((a - self._t_start) * self.cfg.wave_fps)
                    self._tick(layer, wave_i)
                    cost.append((time.perf_counter() - a) * 1000)
                    if len(cost) > 120:
                        cost.pop(0)
                    self.stats["frame_ms"] = round(sum(cost) / len(cost), 1)
                    self.stats["frames"] = self.stats.get("frames", 0) + 1
                    step = 1.0 / self.cfg.fps

                next_tick += step
                sleep = next_tick - time.perf_counter()
                if sleep > 0:
                    time.sleep(sleep)
                else:
                    # 落后了就重设节拍，别追帧
                    next_tick = time.perf_counter()
        except Exception as exc:                     # noqa: BLE001
            raise RuntimeError(str(exc)) from exc
        finally:
            try:
                # 场景结束（退出 / 关壁纸）→ 让 Explorer 重画壁纸，
                # 否则桌面会一直挂着桌宠的最后一帧。
                layer.close(repaint_desktop=True)
            except Exception:                        # noqa: BLE001
                pass

    def _signature_now(self) -> tuple:
        try:
            return _signature(_icon_rects(self.rect))
        except Exception:                            # noqa: BLE001
            return (0, 0)

    # ------------------------------------------------------------ 月球主题
    def _moon_cfg(self) -> moonterrain.MoonConfig:
        if self._mcfg is None:
            self._mcfg = self.theme.moon_config()
        return self._mcfg

    def _compose_moon(self, rects: list | None = None,
                      seeds: list[int] | None = None,
                      region: tuple[int, int, int, int] | None = None):
        """月球地形（逻辑分辨率）。region 给出时只算该子块（生长动画用）。"""
        if rects is None:
            rects = _icon_rects(self.rect)
        t0 = time.perf_counter()
        size = ((self.rect[2] - self.rect[0]) // self.cfg.block,
                (self.rect[3] - self.rect[1]) // self.cfg.block)
        img = moonterrain.compose(size, rects, self._moon_cfg(),
                                  self.cfg.block,
                                  origin=(self.rect[0], self.rect[1]),
                                  seeds=seeds, region=region)
        return img, rects, (time.perf_counter() - t0) * 1000

    def _moon_snapshot(self) -> dict[str, tuple[int, int, int, int]]:
        """读一次图标：名字 → 物理矩形。

        **用 LVIR_ICON（只含图形）**：LVIR_BOUNDS 会把文件名标签算进去，
        文件名一换行（1 行 72px / 2 行 89px）坑就跟着忽大忽小
        （2026-12-03 用户截图：大坑出现又消失）。
        """
        return {i.name: (i.left, i.top, i.right, i.bottom)
                for i in _icon_items(self.rect, icon_only=True)}

    def _moon_sig(self, state: dict) -> tuple:
        return _signature([state[n] for n in sorted(state)])

    def _moon_settle(self, layer: WallpaperLayer, state: dict) -> None:
        """整帧重建并落定（首帧 / 手动 rebuild / 壁纸层被重建后）。"""
        names = sorted(state)
        rects = [state[n] for n in names]
        img, _, ms = self._compose_moon(rects, [_icon_seed(n) for n in names])
        self._moon_state = dict(state)
        self._moon_frame = img
        self._moon_base = img
        self._moon_anim = None
        # 动态层跟着这块地形重建可达图：只把被新坑盖住的实体挪出去，
        # 玉兔号/宇航员/车辙都不重置（重置 = 瞬移，用户明确否过）
        geo = moonterrain.crater_geometry(
            rects, self._moon_cfg(), self.cfg.block,
            (self.rect[0], self.rect[1]))
        if self._moon_actors is None:
            c = self._moon_cfg()
            self._moon_actors = moonactors.MoonActors(
                img.size, geo, rover_px=c.rover_px,
                astro_px=c.astro_px, walk_fps=c.actor_walk_fps,
                astro_area=c.astro_area)
        else:
            self._moon_actors.refresh(geo)
        self._moon_geo_cache = geo
        # 物理分辨率的纯地形底图：动态层每一帧都从它裁一块重画
        blk = self.cfg.block
        self._moon_phys = img.resize((img.width * blk, img.height * blk),
                                     Image.NEAREST)
        if self._moon_props is None:
            c = self._moon_cfg()
            if c.deco_count > 0:
                self._moon_props = moonprops.Props(
                    moonterrain.MOON_ASSETS / c.deco_tex, blk,
                    seed=c.seed, count=c.deco_count, scale=c.deco_scale)
                self._moon_props.place_all(self._moon_pick_plain)
        else:
            self._moon_props.place_all(self._moon_pick_plain)
        if self._moon_stones is None:
            c = self._moon_cfg()
            if c.stone_count > 0:
                stones = sorted(
                    (moonterrain.MOON_ASSETS / "stones").glob("stone-*.png"))
                if stones:
                    self._moon_stones = moonprops.Props(
                        stones, blk, seed=c.seed + 1,
                        count=c.stone_count, scale=c.stone_scale)
                    self._moon_stones.place_all(self._moon_pick_plain)
        else:
            self._moon_stones.place_all(self._moon_pick_plain)
        self._push_small(layer, img)
        self.stats["terrain_ms"] = round(ms, 1)
        self.stats["frames"] = self.stats.get("frames", 0) + 1
        self.stats["strips"] = 0
        self.stats["grow"] = False
        self._live.set()

    def _moon_pick_plain(self, pad: float = 26):
        """给装饰层挑一块空地（逻辑坐标；pad 是净空半径）。"""
        if self._moon_actors is None:
            return None
        return self._moon_actors.random_plain(self._moon_actors.rng,
                                              max(26.0, pad))

    def _moon_changed(self, old: dict, new: dict) -> list[str]:
        """按名字对比新旧图标，**容差 ±1px**（Explorer 会抖一像素）。

        返回真正变了的名字：新增、消失、或矩形偏移超过容差。
        """
        out = []
        for name in set(old) | set(new):
            a, b = old.get(name), new.get(name)
            if a is None or b is None:
                out.append(name)
            elif any(abs(x - y) > 1 for x, y in zip(a, b)):
                out.append(name)
        return out

    def _moon_begin_anim(self, old: dict, new: dict, now: float) -> bool:
        """预生成一段出场动画：最终帧 + 每像素的出现时刻。

        用户方案落地 —— 放下那一刻就把坑的像素算好，之后每帧只按阈值
        点亮像素，不做任何缩放插值（缩放会显得软）。返回 False = 变化
        太大/无变化，调用方应直接整帧落定。
        """
        names = self._moon_changed(old, new)
        if not names or len(names) > 12:
            return False
        if self._moon_anim is not None:
            # 上一段动画没播完又来一段：底稿（_moon_frame）落后于屏幕，
            # 接着播会把旧动画改过的区域回退成半截坑且永不重推 —— 直接
            # 走整帧落定，干净（2026-12-03 用户截图的残留 bug）
            return False
        c = self._moon_cfg()
        origin = (self.rect[0], self.rect[1])
        size = self._moon_frame.size
        # 每个变化坑的满尺寸外接框；相交的合并成一个补丁（互不影响的坑分开算）
        clusters: list[tuple[int, int, int, int]] = []
        for n in names:
            for rect in (old.get(n), new.get(n)):
                if rect is None:
                    continue
                b = moonterrain.crater_bounds(rect, c, self.cfg.block, origin)
                b = (max(0, b[0]), max(0, b[1]),
                     min(size[0], b[2]), min(size[1], b[3]))
                if b[2] <= b[0] or b[3] <= b[1]:
                    continue
                for i, o in enumerate(clusters):
                    if not (b[2] < o[0] or b[0] > o[2]
                            or b[3] < o[1] or b[1] > o[3]):
                        clusters[i] = (min(o[0], b[0]), min(o[1], b[1]),
                                       max(o[2], b[2]), max(o[3], b[3]))
                        break
                else:
                    clusters.append(b)
        if not clusters:
            return False
        keys = sorted(new)
        rects = [new[n] for n in keys]
        seeds = [_icon_seed(n) for n in keys]
        anims = []
        for box in clusters:
            if (box[2] - box[0]) * (box[3] - box[1]) > size[0] * size[1] // 4:
                return False
            base = self._moon_frame.crop(box)
            final, _, _ = self._compose_moon(rects, seeds, region=box)
            anims.append({"box": box, "base": base, "final": final,
                          "thresh": self._moon_threshold(box, names, old, new, c)})
        self._moon_anim = {"anims": anims, "t0": now}
        self._moon_state = dict(new)
        log("scene", f"出场动画：{len(names)} 个坑 → {len(anims)} 块，"
                     f"{c.grow_s * 1000:.0f}ms")
        return True

    def _moon_threshold(self, box, names: list[str], old: dict, new: dict,
                        c) -> np.ndarray:
        """每个像素的出场时刻（0..1）：离最近变化坑心的距离 + 确定性噪声。"""
        w, h = box[2] - box[0], box[3] - box[1]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        xx = xx + box[0] + 0.5
        yy = yy + box[1] + 0.5
        d = np.full((h, w), 1e9, dtype=np.float32)
        origin = (self.rect[0], self.rect[1])
        for n in names:
            for rect in (old.get(n), new.get(n)):
                if rect is None:
                    continue
                b = moonterrain.crater_bounds(rect, c, self.cfg.block, origin)
                cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                r = max(1.0, max(b[2] - b[0], b[3] - b[1]) / 2)
                d = np.minimum(d, np.hypot(xx - cx, yy - cy) / r)
        noise = np.mod(np.sin(xx * 12.9898 + yy * 78.233) * 43758.5453, 1.0)
        t = (np.clip(d, 0, 1) * 0.85 + noise * c.grow_noise * 0.7) \
            / (0.85 + c.grow_noise * 0.7)
        return np.clip(t, 0, 1).astype(np.float32)

    def _moon_anim_tick(self, layer: WallpaperLayer, now: float) -> bool:
        """推一帧出场动画；返回 True = 已到位。

        每帧只是按阈值表点亮像素（约 1.5ms），不重算地形 —— 重算一小块
        要 40~90ms，30fps 下会掉到 12~20fps（2026-12-03 用户实测「很卡」）。
        接缝的柔和已经烘进预生成的最终帧，不需要逐帧插值。
        """
        a = self._moon_anim
        c = self._moon_cfg()
        p = min(1.0, max(0.0, (now - a["t0"]) / max(c.grow_s, 1e-3)))
        frame = self._moon_frame.copy()
        for patch in a["anims"]:
            base = np.asarray(patch["base"], dtype=np.uint8)
            final = np.asarray(patch["final"], dtype=np.uint8)
            pick = (patch["thresh"] <= p)[..., None]
            box = patch["box"]
            frame.paste(Image.fromarray(
                np.where(pick, final, base).astype(np.uint8), "RGB"),
                (box[0], box[1]))
        self._moon_base = frame
        self._push_small(layer, frame)
        if p >= 1.0:
            self._moon_anim = None
            self.stats["grow"] = False
            self._moon_finish_anim()
            return True
        return False

    def _moon_finish_anim(self) -> None:
        """动画落地：重建物理底图，可达图按新坑重算，装饰层随之判埋。

        动画期间不推动态层（每帧只点亮像素），所以这里一次补齐；
        `_moon_phys` 不重建的话，之后的重绘会把旧坑从底下「擦」回来。
        `_moon_frame` 必须同步到最终帧 —— 不然下一轮动画拿旧帧当底稿、
        `_moon_phys` 从旧帧重建，屏幕上有而底图没有的坑会被活物的脏框
        擦掉一块，只剩一段环壁（2026-12-03 用户截图的残留 bug）。
        """
        blk = self.cfg.block
        img = self._moon_base
        self._moon_frame = img
        self._moon_phys = img.resize((img.width * blk, img.height * blk),
                                     Image.NEAREST)
        state = self._moon_state
        names = sorted(state)
        geo = moonterrain.crater_geometry(
            [state[n] for n in names], self._moon_cfg(), blk,
            (self.rect[0], self.rect[1]))
        self._moon_geo_cache = geo
        if self._moon_actors is not None:
            self._moon_actors.refresh(geo)

    def _moon_render(self, layer: WallpaperLayer, dt: float) -> None:
        """动态层：**物理分辨率**上画玉兔号/宇航员/基地舱，只推脏框。

        地形是逻辑分辨率再 ×4 上屏；如果活物也画在逻辑层，18px 的精灵
        只有 4~5 个逻辑像素，扩到屏幕就是一团糊（2026-12-03 用户指出）。
        所以每条脏框单独裁一块物理底图重画，sprite 1:1 贴、像素是地形的
        四分之一细。
        """
        if self._moon_phys is None or self._moon_actors is None:
            return
        blk = self.cfg.block
        c = self._moon_cfg()
        self._moon_t += dt
        self._moon_actors.step(dt)
        boxes = self._moon_actors.boxes(blk)
        if self._moon_props is not None:
            self._moon_props.step(dt, self._moon_buried)
            self._moon_props.respawn(self._moon_pick_plain)
            boxes += self._moon_props.boxes()
        if self._moon_stones is not None:
            self._moon_stones.step(dt, self._moon_buried)
            self._moon_stones.respawn(self._moon_pick_plain)
            boxes += self._moon_stones.boxes()
        patches = []
        for box in boxes:
            x0 = max(0, box[0])
            y0 = max(0, box[1])
            x1 = min(self._moon_phys.width, box[2])
            y1 = min(self._moon_phys.height, box[3])
            if x1 <= x0 or y1 <= y0:
                continue
            work = self._moon_phys.crop((x0, y0, x1, y1))
            # 图层从低到高：车辙 → 石头 → 舱 → 小车 → 宇航员
            # （2026-12-04 用户定稿「宇航员 > 小车 > 有太阳能板的舱体 > 石头」）
            self._moon_actors.draw_tracks(work, blk, x0, y0)
            if self._moon_stones is not None:
                self._moon_stones.draw_into(work, x0, y0)
            if self._moon_props is not None:
                self._moon_props.draw_into(work, x0, y0)
            self._moon_actors.draw_rover(work, blk, x0, y0)
            self._moon_actors.draw_astro(work, blk, x0, y0)
            patches.append((work, (x0, y0, x1, y1)))
        if patches:
            layer.set_regions(patches)
        self.stats["frames"] = self.stats.get("frames", 0) + 1

    def _moon_buried(self, lx: float, ly: float) -> bool:
        """这个逻辑坐标是不是被某个环形山盖住了（装饰层消散判据）。"""
        for cx, cy, rx, ry in self._moon_geo_cache:
            if rx > 1e-3 and ry > 1e-3 \
                    and math.hypot((lx - cx) / rx, (ly - cy) / ry) < 1.30:
                return True
        return False

    def _moon_loop(self, layer: WallpaperLayer) -> None:
        """月球主题主循环：静帧地形 + 差异条带推送 + 新坑从中心生长。

        稳态完全静态，不逐帧画；只有图标增减/移动后跑一段
        `grow_s` 的生长动画（只重算受影响的那一小块，单帧 ~25ms）。
        全屏暂停与层级校验和海景同一套判据。
        """
        cfg = self.cfg
        c = self._moon_cfg()
        state = self._moon_snapshot()
        self._moon_settle(layer, state)
        sig = self._moon_sig(state)
        next_icon_check = time.perf_counter() + cfg.icon_watch_s
        next_watchdog = time.perf_counter() + cfg.watchdog_s
        next_pause_check = time.perf_counter()
        next_anim = 0.0
        next_frame = time.perf_counter() + 1.0 / max(c.actor_fps, 1.0)
        self._moon_t = 0.0
        moon_last = time.perf_counter()
        log("scene", f"月球地形就绪 {self.stats.get('terrain_ms')}ms "
                     f"图标 {len(state)} 个")

        while not self._stop.is_set():
            now = time.perf_counter()
            # ---- 全屏应用 → 整段停帧（与海景同一套判据）----
            if now >= next_pause_check:
                next_pause_check = now + cfg.fullscreen_check_s
                paused = is_fullscreen_active()
                if paused != self._paused:
                    self._paused = paused
                    self.stats["paused"] = paused
                    if paused:
                        log("scene", f"检测到全屏应用，暂停渲染（{fullscreen_reason()}）")
                    else:
                        log("scene", "全屏结束，恢复渲染")
                    if not paused:
                        next_icon_check = now
                        next_watchdog = now
                        next_anim = now
                        next_frame = now
                        moon_last = now
            if self._paused:
                time.sleep(0.25)
                continue

            # ---- 外部要求重建 → 整帧落定 ----
            if self._dirty.is_set():
                self._dirty.clear()
                state = self._moon_snapshot()
                self._moon_settle(layer, state)
                sig = self._moon_sig(state)
                next_watchdog = time.perf_counter() + cfg.watchdog_s
                moon_last = time.perf_counter()
                continue

            # ---- 定时查图标：容差比较，真正变了才起出场动画 ----
            if time.perf_counter() >= next_icon_check:
                now = time.perf_counter()
                next_icon_check = now + cfg.icon_watch_s
                new = self._moon_snapshot()
                new_sig = self._moon_sig(new)
                if new_sig != sig:
                    sig = new_sig
                    if self._moon_begin_anim(self._moon_state, new, now):
                        next_anim = now
                    else:
                        names = self._moon_changed(self._moon_state, new)
                        if names:
                            log("scene", f"图标变化 {len(names)} 处，直接落定")
                            self._moon_settle(layer, new)
                    next_watchdog = now + cfg.watchdog_s

            # ---- 出场动画：预生成帧 + 阈值表，每帧只点亮像素 ----
            if self._moon_anim is not None:
                now = time.perf_counter()
                if now < next_anim:
                    time.sleep(min(next_anim - now, 0.02))
                    continue
                done = self._moon_anim_tick(layer, now)
                next_anim = time.perf_counter() + 1.0 / max(c.grow_fps, 1.0)
                moon_last = time.perf_counter()
                if done:
                    log("scene", "出场动画结束")
                continue

            # ---- 动态层：玉兔号/宇航员巡走，按 fps 节拍推 ----
            if time.perf_counter() >= next_frame:
                now = time.perf_counter()
                dt = min(max(now - moon_last, 0.0), 0.25)
                moon_last = now
                self._moon_render(layer, dt)
                next_frame = now + 1.0 / max(c.actor_fps, 1.0)
                continue

            # ---- 看门狗：层级校验 + 治愈屏幕级残留 ----
            if time.perf_counter() >= next_watchdog:
                next_watchdog = time.perf_counter() + cfg.watchdog_s
                ok, why = layer.verify()
                if not ok:
                    log("scene", f"壁纸层层级异常：{why}")
                    layer.repair()
                if layer.generation != self._layer_gen:
                    self._layer_gen = layer.generation
                    self._prev_small = None
                    self._moon_settle(layer, self._moon_state)
                    moon_last = time.perf_counter()
                else:
                    layer.repaint()
                continue

            # ---- 稳态：只醒在最近的检查点（图标 / 看门狗 / 暂停 / 下一帧）----
            wake = min(next_icon_check, next_watchdog, next_pause_check, next_frame)
            dt = wake - time.perf_counter()
            if dt > 0:
                time.sleep(min(dt, 0.25))

    def _begin_morph(self, t: terrain.Terrain, rects: list) -> None:
        """图标变了 → 启动液态变形（场插值，约 morph_s 秒流变到位）。

        连续拖动时从「当前画面上的场」继续追新目标，不会断档回跳。
        """
        if self._fld_view is None:
            self._pending = (t, rects)               # 首帧直接落定
            return
        self._fld_from = self._fld_view
        self._fld_to = t.field_.img
        self._morph_t0 = time.perf_counter()
        self._pending = (t, rects)

    def _commit(self, layer: WallpaperLayer, t: terrain.Terrain) -> None:
        # 落定帧必须带浪和活物：直接推裸底图会闪一帧无浪无活物的海面
        # （条带要等下一拍才贴上，2026-11-27 用户反馈「整体闪一下」）
        #
        # 而且不能整屏 set_image —— 整窗 InvalidateRect + UpdateWindow 会让
        # 分层壁纸窗口整面重新合成，实机上表现为**整体画面闪一下**。
        # 一开始只改了「带浪」没改「整屏推」，用户复测还在闪；
        # 现在和稳态一样切成差异条带推（_push_small）。
        if self._wcfg is not None:
            now = time.perf_counter()
            wave_i = int((now - self._t_start) * self.cfg.wave_fps)
            frame = waves.draw_wave_frame(t.small, t.field_, self._wcfg,
                                          wave_i % self.cfg.wave_frames,
                                          self._bayer)
            if self._cre:
                self._cre.draw(frame)
            self._push_small(layer, frame)
        else:
            self._push_small(layer, t.small)  # 首次：还没有浪配置
        self._rebuild_frames(t)
        self._fld_view = t.field_.img
        self._pending = None
        if not self._live.is_set():
            self.stats["terrain_ms"] = round(t.ms, 1)
            self.stats["strips"] = len(self._strips)
            log("scene", f"就绪 地形 {t.ms:.0f}ms 脏区 {len(self._strips)} 条 "
                         f"活物 {len(self._cre.entities) if self._cre else 0}")
            self._live.set()

    def _tick_morph(self, layer: WallpaperLayer) -> None:
        """变形期逐帧：场插值 + 弹性鼓包 → 现算地形 → 现算单帧浪 → 推差异条带。

        预览 GIF（preview/morph-A-liquid.gif）定稿的参数：
        缓动 easeOutCubic，出现时先鼓 ±5 码再两级摆动回弹。
        """
        t, rects = self._pending
        now = time.perf_counter()
        if self._fld_view is None:
            self._commit(layer, t)
            return
        t_frac = (now - self._morph_t0) / max(0.05, self.cfg.morph_s)
        if t_frac >= 1.0:
            self._commit(layer, t)
            return
        a = min(1.0, 1.0 - (1.0 - t_frac) ** 3)
        pulse = round(-5.0 * math.exp(-3.5 * t_frac) * math.cos(9.0 * t_frac))
        img = Image.blend(self._fld_from, self._fld_to, a)
        if pulse:
            lut = bytes(max(0, min(255, v + pulse)) for v in range(256))
            img = img.point(lut)
        f0 = t.field_
        fld = Field(img=img, cfg=f0.cfg, size=f0.size, gw=f0.gw, gh=f0.gh)
        T = terrain.compose(self._ocean, rects, self._tcfg, self._sand,
                            origin=(self.rect[0], self.rect[1]),
                            size=(self.rect[2] - self.rect[0],
                                  self.rect[3] - self.rect[1]),
                            fld=fld, prep=self._prep)
        wave_i = int((now - self._t_start) * self.cfg.wave_fps)
        frame = waves.draw_wave_frame(T.small, fld, self._wcfg,
                                      wave_i % self.cfg.wave_frames,
                                      self._bayer)
        if self._cre:
            self._cre.draw(frame)
            self._cre.update(1.0 / self.cfg.morph_fps)
        self._fld_view = img
        self._push_small(layer, frame)

    def _push_small(self, layer: WallpaperLayer, small: Image.Image) -> None:
        """把逻辑分辨率的整帧推上屏，只推与当前屏内容有差异的横条。

        为什么不能整屏 `set_image`：整窗 `InvalidateRect(None)` + `UpdateWindow`
        会让分层壁纸窗口整面重新合成，实机上表现为**整体画面闪一下**
        （2026-11-27 用户复测：液态变形与落定那一刻都能看到）。
        稳态只推条带，从来就不闪 —— 所以变形期和落定帧也切成条带。

        差异按行分带（行内再取列并集），一般只有沿岸十几条，
        比整屏 12MB memmove + 整面重绘都便宜。
        """
        blk = self.cfg.block
        prev = self._prev_small
        if prev is None or prev.size != small.size:
            layer.set_image(small.resize(
                (small.width * blk, small.height * blk), Image.NEAREST))
            self._prev_small = small
            return
        diff = ImageChops.difference(small, prev)
        box = diff.getbbox()
        if box is None:
            self._prev_small = small
            return
        l0, t0, r0, b0 = box
        patches = []
        y = t0
        while y < b0:
            while (y < b0
                   and diff.crop((l0, y, r0, y + 1)).getbbox() is None):
                y += 1
            if y >= b0:
                break
            y1 = y + 1
            while (y1 < b0
                   and diff.crop((l0, y1, r0, y1 + 1)).getbbox() is not None):
                y1 += 1
            sub = diff.crop((l0, y, r0, y1)).getbbox()
            x0, _, x1, _ = sub
            ax0, ax1 = l0 + x0, l0 + x1
            patches.append((
                small.crop((ax0, y, ax1, y1)).resize(
                    ((ax1 - ax0) * blk, (y1 - y) * blk), Image.NEAREST),
                (ax0 * blk, y * blk, ax1 * blk, y1 * blk)))
            y = y1
        if patches:
            layer.set_regions(patches)
        self._prev_small = small

    def _rebuild_frames(self, t: terrain.Terrain) -> None:
        cfg = self.cfg
        wcfg = waves.WaveConfig(frames=cfg.wave_frames,
                                travel_px=cfg.wave_travel,
                                width_px=cfg.wave_width,
                                alpha_edge=0.5)   # 对齐预览定稿（wave-A-内滩细浪.gif）
        self._wcfg = wcfg
        # 浪尾噪声整个生命周期只生成一次：每次重掷会让全部浪尾碎沫换图案，
        # 看起来像「浪刷新了」（2026-11-27 用户拍板修掉）
        if self._bayer is None or self._bayer.size != t.small.size:
            self._bayer = (waves._noise_full(*t.small.size)
                           if wcfg.alpha_edge > 0 else None)
        frames, strips = waves.build_frames(t.small, t.field_, wcfg, cfg.block,
                                            bayer=self._bayer)
        if frames:
            self._frames, self._strips = frames, strips
        else:
            # 没有陆地（图标还没整理过）→ 至少让海鸥和船动起来
            self._frames, self._strips = [t.small.copy()], []
        if self._cre is None:
            self._cre = creatures.CreatureLayer(t.small.size, t.field_,
                                                creatures.CreatureConfig(
                                                    gulls=cfg.gulls,
                                                    boats=cfg.boats))
        else:
            # 只刷新水道，活物位置与动画时钟保持连续（否则集体瞬移）
            self._cre.refresh(t.field_)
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
        self._prev_small = frame


__all__ = ["SceneConfig", "SceneRunner"]
