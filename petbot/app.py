"""Wires tray, hotkeys, preview, orchestrator and the over-threshold peek."""
from __future__ import annotations

import ctypes
import time
from pathlib import Path

from PySide6.QtCore import QFileInfo, QPoint, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileIconProvider, QMenu

from .config import load_settings, rules_fingerprint, save_settings
from .convert import categories
from .convert.bridge import ConvertBridge, find_cli
from .convert.ring import RingMenu
from .core.orchestrator import Orchestrator
from .desktop.scan import scan
from .desktop.win32defs import MONITORENUMPROC, MONITORINFO, kernel32, user32
from .fsops.undo import undo_last
from .scene.controller import SceneConfig, SceneRunner
from .ui.hotkey import HotkeyPoller
from .ui.preview_dialog import confirm_plan
from .ui.robot_window import RobotWindow
from .ui.tray import TrayController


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
        )
        self.bot.set_drag_end_callback(self._save_home)
        self.bot.set_context_menu_callback(self._show_pet_menu)
        self.orch = Orchestrator(self.settings, self.bot)
        self._last_peek = 0.0

        # ---- sea scene: same process as the pet (stage G) ----
        # SceneRunner 自己开线程建壁纸窗，所以这里只构造、延迟 start，
        # 不让首次建场的 ~100ms 卡住机器人第一帧。
        self.scene = SceneRunner(_primary_rect(), SceneConfig(),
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
        self.bridge = ConvertBridge(cli, conv_cfg.get("max_parallel", 2))
        self.bridge.progress.connect(self._guard(self._on_conv_progress))
        self.bridge.done.connect(self._guard(self._on_conv_done))
        self.bridge.failed.connect(self._guard(self._on_conv_failed))
        self.bot.set_drop_callback(self._guard(self._on_file_dropped))

        self.tray = TrayController(qapp, {
            key: self._guard(fn) for key, fn in {
                "summon": self.summon, "stop": self.stop,
                "undo": self.undo, "reset_home": self._reset_home,
                "scene_toggle": self.toggle_scene, "quit": self.quit,
            }.items()
        })
        self.hotkeys = HotkeyPoller({
            key: self._guard(fn) for key, fn in {
                "summon": self.summon, "stop": self.stop, "undo": self.undo,
            }.items()
        }, self.settings["hotkeys"])
        self.hotkeys.start()

        self.peek_timer = QTimer()
        self.peek_timer.setInterval(60_000)
        self.peek_timer.timeout.connect(self.peek)
        self.peek_timer.start()
        QTimer.singleShot(4000, self.peek)  # first check shortly after launch
        self._show_home()                   # live on the desktop from the start

    # ---------- always-on-desktop home position ----------
    def _default_home(self) -> tuple[int, int]:
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else None
        if geo is None:
            return 300, 500
        return (geo.right() - self.bot.width() // 2 - 24,
                geo.bottom() - self.bot.foot_offset - 8)

    def _show_home(self) -> None:
        home = self.settings["bot"].get("home")
        if (isinstance(home, list) and len(home) == 2
                and self._on_screen(int(home[0]), int(home[1]))):
            x, y = int(home[0]), int(home[1])
        else:
            x, y = self._default_home()
        self.bot.show_at(x, y)

    @staticmethod
    def _on_screen(x: int, y: int) -> bool:
        point = QPoint(x, y)
        return any(s.geometry().contains(point) for s in QGuiApplication.screens())

    def _ensure_visible(self) -> None:
        if not self.bot.isVisible():
            self._show_home()

    def _save_home(self, x: int, y: int) -> None:
        self.settings["bot"]["home"] = [x, y]
        save_settings(self.settings)
        print(f"[DeskPet] 新位置 {x},{y}")

    def _reset_home(self) -> None:
        self.settings["bot"].pop("home", None)
        save_settings(self.settings)
        x, y = self._default_home()
        self.bot.show_at(x, y)
        self.bot.set_bubble("回到默认位置")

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

    def _show_pet_menu(self, x: int, y: int) -> None:
        """Right-click on the robot itself - same powers as the tray icon."""
        menu = QMenu()
        running = self.orch.running
        for label, fn, enabled in (
            ("整理桌面…", self.summon, not running),
            ("停止整理", self.stop, running),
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
        if self.orch.running or not self.settings.get("peek_enabled", True):
            return
        cooldown = self.settings.get("peek_cooldown_hours", 6) * 3600
        if time.time() - self._last_peek < cooldown:
            return
        plan = scan(self.settings, want_icons=False)
        threshold = self.settings.get("threshold", 30)
        if plan.count <= threshold:
            return
        self._last_peek = time.time()
        self._ensure_visible()
        self.bot.set_bubble(f"桌面有 {plan.count} 个文件了")
        self.bot.play("peek", 3000)

    def quit(self) -> None:
        self._scene_stop()          # 壁纸窗必须随进程一起撤掉
        self.tray.hide()
        self.qapp.quit()


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from .desktop.win32defs import set_dpi_awareness

    set_dpi_awareness()
    # Single instance: keep the handle alive for the process lifetime.
    mutex = kernel32.CreateMutexW(None, True, "DeskPet_SingleInstance_v1")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return 0
    qapp = QApplication([])
    qapp.setQuitOnLastWindowClosed(False)
    app = DeskPetApp(qapp)
    result = qapp.exec()
    kernel32.CloseHandle(mutex)
    return result
