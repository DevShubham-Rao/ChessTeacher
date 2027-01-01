import os

# Run Qt headless in tests / CI.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Maia runs only in the tests that ask for it.
os.environ["MAIA_DIR"] = "none"

import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

FAKE_ENGINE = [sys.executable, str(Path(__file__).with_name("fake_uci_engine.py"))]


@pytest.fixture
def fake_engine():
    return list(FAKE_ENGINE)


def wait_until(predicate, timeout=10.0):
    """Pump the Qt event loop until predicate() is true (cross-thread signals need it)."""
    from PySide6.QtCore import QCoreApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    # Keep test QSettings (window geometry) separate from the real app's.
    app.setOrganizationName("ChessTrainingStudioTests")
    app.setApplicationName("ChessTrainingStudioTests")
    from ui import gc_guard
    from ui.theme import apply_theme

    apply_theme(app)
    guard = gc_guard.install(app)          # same as the app: GC on the GUI thread only
    yield app
    guard.stop()
    # Delete leftover top-level widgets while Qt is still fully alive; otherwise
    # interpreter shutdown may tear down QApplication first and crash on exit.
    from PySide6.QtCore import QCoreApplication, QEvent

    for widget in QApplication.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
