"""Headless check of the tidy stage: fake robot, real icon coordinates."""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from petbot.config import load_settings  # noqa: E402
from petbot.core.models import Plan  # noqa: E402
from petbot.core.orchestrator import Orchestrator  # noqa: E402
from petbot.desktop.arrange import (  # noqa: E402
    _grid_xs, _grid_ys, compute_targets,
)
from petbot.desktop.icons import DesktopIcons  # noqa: E402
from petbot.desktop.stage import active_order  # noqa: E402
from petbot.desktop.win32defs import desktop_dir, set_dpi_awareness  # noqa: E402


class FakeBot:
    def __init__(self):
        self.bubble = ""
        self.carry = None
        self.walks = 0

    def set_bubble(self, text):
        self.bubble = text

    def set_carry(self, icon, after=None):
        self.carry = icon
        if after:
            after()

    def play(self, state, duration_ms, after=None):
        if after:
            after()

    def walk_to(self, x, y, on_arrive=None):
        self.walks += 1
        if on_arrive:
            on_arrive()

    def show_at(self, x, y):
        pass

    def isVisible(self):
        return True


def main() -> int:
    set_dpi_awareness()
    qapp = QApplication([])
    settings = load_settings()
    desktop = Path(desktop_dir())
    cats = set(settings["categories"].values())

    # Scatter three icons into free cells so the tidy stage has work to do.
    with DesktopIcons() as r:
        items = r.items()
        order = active_order(settings, desktop, set())
        targets = compute_targets(r, items, desktop, order, cats)
        blocked = set(targets.values()) | {(i.left, i.top) for i in items}
        free = [(x, y) for x in _grid_xs(r, 260, 900) for y in _grid_ys(r, 150, 800)
                if (x, y) not in blocked]
        loose = [it for it in items if it.name not in cats][:3]
        r.freeze_paint()
        for it, cell in zip(loose, free[::9]):
            r.set_position(it.index, *cell)
        r.thaw_paint()
    time.sleep(0.25)
    print("scattered:", [it.name[:18] for it in loose])

    bot = FakeBot()
    orch = Orchestrator(settings, bot)
    plan = Plan(moves=[], desktop=desktop)
    result = {}

    def done(info):
        result.update(info)
        qapp.quit()

    orch.run(plan, on_done=done)
    qapp.exec()

    print("done:", result)
    print("walks:", bot.walks)

    with DesktopIcons() as r:
        items = r.items()
        px, py = r.pitch()
        order = active_order(settings, desktop, set())
        t = compute_targets(r, items, desktop, order, cats)
        bad = [it.name for it in items
               if it.index in t and (abs(it.left - t[it.index][0]) >= px // 2
                                     or abs(it.top - t[it.index][1]) >= py // 2)]
    print("off-target:", len(bad), bad)
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
