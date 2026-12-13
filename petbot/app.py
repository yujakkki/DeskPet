"""Wires tray, preview, orchestrator and the periodic tidy reminder."""
from __future__ import annotations

import ctypes
import threading
import time
import webbrowser
from pathlib import Path

from PySide6.QtCore import QFileInfo, QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileIconProvider, QMenu

from .config import load_settings, rules_fingerprint, save_settings
from .convert import categories
from .convert.bridge import ConvertBridge, find_cli
from .convert.ring import RingMenu
from .core.orchestrator import Orchestrator
from .desktop.scan import scan
from .desktop.win32defs import (MONITORENUMPROC, MONITORINFO,
                                is_fullscreen_active, kernel32, user32)
from .fsops.undo import undo_last
from .scene.controller import SceneConfig, SceneRunner
from .ui.preview_dialog import confirm_plan
from .ui.robot_window import RobotWindow
from .ui.tray import TrayController
from . import applog, autostart, updater
from .update import check as check_update
from .update import pack_urls, pick_pack
from .update import repo_of as update_repo


def _primary_rect() -> tuple[int, int, int, int]:
    """主屏物理矩形。与 tools/probe_wallpaper_layer 同一套枚举算法，
    保证壁纸层坐标和 SceneRunner 的图标过滤用同一个原点。"""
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


class _UpdateBridge(QObject):
    """更新检查/下载跑在后台线程，结果用信号切回主线程（QTimer 不能跨线程用）。"""

    done = Signal(object, bool)          # (Update|None, manual)
    dl_progress = Signal(float, str)     # (0..1, 提示文字)
    dl_done = Signal(str)                # "" = 成功，否则是失败原因


