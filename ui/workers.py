"""Run a blocking function on the global QThreadPool and get the result via signals."""
from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger(__name__)


class WorkerSignals(QObject):
    finished = Signal(object)   # return value
    failed = Signal(str)        # human-readable error


class FunctionWorker(QRunnable):
    """Usage:
        worker = FunctionWorker(probe_engine, path)
        worker.signals.finished.connect(on_ok)
        worker.signals.failed.connect(on_err)
        worker.start()
    Keep a reference to the worker until a signal arrives.
    """

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.setAutoDelete(False)   # lifetime is owned by the Python reference
        self._fn, self._args, self._kwargs = fn, args, kwargs
        self.signals = WorkerSignals()

    def run(self) -> None:  # executes on a pool thread
        try:
            result = self._fn(*self._args, **self._kwargs)
        except Exception as exc:  # noqa: BLE001 - surface every failure to the UI
            log.exception("Background task %s failed", getattr(self._fn, "__name__", self._fn))
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.signals.finished.emit(result)

    def start(self) -> None:
        QThreadPool.globalInstance().start(self)
