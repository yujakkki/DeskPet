"""Fixed-tick state machine for the robot (60Hz physics, 110ms sprite frames)."""
from __future__ import annotations

from typing import Callable

# 个别状态要自己的帧间隔：待机的桨叶每帧才转 22.5°，260ms 一格会看成卡顿。
STATE_MS = {"idle": 110}


class Animator:
    def __init__(self, frame_ms: int = 110, idle_frame_ms: int = 260):
        self.frame_ms = max(16, frame_ms)
        # Idle is slow on purpose: a 90ms blink reads as a glitch, not a blink.
        self.idle_frame_ms = max(16, idle_frame_ms)
        self.state = "idle"
        self._elapsed = 0.0
        self._state_elapsed = 0.0
        self._duration: float | None = None
        self._after: Callable[[], None] | None = None
        self.state_ms: dict[str, int] = {}   # 皮肤级帧间隔覆盖（优先级最高）

    def set_state(self, state: str, duration_ms: int | None = None,
                  after: Callable[[], None] | None = None) -> None:
        # Reset the frame clock too: otherwise switching from walk to idle
        # starts at an arbitrary frame and the robot visibly pops.
        self._elapsed = 0.0
        self.state = state
        self._state_elapsed = 0.0
        self._duration = float(duration_ms) if duration_ms else None
        self._after = after

    def tick(self, dt_ms: float) -> None:
        self._elapsed += dt_ms
        self._state_elapsed += dt_ms
        if self._duration is not None and self._state_elapsed >= self._duration:
            callback = self._after
            self._duration = None
            self._after = None
            self.state = "idle"
            self._elapsed = 0.0
            if callback:
                callback()

    @property
    def phase(self) -> int:
        ms = (self.state_ms.get(self.state) or STATE_MS.get(self.state)
              or (self.idle_frame_ms if self.state.startswith("idle") else self.frame_ms))
        return int(self._elapsed // ms)

    @property
    def remaining_ms(self) -> float:
        """当前定时动作还剩多少毫秒（排队下一段动画用）。"""
        if self._duration is None:
            return 0.0
        return max(0.0, self._duration - self._state_elapsed)

    @property
    def progress(self) -> float:
        if not self._duration:
            return 0.0
        return min(1.0, self._state_elapsed / self._duration)

    def busy(self) -> bool:
        return self._duration is not None