class DeskPetApp:
    def __init__(self, qapp, settings: dict | None = None):
        self.qapp = qapp
        self.settings = settings or load_settings()
        bot_cfg = self.settings["bot"]
        self.bot = RobotWindow(
            scale=bot_cfg["scale"],
            speed=bot_cfg["speed_px_per_sec"],
            frame_ms=bot_cfg["frame_ms"],
            idle_frame_ms=bot_cfg.get("idle_frame_ms", 260),
            skin=bot_cfg.get("skin", "saucer"),
        )
        self.bot.set_drag_end_callback(self._save_home)
        self.bot.set_context_menu_callback(self._show_pet_menu)
        self.orch = Orchestrator(self.settings, self.bot,
                                 home_provider=self._home_foot)

        # ---- wallpaper scene: same process as the pet (stage G) ----
        # SceneRunner 自己开线程建壁纸窗，所以这里只构造、延迟 start，
        # 不让首次建场的 ~100ms 卡住机器人第一帧。
        # 主题来自 设置→桌面壁纸（settings.scene.theme，默认海岛）。
        from .scene.theme import ALIASES as _THEME_ALIASES
        _tid = self.settings.get("scene", {}).get("theme", "open-01")
        self.scene = SceneRunner(
            _primary_rect(),
            SceneConfig(theme_id=_THEME_ALIASES.get(_tid, _tid)),
            on_error=self._on_scene_error)
        self.scene_enabled = bool(self.settings.get("scene", {}).get("enabled", True))
        if self.scene_enabled:
            QTimer.singleShot(300, self._scene_start)

        # ---- format conversion ring ----
        conv_cfg = self.settings.get("convert", {})
        self._ring_overrides = conv_cfg.get("ring") or {}
        self._pending_path: str | None = None
        self.ring = RingMenu()
        self.ring.picked.connect(self._guard(self._on_ring_picked))
        cli = find_cli(conv_cfg.get("filee_dir"))
        self.bridge = ConvertBridge(cli, conv_cfg.get("max_parallel", 2),
                                    conv_cfg.get("output_dir") or "")
        self.bridge.progress.connect(self._guard(self._on_conv_progress))
        self.bridge.done.connect(self._guard(self._on_conv_done))
        self.bridge.failed.connect(self._guard(self._on_conv_failed))
        self.bot.set_drop_callback(self._guard(self._on_file_dropped))

        self.tray = TrayController(qapp, {
            key: self._guard(fn) for key, fn in {
                "summon": self.summon, "stop": self.stop,
                "undo": self.undo, "reset_home": self._reset_home,
                "settings": self.open_settings, "feedback": self.open_feedback,
                "update": self.open_update, "pan": self.open_update_page,
                "scene_toggle": self.toggle_scene, "quit": self.quit,
            }.items()
        })
        self.peek_timer = QTimer()
        self.peek_timer.setInterval(60_000)
        self.peek_timer.timeout.connect(self.peek)
        self.peek_timer.start()
        QTimer.singleShot(4000, self.peek)  # first check shortly after launch

        # ---- fullscreen pause: 游戏 / 全屏视频 / 演示期间收起桌宠 ----
        # 海景那边由 SceneRunner 自己查同一个状态，两边各停各的。
        self._fs_paused = False
        self._fs_timer = QTimer()
        self._fs_timer.setInterval(1000)
        self._fs_timer.timeout.connect(self._guard(self._fullscreen_check))
        self._fs_timer.start()

        # ---- 更新推送（默认开：启动 15s 后一次，之后每 check_hours 小时）----
        self._update_info = None            # update.Update
        self._update_busy = False
        self._dl_busy = False
        self._update_failed = False
        self._retry_attempt = 0
        self._retry_pending = False
        self._applied = ""                  # 已装好的新版本号（待重启）
        self._update_bridge = _UpdateBridge()
        self._update_bridge.done.connect(self._guard(self._on_update_checked))
        self._update_bridge.dl_progress.connect(self._guard(self._on_dl_progress))
        self._update_bridge.dl_done.connect(self._guard(self._on_dl_done))
        upd = self.settings.get("update") or {}
        if upd.get("enabled", True) and update_repo(self.settings):
            QTimer.singleShot(15_000, self._guard(self.check_updates))
            hours = float(upd.get("check_hours", 24) or 24)
            self._update_timer = QTimer()
            self._update_timer.setInterval(int(hours * 3_600_000))
            self._update_timer.timeout.connect(self._guard(self.check_updates))
            self._update_timer.start()
        self._sync_autostart()              # 文件夹被挪动过也能修正自启路径
        self._show_home()                   # live on the desktop from the start
        QTimer.singleShot(700, self._greet)  # 开机出现后报到：<角色名>报道！

    # ---------- fullscreen pause ----------
    def _fullscreen_check(self) -> None:
        """有全屏应用 → 收起桌宠并停掉 60Hz 重绘；退出全屏放回原位。

        整理中不打断：行走靠 `_tick` 推进，停了会让整理卡在半路。
        """
        active = is_fullscreen_active()
        if active == self._fs_paused:
            return
        if active and self.orch.running:
            return                      # 下一拍再判断，整理完再收
        self._fs_paused = active
        self.bot.set_paused(active)

    # ---------- update push ----------
    def check_updates(self, manual: bool = False) -> None:
        """后台查 GitHub Releases；结果走信号回主线程。"""
        if self._update_busy:
            if manual:
                self.bot.set_bubble("正在检查更新…")
            return
        if not update_repo(self.settings):
            if manual:
                self.bot.set_bubble("还没配置仓库")
            return
        self._update_busy = True
        if manual:
            self.tray.set_label("update", "检查更新中…")

        def work():
            info = None
            try:
                info = check_update(self.settings)
            except Exception as exc:      # 网络错误一律当没更新，但必须回主线程收尾
                print(f"[DeskPet] 更新检查失败：{exc}")
                applog.log("update", f"检查失败：{exc}")
            finally:
                self._update_busy = False
            self._update_bridge.done.emit(info, manual)

        threading.Thread(target=work, daemon=True, name="UpdateCheck").start()

    def _on_update_checked(self, info, manual: bool) -> None:
        if self._applied:                   # 已装好只等重启，别再喊一遍
            return
        if info:
            self._update_info = info
            tag = info.version
            self.tray.set_label("update", f"下载新版本 {tag}")
            self._show_pan()
            if manual:
                self._retry_attempt = 0
                # 手动检查时直接给下载选项；自动检查只冒泡，不弹窗打断。
                from .ui.update_dialog import ask_download
                if ask_download(tag):
                    self.open_update()
                return
            self.bot.set_bubble(f"有新版本 {tag}")
            self.bot.play("peek", 2200)
            return
        if manual:
            self.bot.set_bubble("已经是最新")
            self.tray.set_label("update", "检查更新")

    def open_update(self) -> None:
        """托盘/右键「下载新版本」：下载落地 → 问重启；失败转网页下载。"""
        if self._applied:
            self._prompt_restart()
            return
        if self._dl_busy:
            self.bot.set_bubble("正在下载…")
            return
        if self._update_info is None:
            self.check_updates(manual=True)
            return
        if self._update_failed:
            # 失败后再点更新 = 重试，绝不自动跳网页。跳网页只能走托盘「网页下载」。
            self._retry_attempt = 0
            self._start_download()
            return
        self._start_download()

    def open_update_page(self) -> None:
        """托盘「网页下载」：只有用户明确点这一项才打开夸克/发布页。"""
        info = self._update_info
        url = (info.pan or info.page) if info else ""
        if url:
            webbrowser.open(url)

    def _show_pan(self) -> None:
        info = self._update_info
        self.tray.set_visible("pan", bool(info and (info.pan or info.page)))

    def _start_download(self) -> None:
        upd = self._update_info
        pack = pick_pack(upd)
        if pack is None:                    # 清单里没有可校验的包：别裸下
            self._on_dl_done("清单里没有可校验的更新包")
            return
        urls = pack_urls(pack, upd)
        self._dl_busy = True
        self._update_failed = False
        self.bot.set_progress(0.0)
        self.bot.set_bubble("下载 0%")
        self.bot.play("peek", 900)

        def work():
            err = ""
            try:
                updater.install(pack, urls, upd.version,
                                progress=self._update_bridge.dl_progress.emit)
            except Exception as exc:        # noqa: BLE001 - 失败降到网页下载
                err = str(exc) or type(exc).__name__
            self._dl_busy = False
            self._update_bridge.dl_done.emit(err)

        threading.Thread(target=work, daemon=True, name="UpdateInstall").start()

    def _on_dl_progress(self, frac: float, text: str) -> None:
        self.bot.set_progress(frac)
        self.bot.set_bubble(text)

    def _on_dl_done(self, err: str) -> None:
        self.bot.set_progress(None)
        if err:
            self._update_failed = True
            applog.log("update", f"下载/安装失败：{err}")
            print(f"[DeskPet] 更新失败：{err}")
            self.bot.set_bubble("更新失败，稍后自动重试")
            self.bot.play("bump", 1800)
            self._show_pan()
            self._schedule_retry()
            return
        self._update_failed = False
        self._retry_attempt = 0
        self._retry_pending = False
        self.tray.set_visible("pan", False)
        self._applied = self._update_info.version
        self.bot.set_bubble(f"{self._applied} 已装好")
        self.tray.set_label("update", f"重启到 {self._applied}")
        self._prompt_restart()

    def _schedule_retry(self) -> None:
        """失败后自动重试：5/10/20/40/60 秒退避，之后每 60 秒，直到成功。"""
        if self._retry_pending or not self._update_info or self._applied:
            return
        delay = (5, 10, 20, 40, 60)[min(self._retry_attempt, 4)]
        self._retry_attempt += 1
        self._retry_pending = True
        self.tray.set_label("update", f"{delay}s 后重试")
        self.bot.set_bubble(f"更新失败，{delay}s 后重试")
        QTimer.singleShot(delay * 1000, self._guard(self._retry_update))

    def _retry_update(self) -> None:
        self._retry_pending = False
        if self._applied:
            return
        if self._dl_busy or self._update_busy:
            # 正在别的下载/检查里，别把重试链断掉，3 秒后再来。
            QTimer.singleShot(3_000, self._guard(self._retry_update))
            return
        upd = self._update_info
        if upd is None or pick_pack(upd) is None:
            # 清单或包不对：重新拉清单，10 秒后再试。
            self._update_info = None
            self.check_updates(manual=False)
            self._retry_pending = True
            QTimer.singleShot(10_000, self._guard(self._retry_update))
            return
        self._start_download()
        self.bot.play("peek", 2000)

    def _prompt_restart(self) -> None:
        from .ui.update_dialog import ask_restart

        if ask_restart(self._applied):
            self._restart()

    def _restart(self) -> None:
        """拉起新版（新进程自己等单实例锁释放），旧进程退出。"""
        if not updater.schedule_restart():
            self.bot.set_bubble("重启失败，手动开吧")
            return
        self.quit()

    # ---------- settings window ----------
    def open_settings(self) -> None:
        """单例设置窗：已开着就前置，不重复建。"""
        if not hasattr(self, "_settings_win") or self._settings_win is None:
            from .ui.settings_window import SettingsWindow
            self._settings_win = SettingsWindow(self)
        self._settings_win.show()
        self._settings_win.raise_()
        self._settings_win.activateWindow()

    # ---------- always-on-desktop home position ----------
    def _default_home(self) -> tuple[int, int]:
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else None
        if geo is None:
            return 300, 500
        dpr = float(screen.devicePixelRatio())
        # 返回物理像素脚点；RobotWindow._place 再除以 dpr 落到 Qt 逻辑窗口。
        return (round(geo.right() * dpr - self.bot._sprite_w / 2 - 24 * dpr),
                round(geo.bottom() * dpr - self.bot.foot_offset * dpr - 8 * dpr))

    def _home_foot(self) -> tuple[int, int]:
        """常驻位置：拖动保存过的 home，否则主屏右下角。坐标一律物理像素。"""
        home = self.settings["bot"].get("home")
        if isinstance(home, list) and len(home) == 2:
            x, y = int(home[0]), int(home[1])
            if self.settings["bot"].get("home_v") != 2:
                # 1.2.3 及以前存的是 Qt 逻辑坐标，先换算成物理像素。
                screen = QGuiApplication.primaryScreen()
                dpr = float(screen.devicePixelRatio()) if screen else 1.0
                x, y = round(x * dpr), round(y * dpr)
            if self._on_screen(x, y):
                return x, y
        return self._default_home()

    def _show_home(self) -> None:
        x, y = self._home_foot()
        self.bot.show_at(x, y)

    def _greet(self) -> None:
        """角色出现 / 切换时报到：优先用皮肤的 bubbles.greet，否则 <角色名>报道！"""
        from .ui import sprites as _sp
        name = getattr(self.bot, "_skin", "")
        meta = _sp.skin_meta(name)
        label = meta.get("label") or name
        line = (meta.get("bubbles") or {}).get("greet")
        self.bot.set_bubble(line or f"{label}报道！")
        if _sp.has_state("intro"):
            # 有开场动画的皮肤（Not Gwen 36 帧）先播完再进待机
            self.bot.play("intro",
                          _sp.state_frames("intro") * _sp.frame_ms("intro"))

    @staticmethod
    def _on_screen(x: int, y: int) -> bool:
        """x/y 是物理像素；QScreen.geometry() 是逻辑像素，要乘回 dpr。"""
        for s in QGuiApplication.screens():
            g = s.geometry()
            d = float(s.devicePixelRatio())
            if (g.left() * d <= x <= (g.right() + 1) * d
                    and g.top() * d <= y <= (g.bottom() + 1) * d):
                return True
        return False

    def _ensure_visible(self) -> None:
        if not self.bot.isVisible():
            self._show_home()

    def _save_home(self, x: int, y: int) -> None:
        self.settings["bot"]["home"] = [x, y]     # 物理像素
        self.settings["bot"]["home_v"] = 2
        save_settings(self.settings)
        print(f"[DeskPet] 新位置 {x},{y}")

    def _reset_home(self) -> None:
        if self.orch.running:
            self.bot.set_bubble("正在整理中…")
            return
        self.settings["bot"].pop("home", None)
        self.settings["bot"].pop("home_v", None)
        save_settings(self.settings)
        x, y = self._default_home()
        self.bot.set_bubble("回到默认位置")
        if self.bot.isVisible():
            self.bot.walk_to(x, y)      # 走过去，不瞬移
        else:
            self.bot.show_at(x, y)

    # ---------- sea scene switch ----------
    def _on_scene_error(self, msg: str) -> None:
        """SceneRunner 的回调跑在场景线程里，Qt 调用必须切回主线程。"""
        def show(m=msg):
            self.bot.set_bubble(m[:14])
            self.bot.play("bump", 1600)
        QTimer.singleShot(0, show)

    def _scene_start(self) -> None:
        if self.scene.running:
            return
        if not self.scene.start():
            self._on_scene_error("海景没能上屏")
            return
        self._sync_scene_menu()

    def _scene_stop(self) -> None:
        if not self.scene.running:
            return
        self.scene.stop(timeout=2.0)   # join：撤除壁纸窗后再往下走
        self._sync_scene_menu()

    def toggle_scene(self) -> None:
        if self.scene.running:
            self._scene_stop()
        else:
            self._scene_start()

    def _sync_scene_menu(self) -> None:
        self.tray.set_label(
            "scene_toggle", "关闭海景" if self.scene.running else "开启海景")

    # ---------- bug feedback ----------
    def open_feedback(self) -> None:
        """右键 / 托盘「反馈 bug」：弹对话框，写完描述直接发到作者邮箱。"""
        from .ui.feedback_dialog import FeedbackDialog

        if getattr(self, "_feedback_win", None) is None:
            self._feedback_win = FeedbackDialog(self)
        self._feedback_win.refresh()
        self._feedback_win.show()
        self._feedback_win.raise_()
        self._feedback_win.activateWindow()

    def _show_pet_menu(self, x: int, y: int) -> None:
        """Right-click on the robot itself - same powers as the tray icon."""
        menu = QMenu()
        running = self.orch.running
        if self._applied:
            upd_label = f"重启到 {self._applied}"
        elif self._update_info:
            upd_label = f"下载新版本 {self._update_info.version}"
        else:
            upd_label = "检查更新"
        for label, fn, enabled in (
            ("整理桌面…", self.summon, not running),
            ("停止整理", self.stop, running),
            ("设置…", self.open_settings, True),
            ("反馈 bug", self.open_feedback, True),
            (upd_label, self.open_update, True),
            ("撤销上一批", self.undo, True),
            ("关闭海景" if self.scene.running else "开启海景",
             self.toggle_scene, True),
            ("回到默认位置", self._reset_home, not running),
            ("退出", self.quit, True),
        ):
            action = menu.addAction(label, self._guard(fn))
            action.setEnabled(enabled)
        hint = menu.addAction("右键拖动可换位置")
        hint.setEnabled(False)
        # Defer: opening a modal menu inside the mouse handler nests a second
        # event loop and can swallow the release on some Qt builds.
        QTimer.singleShot(0, lambda: menu.exec(QPoint(x, y)))

    # ---------- format conversion ring ----------
    def _on_file_dropped(self, path: str, gx: int, gy: int) -> None:
        if self.orch.running:
            self.bot.set_bubble("先让我整理完")
            return
        if self.bridge.busy():
            self.bot.set_bubble("等我转完这个")
            return
        name = Path(path).name
        found = categories.resolve(name)
        if found is None:
            ext = categories.ext_of(name) or "这个"
            self.bot.set_bubble(f"{ext[:6]} 不会转")
            self.bot.play("bump", 1600)
            return
        if not self.bridge.available():
            self.bot.set_bubble("找不到 Filee")
            self.bot.play("bump", 1600)
            return
        cat, ext = found
        targets = categories.targets_for(name, self._ring_overrides)
        if not targets:
            self.bot.set_bubble("没得转")
            return
        self._pending_path = path
        self._ring_pos = (gx, gy)
        self.bot.play("peek", 900)          # look at the file, like the prototype
        self.ring.open_at(gx, gy, name, targets, cat.color,
                          note=f"源格式 {ext.upper()} 已排除")

    def _on_ring_picked(self, target: str) -> None:
        path = self._pending_path
        if not path:
            return
        if target == categories.PDF_OPS:
            ops = list(categories.CATEGORIES["pdf"].op_presets)
            gx, gy = self._ring_pos
            self.ring.open_at(gx, gy, Path(path).name, ops,
                              categories.CATEGORIES["pdf"].color, note="选一个 PDF 工具")
            return
        self._start_convert(path, target)

    def _start_convert(self, path: str, target: str) -> None:
        self._pending_path = None
        icon = QFileIconProvider().icon(QFileInfo(path))
        self.bot.set_carry(icon)
        self.bot.anim.set_state("carry")
        self.bot.set_progress(0.0)
        self.bot.set_bubble("")
        if not self.bridge.convert(path, target):
            self.bot.set_progress(None)
            self.bot.set_carry(None)
            self.bot.anim.set_state("idle")

    def _on_conv_progress(self, source: str, fraction: float) -> None:
        self.bot.set_progress(fraction)

    def _on_conv_done(self, source: str, outputs: list, notice: str) -> None:
        self.bot.set_progress(None)
        self.bot.set_carry(None)
        self.bot.play("put", 600)
        if outputs:
            first = Path(outputs[0])
            text = f"{first.suffix.lstrip('.').upper()} 好了"
            if len(outputs) > 1:
                text = f"{len(outputs)} 个 好了"
            if notice:
                text = "转好了(没变小)" if "smaller" in notice.lower() else text
        else:
            text = "转好了"
        self.bot.set_bubble(text)
        if outputs:
            self._after_convert(outputs)

    def _after_convert(self, outputs: list) -> None:
        """完成动作（2026-11-28 用户定）：转换完打开输出目录 / 什么都不做。"""
        if self.settings.get("convert", {}).get("after_finish", "open") != "open":
            return
        try:
            import os
            os.startfile(str(Path(outputs[0]).parent))   # noqa: S606 - 资源管理器
        except OSError:
            pass

    def _on_conv_failed(self, source: str, message: str) -> None:
        self.bot.set_progress(None)
        self.bot.set_carry(None)
        self.bot.play("bump", 2000)
        self.bot.set_bubble(message[:12])

    @staticmethod
    def _guard(fn):
        """An unexpected error barks a bubble but never kills the pet."""
        def wrapped(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                print(f"[DeskPet] {fn.__name__}: {type(exc).__name__}: {exc}")
        return wrapped

    def summon(self) -> None:
        if self.orch.running:
            self.bot.set_bubble("正在整理中…")
            return
        plan = scan(self.settings)
        if not plan.count:
            # Nothing to carry, but the desktop itself may still be untidy.
            # Run it through the same routine: the bot walks over and pushes
            # the strays into columns instead of everything snapping at once.
            self._run_plan(plan)
            return

        confirmed = self.settings.get("preview_confirmed_fingerprint", "")
        if confirmed != plan.fingerprint:
            if not confirm_plan(plan):
                return
            self.settings["preview_confirmed_fingerprint"] = plan.fingerprint
            save_settings(self.settings)

        self._run_plan(plan)

    def _run_plan(self, plan) -> None:
        # A drag during a pick/carry would strand the orchestrator's callback.
        self.bot.draggable = False
        # 全屏暂停里被叫起来干活：必须恢复 tick，行走靠它推进
        self._fs_paused = False
        self.bot.set_paused(False)
        self.orch.run(plan, on_done=self._report)

    def _report(self, info: dict) -> None:
        self.bot.draggable = True
        if info["stopped"]:
            self.bot.set_bubble("已收工")
            return
        bits = []
        if info["moved"]:
            bits.append(f"搬 {info['moved']}")
        if info.get("tidied"):
            bits.append(f"摆 {info['tidied']}")
        self.bot.set_bubble(" · ".join(bits) if bits else "桌面已经很整齐")

    def stop(self) -> None:
        if self.orch.running:
            self.orch.request_stop()

    def undo(self) -> None:
        try:
            result = undo_last()
        except (ValueError, FileNotFoundError) as exc:
            self._ensure_visible()
            self.bot.set_bubble(str(exc)[:28])
            self.bot.play("bump", 1800)
            return
        self._ensure_visible()
        self.bot.set_bubble(f"已还原 {result['undone']} 个")
        self.bot.play("peek", 2200)

    def peek(self) -> None:
        """周期提醒（2026-11-28 用户定：不再数文件个数，改成每天/每周）。"""
        if self.orch.running:
            return
        secs = {"off": 0, "daily": 86_400, "weekly": 604_800}.get(
            self.settings.get("peek_period", "daily"), 86_400)
        if secs <= 0:
            return
        last = float(self.settings.get("peek_last_ts", 0))
        if last <= 0:                      # 首次运行只记时，不打扰
            self.settings["peek_last_ts"] = time.time()
            save_settings(self.settings)
            return
        if time.time() - last < secs:
            return
        self.settings["peek_last_ts"] = time.time()
        save_settings(self.settings)
        self._ensure_visible()
        self.bot.set_bubble("该收拾一下桌面了")
        self.bot.play("peek", 3000)

    def _scene_switch_theme(self, theme_id: str) -> None:
        """设置页选了新主题：停旧线程（join 撤壁纸窗）→ 换新 SceneRunner。

        必须整个换 Runner 而不是改 cfg —— 主题参数（地形/月球段）在
        Runner 构造时一次性落进 cfg，中途换主题等于换一套参数。
        """
        from .scene.theme import ALIASES as _THEME_ALIASES
        tid = _THEME_ALIASES.get(theme_id, theme_id)
        if getattr(self.scene.cfg, "theme_id", None) == tid:
            return
        was_running = self.scene.running or self.scene_enabled
        self._scene_stop()
        self.scene = SceneRunner(_primary_rect(),
                                 SceneConfig(theme_id=tid),
                                 on_error=self._on_scene_error)
        if was_running:
            QTimer.singleShot(300, self._scene_start)
            self.bot.set_bubble("换壁纸喽")

    # ---------- settings hot apply ----------
    def apply_settings(self) -> None:
        """把 settings 里能热应用的项推给运行中的部件（写盘由保存按钮负责）。"""
        bot_cfg = self.settings.get("bot", {})
        self.bot.speed = float(bot_cfg.get("speed_px_per_sec", self.bot.speed))
        self.bot.set_scale(int(bot_cfg.get("scale", self.bot.scale)))
        skin = bot_cfg.get("skin", "saucer")
        if getattr(self.bot, "_skin", skin) != skin:
            self.bot.set_skin(skin)
            self.tray.set_icon()
            self._greet()          # 切换角色后报到
        conv = self.settings.get("convert", {})
        self.bridge.output_dir = conv.get("output_dir") or ""
        theme = self.settings.get("scene", {}).get("theme")
        if theme:
            self._scene_switch_theme(theme)
        self._sync_autostart()

    def _sync_autostart(self) -> None:
        want = bool((self.settings.get("app") or {}).get("autostart", False))
        try:
            autostart.set_enabled(want)
        except Exception as exc:
            applog.log("app", f"开机自启设置失败：{exc}")
            if want:
                self.bot.set_bubble("开机自启设置失败")

    def save_settings_now(self) -> None:
        save_settings(self.settings)
        self.apply_settings()

    def quit(self) -> None:
        self._scene_stop()          # 壁纸窗必须随进程一起撤掉
        self.tray.hide()
        self.qapp.quit()


def main(retries: int = 0) -> int:
    from PySide6.QtWidgets import QApplication

    from .desktop.win32defs import set_dpi_awareness

    set_dpi_awareness()
    # Single instance: keep the handle alive for the process lifetime.
    # 自动更新重启时旧进程还没放锁，retries 会重试几秒等它退出。
    mutex = None
    for i in range(retries + 1):
        handle = kernel32.CreateMutexW(None, True, "DeskPet_SingleInstance_v1")
        if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            mutex = handle
            break
        kernel32.CloseHandle(handle)
        if i < retries:
            time.sleep(0.1)
    if mutex is None:
        return 0
    qapp = QApplication([])
    qapp.setQuitOnLastWindowClosed(False)
    app = DeskPetApp(qapp)
    result = qapp.exec()
    kernel32.CloseHandle(mutex)
    return result
