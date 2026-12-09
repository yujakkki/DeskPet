"""Render a GIF of the real carry performance for visual review.

Reads the actual desktop plan, so the preview shows the real files, the real
folder labels and the same compacted 3x3 geometry the bot will use.

Usage:  .venv\\Scripts\\python.exe tools\\preview_gif.py [--max-files 4]
Output: preview/choreography.gif + preview/index.html
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QFileInfo, QSize, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QFileIconProvider

from petbot.config import load_settings
from petbot.desktop.scan import scan
from petbot.desktop.stage import active_order
from petbot.ui.robot_window import RobotWindow

CANVAS = (620, 620)
BG = QColor("#14233d")            # dark starry wallpaper tone
GRID = QColor(255, 255, 255, 18)
FRAME_MS = 45

PITCH = (76, 100)                 # same cell size as the real desktop grid
BLOCK_CENTRE = (330, 300)         # where the 3x3 block sits on this canvas
SOURCE_X = 74                     # left column of files waiting to be carried
SOURCE_TOP = 120
SOURCE_GAP = 104
ICON_H = 46

TEXT = QColor("#dfe7f5")
DIM = QColor("#8fa3c8")


def cell_xy(slot: int, cols: int = 3) -> tuple[int, int]:
    """Top-left of grid cell `slot`, matching petbot.desktop.icons.centre_cell."""
    cx, cy = BLOCK_CENTRE
    col, row = slot % cols, slot // cols
    return (int(cx + (col - (cols - 1) / 2) * PITCH[0] - PITCH[0] / 2),
            int(cy + (row - 1) * PITCH[1] - PITCH[1] / 2))


def source_xy(index: int) -> tuple[int, int]:
    return SOURCE_X, SOURCE_TOP + index * SOURCE_GAP


def trim_alpha(img: QImage) -> QImage:
    """Drop the transparent padding every shell icon carries around it."""
    return RobotWindow._trim_transparent(img)


def shell_pixmap(path: Path, provider: QFileIconProvider, height: int = ICON_H) -> QPixmap:
    if not path or not Path(path).exists():
        return QPixmap()
    icon = provider.icon(QFileInfo(str(path)))
    if icon.isNull():
        return QPixmap()
    raw = icon.pixmap(QSize(256, 256)).toImage().convertToFormat(QImage.Format_ARGB32)
    return QPixmap.fromImage(trim_alpha(raw)).scaled(
        QSize(height, height), Qt.KeepAspectRatio, Qt.SmoothTransformation
    )


def elide(text: str, limit: int = 14) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def draw_folder(painter: QPainter, slot: int, label: str, count: int,
                flash: int = 0) -> None:
    x, y = cell_xy(slot)
    cx, cy = x + PITCH[0] // 2, y + 26
    painter.setPen(QColor("#3b3527"))
    painter.setBrush(QColor("#d9a441"))
    painter.drawRoundedRect(cx - 19, cy - 10, 38, 27, 4, 4)
    painter.setBrush(QColor("#c08f2f"))
    painter.drawRoundedRect(cx - 19, cy - 16, 17, 9, 3, 3)
    if flash:
        painter.setBrush(QColor(255, 245, 200, flash))
        painter.drawRoundedRect(cx - 21, cy - 18, 42, 37, 5, 5)

    painter.setPen(TEXT)
    painter.setFont(QFont("Microsoft YaHei", 7))
    painter.drawText(x - 6, cy + 34, PITCH[0] + 12, 14, Qt.AlignHCenter, label)
    if count:
        painter.setPen(DIM)
        painter.setFont(QFont("Microsoft YaHei", 6))
        painter.drawText(x - 6, cy + 46, PITCH[0] + 12, 12, Qt.AlignHCenter, str(count))


def draw_file(painter: QPainter, index: int, pixmap: QPixmap, name: str,
              alpha: int = 255) -> None:
    x, y = source_xy(index)
    painter.setOpacity(alpha / 255)
    if not pixmap.isNull():
        painter.drawPixmap(x, y, pixmap)
    else:
        painter.setPen(DIM)
        painter.setBrush(TEXT)
        painter.drawRoundedRect(x + 6, y, 32, 42, 5, 5)
    painter.setOpacity(1.0)
    painter.setPen(TEXT)
    painter.setFont(QFont("Microsoft YaHei", 6))
    painter.drawText(x - 34, y + ICON_H + 4, PITCH[0] + 62, 26,
                     Qt.AlignHCenter | Qt.TextWordWrap, elide(name, 12))


def snap(bot: RobotWindow, foot: tuple[float, float], frame) -> QImage:
    canvas = QPixmap(*CANVAS)
    canvas.fill(BG)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    for x in range(0, CANVAS[0], 52):
        for y in range(0, CANVAS[1], 52):
            painter.setPen(GRID)
            painter.drawPoint(x, y)

    for slot, label, count, flash in frame["folders"]:
        draw_folder(painter, slot, label, count, flash)
    for idx, pixmap, name, alpha in frame["files"]:
        draw_file(painter, idx, pixmap, name, alpha)

    sprite = bot.grab()
    painter.drawPixmap(int(foot[0] - bot.width() / 2),
                       int(foot[1] - bot._foot_offset), sprite)
    painter.end()
    return canvas.toImage()


def lerp(a, b, t):
    return a + (b - a) * t


def ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def build_plan(settings: dict) -> tuple[list[dict], list[str]]:
    """Real moves for the preview; falls back to folder contents when tidy."""
    plan = scan(settings)
    moves = [{"src": m.src, "label": m.category_label} for m in plan.moves]
    desktop = plan.desktop

    if not moves:
        # Nothing on the desktop: preview what the next batch will look like by
        # sampling one real file out of each category folder.
        for label in active_order(settings, desktop):
            folder = desktop / label
            if not folder.is_dir():
                continue
            for f in sorted(folder.iterdir()):
                if f.is_file():
                    moves.append({"src": f, "label": label})
                    break

    labels = active_order(settings, desktop, {m["label"] for m in moves})
    return moves, labels


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-files", type=int, default=4,
                        help="how many files the preview carries")
    args = parser.parse_args(argv)

    settings = load_settings()
    app = QApplication([])
    bot = RobotWindow(scale=settings["bot"]["scale"],
                      speed=settings["bot"]["speed_px_per_sec"],
                      frame_ms=settings["bot"]["frame_ms"])
    bot.show()
    app.processEvents()

    moves, labels = build_plan(settings)
    provider = QFileIconProvider()

    carried = moves[: args.max_files]
    queue = [
        {"start": source_xy(i),
         "name": carried[i]["src"].name,
         "pixmap": shell_pixmap(carried[i]["src"], provider),
         "label": carried[i]["label"],
         "slot": labels.index(carried[i]["label"]) if carried[i]["label"] in labels else 0}
        for i in range(len(carried))
    ]
    counts: dict[str, int] = {}
    plan_now = scan(settings)
    for m in plan_now.moves:
        counts[m.category_label] = counts.get(m.category_label, 0) + 1
    if not counts:
        # Tidy desktop: show what each folder already holds.
        for label in labels:
            folder = plan_now.desktop / label
            if folder.is_dir():
                counts[label] = sum(1 for f in folder.iterdir() if f.is_file())

    print(f"带走的文件 {len(queue)} 个 / 文件夹 {len(labels)} 个: {labels}")

    frames: list[QImage] = []
    tmpdir = Path(tempfile.mkdtemp(prefix="deskpet-preview-"))

    def capture(foot, state, phase, folders, files):
        bot.anim.state = state
        bot.anim._elapsed = phase * bot.anim.frame_ms
        bot.step_carry_fx(32)      # 没有事件循环，手动推进吸入/放下过渡
        if state == "put" and phase == 0:
            bot._emit_sparks()     # 落位粒子
        bot.step_sparks(32)
        frames.append(snap(bot, foot, {"folders": folders, "files": files}))

    rest_files = [(i, q["pixmap"], q["name"], 255) for i, q in enumerate(queue)]
    visible: list[tuple] = []

    HOME = (520, 520)                 # bottom-right, clear of both the files and the block
    foot = HOME
    for i in range(4):
        capture(foot, "idle", i, visible, rest_files)

    for q_index, q in enumerate(queue):
        target_slot = q["slot"]
        final_footers = [
            (labels.index(label), label, counts.get(label, 0), 0)
            for label in labels
            if label not in {x[1] for x in visible}
        ]

        # walk to the file (always from wherever the bot currently stands)
        start = (foot[0], foot[1])
        dest = (q["start"][0] + 46, q["start"][1] + ICON_H // 2 + 6)
        for i in range(18):
            t = ease(i / 17)
            capture((lerp(start[0], dest[0], t), lerp(start[1], dest[1], t)),
                    "walk", i, visible, rest_files)

        # pick up: the desktop icon vanishes the same instant
        bot.set_carry(provider.icon(QFileInfo(str(carried[q_index]["src"]))))
        remaining = [f for f in rest_files if f[0] != q_index]
        for i in range(4):
            capture(dest, "pick", i, visible, remaining)

        # carry it to its folder cell
        cell = cell_xy(target_slot)
        drop = (cell[0] + PITCH[0] // 2, cell[1] + PITCH[1] - 8)
        for i in range(18):
            t = ease(i / 17)
            capture((lerp(dest[0], drop[0], t), lerp(dest[1], drop[1], t)),
                    "carry", i, visible, remaining)

        # drop: folder appears on this very cell
        label = q["label"]
        for i in range(5):
            shown = visible + [(target_slot, label, counts.get(label, 1), 90 + i * 30)]
            capture(drop, "put", i, shown, remaining)
        visible = visible + [(target_slot, label, counts.get(label, 1), 0)]
        bot.set_carry(None)
        rest_files = remaining
        foot = drop

    # remaining folders pop in
    for slot, label in enumerate(labels):
        if any(v[1] == label for v in visible):
            continue
        for i in range(2):
            capture(foot, "idle", i,
                    visible + [(slot, label, counts.get(label, 0), 120 - i * 50)],
                    rest_files)
        visible = visible + [(slot, label, counts.get(label, 0), 0)]

    # step aside so the finished block is fully visible
    for i in range(12):
        t = ease(i / 11)
        capture((lerp(foot[0], HOME[0], t), lerp(foot[1], HOME[1], t)),
                "walk", i, visible, rest_files)
    for i in range(6):
        capture(HOME, "idle", i, visible, rest_files)

    paths = []
    for i, img in enumerate(frames):
        p = tmpdir / f"f{i:03d}.png"
        img.save(str(p))
        paths.append(p)

    from PIL import Image
    imgs = [Image.open(p).convert("RGB") for p in paths]
    out_dir = Path(__file__).resolve().parents[1] / "preview"
    out_dir.mkdir(exist_ok=True)
    gif = out_dir / "choreography.gif"
    step = 2 if len(imgs) > 70 else 1
    keep = imgs[::step]
    keep[0].save(gif, save_all=True, append_images=keep[1:],
                 duration=FRAME_MS * step, loop=0, optimize=True)

    listing = "".join(
        f"<li>{label} — {counts.get(label, 0)} 项</li>" for label in labels
    )
    shot = out_dir / "desktop-shot.png"
    shot_block = ""
    if shot.exists():
        shot_block = (
            "<div style='margin-top:26px;font-size:13px;letter-spacing:2px;opacity:.7'>"
            "整理后实际排版（离屏截图，不受打开的窗口影响）</div>"
            f"<img src='desktop-shot.png?{shot.stat().st_mtime_ns}' "
            "style='width:720px;margin-top:10px;border-radius:10px;"
            "box-shadow:0 12px 40px #0008'>"
        )

    html = out_dir / "index.html"
    html.write_text(
        "<!doctype html><meta charset='utf-8'>"
        "<title>DeskPet 搬运预览</title>"
        "<body style='margin:0;background:#0d1728;color:#dfe7f5;"
        "font-family:Microsoft YaHei,system-ui;display:flex;flex-direction:column;"
        "align-items:center;min-height:100vh;padding:28px 0;box-sizing:border-box'>"
        "<div style='font-size:13px;letter-spacing:2px;opacity:.7;margin-bottom:12px'>"
        "抱起 → 端走 → 放进文件夹（真实计划）</div>"
        f"<img src='choreography.gif?{len(keep)}' style='width:520px;"
        "image-rendering:pixelated;border-radius:10px;box-shadow:0 12px 40px #0008'>"
        "<div style='margin-top:14px;font-size:12px;opacity:.55'>"
        f"{len(keep)} 帧 · {FRAME_MS * step}ms/帧</div>"
        f"<ul style='margin:18px 0 0;font-size:12px;line-height:1.9;opacity:.75;"
        f"list-style:none;padding:0;text-align:center'>{listing}</ul>"
        f"{shot_block}</body>",
        encoding="utf-8",
    )
    print(f"gif:  {gif}  frames={len(keep)}  {gif.stat().st_size // 1024}KB")
    print(f"html: {html}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
