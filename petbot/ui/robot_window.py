"""Transparent, never-activating robot window with right-button dragging.

Runs on a fixed 16ms tick so 144Hz and 60Hz monitors behave the same.
Coordinates are treated as physical pixels (PMv2 DPI awareness set at startup).

The window no longer uses WindowTransparentForInput: it must receive right
button events to be draggable. ``WS_EX_NOACTIVATE`` keeps that from stealing
focus from the desktop - clicking the robot must not bring anything forward.
"""
from __future__ import annotations

import math
import random
import sys

from PySide6.QtCore import QPointF, Qt, QTimer, QSize
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QWidget

if sys.platform == "win32":
    from ..desktop import zorder
    from ..desktop.win32defs import user32

from .animator import Animator
from . import sprites as _sp
from .sprites import (BASE_SCALE, HELD_TOP, foot_px, frame_pixmap,
                      sprite_size)

TICK_MS = 16

# 移动缓动：梯形速度——加速到巡航、匀速、再滑行停下（2026-12-08 实机定）。
# 早先用 back-out 回弹，机器人会越过图标再退回，且末段速度趋 0 几乎不动，
# 实机表现就是"走到图标上方愣一下"，已弃用。
EASE_ACC = 0.15   # 加速段占全程
EASE_DEC = 0.22   # 减速段占全程（35% 时末段蹭太久，实机读成"愣住"）
MIN_WALK_MS = 90.0  # 极短距离兜底，否则只有一两个 tick，看不出缓动
# 缓动只给浮空机器人（2026-12-08 用户定）：牛仔、小猫保持原来的匀速移动。
EASED_SKINS = {"saucer"}


def screen_dpr() -> float:
    """Qt 的逻辑像素 → 物理像素倍率。100% = 1，150% = 1.5。

    本模块内部一律按物理像素算（图标脚点、海景画布都是物理像素）；
    只有 `move()` / `setGeometry()` 和鼠标事件是 Qt 逻辑坐标，进出时换算。
    """
    scr = QGuiApplication.primaryScreen()
    return float(scr.devicePixelRatio()) if scr else 1.0


def ease_move(p: float) -> float:
    """快启 -> 匀速巡航 -> 滑行停下，端点严格 0 / 1，不过冲。"""
    a, d = EASE_ACC, EASE_DEC
    crest = a / 2 + (1 - d - a) + d / 2
    if p < a:
        return (p * p / (2 * a)) / crest
    if p < 1 - d:
        return (a / 2 + (p - a)) / crest
    q = (p - (1 - d)) / d
    return (a / 2 + (1 - d - a) + (q - q * q / 2) * d) / crest


