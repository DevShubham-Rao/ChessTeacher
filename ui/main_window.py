"""Top-level window: menu, status bar, and a stacked Setup -> Game flow."""
from __future__ import annotations

import logging
from dataclasses import replace

from PySide6.QtCore import QSettings
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QLabel,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QStackedWidget,
)

from core.history import HistoryStore
from core.paths import APP_DISPLAY_NAME, APP_VERSION
from core.positions import PositionError, load_start_board
from core.session import SessionLaunch
from core.settings import OverlaySettings, SessionConfig, SettingsStore
from ui.dialogs.history_dialog import HistoryDialog
from ui.dialogs.report_dialog import ReportDialog
from ui.game_screen import GameScreen
from ui.session_controller import SessionController
from ui.setup_screen import SetupScreen
from ui.widgets import set_status

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self, store: SettingsStore, history: HistoryStore | None = None) -> None:
        super().__init__()
        self.store = store
        self.history = history if history is not None else HistoryStore()
        self.controller: SessionController | None = None
        self.screen_page = None
        self.report_dialog: ReportDialog | None = None
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setMinimumSize(960, 640)
        self.resize(1200, 860)

        # --- screens -------------------------------------------------------
        self.setup_screen = SetupScreen(store.load())
        self._setup_scroll = QScrollArea()
        self._setup_scroll.setWidgetResizable(True)
        self._setup_scroll.setWidget(self.setup_screen)
        self.game_screen = GameScreen()

        self.stack = QStackedWidget()
        self.stack.addWidget(self._setup_scroll)
        self.stack.addWidget(self.game_screen)
        self.setCentralWidget(self.stack)

        # --- status bar ----------------------------------------------------
        self.engine_label = QLabel()
        self.engine_label.setMaximumWidth(560)  # long paths must not widen the window
        self.statusBar().addPermanentWidget(self.engine_label)

        self._build_menu()

        self.setup_screen.start_requested.connect(self._start_session)
        self.setup_screen.engine_status.connect(self._on_engine_status)
        self.game_screen.back_requested.connect(self.show_setup)
        self.game_screen.report_requested.connect(self.show_report)
        self.game_screen.history_requested.connect(self.show_history)
        self.setup_screen.refresh_engine_status()

        self._restore_geometry()

    # ---------------------------------------------------------------- menu
    def _build_menu(self) -> None:
        session_menu = self.menuBar().addMenu("&Session")
        new_action = QAction("&New Session…", self, shortcut=QKeySequence.New)
        new_action.triggered.connect(self.show_setup)
        quit_action = QAction("&Quit", self, shortcut=QKeySequence.Quit)
        quit_action.triggered.connect(self.close)
        session_menu.addAction(new_action)
        report_action = QAction("Game &Report…", self, shortcut=QKeySequence("Ctrl+R"))
        report_action.triggered.connect(self.show_report)
        history_action = QAction("Session &History…", self, shortcut=QKeySequence("Ctrl+H"))
        history_action.triggered.connect(self.show_history)
        session_menu.addAction(report_action)
        session_menu.addAction(history_action)
        session_menu.addSeparator()
        session_menu.addAction(quit_action)

        help_menu = self.menuBar().addMenu("&Help")
        about = QAction("&About", self)
        about.triggered.connect(self._about)
        help_menu.addAction(about)

    def _about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_DISPLAY_NAME}",
            f"<b>{APP_DISPLAY_NAME}</b> v{APP_VERSION}<br><br>"
            "Local sparring and training against a strength-limited Stockfish bot, "
            "with coaching, time-management cues and performance analytics.<br><br>"
            "Chess logic: python-chess · Engine: Stockfish (GPLv3)",
        )

    # ------------------------------------------------------------ navigation
    def show_setup(self) -> None:
        if self.stack.currentWidget() is self.game_screen and not self.game_screen.confirm_leave():
            return
        if self.screen_page is not None:
            self.screen_page.stop()
            self.stack.removeWidget(self.screen_page)
            self.screen_page.deleteLater()
            self.screen_page = None
        self._stop_controller()
        self.stack.setCurrentWidget(self._setup_scroll)
        self.statusBar().showMessage("Configure a new session", 3000)

    def _start_session(self, config: SessionConfig) -> None:
        if config.screen_practice:
            from ui.screen_practice import ScreenPracticePage
            self._stop_controller()
            if self.screen_page is not None:
                self.screen_page.stop()
                self.stack.removeWidget(self.screen_page)
                self.screen_page.deleteLater()
            self.store.save(config)
            self.screen_page = ScreenPracticePage(config.engine, config.resolve_color(), self,
                                                  target_accuracy=config.target_accuracy,
                                                  target_elo=config.target_elo,
                                                  overlay=config.overlay,
                                                  time_control=config.time_control)
            self.screen_page.back_requested.connect(self.show_setup)
            self.screen_page.settings_changed.connect(self._on_overlay_changed)
            self.stack.addWidget(self.screen_page)
            self.stack.setCurrentWidget(self.screen_page)
            self.statusBar().showMessage("Screen practice ready — select the chessboard area", 5000)
            return
        if self.screen_page is not None:
            self.screen_page.stop()
            self.stack.removeWidget(self.screen_page)
            self.screen_page.deleteLater()
            self.screen_page = None
        try:
            board = load_start_board(config)
        except PositionError as exc:  # SetupScreen validates first; belt and braces
            QMessageBox.warning(self, "Starting position", str(exc))
            return
        launch = SessionLaunch(config=config, player_color=config.resolve_color(),
                               start_board=board)
        self.store.save(config)
        log.info("Starting session: %s as %s vs bot %d",
                 config.time_control.label(), launch.player_color_name, config.bot_elo)
        self._stop_controller()
        self.game_screen.begin(launch)
        self.controller = SessionController(launch, self.game_screen, history=self.history)
        self.controller.game_finished.connect(self._on_game_finished)
        self.controller.report_changed.connect(self._on_report_changed)
        self._close_report()
        self.stack.setCurrentWidget(self.game_screen)
        self.statusBar().showMessage(f"Session started — you play {launch.player_color_name}", 4000)

    def _on_overlay_changed(self, overlay: OverlaySettings, elo: int) -> None:
        """Arrows, Elo, style or openings changed during a game: remember them."""
        self.setup_screen.set_overlay_settings(overlay)
        self.setup_screen.target_elo.setValue(elo)
        self.store.save(replace(self.store.load(), overlay=overlay, target_elo=elo))

    def _stop_controller(self) -> None:
        if self.controller is not None:
            self.controller.shutdown()
            self.controller = None

    # ------------------------------------------------------------- analytics
    def _report_subtitle(self) -> str:
        launch = self.game_screen.launch
        if launch is None:
            return ""
        cfg = launch.config
        return (f"You played {launch.player_color_name} vs Stockfish bot {cfg.bot_elo} · "
                f"{cfg.time_control.label()} · targets {cfg.target_accuracy}% / {cfg.target_elo} Elo")

    def show_report(self) -> None:
        if self.controller is None:
            return
        report = self.controller.report()
        if report is None or report.moves == 0:
            self.statusBar().showMessage("Play a few moves first — the report builds as you go.", 4000)
            return
        if self.report_dialog is None:
            self.report_dialog = ReportDialog(
                self._report_subtitle(),
                lambda: self.game_screen.state.to_pgn(self.game_screen.pgn_headers())
                if self.game_screen.state else "", self)
            self.report_dialog.history_requested.connect(self.show_history)
        self.report_dialog.set_report(report, self._report_extra())
        self.report_dialog.show()
        self.report_dialog.raise_()
        self.report_dialog.activateWindow()

    def _report_extra(self) -> dict:
        entry = self.controller.history_entry() if self.controller else None
        return {k: entry[k] for k in ("id", "date", "time_control", "start_fen", "pgn")} if entry else {}

    def _on_game_finished(self, _report) -> None:
        self.game_screen.tabs.setCurrentIndex(1)
        self.show_report()

    def _on_report_changed(self, report) -> None:
        if self.report_dialog is not None and self.report_dialog.isVisible() and report.moves:
            self.report_dialog.set_report(report, self._report_extra())

    def _close_report(self) -> None:
        if self.report_dialog is not None:
            self.report_dialog.close()
            self.report_dialog.deleteLater()
            self.report_dialog = None

    def show_history(self) -> None:
        HistoryDialog(self.history, self).exec()

    def _on_engine_status(self, level: str, message: str) -> None:
        set_status(self.engine_label, level, message)
        self.engine_label.setToolTip(message)

    # ----------------------------------------------------------- persistence
    def _restore_geometry(self) -> None:
        geometry = QSettings().value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.screen_page is not None:
            self.screen_page.stop()
        self._stop_controller()
        QSettings().setValue("window/geometry", self.saveGeometry())
        try:
            self.store.save(self.setup_screen.config())
        except OSError:
            log.exception("Could not save settings")
        super().closeEvent(event)
