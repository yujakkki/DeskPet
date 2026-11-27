"""Global hotkeys via GetAsyncKeyState polling (no native message filter)."""
from __future__ import annotations

from PySide6.QtCore import QTimer

from ..desktop.win32defs import user32

VK_CONTROL = 0x11
VK_MENU = 0x12          # Alt
VK_CODES = {"d": 0x44, "s": 0x53, "z": 0x5A}


class HotkeyPoller:
    """Detects Ctrl+Alt+D/S/Z edge transitions, works in any foreground app."""

    def __init__(self, callbacks: dict[str, callable], bindings: dict[str, str]):
        self._callbacks = callbacks
        self._bindings = bindings
        self._prev: dict[str, bool] = {k: False for k in bindings}
        self._timer = QTimer()
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._timer.start()

    def _down(self, action: str) -> bool:
        combo = self._bindings.get(action, "")
        parts = [p.strip().lower() for p in combo.split("+")]
        if "ctrl" not in parts or "alt" not in parts:
            return False
        key = next((p for p in parts if p not in ("ctrl", "alt")), None)
        if key not in VK_CODES:
            return False
        return bool(
            user32.GetAsyncKeyState(VK_CONTROL) & 0x8000
            and user32.GetAsyncKeyState(VK_MENU) & 0x8000
            and user32.GetAsyncKeyState(VK_CODES[key]) & 0x8000
        )

    def _tick(self) -> None:
        for action in self._bindings:
            now = self._down(action)
            if now and not self._prev.get(action):
                callback = self._callbacks.get(action)
                if callback:
                    callback()
            self._prev[action] = now
