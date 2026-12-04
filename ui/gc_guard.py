"""Run Python's cyclic garbage collector on the GUI thread only.

Python collects garbage in whichever thread happens to allocate when a
threshold is crossed. This app runs Python code on background threads
(python-chess's engine I/O loop, the Stockfish worker QThreads), so a cycle
containing a Qt wrapper could be finalised there, and destroying a QWidget off
the GUI thread crashes the process (access violation in python3xx.dll).

The guard disables automatic collection and collects from a QTimer instead:
the young generation every second, everything every 20 seconds.
"""
from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer


class MainThreadGC(QObject):
    INTERVAL_MS = 1000
    FULL_EVERY = 20                      # ticks

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ticks = 0
        self._timer = QTimer(self)
        self._timer.setInterval(self.INTERVAL_MS)
        self._timer.timeout.connect(self.collect)

    def start(self) -> None:
        gc.disable()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        gc.enable()

    def collect(self) -> None:
        self._ticks += 1
        if self._ticks % self.FULL_EVERY == 0:
            gc.collect()
        else:
            gc.collect(0)


def install(app: QObject) -> MainThreadGC:
    guard = MainThreadGC(app)            # parented to the app: lives as long as it does
    guard.start()
    return guard
