"""设置窗口预览：与 petbot/ui/settings_window.py 同源的离线渲染。

改视觉前先跑这个，别直接改实装：
    .venv\\Scripts\\python.exe tools\\preview_settings.py
    .venv\\Scripts\\python.exe tools\\preview_settings.py --page N --shot OUT
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygon
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget,
)

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "sprites"
sys.path.insert(0, str(ROOT))

from petbot.convert import ring as _ring          # noqa: E402

DEEP = "#3B1409"      # 深棕：正文 / 描边
WOOD = "#AB541E"      # 主木：外框 / 标题带 / 选中填充
LINE = "#E4A362"      # 浅木：内圈亮线
PAPER = "#FCF5D7"     # 纸白：地面 / 反白文字
GROUND = PAPER

WIN_W, WIN_H = 700, 470

DEFAULT_THEME = "open-01"   # 内置默认主题：海岛
DEFAULT_SKIN = "saucer"     # 内置默认外形：浮空机器人
FRAME = 16            # 外框总厚：4px 深描边 + 10px 主木 + 2px 亮线
PAD = 14              # 框内留白
TITLE_H = 46
NAV_W = 160
STEP = 4              # 像素台阶一格
CUT = 16              # 四角切角总高

G_BODY, S_BODY = 10, 2      # 正文 20px（10px 网格 ×2；非粗体，粗体会把复杂字糊死）
G_TITLE, S_TITLE = 12, 3    # 窗标题 36px


# --------------------------------------------------------------- 文字
_TEXT_CACHE: dict[tuple, QImage] = {}


def _families() -> tuple[str, str]:
    _ring._load_pixel_fonts()
    f12 = _ring.PIXEL_FAMILY or "Microsoft YaHei UI"
    f10 = _ring.PIXEL_FAMILY_10 or f12
    return f10, f12


def text_image(text: str, color: str, grid: int = 10, scale: int = 1,
               bold: bool = False, spacing: float = 0.0) -> QImage:
    """像素字图：Fusion Pixel 网格渲染 + alpha 二值化 + 整数倍最近邻放大 + 裁掉透明边。"""
    key = (text, color, grid, scale, bold, spacing)
    img = _TEXT_CACHE.get(key)
    if img is None:
        f10, f12 = _families()
        fam = f12 if grid >= 12 else f10
        img = _ring.render_pixel_text(text, fam, grid, QColor(color), spacing, bold)
        box = _ink_box(img)
        if box is not None:
            img = img.copy(box)
        if scale != 1:
            img = img.scaled(img.width() * scale, img.height() * scale,
                             Qt.IgnoreAspectRatio, Qt.FastTransformation)
        _TEXT_CACHE[key] = img
    return img


def _ink_box(img: QImage) -> QRect | None:
    """不透明像素的包围盒；全透明返回 None。"""
    left, top, right, bottom = img.width(), img.height(), -1, -1
    for y in range(img.height()):
        for x in range(img.width()):
            if (img.pixel(x, y) >> 24) & 255:
                left = min(left, x)
                right = max(right, x)
                top = min(top, y)
                bottom = max(bottom, y)
    if right < 0:
        return None
    return QRect(left, top, right - left + 1, bottom - top + 1)


def draw_text(p: QPainter, rect: QRect, text: str, color: str, grid: int = 10,
              scale: int = 2, align: int = Qt.AlignLeft, bold: bool = False,
              spacing: float = 0.0) -> None:
    img = text_image(text, color, grid, scale, bold, spacing)
    if align & Qt.AlignHCenter:
        x = rect.center().x() - img.width() // 2
    elif align & Qt.AlignRight:
        x = rect.right() + 1 - img.width()
    else:
        x = rect.x()
    p.drawImage(x, rect.center().y() - img.height() // 2, img)


class PxLabel(QWidget):
    """像素字标签：固定为自己的像素尺寸，交给布局排版。"""

    def __init__(self, text: str = "", color: str = DEEP, grid: int = 10,
                 scale: int = 2, bold: bool = False, spacing: float = 0.0):
        super().__init__()
        self._color, self._grid, self._scale = color, grid, scale
        self._bold, self._spacing = bold, spacing
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._text = ""
        self.setText(text)

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:
        self._text = text
        img = text_image(text, self._color, self._grid, self._scale,
                         self._bold, self._spacing)
        self.setFixedSize(img.width(), img.height())
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.drawImage(0, 0, text_image(self._text, self._color, self._grid,
                                     self._scale, self._bold, self._spacing))


# --------------------------------------------------------------- 像素边框
def step_points(x: float, y: float, w: float, h: float, cut: int,
                step: int = STEP) -> QPolygon:
    """四角阶梯切角：每 step 一格，关掉抗锯齿后就是硬像素台阶。"""
    n = max(1, cut // step)
    c = n * step
    pts = [QPoint(round(x + c), round(y)), QPoint(round(x + w - c), round(y))]
    for i in range(1, n + 1):                                   # 右上
        pts.append(QPoint(round(x + w - c + i * step), round(y + i * step)))
    pts.append(QPoint(round(x + w), round(y + h - c)))
    for i in range(1, n + 1):                                   # 右下
        pts.append(QPoint(round(x + w - i * step), round(y + h - c + i * step)))
    pts.append(QPoint(round(x + c), round(y + h)))
    for i in range(1, n + 1):                                   # 左下
        pts.append(QPoint(round(x + c - i * step), round(y + h - i * step)))
    pts.append(QPoint(round(x), round(y + c)))
    for i in range(1, n + 1):                                   # 左上
        pts.append(QPoint(round(x + i * step), round(y + c - i * step)))
    return QPolygon(pts)


def pixel_rect(p: QPainter, x, y, w, h, layers, cut: int = CUT) -> None:
    """按层填阶梯切角矩形：layers = [(inset, color), ...]，由外向内。"""
    for inset, color in layers:
        iw, ih = w - 2 * inset, h - 2 * inset
        if iw < 2 * STEP or ih < 2 * STEP:
            break
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(step_points(x + inset, y + inset, iw, ih,
                                  max(STEP, cut - inset // 2)))


# --------------------------------------------------------------- 像素按钮
class PixelButton(QAbstractButton):
    """阶梯切角 + 深描边按钮；checked/hover 填主木色，文字一律像素字。"""

    def __init__(self, text: str = "", *, check_style: bool = False,
                 align_left: bool = False, icon: QPixmap | None = None,
                 icon_on: QPixmap | None = None, text_color: str | None = None,
                 cut: int = 8, fill: bool = False):
        super().__init__()
        self.setText(text)
        self._check = check_style
        self._align_left = align_left
        self._icon = icon
        self._icon_on = icon_on
        self._text_color = text_color
        self._cut = cut
        self._fill = fill
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        r = self.rect().adjusted(0, 0, -1, -1)
        on = self.isChecked()
        hot = self.underMouse() or self.isDown()
        filled = self._fill or on or (hot and not self._check)

        pixel_rect(p, r.x(), r.y(), r.width(), r.height(),
                   [(0, DEEP), (2, WOOD), (3, LINE), (4, WOOD if filled else GROUND)],
                   self._cut)

        if self._check and on:
            self._draw_check(p, r)
            return

        color = self._text_color or (PAPER if filled else DEEP)
        inner = r.adjusted(10, 2, -10, -2)
        icon = self._icon_on if (filled and self._icon_on is not None) else self._icon
        if icon is not None:
            iw = icon.width()
            if self._align_left:
                x = inner.x()
            else:
                tw = text_image(self.text(), color, G_BODY, S_BODY).width()
                x = inner.center().x() - (iw + 8 + tw) // 2
            p.drawPixmap(x, inner.center().y() - iw // 2, icon)
            inner = QRect(x + iw + 8, inner.y(), inner.width() - iw - 8, inner.height())
        draw_text(p, inner, self.text(), color, G_BODY, S_BODY,
                  Qt.AlignLeft if self._align_left else Qt.AlignHCenter)

    def _draw_check(self, p: QPainter, r: QRect) -> None:
        w, h = r.width(), r.height()
        poly = QPolygon([QPoint(round(r.x() + w * x), round(r.y() + h * y))
                         for x, y in ((0.24, 0.52), (0.42, 0.70), (0.78, 0.30))])
        p.setBrush(Qt.NoBrush)
        pen = QPen(QColor(PAPER))
        pen.setWidth(5)
        pen.setJoinStyle(Qt.MiterJoin)
        pen.setCapStyle(Qt.FlatCap)
        p.setPen(pen)
        p.drawPolyline(poly)


# --------------------------------------------------------------- 滑条
class DragSlider(QWidget):
    """双细线轨道 + 四层方块滑钮。TODO(SETTINGS)：valueChanged 接配置。"""

    valueChanged = Signal(int)

    def __init__(self, lo: int, hi: int, value: int):
        super().__init__()
        self._lo, self._hi, self._v = lo, hi, value
        self.setFixedHeight(34)
        self.setCursor(Qt.PointingHandCursor)

    def value(self) -> int:
        return self._v

    def _set_from_x(self, x: int) -> None:
        w = max(1, self.width() - 28)
        frac = min(1.0, max(0.0, (x - 14) / w))
        v = round(self._lo + frac * (self._hi - self._lo))
        if v != self._v:
            self._v = v
            self.valueChanged.emit(v)
            self.update()

    def mousePressEvent(self, e):
        self._set_from_x(round(e.position().x()))

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._set_from_x(round(e.position().x()))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        w, cy = self.width(), self.height() // 2
        frac = (self._v - self._lo) / max(1, (self._hi - self._lo))
        kx = round(14 + frac * (w - 28))

        p.fillRect(6, cy - 5, w - 12, 1, QColor(WOOD))
        p.fillRect(6, cy + 4, w - 12, 1, QColor(WOOD))
        if kx > 8:
            p.fillRect(6, cy - 4, kx - 6, 8, QColor(WOOD))
        pixel_rect(p, kx - 13, cy - 13, 26, 26,
                   [(0, DEEP), (2, LINE), (3, WOOD), (5, PAPER)], 6)


# --------------------------------------------------------------- 行
class Row(QWidget):
    """一行设置：左标签固定宽 + 右控件，底部虚线分隔。"""

    def __init__(self, label: str, control: QWidget, last: bool = False,
                 expand: bool = False, label_w: int = 104):
        super().__init__()
        self._last = last
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(16)
        lab = PxLabel(label, DEEP, G_BODY, S_BODY)
        lay.addWidget(lab, 0, Qt.AlignVCenter)
        lay.addSpacing(max(0, label_w - lab.width()))
        if expand:
            lay.addWidget(control, 1)
        else:
            lay.addWidget(control, 0, Qt.AlignLeft | Qt.AlignVCenter)
            lay.addStretch(1)

    def paintEvent(self, e):
        if self._last:
            return
        p = QPainter(self)
        y = self.height() - 1
        x = 0
        while x < self.width():          # 手工虚线：4 亮 4 暗
            p.fillRect(x, y, min(4, self.width() - x), 1, QColor(WOOD))
            x += 8


# --------------------------------------------------------------- 图标
ICONS = {"o": WOOD, "s": LINE}
ICONS_ON = {"o": PAPER, "s": WOOD}

GEAR = [
    "..oo....oo..",
    "..oo....oo..",
    ".ooooooooo..",
    ".oooooooooo.",
    ".oo.oo.oooo.",
    "oooooo.ooooo",
    "oooooo.ooooo",
    ".oo.oo.oooo.",
    ".oooooooooo.",
    "..ooooooo...",
    "..oo....oo..",
    "..oo....oo..",
]
FOLDER = [
    "............",
    ".oooooo.....",
    ".ooooooo....",
    ".oooooooooo.",
    ".oooooooooo.",
    ".oooooooooo.",
    ".oooooooooo.",
    ".oooooooooo.",
    ".oooooooooo.",
    "oooooooooooo",
    "............",
    "............",
]
# 文件转换：两个相反的粗箭头（⇄）
CONVERT = [
    "............",
    "............",
    ".....o......",
    "....oo......",
    "...ooo......",
    "..oooooooooo",
    "............",
    ".oooooooooo.",
    "......ooo...",
    "......oo....",
    "......o.....",
    "............",
]
# 宠物外形：机器人头 + 两只方眼
SKIN = [
    "..oooooooo..",
    ".oooooooooo.",
    ".oo..oo..oo.",
    ".oo..oo..oo.",
    ".oooooooooo.",
    ".oooooooooo.",
    ".oooooooooo.",
    ".oo......oo.",
    "..oooooooo..",
    "...oooooo...",
    "............",
    "............",
]
# 桌面壁纸：画框 + 山 + 太阳
WALL = [
    "oooooooooooo",
    "oooooooooooo",
    "oooo.ooooooo",
    "oooooo.ooooo",
    "ooo.oooooooo",
    "oo...ooooooo",
    "oooooooooooo",
    "oooooooooooo",
    "............",
    "............",
    "............",
    "............",
]


def pixmap(rows: list[str], colors: dict[str, str], scale: int = 2) -> QPixmap:
    pm = QPixmap(len(rows[0]), len(rows))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setPen(Qt.NoPen)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch in colors:
                p.fillRect(x, y, 1, 1, QColor(colors[ch]))
    p.end()
    return pm.scaled(pm.width() * scale, pm.height() * scale,
                     Qt.IgnoreAspectRatio, Qt.FastTransformation)


def _elide(text: str, limit: int = 24) -> str:
    """路径太长时中间省略，像素标签不做自动换行。"""
    return text if len(text) <= limit else text[:10] + "…" + text[-(limit - 11):]


# --------------------------------------------------------------- 页面
class PageGeneral(QWidget):
    """移动速度 / 体型缩放 / 常驻位置：改动即时写进 settings 并热应用。"""

    def __init__(self, cfg: dict, owner=None):
        super().__init__()
        self._owner = owner
        bot = cfg.get("bot", {})
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        s = DragSlider(300, 1500, bot.get("speed_px_per_sec", 900))
        val = PxLabel(f"{s.value()} px/s", WOOD, G_BODY, S_BODY)
        s.valueChanged.connect(lambda x: self._speed(x, val))
        line = QWidget()
        ll = QHBoxLayout(line)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(12)
        ll.addWidget(s, 1)
        ll.addWidget(val, 0, Qt.AlignVCenter)

        v.addWidget(Row("移动速度", line, expand=True))

        # 体型缩放四档（2026-11-28 用户定）：0.5 / 1 / 1.2 / 1.5，
        # 1× 就是现在屏幕上的大小；配置存百分比（50 / 100 / 120 / 150）。
        segs = QWidget()
        sl = QHBoxLayout(segs)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)
        cur = int(bot.get("scale", 100))
        self._scale_btns: list[PixelButton] = []
        for i, (pct, text) in enumerate(((50, "0.5×"), (100, "1×"),
                                         (120, "1.2×"), (150, "1.5×"))):
            b = PixelButton(text)
            b.setCheckable(True)
            b.setFixedSize(76, 34)
            b.setChecked(pct == cur)
            b.clicked.connect(lambda _=False, idx=i, p=pct: self._pick_scale(idx, p))
            sl.addWidget(b)
            self._scale_btns.append(b)
        sl.addStretch(1)
        v.addWidget(Row("体型缩放", segs))

        auto_on = bool((cfg.get("app") or {}).get("autostart", False))
        auto = PxCheck("开机自启", checked=auto_on)
        auto.toggled.connect(self._toggle_autostart)
        v.addWidget(Row("启动", auto))

        home = bot.get("home", [0, 0])
        hl = QWidget()
        hll = QHBoxLayout(hl)
        hll.setContentsMargins(0, 0, 0, 0)
        hll.setSpacing(12)
        self._coord = PxLabel(f"({home[0]}, {home[1]})", DEEP, G_BODY, S_BODY)
        coord = self._coord
        pick = PixelButton("设为当前位置")
        pick.clicked.connect(self._use_current_home)
        pick.setFixedSize(146, 36)
        hll.addWidget(coord, 0, Qt.AlignVCenter)
        hll.addStretch(1)
        hll.addWidget(pick)
        v.addWidget(Row("常驻位置", hl, last=True, expand=True))
        v.addStretch(1)

    # ---------- 交互 ----------
    def _speed(self, value: int, label: PxLabel) -> None:
        label.setText(f"{value} px/s")
        if self._owner:
            self._owner.set_cfg(("bot", "speed_px_per_sec"), int(value))

    def _pick_scale(self, idx: int, pct: int) -> None:
        for i, b in enumerate(self._scale_btns):
            b.setChecked(i == idx)
        if self._owner:
            self._owner.set_cfg(("bot", "scale"), int(pct))

    def _toggle_autostart(self, on: bool) -> None:
        if self._owner:
            self._owner.set_cfg(("app", "autostart"), bool(on))

    def _use_current_home(self) -> None:
        if not self._owner:
            return
        foot = self._owner.bot_foot()
        if foot is None:
            return
        self._coord.setText(f"({foot[0]}, {foot[1]})")
        self._owner.set_cfg(("bot", "home"), [int(foot[0]), int(foot[1])])


class PageTidy(QWidget):
    """提醒周期（off/daily/weekly）。2026-11-28 用户定：不要数量阈值，改周期提醒。"""

    def __init__(self, cfg: dict, owner=None):
        super().__init__()
        self._owner = owner
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # 提醒周期：三选一（关闭 = 不提醒）
        period = cfg.get("peek_period", "daily")
        segs = QWidget()
        sl = QHBoxLayout(segs)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)
        self._period_btns: list[PixelButton] = []
        for i, (key, text) in enumerate((("off", "关闭"), ("daily", "每天"),
                                         ("weekly", "每周"))):
            b = PixelButton(text)      # TODO(SETTINGS): 点击写回 peek_period
            b.setCheckable(True)
            b.setFixedSize(84, 34)
            b.setChecked(key == period)
            b.clicked.connect(lambda _=False, idx=i: self._pick(idx))
            sl.addWidget(b)
            self._period_btns.append(b)
        sl.addStretch(1)
        v.addWidget(Row("提醒周期", segs))

        # 豁免规则：翻成人话的 4 组（只读勾）
        ex = QWidget()
        el = QVBoxLayout(ex)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(8)
        for text in ("快捷方式 .lnk / .url", "临时与锁文件 ~$ / .tmp",
                     "文件夹与隐藏项", "未知后缀"):
            line = QWidget()
            ll = QHBoxLayout(line)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.setSpacing(12)
            cb = PixelButton("", check_style=True)   # 只读展示
            cb.setCheckable(True)
            cb.setChecked(True)
            cb.setFixedSize(26, 26)
            cb.setEnabled(False)
            ll.addWidget(cb)
            ll.addWidget(PxLabel(text, DEEP, G_BODY, S_BODY), 0, Qt.AlignVCenter)
            ll.addStretch(1)
            el.addWidget(line)
        v.addWidget(Row("豁免规则", ex, last=True, expand=True))
        v.addStretch(1)

    def _pick(self, idx: int) -> None:
        for i, b in enumerate(self._period_btns):
            b.setChecked(i == idx)
        key = ("off", "daily", "weekly")[idx]
        if self._owner:
            self._owner.set_cfg(("peek_period",), key)


class PageConvert(QWidget):
    """文件转换：输出目录（传给 filee-cli 的 -o）与完成动作（打开输出目录）。"""

    def __init__(self, cfg: dict, owner=None):
        super().__init__()
        self._owner = owner
        conv = cfg.get("convert", {})
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        out = conv.get("output_dir") or "与源文件同目录"
        self._path = PxLabel(_elide(out), DEEP, G_BODY, S_BODY)
        path = self._path
        pick = PixelButton("选择文件夹")
        pick.setFixedSize(146, 36)
        pick.clicked.connect(self._choose_dir)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(12)
        rl.addWidget(path, 0, Qt.AlignVCenter)
        rl.addStretch(1)
        rl.addWidget(pick)
        v.addWidget(Row("输出目录", row, expand=True))

        open_dir = PixelButton("", check_style=True)
        open_dir.setCheckable(True)
        open_dir.setChecked(conv.get("after_finish", "open") == "open")
        open_dir.setFixedSize(34, 34)
        open_dir.clicked.connect(
            lambda: self._after("open" if open_dir.isChecked() else "none"))
        self._after_btn = open_dir
        t1 = PxLabel("转换完打开输出目录", DEEP, G_BODY, S_BODY)
        hb = QWidget()
        hl = QHBoxLayout(hb)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(14)
        hl.addWidget(open_dir)
        hl.addWidget(t1, 0, Qt.AlignVCenter)
        hl.addStretch(1)
        v.addWidget(Row("完成动作", hb, last=True, expand=True))
        v.addStretch(1)

    def _choose_dir(self) -> None:
        if not self._owner:
            return
        folder = self._owner.pick_folder()
        if not folder:
            return
        self._path.setText(_elide(folder))
        self._owner.set_cfg(("convert", "output_dir"), folder)

    def _after(self, value: str) -> None:
        if self._owner:
            self._owner.set_cfg(("convert", "after_finish"), value)


class PxCheck(QAbstractButton):
    """像素勾选框：双线方框 + 粗阶梯勾（与皮肤卡片勾同款）。

    勾上 = 当前选择写入配置，成为启动默认；取消 = 回到内置默认。
    """

    def __init__(self, text: str, checked: bool = False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self._label = text_image(text, DEEP, 12, 2)
        self.setFixedSize(30 + self._label.width(),
                          max(28, self._label.height() + 6))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        y = (self.height() - 22) // 2
        if self.isChecked():
            pixel_rect(p, 0, y, 22, 22, [(0, DEEP), (2, WOOD), (3, WOOD)], 4)
            p.setPen(QPen(QColor(PAPER), 4, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin))
            p.drawPolyline([QPoint(5, y + 12), QPoint(9, y + 16), QPoint(16, y + 6)])
        else:
            pixel_rect(p, 0, y, 22, 22, [(0, DEEP), (2, WOOD), (3, PAPER)], 4)
        p.drawImage(30, (self.height() - self._label.height()) // 2, self._label)


class SkinCard(QAbstractButton):
    """外形卡片：缩略图 + 名称，选中时木框加粗并画勾。"""

    def __init__(self, skin_id: str, label: str, pm, checked: bool):
        super().__init__()
        self._id = skin_id
        self._label = label
        self._pm = pm
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(108, 154)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        if self.isChecked():
            pixel_rect(p, 0, 0, 108, 154,
                       [(0, DEEP), (3, WOOD), (5, LINE), (7, GROUND)])
        else:
            pixel_rect(p, 0, 0, 108, 154,
                       [(0, LINE), (2, WOOD), (3, GROUND)])
        if self._pm is not None and not self._pm.isNull():
            p.drawPixmap((108 - self._pm.width()) // 2, 12, self._pm)
        if self.isChecked():                      # 右上角粗阶梯勾
            p.fillRect(76, 6, 22, 22, QColor(WOOD))
            p.setPen(QPen(QColor(PAPER), 5, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin))
            p.drawPolyline([QPoint(81, 17), QPoint(86, 23), QPoint(95, 10)])
        # 标题 10px 网格 ×2 = 20px/字；卡内可用宽 ~96（两侧各 6px 边框）
        img = text_image(self._label, DEEP, 10, 2)
        if img.width() <= 96:
            p.drawImage((108 - img.width()) // 2, 112, img)
        else:                                     # 长名字折两行（浮空/机器人、Not/Gwen）
            if " " in self._label:
                head, tail = self._label.split(" ", 1)
            elif len(self._label) >= 5:
                head, tail = self._label[:len(self._label) - 3], self._label[len(self._label) - 3:]
            else:
                head, tail = self._label[:1], self._label[1:]
            for n, part in enumerate((head, tail)):
                line = text_image(part, DEEP, 10, 2)
                p.drawImage((108 - line.width()) // 2, 104 + n * 20, line)


class PageSkin(QWidget):
    """宠物外形：扫描 assets/skins/，点卡片立刻换装（写 bot.skin）。"""

    def __init__(self, cfg: dict, owner=None):
        super().__init__()
        from petbot.ui import sprites as sp
        self._owner = owner
        self._cfg = cfg
        cur = cfg.get("bot", {}).get("skin", "saucer")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(8)          # 4 张卡 ×108 + 3×8 = 456，正好等于内容区宽度
        self._cards: list[SkinCard] = []
        for i, (sid, _path) in enumerate(sp.skins()):
            meta = sp.skin_meta(sid)
            card = SkinCard(sid, meta.get("label", sid), sp.skin_preview(sid),
                            sid == cur)
            card.clicked.connect(lambda _=False, idx=i: self._pick(idx))
            self._cards.append(card)
            row.addWidget(card)
        row.addStretch(1)
        v.addLayout(row)
        v.addSpacing(10)
        v.addWidget(PxLabel("点一下即可换装，素材在 assets/skins/ 下。", WOOD, 12, 1))
        v.addSpacing(6)
        self._chk = PxCheck("设为默认", checked=(
            self._saved_value(("bot", "skin")) == cur))
        self._chk.toggled.connect(self._toggle_default)
        v.addWidget(self._chk)
        v.addStretch(1)

    def _pick(self, idx: int) -> None:
        for i, c in enumerate(self._cards):
            c.setChecked(i == idx)
            c.update()
        if self._owner:
            self._owner.set_cfg(("bot", "skin"), self._cards[idx]._id)
        self._chk.blockSignals(True)
        self._chk.setChecked(
            self._saved_value(("bot", "skin")) == self._cards[idx]._id)
        self._chk.blockSignals(False)

    # ---------- 设为默认 ----------
    def _saved_value(self, path: tuple):
        saved = self._owner.saved_cfg() if self._owner else self._cfg
        node = saved
        for key in path[:-1]:
            node = node.get(key, {}) if isinstance(node, dict) else {}
        return node.get(path[-1]) if isinstance(node, dict) else None

    def _toggle_default(self, checked: bool) -> None:
        if self._owner is None:
            return
        if not checked:            # 取消 = 回到内置默认外形
            self._owner.set_cfg(("bot", "skin"), DEFAULT_SKIN)
        self._owner.make_default()


class PageWall(QWidget):
    """桌面壁纸：主题选择（与 petbot/ui/settings_window.py 同源，预览用）。"""

    def __init__(self, cfg: dict, owner=None):
        super().__init__()
        from petbot.scene import theme as themes
        self._owner = owner
        self._cfg = cfg
        cur = cfg.get("scene", {}).get("theme", "open-01")
        cur = themes.ALIASES.get(cur, cur)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        ids = themes.available() or ["open-01"]
        row = QHBoxLayout()
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(10)
        self._ids: list[str] = []
        self._btns: list[PixelButton] = []
        for i, tid in enumerate(ids):
            label = themes.load(tid).label or tid
            b = PixelButton(label)
            b.setCheckable(True)
            b.setFixedSize(110, 40)
            b.setChecked(tid == cur)
            b.clicked.connect(lambda _=False, idx=i: self._pick(idx))
            row.addWidget(b)
            self._ids.append(tid)
            self._btns.append(b)
        row.addStretch(1)
        v.addLayout(row)
        v.addSpacing(10)
        v.addWidget(PxLabel("点一下即切换桌面壁纸主题，切换要几秒。", WOOD, 12, 1))
        v.addSpacing(6)
        self._chk = PxCheck("设为默认", checked=(
            self._saved_value(("scene", "theme")) == cur))
        self._chk.toggled.connect(self._toggle_default)
        v.addWidget(self._chk)
        v.addStretch(1)

    def _pick(self, idx: int) -> None:
        for i, b in enumerate(self._btns):
            b.setChecked(i == idx)
        if self._owner:
            self._owner.set_cfg(("scene", "theme"), self._ids[idx])
        # 勾选状态跟随「盘上保存的主题」：切到没保存过的主题自动取消勾
        self._chk.blockSignals(True)
        self._chk.setChecked(
            self._saved_value(("scene", "theme")) == self._ids[idx])
        self._chk.blockSignals(False)

    # ---------- 设为默认 ----------
    def _saved_value(self, path: tuple):
        """盘上 settings.json 里 path 处的值（预览无 app 时退回传入 cfg）。"""
        saved = self._owner.saved_cfg() if self._owner else self._cfg
        node = saved
        for key in path[:-1]:
            node = node.get(key, {}) if isinstance(node, dict) else {}
        return node.get(path[-1]) if isinstance(node, dict) else None

    def _toggle_default(self, checked: bool) -> None:
        if self._owner is None:
            return
        if not checked:            # 取消 = 回到内置默认主题（海岛）
            self._owner.set_cfg(("scene", "theme"), DEFAULT_THEME)
        self._owner.make_default()


# --------------------------------------------------------------- 主窗
class SettingsWindow(QWidget):
    """外框 + 标题带 + 左导航 + 右内容，全部自绘像素。"""

    def __init__(self, app=None):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(WIN_W, WIN_H)
        self._drag = None
        self._app = app
        cfg = getattr(app, "settings", None) or json.loads(
            (ROOT / "config" / "settings.json").read_text(encoding="utf-8"))

        top = FRAME + TITLE_H + PAD

        # 标题左侧头像
        src = ASSETS / "idle_0.png"
        head_img = QPixmap(str(src)).copy(QRect(0, 0, 64, 40)) if src.is_file() else None

        class _Head(QWidget):
            def paintEvent(self_, e):
                if head_img is not None:
                    QPainter(self_).drawPixmap(0, 0, head_img.scaled(
                        36, 40, Qt.IgnoreAspectRatio, Qt.FastTransformation))

        head = _Head(self)
        head.setGeometry(FRAME + 10, FRAME + 4, 36, 40)
        head.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        close = PixelButton("×")
        close.setFixedSize(28, 28)
        close.move(WIN_W - FRAME - 38, FRAME + 9)
        close.setParent(self)
        close.clicked.connect(self.close)

        # 左导航
        nav = QWidget(self)
        nav.setGeometry(FRAME + PAD, top, NAV_W, WIN_H - FRAME - PAD - top)
        nav.setStyleSheet("background: transparent;")
        nv = QVBoxLayout(nav)
        nv.setContentsMargins(0, 0, 8, 0)
        nv.setSpacing(8)
        self._nav_btns: list[PixelButton] = []
        for i, (rows, name) in enumerate(zip(
                (GEAR, FOLDER, CONVERT, SKIN, WALL),
                ("通用", "桌面整理", "文件转换", "宠物外形", "桌面壁纸"))):
            b = PixelButton(name, align_left=True, icon=pixmap(rows, ICONS, 2),
                            icon_on=pixmap(rows, ICONS_ON, 2))
            b.setCheckable(True)
            b.setFixedHeight(46)
            b.clicked.connect(lambda _=False, idx=i: self._switch(idx))
            nv.addWidget(b)
            self._nav_btns.append(b)
        nv.addStretch(1)
        ver = PxLabel("配置 v2", WOOD, 12, 1)
        nv.addWidget(ver, 0, Qt.AlignHCenter)

        # 右内容
        cx = FRAME + PAD + NAV_W + PAD + 10
        cw = WIN_W - FRAME - PAD - cx
        ch = WIN_H - FRAME - PAD - top
        self._content = QWidget(self)
        self._content.setGeometry(cx, top, cw, ch)
        self._content.setStyleSheet("background: transparent;")
        cv = QVBoxLayout(self._content)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)

        self._page_title = PxLabel("通用", DEEP, 12, 2)
        cv.addWidget(self._page_title)
        cv.addSpacing(8)

        self._pages = QStackedWidget()
        self._pages.setStyleSheet("background: transparent;")
        cv.addWidget(self._pages, 1)

        cv.addSpacing(8)
        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(12)
        self._hint = PxLabel("改动立即生效", WOOD, 12, 1)
        fl.addWidget(self._hint, 1, Qt.AlignVCenter)
        save = PixelButton("保存", fill=True)
        save.setFixedSize(104, 36)
        save.clicked.connect(self._save)
        fl.addWidget(save)
        cv.addWidget(foot)

        for w in (PageGeneral(cfg, self), PageTidy(cfg, self), PageConvert(cfg, self),
                  PageSkin(cfg, self), PageWall(cfg, self)):
            w.setStyleSheet("background: transparent;")
            self._pages.addWidget(w)
        self._nav_btns[0].setChecked(True)

    _TITLES = ("通用", "桌面整理", "文件转换", "宠物外形", "桌面壁纸")

    def _switch(self, idx: int) -> None:
        self._pages.setCurrentIndex(idx)
        self._page_title.setText(self._TITLES[idx])
        for i, b in enumerate(self._nav_btns):
            b.setChecked(i == idx)

    # ---------- 配置桥 ----------
    def set_cfg(self, path: tuple, value) -> None:
        """写进 app.settings（没有 app 时写本地 cfg），然后热应用。"""
        cfg = getattr(self._app, "settings", None)
        if cfg is None:
            return
        node = cfg
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = value
        self._apply()

    def _apply(self) -> None:
        if self._app is not None:
            self._app.apply_settings()

    def _save(self) -> None:
        if self._app is not None:
            self._app.save_settings_now()
            self._hint.setText("已保存")

    def make_default(self) -> None:
        """把当前设置整份写盘：当前选择即成为启动默认。"""
        self._save()
        self._hint.setText("已设为默认")

    def saved_cfg(self) -> dict:
        """盘上 settings.json（与内存中的 app.settings 区分）。"""
        try:
            return json.loads(
                (ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
        except Exception:
            return {}

    def pick_folder(self) -> str:
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(self, "选择转换结果的保存目录")
        return folder or ""

    def bot_foot(self):
        bot = getattr(self._app, "bot", None)
        return bot.foot if bot is not None else None

    # ---------- 拖拽 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < FRAME + TITLE_H:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None

    # ---------- 外框 ----------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        w, h = self.width(), self.height()

        # 像素外框：4px 深描边 -> 10px 主木 -> 2px 亮线（不留缝）
        pixel_rect(p, 0, 0, w, h,
                   [(0, DEEP), (4, WOOD), (14, LINE), (FRAME, GROUND)], CUT)

        # 标题带：整宽主木条，底部 3px 深缝
        pixel_rect(p, FRAME, FRAME, w - 2 * FRAME, TITLE_H,
                   [(0, WOOD)], CUT - 8)
        p.fillRect(FRAME, FRAME + TITLE_H - 3, w - 2 * FRAME, 3, QColor(DEEP))

        # 两端角括号（像素 2px 粗）
        for x0 in (FRAME + 6, w - FRAME - 16):
            p.fillRect(x0, FRAME + 8, 10, 3, QColor(PAPER))
            p.fillRect(x0, FRAME + 8, 3, 16, QColor(PAPER))

        # 标题：深棕投影 + 纸白像素字
        tr = QRect(FRAME, FRAME, w - 2 * FRAME, TITLE_H - 3)
        img_sh = text_image("桌宠设置", DEEP, G_TITLE, S_TITLE)
        img = text_image("桌宠设置", PAPER, G_TITLE, S_TITLE)
        x0 = tr.center().x() - img.width() // 2
        y0 = tr.center().y() - img.height() // 2
        for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3)):
            p.drawImage(x0 + dx, y0 + dy, img_sh)
        p.drawImage(x0, y0, img)

        # 导航/内容竖直分隔：3px 主线 + 拐头
        dx = FRAME + PAD + NAV_W + PAD // 2
        y0 = FRAME + TITLE_H + PAD
        p.fillRect(dx, y0, 3, h - FRAME - PAD - y0, QColor(WOOD))
        p.fillRect(dx - 4, y0, 11, 3, QColor(WOOD))


class _PreviewApp:
    """预览用的假 app：只提供 settings，不写盘、不热应用。"""

    def __init__(self, cfg: dict):
        self.settings = cfg
        self.bot = None

    def apply_settings(self) -> None:
        pass

    def save_settings_now(self) -> None:
        pass


def main() -> None:
    app = QApplication(sys.argv)
    cfg = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    win = SettingsWindow(_PreviewApp(cfg))
    win.show()
    if "--page" in sys.argv:
        win._switch(int(sys.argv[sys.argv.index("--page") + 1]))
    if "--shot" in sys.argv:
        from PySide6.QtCore import QTimer
        out = Path(sys.argv[sys.argv.index("--shot") + 1])

        def snap():
            win.grab().save(str(out))
            app.quit()

        QTimer.singleShot(300, snap)
        app.exec()
        print(f"截图已存 {out}")
        return
    app.exec()


if __name__ == "__main__":
    main()
