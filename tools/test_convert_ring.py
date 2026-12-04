"""Headless checks for the conversion ring (no desktop is touched).

Run:  set QT_QPA_PLATFORM=offscreen && .venv\\Scripts\\python.exe tools\\test_convert_ring.py
      (the script sets the platform itself)
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEventLoop, QPoint, QPointF, QTimer  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from petbot.convert import categories  # noqa: E402
from petbot.convert.bridge import ConvertBridge, find_cli  # noqa: E402
from petbot.convert.ring import R_IN, R_OUT, RingMenu  # noqa: E402

fails: list[str] = []


def check(cond: bool, what: str) -> None:
    print(("  ok   " if cond else "  FAIL ") + what)
    if not cond:
        fails.append(what)


def test_tables() -> None:
    print("\n[扇区表]")
    check(categories.targets_for("a.jpg") == ["png", "webp", "gif", "ico", "pdf"], "jpg 不含 jpg")
    check(categories.targets_for("a.png")[0] == "jpg", "png 首项是 jpg")
    check("pdf-ops" in categories.targets_for("a.pdf"), "pdf 带工具扇区")
    check(categories.targets_for("a.xyz") == [], "未知格式空表")
    check(categories.resolve("A.JPG")[1] == "jpg", "大写扩展名归一")
    check(categories.targets_for("a.jpg", {"image": ["pdf", "jpg"]}) == ["pdf"], "settings 覆盖生效")
    check(categories.cli_args("a.pdf", "合并 PDF") == ["--preset", "merge-pdf"], "合并走 preset")


def test_ring_geometry(app: QApplication) -> None:
    print("\n[圆环命中]")
    ring = RingMenu()
    targets = ["jpg", "png", "webp", "gif", "ico", "pdf"]
    ring.open_at(400, 300, "旅拍.heic", targets, "#1d9e75", note="源格式 HEIC 已排除")
    c = ring._center
    span = 360.0 / len(targets)
    all_ok = True
    for i in range(len(targets)):
        mid = math.radians(-90 + (i + 0.5) * span)
        for r in (R_IN + 8, (R_IN + R_OUT) / 2, R_OUT - 6):
            pt = QPointF(c.x() + r * math.cos(mid), c.y() + r * math.sin(mid))
            if ring._slice_of_point(pt) != i:
                all_ok = False
                print(f"    slice {i} r={r} -> {ring._slice_of_point(pt)}")
    check(all_ok, "六个扇区中线都命中自己")
    check(ring._slice_of_point(c) == -1, "中心圆盘不算扇区")
    edge = QPointF(c.x() + (R_OUT + 40), c.y())
    check(ring._slice_of_point(edge) == -1, "环外空白不算扇区")
    ring.close()

    # 最小圆环：两个扇区
    ring2 = RingMenu()
    ring2.open_at(400, 300, "a.zip", ["zip", "7z"], "#5f5e5a")
    c2 = ring2._center
    spans = 360.0 / 2
    ok2 = all(
        ring2._slice_of_point(QPointF(
            c2.x() + 100 * math.cos(math.radians(-90 + (i + 0.5) * spans)),
            c2.y() + 100 * math.sin(math.radians(-90 + (i + 0.5) * spans)))) == i
        for i in range(2))
    check(ok2, "两扇区布局正确")
    ring2.close()


def test_bridge(app: QApplication) -> None:
    print("\n[真实转换]")
    cli = find_cli(ROOT / "Filee")
    check(cli is not None, f"找到 filee-cli: {cli}")
    if cli is None:
        return
    from PIL import Image
    tmp = Path(tempfile.mkdtemp(prefix="ring_test_"))
    src = tmp / "小 测试.jpg"
    Image.new("RGB", (40, 30), (200, 90, 40)).save(src, "JPEG")

    got: dict = {}
    loop = QEventLoop()
    bridge = ConvertBridge(cli)
    bridge.done.connect(lambda s, outs, note: (got.update(ok=outs), loop.quit()))
    bridge.failed.connect(lambda s, msg: (got.update(err=msg), loop.quit()))
    bridge.progress.connect(lambda s, f: got.__setitem__("max_progress", max(got.get("max_progress", 0), f)))
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(loop.quit)
    guard.start(60_000)

    started = bridge.convert(str(src), "png")
    check(started, "任务已入队")
    loop.exec()
    check("ok" in got, f"转换成功 {got.get('ok')}")
    check(any(str(p).endswith(".png") for p in got.get("ok", [])), "产出 png")
    check(got.get("max_progress", 0) > 0, f"收到进度事件 max={got.get('max_progress')}")
    check(Path(got["ok"][0]).exists() if got.get("ok") else False, "输出文件真的在磁盘上")


def test_ring_pixels(app: QApplication) -> None:
    """Render the ring and check real pixels: each slice mid-line must carry
    its own colour. Catches arc-sweep mistakes that labels alone would hide."""
    print("\n[圆环渲染]")
    ring = RingMenu()
    targets = ["pdf", "md", "txt", "html"]      # docx 拖进去的样子
    ring.open_at(500, 400, "瑶海区墙绘.docx", targets, "#185fa5", note="源格式 DOCX 已排除")
    ring._scale = 1.0                            # skip the pop-in animation
    ring.update()
    img = ring.grab().toImage()
    c = ring._center
    span = 360.0 / len(targets)
    expected = QColor("#185fa5")
    ok = True
    for i, t in enumerate(targets):
        mid = math.radians(-90 + (i + 0.5) * span)
        # 加粗标签占满中线径向带，单点采样会撞到字。改为径向扫描：
        # 透明标签底和明暗带都算扇区色，只有字（奶油色）不算，≥50% 即过。
        hits = total = 0
        for r in range(R_IN + 5, R_OUT - 13):
            x = int(round(c.x() + r * math.cos(mid)))
            y = int(round(c.y() + r * math.sin(mid)))
            px = img.pixelColor(x, y)
            total += 1
            if abs(px.red() - expected.red()) <= 24 and abs(px.blue() - expected.blue()) <= 24:
                hits += 1
        if hits / total < 0.5:
            ok = False
            print(f"    {t} 中线扇区色占比 {hits}/{total}")
    check(ok, "四个扇区中线颜色都对")

    # A wrong sweep leaves the backing disc showing through; a correct ring is
    # solid colour for the whole circumference.
    dark = 0
    for deg in range(0, 360, 2):
        a = math.radians(deg)
        px = img.pixelColor(int(round(c.x() + 100 * math.cos(a))),
                            int(round(c.y() + 100 * math.sin(a))))
        if px.red() < 60 and px.green() < 60:
            dark += 1
    check(dark < 12, f"环带基本铺满（底色露出 {dark}/180 个采样点）")

    centre = img.pixelColor(int(c.x()), int(c.y() - 50))
    check(centre.red() > 230 and centre.green() > 200, f"中心盘是浅色 {centre.name()}")
    ring.close()

    ring2 = RingMenu()
    ring2.open_at(500, 400, "PixPin_2026-11-23.png", ["jpg", "webp", "gif", "ico", "pdf"],
                  "#1d9e75")
    ring2._scale = 1.0
    ring2.update()
    img2 = ring2.grab().toImage()
    c2 = ring2._center
    span2 = 360.0 / 5
    all_ok = True
    for i in range(5):
        mid = math.radians(-90 + (i + 0.5) * span2)
        hits = total = 0
        for r in range(R_IN + 5, R_OUT - 13):   # 径向扫描，避开单点撞标签
            x = int(round(c2.x() + r * math.cos(mid)))
            y = int(round(c2.y() + r * math.sin(mid)))
            px = img2.pixelColor(x, y)
            total += 1
            if abs(px.red() - 0x1d) <= 24 and abs(px.green() - 0x9e) <= 24:
                hits += 1
        if hits / total < 0.5:
            all_ok = False
            print(f"    slice {i} 中线扇区色占比 {hits}/{total}")
    check(all_ok, "五扇区中线颜色都对")
    ring2.close()


def test_bot_drop(app: QApplication) -> None:
    print("\n[机器人接收拖放]")
    from PySide6.QtCore import QMimeData, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from petbot.ui.robot_window import RobotWindow

    bot = RobotWindow(scale=2, speed=900, frame_ms=90)
    got: dict = {}
    bot.set_drop_callback(lambda p, x, y: got.update(path=p, x=x, y=y))
    check(bot.acceptDrops(), "RobotWindow 接受拖放")

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(r"C:\tmp\旅拍.heic")])
    enter = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(bot, enter)
    check(enter.isAccepted(), "dragEnter 被接受")
    ev = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    bot.dropEvent(ev)   # sendEvent would need a real OLE drag session
    check(got.get("path", "").endswith("旅拍.heic"), f"drop 回调收到路径 {got.get('path')}")

    # a URL list without local files must be refused
    got.clear()
    mime2 = QMimeData()
    mime2.setUrls([QUrl("https://example.com/a.jpg")])
    ev2 = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime2, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(bot, ev2)
    check("path" not in got, "网络 URL 不触发转换")

    bot.set_progress(0.5)
    check(bot._progress == 0.5, "进度条数值可设")
    bot.set_progress(None)
    check(bot._progress is None, "进度条可隐藏")
    bot.close()


def main() -> int:
    app = QApplication.instance() or QApplication([])
    test_tables()
    test_ring_geometry(app)
    test_ring_pixels(app)
    test_bot_drop(app)
    test_bridge(app)
    print("\n" + ("全部通过" if not fails else f"{len(fails)} 项失败: {fails}"))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
