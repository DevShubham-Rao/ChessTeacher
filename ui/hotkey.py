"""System-wide hotkey (Windows RegisterHotKey) so the overlays can be toggled while the
browser has focus. Runs its own tiny message loop on a background thread."""
from __future__ import annotations

import logging
import sys
import threading

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
HOTKEY_ID = 0xC0DE


def parse_hotkey(spec: str) -> tuple[int, int] | None:
    """'F8' / 'Ctrl+Shift+O' -> (modifiers, virtual key); None for 'Off' or unknown."""
    if not spec or spec.lower() == "off":
        return None
    mods, key = 0, None
    for part in spec.split("+"):
        p = part.strip().lower()
        if p in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif p == "shift":
            mods |= MOD_SHIFT
        elif p == "alt":
            mods |= MOD_ALT
        elif len(p) >= 2 and p[0] == "f" and p[1:].isdigit() and 1 <= int(p[1:]) <= 24:
            key = 0x70 + int(p[1:]) - 1
        elif len(p) == 1 and p.isalnum():
            key = ord(p.upper())
        else:
            return None
    return (mods, key) if key is not None else None


class GlobalHotkey(QObject):
    """Emits ``triggered`` (on the Qt thread) whenever the key is pressed anywhere."""
    triggered = Signal()

    def __init__(self, spec: str, parent=None):
        super().__init__(parent)
        self.spec = spec
        self.ok = False
        self.error = ""
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()

    def start(self) -> bool:
        parsed = parse_hotkey(self.spec)
        if parsed is None:
            self.error = "no hotkey set"
            return False
        if sys.platform != "win32":
            self.error = "global hotkeys need Windows"
            return False
        self._thread = threading.Thread(target=self._run, args=parsed, name="overlay-hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        return self.ok

    def _run(self, mods: int, vk: int) -> None:
        import ctypes
        from ctypes import wintypes

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)       # create this thread's queue
        self._thread_id = kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, HOTKEY_ID, mods | MOD_NOREPEAT, vk):
            self.error = f"{self.spec} is already used by another program"
            self._ready.set()
            return
        self.ok = True
        self._ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self.triggered.emit()
        finally:
            user32.UnregisterHotKey(None, HOTKEY_ID)

    def stop(self) -> None:
        if self._thread is None:
            return
        if self._thread_id:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self._thread.join(1.0)
        self._thread = None
        self.ok = False
