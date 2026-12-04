"""Console + rotating file logging (%APPDATA%\\ChessTrainingStudio\\logs\\app.log)."""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from core.paths import user_data_dir


def configure_logging(level: int = logging.INFO) -> None:
    log_dir = user_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    file_handler = RotatingFileHandler(
        log_dir / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    if sys.stderr is not None:  # None in a windowed PyInstaller build
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(fmt)
        root.addHandler(console)

    # python-chess logs every UCI line at DEBUG; keep it quiet unless asked.
    logging.getLogger("chess.engine").setLevel(logging.WARNING)