class SpeechBubble(QWidget):
    """漫画式像素气泡：挂在宠物右上角，尾巴指向宠物（2026-11-28 用户定）。

    独立窗口，不动宠物窗口尺寸；文字走 ring.render_pixel_text（硬边像素字）。
    """

    GRID, SCALE = 10, 2     # 20px 像素字（2026-11-28：原 12×2=24px 偏大，缩到正文标准 20px）
    PAD = 8                 # 内留白收小
    TAIL_H = 16
    MIN_MS = 1500           # 每条消息最短停留
    MAX_MS = 1500           # 到点自动消失；统一 1.5s，不按长度延长
    INK = "#3B1409"
    PAPER = "#FCF5D7"

    def __init__(self) -> None:
        super().__init__(None)
        # 不再是 TOPMOST：气泡只允许压在宠物上面，别越过宠物去盖应用窗口。
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool
                            | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._imgs: list[QImage] = []
        self._dpr = screen_dpr()
        self._img_w = 0              # 气泡内容的物理像素尺寸
        self._img_h = 0
        self._anchor = None          # callable -> (x, y) 屏幕坐标
        self._below = None           # callable -> 宠物 hwnd（气泡贴它正上方）
        self._shown_at = 0.0
        self._t_min = QTimer(self)       # 最短停留计时
        self._t_min.setSingleShot(True)
        self._t_min.timeout.connect(self._do_hide)
        self._t_max = QTimer(self)       # 自动消失计时
        self._t_max.setSingleShot(True)
        self._t_max.timeout.connect(self._do_hide)

    def attach(self, anchor, below=None) -> None:
        self._anchor = anchor
        self._below = below
        self._reposition()

    def set_text(self, text: str) -> None:
        import time
        text = (text or "").strip()
        if not text:
            # 被清空：没到最短停留就补足，否则立即消失
            self._t_max.stop()
            if self.isVisible() and self._imgs:
                left = self.MIN_MS - (time.monotonic() - self._shown_at) * 1000
                if left > 0:
                    self._t_min.start(int(left))
                else:
                    self._do_hide()
            else:
                self._do_hide()
            return
        self._t_min.stop()
        self._t_max.stop()
        if self._owner_hwnd() == 0:
            # 宠物没上屏（全屏暂停 / 被收起来）：气泡也不许冒出来压应用窗口
            self._do_hide()
            return
        lines = [text[i:i + 12] for i in range(0, len(text), 12)]
        self._imgs = [self._img(line) for line in lines]
        w = max(i.width() for i in self._imgs) + self.PAD * 2 + 8
        h = (sum(i.height() for i in self._imgs)
             + 6 * (len(self._imgs) - 1) + self.PAD * 2 + self.TAIL_H)
        self._img_w, self._img_h = w, h
        self.setFixedSize(max(1, round(w / self._dpr)),
                          max(1, round(h / self._dpr)))
        if not self.isVisible():
            self.show()
        self._reposition()
        self._raise_to_owner()
        self.update()
        # 没人清空也会自动消失：长消息按长度延长，封顶 LONG_MS
        self._shown_at = time.monotonic()
        self._t_max.start(self.MAX_MS)

    def _do_hide(self) -> None:
        self._t_min.stop()
        self._t_max.stop()
        self._imgs = []
        self.hide()

    def _owner_hwnd(self) -> int | None:
        """宠物窗口句柄；拿不到（非 Windows / 没挂回调）返回 None。"""
        if sys.platform != "win32" or self._below is None:
            return None
        return int(self._below() or 0)

    def _raise_to_owner(self) -> None:
        """气泡插在宠物正上方：宠物贴着桌面，气泡只压宠物一格。"""
        owner = self._owner_hwnd()
        if owner:
            zorder.place_directly_above(int(self.winId()), owner)

    def _img(self, line: str) -> QImage:
        from ..convert import ring
        ring._load_pixel_fonts()
        # 网格 10 必须配 10px 原生字形族；用 12px 族缩到 10px 会糊（2026-11-28 修）
        fam = (ring.PIXEL_FAMILY_10 if self.GRID <= 10 and ring.PIXEL_FAMILY_10
               else ring.PIXEL_FAMILY)
        img = ring.render_pixel_text(line, fam, self.GRID,
                                     QColor(self.INK), 0.5)
        return img.scaled(img.width() * self.SCALE, img.height() * self.SCALE,
                          Qt.IgnoreAspectRatio, Qt.FastTransformation)

    def _reposition(self) -> None:
        if self._anchor is None or not self._imgs:
            return
        ax, ay = self._anchor()
        scr = QGuiApplication.primaryScreen().availableGeometry()
        x = ax - self.width() // 2     # 正上方：气泡水平居中于宠物
        y = ay - self.height() - 2
        x = max(scr.left() + 4, min(x, scr.right() - self.width() - 4))
        y = max(scr.top() + 4, min(y, scr.bottom() - self.height() - 4))
        self.move(x, y)

    def paintEvent(self, _e) -> None:
        if not self._imgs:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.scale(1.0 / self._dpr, 1.0 / self._dpr)   # 之后全按物理像素画
        bw = self._img_w - 8
        bh = self._img_h - self.TAIL_H
        p.fillRect(4, 0, bw, bh, QColor(self.INK))            # 深描边
        p.fillRect(8, 4, bw - 8, bh - 8, QColor(self.PAPER))  # 纸白底
        p.fillRect(8, 4, bw - 8, 2, QColor("#E4A362"))        # 顶部亮线
        # 底部居中的阶梯尾巴，尖端指向宠物头顶
        tail_x = (self._img_w - 12) // 2
        for i in range(4):
            p.fillRect(tail_x, bh + i * 4, 12 - i * 3, 4, QColor(self.INK))
        y = 4 + self.PAD - 2
        for img in self._imgs:
            p.drawImage((self._img_w - img.width()) // 2, y, img)
            y += img.height() + 6


class RobotWindow(QWidget):
    IDLE_ALT_RANGE = (4200, 5400)   # 待机轮播间隔（带抖动，不机械）

    def __init__(self, scale: int = 3, speed: float = 420.0, frame_ms: int = 110,
                 idle_frame_ms: int = 260, skin: str = "saucer"):
        super().__init__(None)
        self.scale = max(10, int(scale))     # 百分比：100 = 原尺寸
        self.speed = float(speed)
        self._dpr = screen_dpr()
        self.anim = Animator(frame_ms, idle_frame_ms)
        self._base_frame_ms = frame_ms        # 全局设置值，换皮肤时回退
        self._base_idle_ms = idle_frame_ms
        self._skin_scale = 1.0                # 皮肤自带显示倍率（skin.json render_scale）
        self._start_hold = False              # to_walk 起步过渡期间原地不动
        self._held_top_row = HELD_TOP
        self._held_side: tuple[int, int] | None = None   # 侧挂：图标左上角（精灵本地像素）
        self._sprite_y = self.HELD_SIZE
        self.set_skin(skin)          # 皮肤决定搬运挂点：头顶 / 机腹 / 侧挂
        self._apply_layout()
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        # 不用 WindowStaysOnTopHint：桌宠只该压在桌面图标上面，
        # 文件夹 / 浏览器 / 全屏应用都要能盖住它（2026-11-30 用户定）。
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        )

        self._foot = QPointF(0, 0)
        self._target: QPointF | None = None
        # 移动缓动：起步快、末段回弹。位置 = _from + (target - _from) * ease(p)，
        # p 由累计时间推进，不再按剩余距离步进（缓动末端速度趋 0 会永远差几像素）。
        self._from = QPointF(0, 0)
        self._elapsed = 0.0
        self._dur = 0.0
        self._eased = False
        self._on_arrive = None
        self._face_to: float | None = None   # 到站后要朝向的目标 x（图标）
        self._held: QPixmap | None = None
        self._held_img: QImage | None = None  # 裁边后的原图，体型变化时重采样
        # 搬运图标的过渡：in = 从光束里弹出，out = 缩进文件夹后消失。
        # 60Hz 在宠物窗口内自绘，不碰 16fps 的海景层。
        self._carry_fx: dict | None = None
        self._carry_fx_cb = None
        # 落位粒子：不透明像素块（按寿命整颗消失，不做 alpha 渐变，
        # 避免和背景逐像素混色），只在宠物窗口内画。
        self._sparks: list[dict] = []
        self._spark_seed = 0
        self._facing = 1          # 1 = 朝右, -1 = 朝左（镜像绘制）
        self._bubble = ""
        self._bubble_win = SpeechBubble()
        self._bubble_win.attach(self._bubble_anchor, self._hwnd_or_zero)
        self._clicks: list[float] = []   # 左键连点时间戳（彩蛋用）
        self._click_level = 0
        self._follow = None   # callback(foot_x, foot_y) - drags the real icon
        self._progress: float | None = None
        self._on_file_drop = None
        self.setAcceptDrops(True)

        # One right button, two gestures: click -> function menu,
        # move past the drag threshold -> reposition the pet.
        # A pending arrival callback means the orchestrator is mid-gesture:
        # dragging would strand it, so refuse (the menu still works).
        self.draggable = True
        self._press_global: QPointF | None = None
        self._dragging = False
        self._drag_moved = False
        self._drag_allowed = False
        self._drag_delta = QPointF(0, 0)
        self._on_drag_end = None
        self._on_context_menu = None
        self.setCursor(Qt.OpenHandCursor)

        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._paused = False
        # 层级看门狗：普通窗口 show 的落点不确定（实测有一次直接压住浏览器），
        # 也可能被桌面顶掉。每 300ms 校一次「紧贴桌面之上」，在位时不重设。
        self._z_timer = QTimer(self)
        self._z_timer.setInterval(300)
        self._z_timer.timeout.connect(self._ensure_z)
        self._z_timer.start()
        self._update_mask()

    def _apply_layout(self) -> None:
        """按体型 + 皮肤搬运挂点算窗口几何。

        侧挂皮肤（鳄鱼）的图标伸到 128 画布外面，窗口必须**左右对称**加宽：
        朝左镜像时图标换到另一边，同样需要那块地方，否则会被窗口裁掉。
        精灵始终居中，`_place` 用精灵中心锚脚点，加宽不会让人物整体偏移。
        """
        w, h = sprite_size(self._vis_scale())
        self._sprite_w, self._sprite_h = w, h
        f = self._f()
        over = 0
        if self._held_side is not None:
            right = round(self._held_side[0] * f) + self._held_px() - w
            left = round(-self._held_side[0] * f)
            over = max(0, right, left)
        win_w = max(w + 2 * over, self.HELD_SIZE)
        win_h = h + self.HELD_SIZE + round(8 * f)
        self._win_w, self._win_h = win_w, win_h
        self._sprite_x = (win_w - w) // 2
        self._foot_offset = self._sprite_y + foot_px(self._vis_scale())
        # Qt 的窗口尺寸是逻辑像素；内部布局和绘制全部按物理像素。
        self.setFixedSize(max(1, round(win_w / self._dpr)),
                          max(1, round(win_h / self._dpr)))

    def _update_mask(self) -> None:
        """Only the robot's own pixels eat mouse clicks, not the empty strip
        below its feet - otherwise右键桌面 near the pet would grab it.

        侧挂后窗口比画布宽，左右两截是全透明的：mask 只给「精灵整条 + 图标
        矩形（含落位粒子外扩）」，不让透明带抢桌面右键。
        """
        bottom = self._foot_offset
        held = self._held is not None or self._carry_fx is not None
        if held:
            hx, hy, hs = self._held_draw_rect()
            pad = round(10 * self._f())
            bottom = max(bottom, hy + hs + pad)
        mask_bottom = min(max(1, round(bottom / self._dpr)), self.height())
        region = QRegion(round(self._sprite_x / self._dpr), 0,
                         max(1, round(self._sprite_w / self._dpr)), mask_bottom)
        if held:
            pad = round(40 * self._f())          # 粒子最远约 35px，留点余量
            region += QRegion(round((hx - pad) / self._dpr), round((hy - pad) / self._dpr),
                              max(1, round((hs + 2 * pad) / self._dpr)),
                              max(1, round((hs + 2 * pad) / self._dpr)))
        self.setMask(region)

    # ---------- geometry ----------
    def show_at(self, x: float, y: float) -> None:
        self._foot = QPointF(x, y)
        self._place()
        if self._paused:            # 全屏中只记位置，不冒头
            return
        self.show()
        self._keep_no_activate()
        self._ensure_z()
        self._timer.start()

    def set_paused(self, paused: bool) -> None:
        """全屏应用期间整只收起来：停 60Hz 重绘并隐藏。

        它本来就压在全屏画面下面，留着只会持续重绘、跟着视频/游戏抢合成。
        隐藏保留位置和动画相位，退出全屏原地接着走，不瞬移。
        """
        if paused == self._paused:
            return
        self._paused = paused
        if paused:
            self._timer.stop()
            self._bubble_win.set_text("")
            self.hide()
        else:
            self.show()
            self._keep_no_activate()
            self._ensure_z()
            self._timer.start()

    def _hwnd_or_zero(self) -> int:
        """气泡挂点用：宠物没上屏就返回 0（气泡不跟一个看不见的窗口排列）。"""
        if sys.platform != "win32" or not self.isVisible():
            return 0
        return int(self.winId())

    def _ensure_z(self) -> None:
        """把桌宠钉在「图标之上、所有应用之下」这一格。"""
        if sys.platform != "win32":
            return
        zorder.ensure_above_desktop(int(self.winId()))

    def _keep_no_activate(self) -> None:
        """Clicking the pet must never focus/raise Explorer's desktop behind it."""
        if sys.platform != "win32":
            return
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x80
        hwnd = int(self.winId())
        style = int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
        if not style & WS_EX_NOACTIVATE:
            user32.SetWindowLongPtrW(
                hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
            )

    @property
    def _speed_px(self) -> float:
        """物理像素/秒。speed 配置按 100% 逻辑速度理解，高 DPI 下乘 dpr，
        否则 150% 屏幕上看起来会慢 1.5 倍。"""
        return self.speed * self._dpr

    def _place(self) -> None:
        # 脚点锚在精灵中心（不是窗口中心）：侧挂皮肤窗口更宽，用窗口中心会整体偏右。
        self.move(round((self._foot.x() - (self._sprite_x + self._sprite_w / 2)) / self._dpr),
                  round((self._foot.y() - self._foot_offset) / self._dpr))
        if hasattr(self, "_bubble_win"):
            self._bubble_win._reposition()

    def _bubble_anchor(self) -> tuple[int, int]:
        """气泡挂点：宠物窗口中线、**头顶内容**高度（Qt 逻辑坐标）。

        不能用窗口顶边：画布顶部有一大截透明区（Not Gwen 54px，150% 后 81px），
        挂窗口顶边气泡会悬在离脑袋很远的地方（2026-12-13 用户报）。
        """
        head = self._sprite_y + round(_sp.content_top("idle") * self._f())
        return (self.x() + self.width() // 2,
                self.y() + round(head / self._dpr))

    def moveEvent(self, e) -> None:
        super().moveEvent(e)
        if getattr(self, "_bubble_win", None) is not None:
            self._bubble_win._reposition()

    def closeEvent(self, e) -> None:
        if getattr(self, "_bubble_win", None) is not None:
            self._bubble_win.close()
        super().closeEvent(e)

    @property
    def foot(self) -> tuple[int, int]:
        return round(self._foot.x()), round(self._foot.y())

    def set_scale(self, scale: int) -> None:
        """热切换体型（百分比）。原地改尺寸，保留脚下位置。"""
        scale = max(10, int(scale))
        if scale == self.scale:
            return
        self.scale = scale
        self._apply_layout()
        self._apply_held_size()  # 正提着图标时跟随新体型重采样
        self._update_mask()      # 必须重算，否则旧 mask 会把新身体裁掉
        self._place()
        self.update()

    @property
    def foot_offset(self) -> int:
        """Screen distance from the window's top edge down to the foot line."""
        return self._foot_offset

    # ---------- motion ----------
    def walk_to(self, x: float, y: float, on_arrive=None,
                face_to: float | None = None) -> None:
        target = QPointF(x, y)
        distance = ((target - self._foot).x() ** 2 + (target - self._foot).y() ** 2) ** 0.5
        if distance < 1.5:
            if face_to is not None:
                self._face_toward(face_to)
            if on_arrive:
                on_arrive()
            return
        self._target = target
        self._from = QPointF(self._foot)
        self._elapsed = 0.0
        self._dur = max(distance / self._speed_px * 1000.0, MIN_WALK_MS)
        self._eased = self._skin in EASED_SKINS
        self._on_arrive = on_arrive
        self._face_to = face_to
        # Face the walking direction; sprites are drawn front-on and mirrored.
        dx = target.x() - self._foot.x()
        if dx > 1:
            self._facing = 1
        elif dx < -1:
            self._facing = -1
        moving = "carry" if self._held is not None else "walk"
        if self.anim.state.startswith("idle") and _sp.has_state("to_walk"):
            # 起步过渡（Not Gwen）：先原地播完 to_walk 再位移，播完由回调切状态
            self._start_hold = True
            self.anim.set_state(
                "to_walk", _sp.to_walk_frames() * self.anim.frame_ms,
                after=self._begin_move)
        else:
            self._start_hold = False
            self.anim.set_state(moving)

    def _begin_move(self) -> None:
        """to_walk 播完：落回走路状态，从这一刻开始真正位移。"""
        self._start_hold = False
        self._elapsed = 0.0
        self.anim.set_state("carry" if self._held is not None else "walk")

    def is_walking(self) -> bool:
        return self._target is not None

    def play(self, state: str, duration_ms: int, after=None) -> None:
        # 皮肤可以对某状态定帧间隔（Not Gwen carry/put 45ms）或最短时长
        per = _sp.state_frame_ms(state)
        if per:
            duration_ms = _sp.state_frames(state) * per
        override = _sp.state_ms(state)
        if override:
            duration_ms = max(duration_ms, override)
        self.anim.set_state(state, duration_ms, after)

    def _arrive(self) -> None:
        self._foot = QPointF(self._target)
        self._target = None
        self.anim.set_state("carry" if self._held is not None else "idle")
        if self._face_to is not None:
            self._face_toward(self._face_to)
            self._face_to = None
        self._place()
        callback, self._on_arrive = self._on_arrive, None
        if callback:
            callback()

    def _face_toward(self, x: float) -> None:
        """到站后朝目标（图标）翻一次身，别保持走路方向。

        2026-12-14 用户截图：站在图标右侧、却因为最后一步是向右走而面朝右。
        正面待机图翻不出方向，所以同时切到四分之三视角那套待机帧
        （只有提供了 idle_b 的皮肤才切；正面皮肤本来就看不出朝向）。
        """
        dx = x - self._foot.x()
        if abs(dx) < 1:
            return
        self._facing = 1 if dx > 0 else -1
        if (self._held is None and self.anim.state == "idle"
                and _sp.has_state("idle_b") and self._idle_alt == "idle_b"):
            self.anim.set_state("idle_b")

    def _tick(self) -> None:
        dt = TICK_MS
        if self._target is not None and not self._start_hold:
            if self._eased:
                self._elapsed += dt
                p = min(1.0, self._elapsed / self._dur) if self._dur > 0 else 1.0
                self._foot = self._from + (self._target - self._from) * ease_move(p)
                self._place()
                if p >= 1.0:
                    self._arrive()
            else:
                delta = self._target - self._foot
                distance = (delta.x() ** 2 + delta.y() ** 2) ** 0.5
                step = self._speed_px * dt / 1000.0
                if distance <= step:
                    self._arrive()
                else:
                    self._foot += delta * (step / distance)
                    self._place()
        if self._follow is not None:
            try:
                self._follow(self._foot.x(), self._foot.y())
            except Exception:
                self._follow = None
        self.step_carry_fx(dt)
        self.step_sparks(dt)
        self.anim.tick(dt)
        self._tick_idle_alt(dt)
        self.update()

    def _tick_idle_alt(self, dt_ms: float) -> None:
        """待机轮播：idle_a / idle_b 隔 4.2~5.4s 换一次。

        只在走动、搬运、定时动作都没有、状态确实是待机时计时；
        切状态就把计时归零，否则刚从走路停下就马上换待机，看着像抖一下。
        """
        if self.anim.state != self._idle_seen:
            self._idle_seen = self.anim.state
            self._idle_hold = 0.0
            if self.anim.state in ("idle", "idle_b"):
                self._idle_variant = self.anim.state      # 留着给点击选 tap 变体
        if (not self._idle_alt or self._target is not None or self._held is not None
                or self.anim.busy() or not self.anim.state.startswith("idle")):
            self._idle_hold = 0.0
            return
        self._idle_hold += dt_ms
        if self._idle_hold < self._idle_alt_at:
            return
        self._idle_hold = 0.0
        self._idle_alt_at = random.randint(*self._idle_alt_range)
        self.anim.set_state(self._idle_alt if self.anim.state == "idle" else "idle")

    def step_carry_fx(self, dt_ms: float) -> None:
        """推进「吸入 / 放进文件夹」过渡；预览工具没有事件循环时手动调用。"""
        if self._carry_fx is None:
            return
        self._carry_fx["t"] += dt_ms
        if self._carry_fx["t"] >= self._carry_fx["dur"]:
            self._carry_fx = None
            self._update_mask()
            callback, self._carry_fx_cb = self._carry_fx_cb, None
            if callback:
                callback()

    # ---------- 落位粒子 ----------
    SPARK_COLORS = ("#FCF5D7", "#E4A362", "#9FE8FF")
    SPARK_LIFE_MS = 320

    def _emit_sparks(self) -> None:
        """图标落进文件夹时从光束底部弹 9 颗不透明像素，寿命在走人之前结束。"""
        self._spark_seed += 1
        seed = self._spark_seed
        # 从图标下缘往外炸：侧挂时喷发点跟着图标走，别从肚子中间冒
        hx, hy, hs = self._held_draw_rect()
        base_x = hx + hs / 2
        base_y = hy + hs
        for i in range(10):
            def rnd(n):
                v = (math.sin((seed * 97 + i * 31 + n) * 12.9898) * 43758.5453) % 1.0
                return v
            ang = (i / 10) * math.tau + (rnd(1) - 0.5) * 0.7
            speed = 50 + rnd(2) * 60
            self._sparks.append({
                "x": base_x + (rnd(3) - 0.5) * 24,
                "y": base_y + (rnd(4) - 0.5) * 5,
                "vx": math.cos(ang) * speed,
                "vy": -abs(math.sin(ang)) * speed * 0.7,
                "age": 0.0,
                "life": 220 + rnd(5) * 110,
                "size": 2 + int(rnd(6) * 2.2),
                "color": self.SPARK_COLORS[i % len(self.SPARK_COLORS)],
            })

    def step_sparks(self, dt_ms: float) -> None:
        if not self._sparks:
            return
        dt = dt_ms / 1000.0
        alive = []
        for s in self._sparks:
            s["age"] += dt_ms
            if s["age"] >= s["life"]:
                continue
            s["x"] += s["vx"] * dt
            s["y"] += s["vy"] * dt
            s["vy"] += 420 * dt     # 轻微重力，落回桌面方向
            alive.append(s)
        self._sparks = alive

    # ---------- right button: click = menu, drag = move ----------
    def set_drag_end_callback(self, callback) -> None:
        """callback(foot_x, foot_y) - called after a real (moved) drag."""
        self._on_drag_end = callback

    def set_context_menu_callback(self, callback) -> None:
        """callback(screen_x, screen_y) - a right-click without a real drag."""
        self._on_context_menu = callback

    def mouseDoubleClickEvent(self, event) -> None:
        """快速连点的第二下会被 Qt 派成「双击事件」，不走 mousePressEvent。

        不并进同一套计数的话，快速点三下最多只数到 1~2 下，anger 永远不触发
        （2026-12-12 用户报「连点三下 anger 不播」的根因）。
        """
        if event.button() == Qt.LeftButton:
            self._on_click()
            event.ignore()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._on_click()             # 连点彩蛋 + tap / anger，不影响右键拖拽/菜单
            event.ignore()
            return
        if event.button() != Qt.RightButton:
            event.ignore()
            return
        pos = event.globalPosition()
        self._press_global = QPointF(pos.x() * self._dpr, pos.y() * self._dpr)
        self._drag_moved = False
        self._drag_delta = self._foot - self._press_global
        # Mid-cleanup drags are refused; the function menu is still available.
        self._drag_allowed = self.draggable and self._on_arrive is None
        self._dragging = self._drag_allowed
        if self._dragging:
            self._target = None
            self.grabMouse()
            self.setCursor(Qt.ClosedHandCursor)
            self.anim.set_state("idle")
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if not self._dragging or self._press_global is None:
            event.ignore()
            return
        pos = event.globalPosition()
        now = QPointF(pos.x() * self._dpr, pos.y() * self._dpr)
        delta = now - self._press_global
        if not self._drag_moved:
            # A few pixels of hand tremor must still count as a click.
            limit = QApplication.startDragDistance() * self._dpr
            if abs(delta.x()) + abs(delta.y()) < limit:
                event.accept()
                return
            self._drag_moved = True
            self.set_bubble("")
        self._foot = now + self._drag_delta
        self._place()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.RightButton or self._press_global is None:
            event.ignore()
            return
        was_dragging = self._dragging
        self._press_global = None
        self._dragging = False
        if was_dragging:
            try:
                self.releaseMouse()
            except Exception:
                pass
        self.setCursor(Qt.OpenHandCursor)
        if was_dragging and self._drag_moved:
            if self._on_drag_end:
                self._on_drag_end(*self.foot)
        elif self._on_context_menu:
            pos = event.globalPosition()
            self._on_context_menu(int(pos.x()), int(pos.y()))
        event.accept()

    def _bubble_text(self, kind: str, default: str) -> str:
        """皮肤自定义气泡文案（skin.json 的 bubbles.greet / bubbles.anger）。

        没有配置的皮肤（猫 / 牛仔 / 浮空机器人）一律走默认文案。
        """
        lines = _sp.skin_meta(self._skin).get("bubbles") or {}
        return lines.get(kind) or default

    def _role_report(self) -> str:
        label = _sp.skin_meta(self._skin).get("label") or self._skin
        return self._bubble_text("greet", f"{label}报道！")

    def _on_click(self) -> None:
        """左键：气泡彩蛋（2/5 次）+ tap；出现「干啥？」时播 anger。"""
        import time
        if self.anim.state in ("angry", "intro"):
            return                     # 怒气 / 开场动画不可打断：播完前点什么都不响应
        now = time.monotonic()
        self._clicks = [t for t in self._clicks if now - t <= 4.0]
        self._clicks.append(now)
        c1 = sum(1 for t in self._clicks if now - t <= 1.0)
        c2 = sum(1 for t in self._clicks if now - t <= 2.0)
        level = 2 if c2 >= 5 else 1 if c1 >= 2 else 0
        if level > self._click_level:
            self._click_level = level
            msg = {1: self._role_report(),
                   2: self._bubble_text("anger", "干啥？")}[level]
            self.set_bubble(msg)
            if level == 2:
                self._play_anger()     # 「干啥？」这个特殊状态 → 整段 anger
                return
        elif level == 0:
            self._click_level = 0      # 停顿够久，重置，下轮可再触发
        self._tap_react(now)

    def _tap_react(self, now: float) -> None:
        """单击反应：播 tap（正面待机播正面版，四分之三播侧面板）。"""
        if not _sp.has_state("tap"):
            return
        if self.is_walking() or self._held is not None or self._carry_fx is not None:
            return
        # 待机是正面就播正面 tap，四分之三就播侧面 tap（2026-12-12 用户定）
        tap_state = "tap_b" if (self._idle_variant == "idle_b"
                                and _sp.has_state("tap_b")) else "tap"
        self.play(tap_state, _sp.state_frames(tap_state) * self.anim.frame_ms,
                  after=self._restore_idle)

    def _restore_idle(self) -> None:
        """一次性动作播完回到刚才那种待机（正面 / 四分之三），别强制切回正面。"""
        self.anim.set_state(self._idle_variant or "idle")

    def _play_anger(self) -> None:
        self.play("angry", _sp.state_frames("angry") * self.anim.frame_ms,
                  after=self._restore_idle)

    # ---------- visuals ----------
    HELD_SIZE = 52  # matches the real desktop icon height (76x52 from LVIR_ICON)
    CARRY_IN_MS = 150
    CARRY_OUT_MS = 160
    # 飞碟把图标吸在机腹下的光束里（HELD_TOP 是图标上缘行，见 sprites.py），
    # 不再举在头顶，所以不需要原来那套"头顶透明行 + 重合量"的补偿。
    def _vis_scale(self) -> int:
        """素材实际渲染倍率（%）：设置体型 × 皮肤 render_scale（Not Gwen = 1.5）。"""
        return max(10, round(self.scale * self._skin_scale))

    def _f(self) -> float:
        """当前显示倍率（1.0 = 原尺寸）。"""
        return self._vis_scale() / BASE_SCALE

    ICON_HALF_W = 38       # 桌面图标 76×52 取半宽
    STAND_GAP = 4

    def stand_offset(self) -> int:
        """脚点要离图标中心多远才站到「旁边」（逻辑像素）。

        图标半宽 + 宠物身体半宽 + 一点缝，身体刚好越过图标不被压住；
        按当前体型×皮肤倍率换算，不同皮肤/体型都成立。
        """
        half = round(_sp.content_half_width("idle") * self._f())
        return half + self.ICON_HALF_W + self.STAND_GAP

    def _held_top(self) -> int:
        return self._sprite_y + round(self._held_top_row * self._f())

    def _mirror_now(self) -> bool:
        """与 paintEvent 同一判断：正面状态不翻；强制朝左的状态其次；其余按走向。

        `idle_b` 必须按「朝向」翻（2026-12-14）：旧写法 `startswith("idle")`
        让所有待机帧恒翻，结果站到图标右侧也永远朝左。
        只有正面 `idle` 保持恒翻（老皮肤一直这么画，动了会变样）。
        """
        if _sp.no_mirror(self.anim.state):
            return False
        if _sp.mirror_always(self.anim.state):
            return True
        return self.anim.state == "idle" or self._facing < 0

    def _held_px(self) -> int:
        """搬运图标边长：固定成真实桌面图标大小（52），**不随宠物放大**。

        Not Gwen 150% 时按 52×1.5=78 画，比桌面图标大一圈（用户 2026-12-12 报）。
        缩小体型（<100%）仍跟着缩，否则图标会超出窗口底边被裁。
        """
        return max(1, round(self.HELD_SIZE * min(self._f(), 1.0)))

    def _held_draw_rect(self, mirror: bool | None = None) -> tuple[int, int, int]:
        """图标在窗口内的像素 (x, y, size)。

        侧挂：坐标是精灵本地像素，镜像时按 sprite_w 翻到另一边；
        头顶 / 机腹：仍然水平居中。
        """
        f = self._f()
        size = self._held_px()
        if self._held_side is None:
            return (self._win_w - size) // 2, self._held_top(), size
        m = self._mirror_now() if mirror is None else mirror
        lx, ly = self._held_side
        x = (self._sprite_x + self._sprite_w - round(lx * f) - size
             if m else self._sprite_x + round(lx * f))
        return x, self._sprite_y + round(ly * f), size

    def set_skin(self, name: str) -> None:
        """换角色素材（2026-11-28）。搬运姿态由 skin.json 决定：头顶 / 机腹 / 侧挂。"""
        _sp.set_skin(name)
        self._skin = name
        meta = _sp.skin_meta(name)
        self._held_side = None
        if meta.get("carry") == "side":
            side = meta.get("carry_side") or {}
            self._held_side = (int(side.get("x", 0)), int(side.get("y", 0)))
            self._held_top_row = HELD_TOP
        elif meta.get("carry") == "belly":
            self._held_top_row = HELD_TOP
        else:
            self._held_top_row = _sp.top_row(name) - self.HELD_SIZE + 6
        # 待机轮播 / 点击反应都是皮肤可选的（没有素材就不触发）
        self._idle_alt = _sp.idle_alt()
        self._idle_alt_range = _sp.idle_alt_ms() or self.IDLE_ALT_RANGE
        self._idle_variant = "idle"          # 当前展示的待机：idle=正面 / idle_b=四分之三
        self._idle_alt_at = random.randint(*self._idle_alt_range)
        self._idle_hold = 0.0
        self._idle_seen = self.anim.state
        # 皮肤级显示倍率 / 帧间隔（Not Gwen：1.5 倍、87ms）
        self._skin_scale = _sp.skin_scale()
        self.anim.frame_ms = _sp.frame_ms("walk") or self._base_frame_ms
        self.anim.idle_frame_ms = _sp.frame_ms("idle") or self._base_idle_ms
        ms_idle = _sp.frame_ms("idle")
        per = {"idle": ms_idle, "idle_b": ms_idle} if ms_idle else {}
        for st in ("carry", "put", "pick", "tap", "angry", "walk", "to_walk"):
            v = _sp.state_frame_ms(st)
            if v:
                per[st] = v
        self.anim.state_ms = per
        if hasattr(self, "_win_w"):          # 换装会改窗口宽度（侧挂），要重排
            self._apply_layout()
            self._update_mask()
            self._place()
        self.update()

    def set_carry(self, icon: QIcon | None, after=None) -> None:
        """Real system icon: trim transparent padding, then scale to HELD_SIZE.

        QFileIconProvider returns a 256px canvas with large transparent margins;
        scaling the canvas keeps the glyph small. Trimming first makes the icon
        actually large on screen.

        `after` 只在放下（icon=None）时有效：缩小动画播完再回调，
        让机器人站定把图标"收进"文件夹，别边走边掉。
        """
        if icon is None:
            if self._held is not None:
                self._emit_sparks()      # 碎片从松手那一刻炸（put 现在有 2s，不能提前放）
                self._carry_fx_cb = after
                self._carry_fx = {
                    "mode": "out", "t": 0.0,
                    "dur": self.CARRY_OUT_MS, "pm": self._held,
                    "mirror": self._mirror_now(),   # 冻结朝向：动画期状态回 idle 会翻
                }
            elif self._carry_fx is not None and self._carry_fx.get("mode") == "out":
                # 缩小动画还在跑：重复清空不能把它掐掉，否则回调永远不来
                if after:
                    self._carry_fx_cb = after
            else:
                if after:
                    after()
            self._held = None
            self._held_img = None
            self._update_mask()
            return
        raw = icon.pixmap(QSize(256, 256)).toImage().convertToFormat(QImage.Format_ARGB32)
        self._held_img = self._trim_transparent(raw)
        self._apply_held_size()
        self._carry_fx = {"mode": "in", "t": 0.0, "dur": self.CARRY_IN_MS,
                          "mirror": self._mirror_now()}
        self._carry_fx_cb = None

    def _apply_held_size(self) -> None:
        """搬运图标边长走 _held_px()：100% 以上固定 52（桌面图标大小），
        0.5 倍体型才跟着缩（否则图标会超出窗口底边被裁一半）。"""
        if self._held_img is None:
            self._held = None
        else:
            size = self._held_px()
            self._held = QPixmap.fromImage(self._held_img).scaled(
                QSize(size, size),
                Qt.KeepAspectRatio, Qt.SmoothTransformation,
            )
        self._update_mask()

    @staticmethod
    def _trim_transparent(img: QImage) -> QImage:
        """Crop the image to its non-transparent bounding box."""
        w, h = img.width(), img.height()
        bits = img.constBits()
        min_x, min_y, max_x, max_y = w, h, -1, -1
        for y in range(h):
            row = y * img.bytesPerLine()
            for x in range(w):
                if (bits[row + x * 4 + 3] & 0xFF) > 16:
                    if x < min_x:
                        min_x = x
                    if x > max_x:
                        max_x = x
                    if y < min_y:
                        min_y = y
                    if y > max_y:
                        max_y = y
        if max_x < 0:
            return img
        return img.copy(min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)

    def set_follow(self, callback) -> None:
        self._follow = callback

    def clear_follow(self) -> None:
        self._follow = None

    # ---------- drag a file onto the robot ----------
    def set_drop_callback(self, callback) -> None:
        """callback(path, screen_x, screen_y) when a local file is dropped on us."""
        self._on_file_drop = callback

    @staticmethod
    def _first_local_file(mime) -> str | None:
        if mime is None or not mime.hasUrls():
            return None
        for url in mime.urls():
            if url.isLocalFile():
                path = url.toLocalFile()
                if path:
                    return path
        return None

    def dragEnterEvent(self, event) -> None:
        if self._first_local_file(event.mimeData()):
            event.acceptProposedAction()
            self.set_bubble("放到我身上")
            self.play("peek", 900)
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._first_local_file(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self.set_bubble("")

    def dropEvent(self, event) -> None:
        path = self._first_local_file(event.mimeData())
        if not path:
            event.ignore()
            return
        event.acceptProposedAction()
        self.set_bubble("")
        # Qt6 has no globalPosition() on QDropEvent - map the local point.
        g = self.mapToGlobal(event.position().toPoint())
        if self._on_file_drop:
            self._on_file_drop(path, g.x(), g.y())

    # ---------- conversion progress ----------
    def set_progress(self, value: float | None) -> None:
        """0..1 draws a thin bar above the foot line; None hides it."""
        self._progress = None if value is None else max(0.0, min(1.0, float(value)))
        self.update()

    def set_bubble(self, text: str) -> None:
        if text != self._bubble:
            self._bubble = text
            self._bubble_win.set_text(text)
            self._update_mask()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.scale(1.0 / self._dpr, 1.0 / self._dpr)   # 之后全按物理像素画
        sprite_x = self._sprite_x
        sprite = frame_pixmap(self.anim.state, self.anim.phase, self._vis_scale())
        # 待机（idle / idle_b）统一朝左；行走/搬运/反应按移动方向。
        mirror = self._mirror_now()
        if mirror:
            painter.save()
            painter.translate(sprite_x + sprite.width(), self._sprite_y)
            painter.scale(-1, 1)
            painter.drawPixmap(0, 0, sprite)
            painter.restore()
        else:
            painter.drawPixmap(sprite_x, self._sprite_y, sprite)

        fx = self._carry_fx
        if self._held is not None:
            # 图标：头顶举 / 机腹吸 / 侧挂（skin.json 决定），侧挂跟着镜像换边
            pm = self._held
            x, y, _size = self._held_draw_rect()
            if fx is not None and fx.get("mode") == "in":
                p = min(1.0, fx["t"] / fx["dur"])
                e = 1 - (1 - p) ** 3
                scale = 0.55 + 0.45 * e
                y += round((1 - e) * 10 * self._f())
                painter.setOpacity(0.4 + 0.6 * e)
            else:
                scale = 1.0
            if scale != 1.0:
                painter.save()
                painter.translate(x + pm.width() / 2, y + pm.height() / 2)
                painter.scale(scale, scale)
                painter.drawPixmap(-pm.width() // 2, -pm.height() // 2, pm)
                painter.restore()
                painter.setOpacity(1.0)
            else:
                painter.drawPixmap(x, y, pm)
        elif fx is not None and fx.get("mode") == "out" and fx.get("pm") is not None:
            pm = fx["pm"]
            p = min(1.0, fx["t"] / fx["dur"])
            e = 1 - (1 - p) ** 3
            scale = 1.0 - 0.62 * e
            # 朝向在缩小动画开始时冻结：动画期状态已回 idle（会翻），不冻会跳边
            x, y, _size = self._held_draw_rect(fx.get("mirror"))
            y += round(e * 16 * self._f())
            painter.setOpacity(1.0 - p)
            painter.save()
            painter.translate(x + pm.width() / 2, y + pm.height() / 2)
            painter.scale(scale, scale)
            painter.drawPixmap(-pm.width() // 2, -pm.height() // 2, pm)
            painter.restore()
            painter.setOpacity(1.0)

        for s in self._sparks:
            painter.fillRect(round(s["x"]), round(s["y"]), s["size"], s["size"],
                             QColor(s["color"]))

        if self._progress is not None:
            # 像素风进度条：深描边 + 纸白底槽 + 硬边绿填充（2026-11-28 用户定）
            bar_w = max(64, self._win_w - 24)
            bar_x = (self._win_w - bar_w) // 2
            bar_h = 12
            bar_y = 6      # 放头顶上方，别压住腿
            painter.fillRect(bar_x - 4, bar_y - 4, bar_w + 8, bar_h + 8, QColor("#3B1409"))
            painter.fillRect(bar_x, bar_y, bar_w, bar_h, QColor("#FCF5D7"))
            fill_w = round(bar_w * max(0.0, min(1.0, self._progress)))
            if fill_w > 0:
                painter.fillRect(bar_x, bar_y, fill_w, bar_h, QColor("#1d9e75"))
                painter.fillRect(bar_x, bar_y, fill_w, 2, QColor("#5fc9a4"))

        painter.end()
