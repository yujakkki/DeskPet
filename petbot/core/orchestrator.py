"""Batch orchestration: sequence the choreography, own the journal, handle stop."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QTimer

from ..core.models import Plan
from ..desktop.arrange import TidyStep, arrange_desktop, plan_tidy
from ..desktop.icons import DesktopIcons, DesktopUnavailable
from ..desktop.stage import (
    active_order, category_feet, create_folder_at_centre,
)
from ..desktop.win32defs import notify_item_removed, user32
from ..fsops.journal import Journal
from ..fsops.mover import move_file
from ..fsops.transaction import new_batch_id
from ..ui.choreography import Choreographer


class Orchestrator:
    def __init__(self, settings: dict, bot, journal: Journal | None = None,
                 home_provider=None):
        self.settings = settings
        self.bot = bot
        self.journal = journal or Journal()
        # 常驻位置（默认主屏右下角）。由 app 注入；不注入时退回 settings 里的 home。
        self._home_provider = home_provider
        self.stopped = False
        self._plan: Plan | None = None
        self._batch = ""
        self._index = 0
        self._moved = 0
        self._failed = 0
        self._choreo: Choreographer | None = None
        self._on_progress = None
        self._on_done = None
        self._created: set[str] = set()
        self._steps: list[TidyStep] = []
        self._tidy_i = 0

    def request_stop(self) -> None:
        self.stopped = True
        self.bot.set_bubble("收工啦")

    @property
    def running(self) -> bool:
        return self._plan is not None

    def _home_foot(self) -> tuple[int, int] | None:
        """机器人整理完该回的常驻位置。"""
        if self._home_provider is not None:
            return self._home_provider()
        home = self.settings.get("bot", {}).get("home")
        if isinstance(home, (list, tuple)) and len(home) == 2:
            return int(home[0]), int(home[1])
        return None

    def run(self, plan: Plan, on_progress=None, on_done=None) -> str:
        if self.running:
            raise RuntimeError("整理正在进行中")
        self.stopped = False
        self._plan = plan
        self._index = 0
        self._moved = self._failed = 0
        self._batch = new_batch_id()
        self._on_progress = on_progress
        self._on_done = on_done

        self._created.clear()
        QTimer.singleShot(200, self._start)

        self.journal.append(self._batch, "begin", count=plan.count,
                            desktop=str(plan.desktop), dry_run=bool(self.settings.get("dry_run")))
        self.journal.batch_header(self._batch, {
            "batch": self._batch, "count": plan.count, "created_at": plan.created_at,
            "moves": [{"src": str(m.src), "dst": str(m.dst), "category": m.category,
                       "lv": m.icon_level, "foot": m.foot} for m in plan.moves],
        })
        return self._batch

    def _start(self) -> None:
        # No silent pre-arrange any more: the centre block gets freed as the
        # bot claims its slots, and the strays are pushed into columns by the
        # bot afterwards, one icon at a time. That also removes the wall of
        # instant reshuffling that used to greet the very first click.
        self._steps = []
        self._tidy_i = 0

        feet = category_feet(self.settings)
        self._choreo = Choreographer(self.bot, self.settings, self._perform, feet)
        # 不瞬移到图标旁边：机器人从常驻位置一路走过去。
        # 只有还没上屏（首帧）时才直接落位。
        if not self.bot.isVisible():
            home = self._home_foot()
            if home is not None:
                self.bot.show_at(home[0], home[1])
        self._next()

    def _perform(self, item, done) -> None:
        if self.settings.get("dry_run"):
            self.journal.append(self._batch, "dry_run", src=str(item.src), dst=str(item.dst))
            done()
            return
        if not item.src.exists() or item.dst.exists():
            self.journal.append(self._batch, "failed", src=str(item.src), dst=str(item.dst),
                                error="源文件丢失或目标已存在")
            self._failed += 1
            self.bot.play("bump", 400)
            done()
            return
        stat = item.src.stat()
        self.journal.append(self._batch, "planned", src=str(item.src), dst=str(item.dst),
                            size=stat.st_size, mtime_ns=stat.st_mtime_ns, lv=item.icon_level,
                            step=self._index + 1)
        try:
            how = move_file(item.src, item.dst)
        except Exception as exc:
            self.journal.append(self._batch, "failed", src=str(item.src), dst=str(item.dst),
                                error=f"{type(exc).__name__}: {exc}")
            self._failed += 1
            self.bot.play("bump", 400)
            done()
            return
        self.journal.append(self._batch, "done", src=str(item.src), dst=str(item.dst),
                            how=how, step=self._index + 1)
        # Exact-path delete event so the desktop icon disappears in this frame,
        # not seconds later when Explorer's async watcher notices.
        notify_item_removed(str(item.src))
        self._moved += 1
        done()

    def _next(self) -> None:
        assert self._plan is not None
        if self.stopped or self._index >= len(self._plan.moves):
            self._begin_tidy()
            return
        item = self._plan.moves[self._index]
        if self._on_progress:
            self._on_progress(self._index + 1, len(self._plan.moves), item)

        # Folder appears only when its first file is about to be carried.
        if item.category_label not in self._created:
            existed = (self._plan.desktop / item.category_label).exists()
            self.bot.walk_to(user32.GetSystemMetrics(0) // 2,
                             user32.GetSystemMetrics(1) // 2,
                             on_arrive=lambda: self._make_folder(item, existed))
            return

        assert self._choreo is not None
        self._begin_carry(item)

    def _begin_carry(self, item) -> None:
        assert self._choreo is not None
        self._choreo.carry(item, self._after_item)

    def _make_folder(self, item, existed: bool) -> None:
        assert self._plan is not None and self._choreo is not None
        label = item.category_label
        # Slots come from the whole batch, not from what exists right now, so a
        # folder never has to be re-shuffled later in the run.
        plan_labels = {m.category_label for m in self._plan.moves}
        order = active_order(self.settings, self._plan.desktop, plan_labels)
        slot = order.index(label) if label in order else len(self._created)
        try:
            foot = create_folder_at_centre(label, self._plan.desktop, slot)
        except Exception as exc:
            # Never let a folder hiccup stop the whole batch.
            print(f"[DeskPet] 创建「{label}」失败: {exc}")
            (self._plan.desktop / label).mkdir(parents=True, exist_ok=True)
            foot = (user32.GetSystemMetrics(0) // 2,
                    user32.GetSystemMetrics(1) // 2)
        self._choreo.folder_feet[label] = foot
        # Marked only after the folder exists and has a position.
        self._created.add(label)
        self.bot.set_bubble(f"新建「{label}」" if not existed else f"「{label}」就位")
        self.bot.play("put", 180, lambda: self._begin_carry(item))

    def _after_item(self) -> None:
        self._index += 1
        QTimer.singleShot(90, self._next)

    # ---------- tidy stage: push every stray icon into its column ----------
    def _begin_tidy(self) -> None:
        assert self._plan is not None
        if self.stopped:
            self._finish()
            return
        try:
            self._steps = plan_tidy(self.settings, self._plan.desktop)
        except Exception as exc:
            print(f"[DeskPet] 规划图标排列失败: {type(exc).__name__}: {exc}")
            self._steps = []
        self._tidy_i = 0
        if not self._steps:
            self._finish()
            return
        self.journal.append(self._batch, "tidy_plan", icons=len(self._steps))
        self.bot.set_bubble(f"还有 {len(self._steps)} 个图标要摆好")
        QTimer.singleShot(220, self._tidy_next)

    def _tidy_next(self) -> None:
        if self.stopped or self._tidy_i >= len(self._steps):
            self._finish()
            return
        assert self._choreo is not None
        step = self._steps[self._tidy_i]
        # A previously pushed icon may have swapped this one out of its cell,
        # so re-read where it actually stands before walking over.
        step = self._refresh_step(step)
        if step is None:
            self._after_tidy()
            return
        icon = self._choreo.icon_for(step.path)
        self._choreo.push(step, icon,
                          lambda: self._apply_tidy(step),
                          self._after_tidy)

    def _refresh_step(self, step: TidyStep) -> TidyStep | None:
        """Re-read the icon's live index and position; None if it is gone."""
        try:
            with DesktopIcons() as reader:
                total = reader.count
                for i in range(total):
                    if reader.name(i) == step.name:
                        left, top, right, bottom = reader.rect(i)
                        return replace(step, index=i,
                                       foot=((left + right) // 2, bottom))
        except DesktopUnavailable as exc:
            print(f"[DeskPet] 读取图标位置失败: {exc}")
            return step
        return None

    def _apply_tidy(self, step: TidyStep) -> None:
        """The real repositioning: one icon slides to its column."""
        try:
            with DesktopIcons() as reader:
                if reader.set_position(step.index, step.cell[0], step.cell[1]):
                    return
                index = reader.index_by_name(step.name)
                if index is not None:
                    reader.set_position(index, step.cell[0], step.cell[1])
        except DesktopUnavailable as exc:
            print(f"[DeskPet] 图标归位失败: {exc}")

    def _after_tidy(self) -> None:
        self._tidy_i += 1
        QTimer.singleShot(70, self._tidy_next)

    def _finish(self) -> None:
        desktop = self._plan.desktop if self._plan else None
        self.journal.append(self._batch, "end", moved=self._moved, failed=self._failed,
                            stopped=self.stopped, tidied=self._tidy_i)
        # Safety net: if the walk was interrupted, leave a tidy desktop behind.
        # The batch pass paints once at the end, so this never flickers.
        if desktop is not None and not self.stopped:
            try:
                arrange_desktop(self.settings, desktop)
            except Exception as exc:
                print(f"[DeskPet] 收尾排列失败: {type(exc).__name__}: {exc}")
        self.bot.set_bubble("整理完成" if not self.stopped else "已收工")
        # 走回常驻位置再收工：这段路期间 running 仍为 True，拖拽也仍被拒绝。
        home = self._home_foot()
        if home is not None:
            self.bot.walk_to(home[0], home[1], on_arrive=self._report_done)
        else:
            self._report_done()

    def _report_done(self) -> None:
        self._plan = None
        if self._on_done:
            self._on_done({"batch": self._batch, "moved": self._moved,
                           "failed": self._failed, "stopped": self.stopped,
                           "tidied": self._tidy_i})
