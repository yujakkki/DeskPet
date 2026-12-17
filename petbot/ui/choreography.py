"""One file's performance: walk -> pick (file moves NOW) -> carry icon -> drop.

The real file is moved the instant the bot picks it up. The desktop icon
therefore vanishes at that moment; what travels with the bot is the file's
real system icon painted on its own independent layer, so it never snaps to
the Explorer grid.斜线还是直线都不受网格影响。
"""
from __future__ import annotations

from PIL import ImageGrab
from PySide6.QtCore import QFileInfo, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QImage, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QFileIconProvider, QWidget

from ..desktop import zorder
from ..desktop.wallpaper_layer import current_layer
from ..desktop.win32defs import SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, user32


class PatchCover(QWidget):
    """目标格上的临时背景补丁：拿起点把目标格盖住，落点才露出来。

    Explorer 没有单独隐藏一个桌面图标的手段：位置一写过去那一格立刻可见。
    为了兑现「落点之前目标格不许出现图标」，在拿起点先截一块背景盖住目标格，
    `put` 动画结束时撤掉，图标才露出来。
    """

    def __init__(self) -> None:
        super().__init__(None)
        self._pm: QPixmap | None = None
        self._rect: tuple[int, int, int, int] | None = None
        self._dpr = 1.0
        self._live = False
        """目标格确实露在桌面上的时候才跟海景实时帧；被窗口盖住时保持静态。"""
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        # 半透明背景：窗口第一次绘制前是透明的，不会闪黑块。
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._refresh)

    def paintEvent(self, _event) -> None:
        if self._pm is not None:
            painter = QPainter(self)
            painter.drawPixmap(0, 0, self._pm)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _refresh(self) -> None:
        """从海景画布取当前像素：地形从海底变沙滩时补丁跟着变。"""
        if not self._live or self._rect is None:
            return
        layer = current_layer()
        if layer is None:
            return
        data = layer.snapshot(self._rect)
        if not data:
            return
        left, top, right, bottom = self._rect
        bw, bh = right - left, bottom - top
        qimg = QImage(data, bw, bh, bw * 4, QImage.Format_ARGB32).copy()
        self._pm = QPixmap.fromImage(qimg)
        self._pm.setDevicePixelRatio(self._dpr)
        self.update()

    def cover(self, rect: tuple[int, int, int, int], below_hwnd: int) -> bool:
        """截 `rect` 处的背景铺上来；截不到就返回 False（退回旧行为）。

        只截主屏：`ImageGrab(all_screens=True)` 的 bbox 在多屏下和图标坐标
        对不上（实测截到了另一块屏）。目标格不在主屏时宁可不盖，也不盖错。
        """
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        if rect[0] < 0 or rect[1] < 0 or rect[2] > sw or rect[3] > sh:
            return False
        try:
            img = ImageGrab.grab(bbox=rect).convert("RGB")
        except Exception as exc:
            print(f"[DeskPet] 目标格背景补丁截取失败: {type(exc).__name__}: {exc}")
            return False
        w, h = img.size
        # 目标格被别的窗口盖住时不能换成海景像素，否则会在窗口上挖一个洞；
        # 只有截图和海景画布对得上（确实露在桌面上）才启用实时帧。
        self._live = False
        layer = current_layer()
        if layer is not None:
            snap = layer.snapshot(rect)
            if snap:
                i = ((h // 2) * w + w // 2) * 4
                cr, cg, cb = img.getpixel((w // 2, h // 2))
                if (abs(snap[i + 2] - cr) <= 16 and abs(snap[i + 1] - cg) <= 16
                        and abs(snap[i] - cb) <= 16):
                    self._live = True
        if not self._live:
            # 截到的不是桌面海景（被窗口盖住 / 桌面正在重绘），宁可不盖。
            # 以前这里照旧 show，静态截图里夹着机器人或空白，就是实机看到的白块。
            return False
        qimg = QImage(img.tobytes("raw", "RGB"), w, h, w * 3,
                      QImage.Format_RGB888).copy()
        self._pm = QPixmap.fromImage(qimg)
        scr = QGuiApplication.primaryScreen()
        self._dpr = float(scr.devicePixelRatio()) if scr else 1.0
        self._pm.setDevicePixelRatio(self._dpr)
        self._rect = rect
        # rect 是物理像素；Qt 的 setGeometry 是逻辑像素。
        self.setGeometry(round(rect[0] / self._dpr), round(rect[1] / self._dpr),
                         max(1, round(w / self._dpr)),
                         max(1, round(h / self._dpr)))
        self.show()
        if below_hwnd:
            # 压在机器人下面：它走到目标格时脚和身体不能被补丁盖住。
            user32.SetWindowPos(
                int(self.winId()), int(below_hwnd), 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        else:
            # 没有机器人可压时就贴桌面：补丁同样不许盖到应用窗口上。
            zorder.ensure_above_desktop(int(self.winId()))
        # 立刻同步画一遍：接下来 apply_move 会阻塞事件循环（最多 800ms），
        # 不先画的话窗口会以未绘制状态停在那里，看起来就是一块黑屏。
        self.repaint()
        self._timer.start()   # 之后跟着海景画布实时刷新
        return True


class Choreographer:
    """Drives the bot widget; never performs file IO itself.

    `perform_move(item, done)` is injected by the orchestrator.
    """

    def __init__(self, bot, settings: dict, perform_move,
                 folder_feet: dict[str, tuple[int, int]]):
        self.bot = bot
        self.settings = settings
        self.perform_move = perform_move
        self.folder_feet = folder_feet
        self._provider = QFileIconProvider()
        self._cover: PatchCover | None = None
        # 整理流程提速：走路 ×1.6（搬运动作本身的提速在 skin.json 里，2026-12-12 用户定）
        self.bot.speed = self.bot.speed * 1.6

    def _fallback_foot(self) -> tuple[int, int]:
        return (1180, 700)

    # 桌面图标 76×52，取半宽做「站到旁边」的基准
    ICON_HALF_W = 38
    STAND_GAP = 4

    def _beside(self, foot: tuple[int, int]) -> tuple[int, int]:
        """站到图标旁边而不是图标身上（2026-12-12 用户定）。

        屏幕左半边的图标 → 宠物站它右侧；右半边 → 站左侧，永远朝屏幕中间让，
        图标不会被身体压住，宠物也不会被顶到屏幕外。
        """
        sw = QGuiApplication.primaryScreen().geometry().width()
        dx = self.bot.stand_offset()
        x = foot[0] + dx if foot[0] < sw / 2 else foot[0] - dx
        return (round(x), foot[1])

    def icon_for(self, path) -> QIcon:
        """Real system icon for a desktop item (used by the tidy gesture).

        QFileIconProvider only yields a 32px bitmap for a .lnk, which turns to
        mush once blown up to the carried size. A shortcut displays its
        target's icon anyway, so resolve the target first and take its
        full-size glyph.
        """
        if str(path).lower().endswith(".lnk"):
            target = QFileInfo(str(path)).symLinkTarget()
            if target and QFileInfo(target).exists():
                return self._provider.icon(QFileInfo(target))
        return self._provider.icon(QFileInfo(str(path)))

    def carry(self, item, done) -> None:
        # Grab the icon BEFORE the file is moved away (path no longer exists).
        icon = self._provider.icon(QFileInfo(str(item.src)))
        icon_foot = item.foot or self._fallback_foot()
        foot = self._beside(icon_foot)
        self.bot.set_bubble("")
        self.bot.walk_to(foot[0], foot[1], face_to=icon_foot[0],
                         on_arrive=lambda: self.bot.play(
                             "pick", 200, lambda: self._picked(item, icon, done)
                         ))

    def _picked(self, item, icon, done) -> None:
        self.bot.set_carry(icon)
        # The real move happens here - desktop icon disappears at pick-up.
        self.perform_move(item, lambda: self._walk_to_folder(item, done))

    def _walk_to_folder(self, item, done) -> None:
        folder_foot = self.folder_feet.get(item.category_label) or self._fallback_foot()
        foot = self._beside(folder_foot)
        self.bot.walk_to(foot[0], foot[1], face_to=folder_foot[0],
                         on_arrive=lambda: self.bot.play(
                             "put", 180, lambda: self._finish(done)
                         ))

    def _finish(self, done) -> None:
        def settled():
            self.bot.play("idle", 90)
            done()
        # 图标缩进文件夹的那一下要走完再走人，别拖着它边走边掉。
        self.bot.set_carry(None, after=settled)

    # ---------- tidying: push a stray icon to its column ----------
    def push(self, step, icon, apply_move, done) -> None:
        """Walk to a stray icon, lift it, walk to its column, put it down.

        No file moves here - only Explorer's icon coordinates change. The icon
        leaves its old cell the instant the bot grabs it, so the gesture reads
        as a real drag instead of the desktop silently reshuffling.
        """
        self._drop_cover()          # 上一轮万一没走到落点，先清干净
        self.bot.set_bubble("")
        self.bot.walk_to(
            *self._beside(step.foot), face_to=step.foot[0],
            on_arrive=lambda: self.bot.play(
                "pick", 170, lambda: self._lifted(step, icon, apply_move, done)
            ),
        )

    def _lifted(self, step, icon, apply_move, done) -> None:
        self.bot.set_carry(icon)
        # 拿起点：先盖住目标格，再写坐标。图标此时已经在目标格下方，
        # 但用户看不到；补丁一直留到 put 结束。
        self._cover_target(step)
        try:
            apply_move()
        except Exception as exc:   # a failed push must not end the whole run
            print(f"[DeskPet] 推图标失败: {type(exc).__name__}: {exc}")
        self.bot.walk_to(
            *self._beside(step.target_foot), face_to=step.target_foot[0],
            on_arrive=lambda: self.bot.play(
                "put", 160, lambda: self._settled(done)
            ),
        )

    def _settled(self, done) -> None:
        def settled():
            self._drop_cover()
            self.bot.play("idle", 80)
            done()
        # 缩完再撤补丁：补丁一撤，图标就出现在落点，不能和缩小动画叠在一起。
        self.bot.set_carry(None, after=settled)

    # ---------- target-cell patch ----------
    def _cover_target(self, step) -> None:
        """盖住目标格；截不到背景就不盖（宁可退旧行为也不盖错颜色）。"""
        w, h = step.size
        rect = (step.cell[0], step.cell[1],
                step.cell[0] + w, step.cell[1] + h)
        if self._cover is None:
            self._cover = PatchCover()
        try:
            below = int(self.bot.winId()) if self.bot.isVisible() else 0
        except Exception:
            below = 0
        if not self._cover.cover(rect, below):
            self._drop_cover()

    def _drop_cover(self) -> None:
        """撤掉补丁。图标在拿起点就已经画在补丁下面，撤掉即露出。

        这里**不能**再同步重绘 Explorer：用户正在拖文件时 Explorer 停在拖拽
        循环里，`UpdateWindow` 会把 Qt 主线程一起卡住（实测机器人僵住 + 补丁
        来不及绘制闪黑块）。
        """
        cover = self._cover
        if cover is None or not cover.isVisible():
            return
        cover.hide()
