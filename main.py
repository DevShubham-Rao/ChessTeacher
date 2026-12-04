"""Chess Training Studio — entry point.

Run from the project folder:   python main.py
"""
from __future__ import annotations

import faulthandler
import logging
import sys
from datetime import datetime

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from core.logging_setup import configure_logging
from core.paths import APP_NAME, APP_VERSION, asset_path, user_data_dir
from core.settings import SettingsStore
from ui import gc_guard
from ui.main_window import MainWindow
from ui.theme import apply_theme


def _set_windows_app_id() -> None:
    """Give the process its own taskbar identity (otherwise it groups under python.exe)."""
    if sys.platform == "win32":
        import ctypes

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                f"{APP_NAME}.App.{APP_VERSION}"
            )
        except (AttributeError, OSError):
            pass


def _enable_crash_log() -> None:
    """Write a Python traceback of every thread to logs/crash.log on a hard crash
    (access violation etc.) — the windowed .exe has no console to print it to."""
    try:
        path = user_data_dir() / "logs" / "crash.log"
        handle = open(path, "a", encoding="utf-8")  # noqa: SIM115 - must stay open
        handle.write(f"\n=== {APP_NAME} {APP_VERSION} started {datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
        handle.flush()
        faulthandler.enable(handle, all_threads=True)
        _enable_crash_log.handle = handle            # keep it alive
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    logging.getLogger(__name__).info("%s %s starting (data folder %s)",
                                     APP_NAME, APP_VERSION, user_data_dir())
    _enable_crash_log()
    _set_windows_app_id()

    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    apply_theme(app)
    gc_guard.install(app)                 # garbage-collect on the GUI thread only
    icon = asset_path("app.ico")          # rendered by build.ps1; absent in a fresh checkout
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))

    window = MainWindow(SettingsStore())
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
