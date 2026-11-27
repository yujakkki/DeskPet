"""One file's performance: walk -> pick (file moves NOW) -> carry icon -> drop.

The real file is moved the instant the bot picks it up. The desktop icon
therefore vanishes at that moment; what travels with the bot is the file's
real system icon painted on its own independent layer, so it never snaps to
the Explorer grid.斜线还是直线都不受网格影响。
"""
from __future__ import annotations

from PySide6.QtCore import QFileInfo
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFileIconProvider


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

    def _fallback_foot(self) -> tuple[int, int]:
        return (1180, 700)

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
        foot = item.foot or self._fallback_foot()
        self.bot.set_bubble("")
        self.bot.walk_to(foot[0], foot[1],
                         on_arrive=lambda: self.bot.play(
                             "pick", 200, lambda: self._picked(item, icon, done)
                         ))

    def _picked(self, item, icon, done) -> None:
        self.bot.set_carry(icon)
        # The real move happens here - desktop icon disappears at pick-up.
        self.perform_move(item, lambda: self._walk_to_folder(item, done))

    def _walk_to_folder(self, item, done) -> None:
        foot = self.folder_feet.get(item.category_label) or self._fallback_foot()
        self.bot.walk_to(foot[0], foot[1],
                         on_arrive=lambda: self.bot.play(
                             "put", 180, lambda: self._finish(done)
                         ))

    def _finish(self, done) -> None:
        self.bot.set_carry(None)
        self.bot.play("idle", 90)
        done()

    # ---------- tidying: push a stray icon to its column ----------
    def push(self, step, icon, apply_move, done) -> None:
        """Walk to a stray icon, lift it, walk to its column, put it down.

        No file moves here - only Explorer's icon coordinates change. The icon
        leaves its old cell the instant the bot grabs it, so the gesture reads
        as a real drag instead of the desktop silently reshuffling.
        """
        self.bot.set_bubble("")
        self.bot.walk_to(
            step.foot[0], step.foot[1],
            on_arrive=lambda: self.bot.play(
                "pick", 170, lambda: self._lifted(step, icon, apply_move, done)
            ),
        )

    def _lifted(self, step, icon, apply_move, done) -> None:
        self.bot.set_carry(icon)
        try:
            apply_move()
        except Exception as exc:   # a failed push must not end the whole run
            print(f"[DeskPet] 推图标失败: {type(exc).__name__}: {exc}")
        self.bot.walk_to(
            step.target_foot[0], step.target_foot[1],
            on_arrive=lambda: self.bot.play(
                "put", 160, lambda: self._settled(done)
            ),
        )

    def _settled(self, done) -> None:
        self.bot.set_carry(None)
        self.bot.play("idle", 80)
        done()
