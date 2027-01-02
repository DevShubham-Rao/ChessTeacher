"""Screen based chess practice with a calibrated board and compact engine overlay."""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import replace

import chess
import chess.engine
from PySide6.QtCore import QPoint, QRect, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QGroupBox, QHBoxLayout,
                               QLabel, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from analytics.classify import MoveJudgement, judge_move
from analytics.screen_insight import Insight, arrows_for, build_insight, game_accuracy
from core import repertoire
from core.paths import app_root, find_stockfish, user_data_dir
from analytics.think_time import ClockEstimate, ThinkPlan, fmt_seconds, plan as plan_think_time
from core.settings import EngineSettings, InfoPlacement, OverlaySettings, TimeControl
from engine.maia import HumanMoves, MaiaJob, MaiaThread, find_maia, net_for
from engine.threads import AnalysisJob, AnalysisThread
from engine.types import AnalysisResult, position_key
from ui.board_vision import (PieceLibrary, highlighted_squares, read_squares, scaled_scan,
                             snap_to_board)
from ui.screen_debug import (CONFIDENT_ERROR, DetectionOverlay, TestBoardWindow, annotate_scan,
                             debug_dir, inspect_capture, render_board_image, timestamp)
from analytics.move_explain import judgement_text
from analytics.position_track import (find_move_and_premoves, find_moves, find_premoves, movers, placement, resolve_premoves,
                                      turn_from_marks)
from analytics.premove import NODE_BUDGET, MatePlan, advance, forced_mates, mate_plan, plan_arrows
from ui.hotkey import GlobalHotkey
from ui.live_controls import LiveControls
from ui.screen_overlay import (BoardArrowOverlay, BoardStatusFrame, HudData, HudWindow, InfoPanel,
                               MoveOverlay, PanelContext, SeenBoardWidget, SeenState, TimerBar,
                               TimerState, arrow_mask, arrow_switches, union_masks)

log = logging.getLogger(__name__)

MIN_RELIABLE_PX = 400                # smaller boards blur enough to misread pieces
DEEPEN_DEPTH = 30                    # keep searching the current position up to this depth ...
DEEPEN_SECONDS = 30.0                # ... or this long
MASK_GRACE = 1.5                     # s: old arrows may still be on screen right after a change
ENGINE_RETRY = 5.0                   # s between engine restart attempts
RESET_DELAY_MS = 250                 # reset board: time for our arrows to leave the screen
SCAN_INTERVAL_MS = 500               # twice a second, so the move timer starts promptly
BACKFILL_DEPTH = 14                  # grading positions the live search never finished ...
BACKFILL_SECONDS = 0.4               # ... is quick, so the whole game gets graded
# Known position used by the end-to-end screen test (Ruy Lopez, every piece type).
TEST_FEN = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3"
START_BOARD_FEN = chess.Board().board_fen()


def calibration_path():
    return user_data_dir() / "screen_pieces.json"


def hud_path():
    return user_data_dir() / "screen_display_area.json"


def load_hud_rect() -> QRect | None:
    try:
        x, y, w, h = json.loads(hud_path().read_text(encoding="utf-8"))["rect"]
        return QRect(int(x), int(y), int(w), int(h))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_hud_rect(rect: QRect) -> None:
    try:
        hud_path().write_text(json.dumps({"rect": [rect.x(), rect.y(), rect.width(), rect.height()]}),
                              encoding="utf-8")
    except OSError as exc:
        log.warning("Could not save the display area: %s", exc)


def describe_invalid(board: chess.Board) -> str:
    status = board.status()
    names = [s.name.replace("_", " ").lower() for s in chess.Status if s and s in status]
    return ", ".join(names) or "invalid position"


class BoardPicker(QWidget):
    """Drag a rectangle around the chessboard (or any area) on the primary display."""
    selected = Signal(QRect)
    cancelled = Signal()

    def __init__(self, parent=None, *, square: bool = True,
                 prompt: str = "Drag around the chessboard · Esc cancels"):
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.square = square
        self.prompt = prompt
        screen = QApplication.primaryScreen()
        self.setGeometry(screen.geometry())
        self.setCursor(Qt.CrossCursor)
        self.setWindowOpacity(0.25)
        self.setStyleSheet("background:#18231c")
        self._origin = QPoint()
        self._rect = QRect()
        self.showFullScreen()
        self.raise_()
        self.activateWindow()

    def mousePressEvent(self, event):
        self._origin = event.position().toPoint()
        self._rect = QRect(self._origin, self._origin)

    def mouseMoveEvent(self, event):
        self._rect = QRect(self._origin, event.position().toPoint()).normalized()
        self.update()

    def mouseReleaseEvent(self, event):
        rect = QRect(self._origin, event.position().toPoint()).normalized()
        if self.square:
            ok = rect.width() >= 160 and rect.height() >= 160 and abs(rect.width()-rect.height()) <= max(30, rect.width()//8)
        else:
            ok = rect.width() >= 180 and rect.height() >= 90
        if ok:
            self.selected.emit(rect)
            self.close()
        else:
            log.info("Selection rejected (%dx%d): too small%s", rect.width(), rect.height(),
                     " or not square" if self.square else "")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.cancelled.emit()
            self.close()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(10, 20, 15, 120))
        p.setPen(QPen(QColor("#82e7a0"), 3, Qt.DashLine))
        p.drawRect(self._rect)
        p.setPen(Qt.white)
        p.drawText(24, 42, self.prompt)


class ScreenPracticePage(QWidget):
    """Screen practice page. Start launches a board picker and a separate overlay."""
    back_requested = Signal()
    _mate_found = Signal(str, object)             # position key, MatePlan or None (from the search thread)
    settings_changed = Signal(object, int)        # OverlaySettings, target Elo: changed during a game

    def __init__(self, engine: EngineSettings, color: chess.Color, parent=None, *,
                 target_accuracy: float = 80, target_elo: int = 1500, overlay: OverlaySettings | None = None,
                 time_control: TimeControl | None = None):
        super().__init__(parent)
        self.engine_settings = engine.validated()
        self.engine_path = self._resolve_engine_path()
        self.color = color
        self.target_accuracy = target_accuracy
        self.target_elo = target_elo
        # What players of your rating would play (Maia, its own background thread).
        self.maia: MaiaThread | None = None
        self._maia_failed = False
        self.human: dict[tuple[str, int], dict[chess.Move, float]] = {}    # (position key, rating)
        # A mate you can premove for certain, its arrows while switched on, and the premoves
        # seen waiting on the board. The search runs on its own thread.
        self.mate: MatePlan | None = None
        self._mate_key = ""
        self.mate_arrows: list | None = None
        self._mate_asked: tuple = ()
        self._mate_budget = [0]
        self._mate_found.connect(self._on_mate_found)
        self.premoves: list[chess.Move] = []
        self.settings = (overlay or OverlaySettings()).validated()
        self.time_control = time_control or TimeControl()
        # Move timer: when the current turn started, its time budget, your estimated clock.
        self.clock = ClockEstimate(self.time_control)
        self._turn_key = ""
        self._turn_started = time.monotonic()
        self._turn_mine = False
        self._turn_last_move: chess.Move | None = None
        self.think_plan: ThinkPlan | None = None
        self._plan_locked = False
        self.last_think = ""
        # Big display in a screen area you pick.
        self.hud = HudWindow()
        self.hud.hide()
        self.hud_rect: QRect | None = load_hud_rect()
        self.overlay = MoveOverlay()
        self.overlay.hide()
        self.overlay.toggled.connect(self._side_panel_closed)
        self.arrow_overlay = BoardArrowOverlay()
        self.arrow_overlay.hide()
        # Steady "I can see the position" frame + label just outside the board.
        self.status_frame = BoardStatusFrame()
        self.status_frame.hide()
        self.seen = SeenState()
        self._prev: tuple[chess.Board, chess.Move] | None = None   # (before last move, last move)
        self._turn_known = False          # turn proven by moves / start position / highlight
        self._turn_how = ""               # how the turn was worked out after a re-sync
        self._unmatched = ""              # placement seen once that no legal moves explain
        # What the user switched on, and the master "hide everything" switch.
        self._side_on = self.settings.info_placement in (InfoPlacement.OVERLAY, InfoPlacement.BOTH)
        self._hud_on = self.settings.hud_enabled
        self.overlays_hidden = False
        self.detection_overlay = DetectionOverlay()
        self.detection_overlay.hide()
        self.picker = None
        self.board_rect = None
        self.screen = QApplication.primaryScreen()
        self.board = None
        # Analysis (background Stockfish thread).
        self.analyzer: AnalysisThread | None = None
        self._request_id = 0
        self._analysis_board: chess.Board | None = None
        self._analysis_kind = ""                      # live | deepen | backfill | done
        self._live_board: chess.Board | None = None   # the position on screen being analysed
        self._live_deepened = False
        self._backfill_tried: set[str] = set()
        self._engine_error = ""
        self._engine_failed_at = 0.0
        self.results: dict[str, AnalysisResult] = {}  # position key -> deepest final result
        self.insight: Insight | None = None
        self._shown: tuple[chess.Board, AnalysisResult] | None = None   # what the insight was built from
        self._render_pending = False
        # Arrows currently on screen, and where they cover the board (for scanning).
        self.arrows = []
        self._mask = None
        self._mask_prev = None
        self._mask_changed = 0.0
        # Moves seen this game, for grading and accuracy.
        self.moves_seen: list[tuple[int, chess.Board, chess.Move]] = []
        self.judgements: dict[int, MoveJudgement] = {}
        self.note = ""
        self.last_capture: QImage | None = None
        self.last_squares = None
        self.last_cells = None
        self._test_window = None
        self._templates = self._load_templates()
        self.sprite_library = PieceLibrary.from_sprites(self._templates)
        saved = PieceLibrary.load(calibration_path())
        self.library = saved or self.sprite_library
        self.timer = QTimer(self)
        self.timer.setInterval(SCAN_INTERVAL_MS)
        self.timer.timeout.connect(self._scan)
        self._reset_timer = QTimer(self)               # reset board: wait for the arrows to go
        self._reset_timer.setSingleShot(True)
        self._reset_timer.setInterval(RESET_DELAY_MS)
        self._reset_timer.timeout.connect(self._finish_reset)
        self.clock_timer = QTimer(self)                # live move timer
        self.clock_timer.setInterval(100)
        self.clock_timer.timeout.connect(self._tick)

        # Scrolls on small screens instead of forcing the window taller than the display.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, content = QScrollArea(), QWidget()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(30, 26, 30, 24)
        title = QLabel("Screen Practice")
        title.setObjectName("pageTitle")
        self.instructions = QLabel("Set the game to the starting position, choose Select board, then drag around the chessboard on your primary screen. The scanner learns that site's pieces from the starting position, then follows the game: coloured arrows on the board show the best move, a natural move for your Elo and one move of every other grade; the info panel shows the full analysis.")
        self.instructions.setWordWrap(True)
        self.status = QLabel("Ready to select a board.")
        self.status.setWordWrap(True)
        self.select_btn = QPushButton("Select board area")
        self.overlay_btn = QPushButton("Overlay: On")
        self.hud_pick_btn = QPushButton("Pick big display area")
        self.hud_pick_btn.setToolTip("Drag a rectangle anywhere on screen: the timer, eval, win %, depth, "
                                     "recommended and best move are shown there in large text")
        self.hud_btn = QPushButton("Big display: Off")
        self.all_btn = QPushButton()
        self.all_btn.setToolTip("Show or hide every overlay at once: arrows, side panel, big display "
                                "and the board frame (scanning keeps running)")
        self.all_btn.clicked.connect(self.toggle_all_overlays)
        self.back_btn = QPushButton("Back to settings")
        self.select_btn.clicked.connect(self._select_board)
        self.overlay_btn.clicked.connect(self._toggle_overlay)
        self.hud_pick_btn.clicked.connect(self._pick_hud_area)
        self.hud_btn.clicked.connect(self._toggle_hud)
        self.back_btn.clicked.connect(self.stop)
        self.back_btn.clicked.connect(self.back_requested.emit)
        layout.addWidget(title)
        layout.addWidget(self.instructions)
        layout.addWidget(self.status)
        # Which side you play (= which colour is at the bottom of the board on screen).
        side_row = QHBoxLayout()
        side_row.addWidget(QLabel("I'm playing:"))
        self.side_group = QButtonGroup(self)
        self.side_group.setExclusive(True)
        self.white_btn = QPushButton("♔ White")
        self.black_btn = QPushButton("♚ Black")
        for btn, side in ((self.white_btn, chess.WHITE), (self.black_btn, chess.BLACK)):
            btn.setObjectName("segment")
            btn.setCheckable(True)
            btn.setMinimumWidth(120)
            btn.setToolTip("The colour you play, i.e. the colour at the bottom of the board on screen. "
                           "Switching restarts tracking from the position on screen.")
            btn.clicked.connect(lambda _checked=False, c=side: self.set_color(c))
            self.side_group.addButton(btn)
            side_row.addWidget(btn)
        side_row.addStretch(1)
        # Arrows, style, openings and board reset: here and in the floating panel.
        self.controls = LiveControls()
        for controls in (self.controls, self.overlay.controls):
            controls.changed.connect(self.change_settings)
            controls.reset_requested.connect(self.reset_board)
            controls.turn_requested.connect(self.switch_turn)
            controls.premoves_requested.connect(self.toggle_premoves)
        self._update_side_buttons()
        layout.addWidget(self.select_btn)
        layout.addLayout(side_row)
        layout.addWidget(self.controls)
        layout.addWidget(self.all_btn)
        row = QHBoxLayout()
        row.addWidget(self.overlay_btn)
        row.addWidget(self.hud_pick_btn)
        row.addWidget(self.hud_btn)
        layout.addLayout(row)
        layout.addWidget(self.back_btn)
        # What the app sees, move timer + full info panel inside the app window.
        self.app_seen = SeenBoardWidget()
        self.app_seen.set_sprites(self._templates)
        self.app_seen.setVisible(self.settings.show_seen_board)
        layout.addWidget(self.app_seen)
        self.app_timer = TimerBar()
        layout.addWidget(self.app_timer)
        self.app_timer.setVisible(self.settings.show_timer)
        self.app_panel = InfoPanel()
        self.app_panel.setMinimumHeight(260)
        self.app_panel.setVisible(self.settings.info_placement in (InfoPlacement.APP, InfoPlacement.BOTH))
        layout.addWidget(self.app_panel, 2)
        layout.addWidget(self._build_debug_box(), 1)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(200)           # panel refresh at most 5x a second
        self._render_timer.timeout.connect(self._render)
        self.overlay.seen.set_sprites(self._templates)
        self.overlay.seen.setVisible(self.settings.show_seen_board)
        self.overlay.timer_bar.setVisible(self.settings.show_timer)
        self.hotkey: GlobalHotkey | None = None
        self._start_hotkey()
        self._apply_visibility()

        self._debug(f"Loaded {len(self._templates)}/12 piece PNGs from {app_root()}")
        if len(self._templates) < 12:
            self._debug("WARNING: piece PNGs missing - the end-to-end test cannot run")
        self._debug(f"Piece library: {self.library.source}"
                    + ("" if saved else " (will learn the real pieces from a starting position)"))
        self._debug(f"Engine: {self.engine_path or 'NOT FOUND'}")
        self._debug(self._screen_description())

    def _resolve_engine_path(self) -> str:
        """Saved paths go stale (the .exe unpacks to a new temp folder each run)."""
        configured = self.engine_settings.stockfish_path
        found = find_stockfish(configured or None)
        if found is None:
            return configured
        if configured and str(found) != configured:
            log.info("Configured engine %s not found; using %s", configured, found)
        return str(found)

    # ------------------------------------------------------------ debug UI
    def _build_debug_box(self) -> QGroupBox:
        box = QGroupBox("Debug tools")
        v = QVBoxLayout(box)
        self.debug_check = QCheckBox("Debug mode: log every scan and draw the detection grid over the board")
        self.debug_check.toggled.connect(self._debug_mode_changed)
        row = QHBoxLayout()
        self.capture_test_btn = QPushButton("Test screen capture")
        self.capture_test_btn.setToolTip("Grab the screen (and the selected board), check it is not blank, save the images")
        self.calibrate_btn = QPushButton("Learn pieces now")
        self.calibrate_btn.setToolTip("With the selected board at the starting position, learn this site's piece style")
        self.e2e_test_btn = QPushButton("End-to-end screen test")
        self.e2e_test_btn.setToolTip("Show a known board on screen, capture it, and check every square is recognised")
        self.open_dir_btn = QPushButton("Open debug folder")
        self.capture_test_btn.clicked.connect(self.run_capture_test)
        self.calibrate_btn.clicked.connect(self.calibrate_now)
        self.e2e_test_btn.clicked.connect(self.run_screen_test)
        self.open_dir_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(debug_dir()))))
        for b in (self.capture_test_btn, self.calibrate_btn, self.e2e_test_btn, self.open_dir_btn):
            row.addWidget(b)
        self.debug_log = QPlainTextEdit()
        self.debug_log.setReadOnly(True)
        self.debug_log.setMaximumBlockCount(500)
        self.debug_log.setMinimumHeight(140)
        self.debug_log.setPlaceholderText("Debug output appears here (also written to logs\\app.log)")
        v.addWidget(self.debug_check)
        v.addLayout(row)
        v.addWidget(self.debug_log, 1)
        return box

    def _debug(self, message: str) -> None:
        log.info("[screen-debug] %s", message)
        self.debug_log.appendPlainText(f"{time.strftime('%H:%M:%S')}  {message}")

    def _screen_description(self) -> str:
        s = self.screen
        g = s.geometry()
        return (f"Primary screen '{s.name()}': {g.width()}x{g.height()} at ({g.x()},{g.y()}), "
                f"scale {s.devicePixelRatio():.2f}, {len(QApplication.screens())} screen(s) total")

    def _debug_mode_changed(self, on: bool) -> None:
        self._debug(f"Debug mode {'ON' if on else 'OFF'}")
        if on and self.board_rect is not None:
            self.detection_overlay.setGeometry(self.board_rect)
            self.detection_overlay.set_cells(self.last_cells)
            self.detection_overlay.show()
        else:
            self.detection_overlay.hide()

    def run_capture_test(self) -> None:
        """Can the app see the screen at all? Saves full + board captures."""
        stamp = timestamp()
        self._debug("--- Screen capture test ---")
        self._debug(self._screen_description())
        full = self.capture_rect(self.screen.geometry().translated(-self.screen.geometry().topLeft()))
        report = inspect_capture(full)
        self._debug(f"Full screen: {report.summary()}")
        if full is not None and not full.isNull():
            path = debug_dir() / f"{stamp}-fullscreen.png"
            full.save(str(path))
            self._debug(f"Saved {path}")
        if self.board_rect is None:
            self._debug("No board selected yet - select one to also test the board region")
            self.status.setText(f"Capture test: {report.verdict()}")
            return
        r = self.board_rect
        board = self._capture_without_debug_overlay(r)
        board_report = inspect_capture(board)
        self._debug(f"Board region {r.width()}x{r.height()} at ({r.x()},{r.y()}): {board_report.summary()}")
        if board is not None and not board.isNull():
            scaled = scaled_scan(board)
            cells = self.scan_cells(scaled, squares=read_squares(scaled, self.current_mask()))
            board.save(str(debug_dir() / f"{stamp}-board-raw.png"))
            annotate_scan(scaled, cells).save(str(debug_dir() / f"{stamp}-board-detected.png"))
            self._debug(f"Board scan reads: {self.board_from_cells(cells).board_fen()} "
                        f"(pieces: {self.library.source})")
            self._debug(f"Saved {stamp}-board-raw.png and {stamp}-board-detected.png")
        self.status.setText(f"Capture test: {board_report.verdict()}")

    def run_screen_test(self) -> None:
        """Show a known board on screen, capture it, and compare square by square."""
        if not self._templates:
            self._debug("End-to-end test skipped: no piece PNGs loaded")
            return
        expected = chess.Board(TEST_FEN)
        size = 400
        geo = self.screen.availableGeometry()
        rect = QRect(geo.x() + 40, geo.y() + 40, size, size)
        image = render_board_image(expected, self.color, self._templates, size)
        self._debug(f"--- End-to-end screen test ({'white' if self.color else 'black'} at bottom) ---")
        self._debug(f"Showing test board at ({rect.x()},{rect.y()}) {size}x{size}")
        self._test_window = TestBoardWindow(image, rect)
        self._test_window.show()
        self._test_window.raise_()
        self.e2e_test_btn.setEnabled(False)
        QTimer.singleShot(500, lambda: self._finish_screen_test(rect, expected))

    def _finish_screen_test(self, rect: QRect, expected: chess.Board) -> dict:
        window, self._test_window = self._test_window, None
        try:
            raw = self._capture_without_debug_overlay(rect, restore=False)
        finally:
            if window is not None:
                window.close()
                window.deleteLater()
            self.e2e_test_btn.setEnabled(True)
            self._restore_debug_overlay()
        report = inspect_capture(raw)
        self._debug(f"Captured test board: {report.summary()}")
        if report.blank:
            self.status.setText("End-to-end test FAILED: screen capture is blank")
            return {"ok": False, "correct": 0, "report": report}
        scaled = scaled_scan(raw)
        start = time.perf_counter()
        # The test board is drawn with the bundled PNGs, so match against those.
        cells = self.scan_cells(scaled, self.sprite_library)
        ms = (time.perf_counter() - start) * 1000
        scanned = self.board_from_cells(cells)
        mismatches = []
        for sq in chess.SQUARES:
            want, got = expected.piece_at(sq), scanned.piece_at(sq)
            if want != got:
                mismatches.append(f"{chess.square_name(sq)}: expected {want.symbol() if want else '·'}, "
                                  f"saw {got.symbol() if got else '·'}")
        correct = 64 - len(mismatches)
        stamp = timestamp()
        raw.save(str(debug_dir() / f"{stamp}-e2e-raw.png"))
        annotate_scan(scaled, cells).save(str(debug_dir() / f"{stamp}-e2e-detected.png"))
        self._debug(f"Recognised {correct}/64 squares in {ms:.0f} ms")
        for line in mismatches:
            self._debug(f"  mismatch {line}")
        self._debug(f"Expected {expected.board_fen()}")
        self._debug(f"Scanned  {scanned.board_fen()}")
        self._debug(f"Saved {stamp}-e2e-raw.png and {stamp}-e2e-detected.png")
        ok = correct == 64
        self.status.setText(f"End-to-end test {'PASSED' if ok else 'FAILED'}: {correct}/64 squares recognised")
        return {"ok": ok, "correct": correct, "mismatches": mismatches, "report": report}

    # ------------------------------------------------------------ recognition
    def _load_templates(self):
        pieces = {"k": chess.KING, "q": chess.QUEEN, "r": chess.ROOK, "b": chess.BISHOP, "n": chess.KNIGHT, "p": chess.PAWN}
        result = []
        for letter, piece_type in pieces.items():
            for shade, color in (("l", chess.WHITE), ("d", chess.BLACK)):
                path = app_root() / f"Chess_{letter}{shade}t60.png"
                image = QImage(str(path))
                if image.isNull():
                    log.warning("Piece PNG missing or unreadable: %s", path)
                    continue
                result.append((chess.Piece(piece_type, color), image.convertToFormat(QImage.Format_ARGB32)))
        return result

    def scan_cells(self, image: QImage, library: PieceLibrary | None = None, squares=None):
        """Classify every square in screen order: cells[row][col] from the top-left."""
        library = library or self.library
        squares = squares or read_squares(image)
        return [[library.classify(sq) for sq in row] for row in squares]

    def matrix_from_cells(self, cells):
        """Re-orient to matrix[r][f] = piece on file f, rank 8-r (White's view)."""
        if self.color == chess.WHITE:
            return [[cells[r][f][0] for f in range(8)] for r in range(8)]
        return [[cells[7 - r][7 - f][0] for f in range(8)] for r in range(8)]

    def board_from_cells(self, cells) -> chess.Board:
        return self._board_from_scan(self.matrix_from_cells(cells))

    def _learn_from(self, squares, force: bool = False) -> bool:
        """Calibrate from a starting position. Returns True when the library changed."""
        lib, bottom, message = PieceLibrary.from_start_position(squares)
        if lib is None:
            if force:
                self._debug(f"Could not learn pieces: {message}. Set the board to the starting position")
            return False
        self.library = lib
        try:
            lib.save(calibration_path())
        except OSError as exc:
            log.warning("Could not save piece calibration: %s", exc)
        self._debug(f"Pieces learned from the screen: {message}")
        if bottom != self.color:
            self._debug(f"{'White' if bottom else 'Black'} is at the bottom of the board; "
                        f"switching orientation to match (setting said {'white' if self.color else 'black'})")
            self.color = bottom
            self._update_side_buttons()
        self.board = None
        return True

    def calibrate_now(self) -> None:
        if self.board_rect is None:
            self._debug("Select the board first, with the game at the starting position")
            return
        shot = self._capture_board()
        if shot is None:
            self._debug("Could not learn pieces: screen capture failed")
            return
        if self._learn_from(read_squares(shot, self.current_mask()), force=True):
            self.status.setText("Pieces learned from the screen.")
            self._scan()

    def capture_rect(self, rect: QRect) -> QImage | None:
        shot = self.screen.grabWindow(0, rect.x(), rect.y(), rect.width(), rect.height()).toImage()
        return None if shot.isNull() else shot

    def _capture_without_debug_overlay(self, rect: QRect, restore: bool = True) -> QImage | None:
        """The detection grid is drawn on top of the board; keep it out of the capture."""
        if self.detection_overlay.isVisible():
            self.detection_overlay.hide()
            deadline = time.perf_counter() + 0.08     # let the compositor drop it
            while time.perf_counter() < deadline:
                QApplication.processEvents()
                time.sleep(0.01)
        try:
            return self.capture_rect(rect)
        finally:
            if restore:
                self._restore_debug_overlay()

    def _restore_debug_overlay(self) -> None:
        if self.debug_check.isChecked() and self.board_rect is not None:
            self.detection_overlay.show()

    def _capture_board(self):
        if self.board_rect is None:
            return None
        shot = self._capture_without_debug_overlay(self.board_rect)
        return None if shot is None else scaled_scan(shot)

    def current_mask(self):
        """Where our own drawing covers the board, at scan size: the arrows (including
        ones just replaced, which may still be on screen) and any of our windows
        (big display, info overlay) placed over the board."""
        mask = self._mask
        if self._mask_prev is not None and time.monotonic() - self._mask_changed < MASK_GRACE:
            mask = union_masks(self._mask, self._mask_prev)
        return union_masks(mask, self._window_mask())

    def _window_mask(self):
        if self.board_rect is None:
            return None
        covered = [w.frameGeometry() & self.board_rect for w in (self.hud, self.overlay)
                   if w.isVisible() and w.frameGeometry().intersects(self.board_rect)]
        if not covered:
            return None
        size = 8 * 60
        sx, sy = size / self.board_rect.width(), size / self.board_rect.height()
        mask = QImage(size, size, QImage.Format_ARGB32)
        mask.fill(Qt.transparent)
        p = QPainter(mask)
        for r in covered:
            p.fillRect(QRect(int((r.x() - self.board_rect.x()) * sx) - 2, int((r.y() - self.board_rect.y()) * sy) - 2,
                             int(r.width() * sx) + 4, int(r.height() * sy) + 4), QColor(255, 0, 0))
        p.end()
        return mask

    def _read_position(self):
        image = self._capture_board()
        if image is None:
            return None
        squares = read_squares(image, self.current_mask())
        cells = self.scan_cells(image, squares=squares)
        # A starting position the current pieces don't read correctly means a new
        # piece style (or the first scan): learn it from the screen.
        if self.board_from_cells(cells).board_fen() != START_BOARD_FEN and self._learn_from(squares):
            cells = self.scan_cells(image, squares=squares)
        self.last_capture, self.last_squares, self.last_cells = image, squares, cells
        return self.matrix_from_cells(cells)

    def _board_from_scan(self, matrix):
        """matrix[r][f] is in White's view (row 0 = rank 8) whatever the orientation."""
        board = chess.Board(None)
        board.turn = self.color
        for r in range(8):
            for f in range(8):
                piece = matrix[r][f]
                if piece is not None:
                    board.set_piece_at(chess.square(f, 7 - r), piece)
        if board.board_fen() == START_BOARD_FEN:
            board.turn = chess.WHITE                  # White always moves first
        # The standard initial setup grants castling rights when pieces are on home squares.
        for color, rank in ((chess.WHITE, 0), (chess.BLACK, 7)):
            king_sq = chess.square(4, rank)
            if board.piece_at(king_sq) == chess.Piece(chess.KING, color):
                for f in (0, 7):
                    rook = board.piece_at(chess.square(f, rank))
                    if rook == chess.Piece(chess.ROOK, color):
                        board.castling_rights |= chess.BB_SQUARES[chess.square(f, rank)]
        return board

    # ------------------------------------------------------------ live scanning
    def _select_board(self):
        self.hide()
        self.picker = BoardPicker()
        self.picker.selected.connect(self._board_selected)
        self.picker.cancelled.connect(self.show)

    def _snap(self, rect: QRect) -> QRect:
        """Trim the selection to the board grid (e.g. drop a name bar under it)."""
        raw = self.capture_rect(rect)
        if raw is None or inspect_capture(raw, grid=16).blank:
            return rect
        snapped, fit = snap_to_board(raw)
        sx, sy = rect.width() / raw.width(), rect.height() / raw.height()     # physical -> logical
        result = QRect(rect.x() + round(snapped.x() * sx), rect.y() + round(snapped.y() * sy),
                       round(snapped.width() * sx), round(snapped.height() * sy))
        self._debug(f"Board grid fit {fit:.0%}; selection {rect.width()}x{rect.height()} at "
                    f"({rect.x()},{rect.y()}) snapped to {result.width()}x{result.height()} at "
                    f"({result.x()},{result.y()})")
        if fit < 0.85:
            self._debug("WARNING: the selection does not line up with a chessboard grid; "
                        "drag exactly around the 8x8 squares")
        return result

    @property
    def floating_enabled(self) -> bool:
        return self.settings.info_placement in (InfoPlacement.OVERLAY, InfoPlacement.BOTH)

    def _board_selected(self, rect):
        rect = self._snap(rect)
        self.board_rect = rect
        geo = self.screen.geometry()
        x = rect.x() + rect.width() + 12
        if x + self.overlay.width() > geo.width():
            x = max(0, rect.x() - self.overlay.width() - 12)
        self.overlay.move(x, max(0, rect.y()))
        self.overlay.resize(self.overlay.width(), max(self.overlay.height(), min(rect.height(), 760)))
        self.show()
        self.status.setText("Board selected. Scanning twice a second; positions that do not match a legal move are re-synchronized automatically.")
        self.arrow_overlay.setGeometry(rect)
        self.status_frame.place(rect, self.screen.geometry())
        self._apply_visibility()
        overlay_geo = self.overlay.frameGeometry()
        self._debug(f"Board selected: {rect.width()}x{rect.height()} at ({rect.x()},{rect.y()}); "
                    f"overlay at ({overlay_geo.x()},{overlay_geo.y()}) {overlay_geo.width()}x{overlay_geo.height()}")
        if min(rect.width(), rect.height()) * self.screen.devicePixelRatio() < MIN_RELIABLE_PX:
            self._debug(f"WARNING: board is under {MIN_RELIABLE_PX}px on screen; pieces may be "
                        "misread. Zoom the page in so the board is larger")
        if self._side_on and overlay_geo.intersects(rect):
            self._debug("WARNING: the info overlay overlaps the board; squares under it cannot be read. Move it aside")
        if self.debug_check.isChecked():
            self.detection_overlay.setGeometry(rect)
            self.detection_overlay.show()
        self.timer.start()
        self.clock_timer.start()
        self._scan()

    # ------------------------------------------------------------ big display
    def _pick_hud_area(self):
        self.hide()
        self.picker = BoardPicker(square=False, prompt="Drag the area for the big display (timer, eval, "
                                                       "win %, depth, best + recommended move) · Esc cancels")
        self.picker.selected.connect(self._hud_area_selected)
        self.picker.cancelled.connect(self.show)

    def _hud_area_selected(self, rect: QRect):
        self.show()
        self.hud_rect = rect
        save_hud_rect(rect)
        self._show_hud(rect)
        self._debug(f"Big display area: {rect.width()}x{rect.height()} at ({rect.x()},{rect.y()})")
        if self.board_rect is not None and rect.intersects(self.board_rect):
            self._debug("Note: the big display overlaps the board; the scanner ignores that part, "
                        "so pieces under it can't be read")

    def _show_hud(self, rect: QRect):
        self.hud_rect = rect
        self._hud_on = True
        self.overlays_hidden = False
        self._apply_visibility()

    def _toggle_hud(self):
        if self.hud.isVisible():
            self._hud_on = False
            self._apply_visibility()
        elif self.hud_rect is not None:
            self._show_hud(self.hud_rect)
        else:
            self._pick_hud_area()

    # ------------------------------------------------------------ showing / hiding overlays
    def _apply_visibility(self) -> None:
        """Show each overlay window if it is switched on and nothing hides them all."""
        shown = not self.overlays_hidden
        on_board = shown and self.board_rect is not None
        mate_only = self.mate_arrows is not None
        self.arrow_overlay.setVisible(on_board and (self.settings.show_arrows or mate_only))
        self.status_frame.setVisible(on_board and self.settings.show_status_frame and not mate_only)
        self.overlay.setVisible(on_board and self._side_on)
        if shown and self._hud_on and self.hud_rect is not None and not mate_only:
            if self.hud.geometry() != self.hud_rect:
                self.hud.setGeometry(self.hud_rect)
            self.hud.show()
        else:
            self.hud.hide()
        self.overlay_btn.setText(f"Side panel: {'On' if self._side_on else 'Off'}")
        self.hud_btn.setText(f"Big display: {'On' if self.hud.isVisible() else 'Off'}")
        self._update_all_button()
        self._update_arrows()
        self._tick()
        if self._side_on and shown:
            self._schedule_render()

    def toggle_all_overlays(self) -> None:
        """Master switch (button or hotkey): hide/show arrows, side panel, big display, frame."""
        self.overlays_hidden = not self.overlays_hidden
        self._debug(f"All overlays {'hidden' if self.overlays_hidden else 'shown'}")
        self._apply_visibility()

    def _update_all_button(self) -> None:
        key = f"  ({self.hotkey.spec} from anywhere)" if self.hotkey is not None and self.hotkey.ok else ""
        self.all_btn.setText(("Show all overlays" if self.overlays_hidden else "Hide all overlays") + key)

    def _start_hotkey(self) -> None:
        spec = self.settings.toggle_hotkey
        if spec == "Off" or QApplication.platformName() == "offscreen":
            return
        hotkey = GlobalHotkey(spec, self)
        hotkey.triggered.connect(self.toggle_all_overlays)
        if hotkey.start():
            self.hotkey = hotkey
            self._debug(f"Hotkey {spec}: show/hide all overlays (works while the browser is focused)")
        else:
            self._debug(f"Hotkey {spec} not available: {hotkey.error}. Pick another in the settings")

    def _side_panel_closed(self, _on: bool = False) -> None:
        self._side_on = False
        self._apply_visibility()

    # ------------------------------------------------------------ move timer
    def _start_turn(self, board: chess.Board) -> None:
        """A new position is on the board: restart the move timer for whoever is to move."""
        key = position_key(board)
        if key == self._turn_key:
            return
        self._turn_key = key
        self._turn_started = self._now()
        self._turn_mine = board.turn == self.color
        self._turn_last_move = self.board.peek() if self.board is not None and self.board.move_stack else None
        self.think_plan = None
        self._plan_locked = False
        cached = self.results.get(key)
        if cached is not None:
            self._update_plan(board, cached, lock=True)

    def _update_plan(self, board: chess.Board, result: AnalysisResult, lock: bool) -> None:
        if self._plan_locked or position_key(board) != self._turn_key:
            return
        new = plan_think_time(board, result, self.engine_settings.multipv, self.time_control,
                              self.clock.remaining_ms, self._turn_last_move, self.target_elo)
        if new is not None:
            self.think_plan = new
            self._plan_locked = lock          # keep the target steady once the first search is done

    @staticmethod
    def _now() -> float:
        return time.monotonic()

    def elapsed_ms(self) -> int:
        return int((self._now() - self._turn_started) * 1000)

    def timer_state(self) -> TimerState:
        return TimerState(my_turn=self._turn_mine, elapsed_ms=self.elapsed_ms(),
                          plan=self.think_plan if self._turn_mine else None,
                          clock_ms=self.clock.remaining_ms)

    def _finish_my_turn(self, before: chess.Board) -> None:
        """You just moved: charge the estimated clock and remember how it went."""
        if position_key(before) != self._turn_key or not self._turn_mine:
            return
        think = self.elapsed_ms()
        self.clock.spend(think)
        pl = self.think_plan
        if pl is None:
            self.last_think = f"Your last move took {fmt_seconds(think)}"
            return
        verdict = ("too fast" if think < pl.min_ms else "in range" if think <= pl.max_ms else "too slow")
        self.last_think = (f"Your last move took {fmt_seconds(think)} - {verdict} (target "
                           f"{fmt_seconds(pl.target_ms)}, range {fmt_seconds(pl.min_ms)}–"
                           f"{fmt_seconds(pl.max_ms)}, {pl.kind.value.lower()})")

    def _tick(self) -> None:
        state = self.timer_state()
        if self.settings.show_timer:
            self.overlay.timer_bar.set_state(state)
            self.app_timer.set_state(state)
        if self.hud.isVisible():
            self.hud.set_data(HudData(state, self.insight, self.panel_context()), self.settings)

    def _toggle_overlay(self):
        self._side_on = not self._side_on
        if self._side_on:
            self.overlays_hidden = False
        self._apply_visibility()

    def _scan(self):
        # Capturing can pump the event loop (hiding the debug grid), which may fire
        # the scan timer again: never let two scans run inside each other.
        if getattr(self, "_scanning", False):
            return
        if QApplication.activePopupWidget() is not None:
            return                        # an open style/opening list may cover the board
        self._scanning = True
        try:
            self._scan_once()
        finally:
            self._scanning = False

    def _scan_once(self):
        debug = self.debug_check.isChecked()
        start = time.perf_counter()
        matrix = self._read_position()
        if matrix is None:
            self._set_seen(SeenState("bad", "Screen capture failed", "the app can't see the screen"))
            self.status.setText("Screen capture unavailable.")
            if debug:
                self._debug("Scan failed: screen capture unavailable")
            return
        scan_ms = (time.perf_counter() - start) * 1000
        if debug:
            report = inspect_capture(self.last_capture, grid=16)
            if report.blank:
                self._debug(f"Scan capture looks blank: {report.summary()}")
            self.detection_overlay.set_cells(self.last_cells)
        scanned = self._board_from_scan(matrix)
        note = "Position scanned"
        if self.board is None:
            if self.moves_seen and scanned.board_fen() == START_BOARD_FEN:
                self._new_game()              # don't mix the last game's grades and clock in
            self._resync(scanned)
            note = "Position scanned" if scanned.board_fen() == START_BOARD_FEN else "Position re-synced"
        elif (premove_note := self._scan_premoves(scanned)):
            self._unmatched = ""
            note = premove_note
        elif self.board.board_fen() != scanned.board_fen():
            moves = self._moves_to(scanned)
            if moves:
                self._unmatched = ""
                self._play_moves(moves)
                note = "Move detected" if len(moves) == 1 else f"{len(moves)} moves detected"
            elif self._scan_move_and_premoves(scanned):
                self._unmatched = ""
                note = self._premove_note()
            elif scanned.board_fen() == START_BOARD_FEN:
                self._unmatched = ""
                self._new_game()
                self._resync(scanned)
                note = "New game"
            elif scanned.board_fen() != self._unmatched:
                # Pieces may be mid-animation: only re-sync once the same placement is
                # seen twice in a row. Until then keep the last good position (steady display).
                self._unmatched = scanned.board_fen()
                if debug:
                    self._debug(f"Unexplained placement {scanned.board_fen()}; waiting for it to settle")
                self._analyse("Position scanned")
                return
            else:
                self._unmatched = ""
                self._resync(scanned)
                note = "Position re-synced"
        else:
            self._unmatched = ""
        pieces = sum(1 for row in self.last_cells for c in row if c[0] is not None)
        unsure = [f"r{r}c{c}" for r in range(8) for c in range(8)
                  if self.last_cells[r][c][1] > CONFIDENT_ERROR]
        if debug:
            self._debug(f"Scan {scan_ms:.0f} ms · {pieces} pieces · {note} · {scanned.board_fen()}"
                        + (f" · low-confidence: {', '.join(unsure)}" if unsure else ""))
        self._analyse(note)
        self._update_seen(scanned, note, pieces, len(unsure))

    def _moves_to(self, scanned: chess.Board) -> list[chess.Move] | None:
        """Legal moves from the current position to the scanned placement (up to 3 plies,
        e.g. your move and a fast reply between two scans). If the turn was only guessed,
        also try with the other side to move and fix the turn when that explains it."""
        moves = find_moves(self.board, scanned.board_fen())
        if moves or self._turn_known:
            return moves
        flipped = self.board.copy(stack=False)
        flipped.turn = not flipped.turn
        flipped.ep_square = None
        if not flipped.is_valid():
            return None
        moves = find_moves(flipped, scanned.board_fen())
        if moves:
            self.board = flipped
        return moves

    def _scan_premoves(self, scanned: chess.Board) -> str:
        """Your pieces moved while the opponent is still to move: that is a premove, not a
        move. Keep the real position and remember it. Returns a note, or "" if none of this fits."""
        fen = scanned.board_fen()
        if self.premoves:
            if fen == placement(self.board, self.premoves):
                return self._premove_note()
            if fen == self.board.board_fen():
                self._set_premoves([])
                return "Premove cancelled"
            resolved = resolve_premoves(self.board, self.premoves, fen)
            if resolved is not None:
                moves, waiting = resolved
                self._play_moves(moves)
                self._set_premoves(waiting)
                return self._premove_note() if waiting else "Your premove was played"
        if self.board.turn == self.color or not self._turn_known or fen == self.board.board_fen():
            return ""
        plan = self.mate.moves if self.mate and not self.mate.your_turn else ()
        found = find_premoves(self.board, fen, self.color, plan, tuple(self.premoves))
        if not found:
            return ""
        self._set_premoves(found)
        self._debug(f"Premove seen: {' '.join(m.uci() for m in found)}")
        return self._premove_note()

    def _scan_move_and_premoves(self, scanned: chess.Board) -> bool:
        """You played your move and premoved the next one between two scans."""
        fen = scanned.board_fen()
        if self.board.turn != self.color:
            return False
        found = None
        if self.mate and self.mate.play:
            after = self.board.copy(stack=False)
            after.push(self.mate.play)
            premoves = find_premoves(after, fen, self.color, self.mate.premoves)
            found = (self.mate.play, premoves) if premoves else None
        if found is None and self._turn_known and fen == self._unmatched:       # seen twice: not mid-animation
            found = find_move_and_premoves(self.board, fen, self.color)
        if found is None:
            return False
        self._play_moves([found[0]])
        self._set_premoves(found[1])
        return True

    def _premove_note(self) -> str:
        names = []
        for m in self.premoves:
            piece = self.board.piece_at(m.from_square)
            letter = piece.symbol().upper().replace("P", "") if piece else ""
            names.append(letter + chess.square_name(m.from_square) + "-" + chess.square_name(m.to_square))
        return f"Premove set: {', '.join(names)}, waiting for your opponent"

    def _set_premoves(self, premoves: list[chess.Move]) -> None:
        if premoves != self.premoves:
            self.premoves = premoves
            self._show_mate()

    def _play_moves(self, moves: list[chess.Move]) -> None:
        self.premoves = []
        for move in moves:
            self.mate = advance(self.mate, self.board, move, self.color)
            self._finish_my_turn(self.board)
            self._record_move(self.board, move)
            self._prev = (self.board.copy(stack=False), move)
            self.board = self.board.copy()
            self.board.push(move)
        self._mate_key = position_key(self.board)
        if self.mate is None and not self.board.is_checkmate():
            self.mate_arrows = None              # you left the plan: its arrows would be wrong now
        self._show_mate()
        self._turn_known = True
        self._turn_how = ""

    def _resync(self, scanned: chess.Board) -> None:
        """Start following from a scanned position whose history is unknown: work out
        whose turn it is from the site's last-move highlight, else from which colour's
        pieces moved since the last known position, else assume it is yours."""
        old = self.board
        self._prev = None
        scanned.fullmove_number = self._next_move_number()
        if scanned.board_fen() == START_BOARD_FEN:
            self.board, self._turn_known, self._turn_how = scanned, True, ""
            return
        turn = turn_from_marks(scanned, self._marked_squares())
        if turn is not None:
            how, known = "from the last-move highlight", True
        else:
            moved = movers(old, scanned) if old is not None else set()
            if len(moved) == 1:
                turn, how, known = not moved.pop(), "guessed from the pieces that moved", False
            else:
                turn, how, known = self.color, "assumed it is your turn", False
        scanned.turn = turn
        scanned.ep_square = None
        if not scanned.is_valid() and scanned.status() & chess.STATUS_OPPOSITE_CHECK:
            scanned.turn = not turn                    # the side in check must be to move
            how, known = "from the check", True
        self.board, self._turn_known, self._turn_how = scanned, known, how
        if self.debug_check.isChecked():
            side = "White" if scanned.turn == chess.WHITE else "Black"
            self._debug(f"Re-synced: {side} to move ({how})")

    def _drop_mate(self) -> None:
        self._mate_budget[0] = 0                 # stop a running search
        self.mate, self._mate_key, self._mate_asked = None, "", ()
        self.premoves, self.mate_arrows = [], None
        self._show_mate()

    def _refresh_mate(self, board: chess.Board, result: AnalysisResult) -> None:
        """Look for a mate you can premove for certain in this position (in the background)."""
        key = position_key(board)
        if self._mate_key == key and self.mate is not None:
            return                               # proven: no later search can change it
        mates = forced_mates(board, result.lines, self.color)
        if not mates:
            if result.final and self._mate_key != key:
                self._on_mate_found(key, None)
            return
        asked = (key, frozenset((line.move, line.mate) for line in mates))      # a shorter mate: search again
        if self._mate_asked == asked or (self._mate_asked[:1] == (key,) and not result.final):
            return
        self._mate_asked = asked
        self._mate_budget[0] = 0                 # the previous search is out of date
        budget = self._mate_budget = [NODE_BUDGET]
        board, me = board.copy(stack=False), self.color
        threading.Thread(target=lambda: self._mate_found.emit(key, mate_plan(board, result.lines, me, budget)),
                         daemon=True).start()

    def _on_mate_found(self, key: str, plan: MatePlan | None) -> None:
        if self.board is None or position_key(self.board) != key or (self._mate_key == key and self.mate):
            return
        if plan is None and self._mate_key == key:
            return
        self.mate, self._mate_key = plan, key
        if self.mate_arrows is not None and plan:        # read again; no plan may be a misread: keep the arrows
            self.mate_arrows = plan_arrows(plan)
        self._show_mate()

    def toggle_premoves(self) -> None:
        """The "Mate in N" pop-up was clicked: its arrows stay until it is clicked again."""
        self.mate_arrows = plan_arrows(self.mate) if self.mate and self.mate_arrows is None else None
        self._show_mate()

    def _premoves_followed(self) -> int:
        """How many of the suggested premoves are already waiting on the board."""
        n = len(self.premoves)
        return n if n and self.mate and list(self.mate.premoves[:n]) == self.premoves else 0

    def _show_mate(self) -> None:
        note = ""
        if self.premoves and self.mate:
            done = self._premoves_followed()
            note = f"✓ Premove {done} of {len(self.mate.premoves)} set." if done else "You set a different premove."
        shown = self.mate_arrows is not None
        for controls in (self.controls, self.overlay.controls):
            controls.set_mate(self.mate, shown, note, self.board is not None and self.board.is_checkmate())
        self.overlay.set_mate_only(shown)
        self._apply_visibility()

    def _next_move_number(self) -> int:
        """Move number for a position read afresh. A scan doesn't show it, and starting at 1
        again would overwrite the grades of the moves already played."""
        return self.moves_seen[-1][1].fullmove_number + 1 if self.moves_seen else 1

    def _forget_position(self) -> None:
        """Drop the followed position and its running search; grades and clock stay."""
        self._drop_mate()
        self._request_id += 1                     # ignore results still on their way
        self._prev = None
        self._unmatched = ""
        self._live_board = self._analysis_board = None
        self._analysis_kind = ""
        self._turn_key = ""
        self.insight = self._shown = None
        self._set_arrows([])

    def reset_board(self) -> None:
        """The position is wrong: forget it and read the board from the screen again."""
        if self.board_rect is None:
            self.status.setText("Select the board first.")
            return
        self._debug("Board reset by you: reading it from the screen again")
        self._forget_position()
        self.board = None
        self._turn_known, self._turn_how = False, ""
        self.note = "Reading the board again…"
        self.status.setText(self.note)
        self._set_seen(SeenState("warn", self.note))
        # Read once our own arrows are off the screen: squares under them are only guessed.
        self.timer.stop()
        self._reset_timer.start()
        self._schedule_render()

    def _finish_reset(self) -> None:
        if self.board_rect is None:
            return
        self._mask_prev = None
        self.timer.start()
        self._scan()

    def switch_turn(self) -> None:
        """The pieces are right but the wrong side is to move."""
        if self.board is None:
            self.status.setText("No position yet: select the board first.")
            return
        board = self.board.copy(stack=False)
        board.turn = not board.turn
        board.ep_square = None
        side = "White" if board.turn == chess.WHITE else "Black"
        if not board.is_valid():
            self.status.setText(f"It can't be {side}'s turn here ({describe_invalid(board)}).")
            return
        self._forget_position()
        board.fullmove_number = self._next_move_number()
        self.board, self._turn_known, self._turn_how = board, True, "set by you"
        self._debug(f"Turn switched by you: {side} to move")
        self._analyse(f"{side} to move, set by you")
        self._update_seen(board, "Position re-synced", len(board.piece_map()), 0)

    def _marked_squares(self) -> set[chess.Square]:
        """Highlighted squares in the last capture, as chess squares."""
        if not self.last_squares:
            return set()
        try:
            marks = highlighted_squares(self.last_squares)
        except (ValueError, IndexError):
            return set()
        if self.color == chess.WHITE:
            return {chess.square(c, 7 - r) for r, c in marks}
        return {chess.square(7 - c, r) for r, c in marks}

    def _update_seen(self, scanned: chess.Board, note: str, pieces: int, unsure: int) -> None:
        """Steady 'what the app sees' indicator (frame label + mini board)."""
        board = self.board
        if board is not None and self.premoves:
            self._set_seen(SeenState("ok", "✓ Premove seen", note, board, None))
            return
        if board is None:
            state = SeenState("bad", "Can't read a legal position", describe_invalid(scanned) +
                              " - check the board selection", scanned, None)
        else:
            side = "White" if board.turn == chess.WHITE else "Black"
            last = ""
            if self._prev is not None:
                before, move = self._prev
                last = f" · last move {before.san(move) if before.is_legal(move) else move.uci()}"
            detail = f"{pieces} pieces · {side} to move{last}"
            if unsure:
                detail += f" · {unsure} unclear square(s)"
            if note.startswith("Position re-synced") and not self._turn_known:
                state = SeenState("warn", "Position re-synced",
                                  f"{detail} · turn {self._turn_how} - check it", board, None)
            elif note.startswith("Position re-synced"):
                state = SeenState("ok", "✓ Position read", f"{detail} · turn {self._turn_how}", board, None)
            else:
                state = SeenState("ok", "✓ Position read", detail, board,
                                  self._prev[1] if self._prev else None)
        self._set_seen(state)

    def _set_seen(self, state: SeenState) -> None:
        self.seen = state
        self.status_frame.set_state(state)
        self.overlay.seen.set_state(state, self.color)
        self.app_seen.set_state(state, self.color)

    def set_color(self, color: chess.Color) -> None:
        """Switch the side you play. The board is read the other way up from now on,
        so the game is followed afresh from what is on screen."""
        self._update_side_buttons(color)
        if color == self.color:
            return
        self.color = color
        name = "White" if color == chess.WHITE else "Black"
        self._debug(f"Now playing {name} ({name} at the bottom of the board)")
        self._new_game()
        self._drop_mate()
        self.board = None
        self._unmatched = ""
        self._turn_known = False
        self.insight = self._shown = None
        self._set_arrows([])
        self._set_seen(SeenState())
        if self.board_rect is not None and self.timer.isActive():
            self._scan()                          # re-read right away with the new orientation
            self.status.setText(f"Now playing {name}. Following the game from the position on screen.")
        else:
            self.status.setText(f"Now playing {name}. Select the board to start.")
        self._schedule_render()

    def _update_side_buttons(self, color: chess.Color | None = None) -> None:
        color = self.color if color is None else color
        self.white_btn.setChecked(color == chess.WHITE)
        self.black_btn.setChecked(color == chess.BLACK)
        self._refresh_controls(color)

    def _refresh_controls(self, color: chess.Color | None = None) -> None:
        for controls in (self.controls, self.overlay.controls):
            controls.set_state(self.settings, self.color if color is None else color, self.target_elo)

    def change_settings(self, changes: dict) -> None:
        """Arrows, Elo, style or opening changed in the live controls: use it right away."""
        self.target_elo = changes.get("target_elo", self.target_elo)
        self.settings = replace(self.settings, **{k: v for k, v in changes.items()
                                                  if k != "target_elo"}).validated()
        if self.board is not None:
            self._ask_maia(self.board)
        self._refresh_controls()
        self._rebuild_insight()
        self._apply_visibility()
        self._schedule_render()
        self._debug("Changed: " + ", ".join(f"{k} = {v if v != '' else 'any'}" for k, v in changes.items()))
        self.settings_changed.emit(self.settings, self.target_elo)

    def _build_insight(self, board: chess.Board, result: AnalysisResult) -> Insight:
        """Elo, style and openings only steer your own moves."""
        self._shown = (board.copy(), result)          # the live board moves on
        self._refresh_mate(board, result)
        if board.turn != self.color:
            return build_insight(board, result, self.target_accuracy)
        s = self.settings
        book = repertoire.book_move(board, [getattr(s, slot) for slot in repertoire.SLOTS])
        net = net_for(self.target_elo) if self.maia is not None else 0
        return build_insight(board, result, self.target_accuracy, s.style, book, elo=net,
                             human=self.human.get((position_key(board), net)))

    # ------------------------------------------------------------ moves typical for your rating
    def _ensure_maia(self) -> bool:
        if self.maia is None and not self._maia_failed:
            folder = find_maia()
            if folder is None:
                self._maia_failed = True
                self._debug("Maia not found: suggestions follow your accuracy target instead of your Elo "
                            "(see assets/engine/README.md)")
                return False
            self.maia = MaiaThread(str(folder / "lc0.exe"), folder)
            self.maia.human_moves.connect(self._on_human_moves)
            self.maia.failed.connect(self._on_maia_failed)
            self.maia.start()
        return self.maia is not None

    def _ask_maia(self, board: chess.Board) -> None:
        if board.turn != self.color or not self._ensure_maia():
            return
        net = net_for(self.target_elo)
        if (position_key(board), net) not in self.human:
            self.maia.submit(MaiaJob(board.copy(), net))

    def _on_human_moves(self, moves: HumanMoves) -> None:
        self.human[(moves.key, moves.net)] = moves.share
        self._rebuild_insight()

    def _on_maia_failed(self, message: str) -> None:
        log.warning("Maia failed: %s", message)
        self._debug(f"Maia error: {message}. Suggestions follow your accuracy target instead")
        self._maia_failed = True
        self._drop_maia()
        self._rebuild_insight()

    def _drop_maia(self) -> None:
        if self.maia is not None:
            maia, self.maia = self.maia, None
            maia.human_moves.disconnect()
            maia.failed.disconnect()
            maia.shutdown(3000)

    def _rebuild_insight(self) -> None:
        # Maia often answers before the engine: never bring back the previous position's insight.
        if self._shown is not None and self.board is not None \
                and position_key(self._shown[0]) == position_key(self.board):
            self.insight = self._build_insight(*self._shown)
            self._update_arrows()
            self._schedule_render()

    def _new_game(self) -> None:
        self._prev = None
        self._backfill_tried.clear()
        self.moves_seen.clear()
        self.judgements.clear()
        self.results.clear()
        self.human.clear()
        self._drop_mate()
        self.clock.reset()
        self.last_think = ""
        self._turn_key = ""

    def _playable(self) -> chess.Board | None:
        """The engine crashes on impossible positions (e.g. no kings), so check first."""
        if self.board.is_valid():
            return self.board
        if self.board.status() & chess.STATUS_OPPOSITE_CHECK:
            flipped = self.board.copy(stack=False)
            flipped.turn = not flipped.turn
            if flipped.is_valid():
                self.board = flipped
                return flipped
        return None

    # ------------------------------------------------------------ analysis
    def _ensure_analyzer(self) -> bool:
        if self.analyzer is not None:
            return True
        if not self.engine_path:
            self._engine_error = "Stockfish not found - set it in the settings screen"
            return False
        if time.monotonic() - self._engine_failed_at < ENGINE_RETRY:
            return False
        self.analyzer = AnalysisThread(self.engine_path, self.engine_settings.threads,
                                       self.engine_settings.hash_mb)
        self.analyzer.updated.connect(self._on_analysis)
        self.analyzer.finished_analysis.connect(self._on_analysis)
        self.analyzer.job_done.connect(self._on_job_done)
        self.analyzer.failed.connect(self._on_engine_failed)
        self.analyzer.ready.connect(lambda name: self._debug(f"Engine ready: {name}"))
        self.analyzer.start()
        self._engine_error = ""
        return True

    def _drop_engine(self) -> None:
        if self.analyzer is not None:
            analyzer, self.analyzer = self.analyzer, None
            for signal in (analyzer.updated, analyzer.finished_analysis, analyzer.job_done,
                           analyzer.failed, analyzer.ready):
                try:
                    signal.disconnect()
                except (RuntimeError, TypeError):
                    pass
            analyzer.shutdown(3000)
        self._analysis_board = None
        self._analysis_kind = ""
        self._live_board = None

    def _submit(self, board: chess.Board, kind: str) -> None:
        cfg = self.engine_settings
        self._request_id += 1
        if kind == "backfill":
            job = AnalysisJob(self._request_id, board.copy(stack=False), cfg.multipv,
                              depth=min(BACKFILL_DEPTH, cfg.analysis_depth), seconds=BACKFILL_SECONDS)
        elif kind == "deepen":
            base = self.results.get(position_key(board))
            job = AnalysisJob(self._request_id, board.copy(stack=False), cfg.multipv,
                              depth=max(DEEPEN_DEPTH, cfg.analysis_depth), seconds=DEEPEN_SECONDS,
                              deepen=True, base_lines=base.lines if base else ())
        else:
            job = AnalysisJob(self._request_id, board.copy(stack=False), cfg.multipv,
                              depth=cfg.analysis_depth, seconds=cfg.analysis_time_ms / 1000, wide=True)
        self._analysis_board = board.copy(stack=False)
        self._analysis_kind = kind
        if kind != "backfill":
            self._live_board = board.copy(stack=False)
            self._live_deepened = kind == "deepen"
        self.analyzer.submit(job)

    def _analyse(self, note):
        self.note = note
        board = self._playable()
        if board is None:
            reason = describe_invalid(self.board)
            msg = f"Can't analyse this position ({reason}). Check the board selection and piece detection."
            self.status.setText(msg)
            self.note = msg
            self.insight = self._shown = None
            self._set_arrows([])
            self._schedule_render()
            if self.debug_check.isChecked():
                self._debug(f"Skipped engine: {reason}")
            self.board = None             # re-sync from the next scan
            return
        key = position_key(board)
        self._start_turn(board)
        self._ask_maia(board)
        if self._live_board is not None and position_key(self._live_board) == key and self._analysis_kind:
            self._schedule_render()       # same position: the running search keeps going
            return
        if not self._ensure_analyzer():
            self.status.setText(f"Engine error: {self._engine_error or 'restarting…'}")
            self._schedule_render()
            return
        cached = self.results.get(key)
        self.insight = self._shown = None
        if cached is not None:
            self.insight = self._build_insight(board, cached)
        self._update_arrows()
        self._submit(board, "live")
        self._schedule_render()

    def _on_analysis(self, result: AnalysisResult) -> None:
        if result.request_id != self._request_id or self._analysis_board is None:
            return
        board = self._analysis_board
        if self._analysis_kind == "backfill":
            if result.final:
                known = self.results.get(result.key)
                if known is None or result.depth >= known.depth:
                    self.results[result.key] = result
                self._regrade(result.key)
                self._schedule_render()
            return
        if result.final:
            known = self.results.get(result.key)
            if known is None or result.depth >= known.depth or len(result.lines) > len(known.lines):
                self.results[result.key] = result
            self._regrade(result.key)
        elif result.key in self.results and len(self.results[result.key].lines) > len(result.lines):
            return                        # keep showing every move until the new search catches up
        self._update_plan(board, result, lock=result.final)
        self.insight = self._build_insight(board, result)
        self._update_arrows()
        self._schedule_render()

    def _on_job_done(self, request_id: int) -> None:
        if request_id != self._request_id or self._analysis_board is None:
            return
        # Grade earlier moves the live search never finished (quick searches), then keep
        # improving the position on screen while it is unchanged.
        missing = self._next_backfill()
        if missing is not None:
            self._submit(missing, "backfill")
        elif self._live_board is not None and not self._live_deepened:
            self._submit(self._live_board, "deepen")
        else:
            self._analysis_kind = "done"
        self._schedule_render()

    def _next_backfill(self) -> chess.Board | None:
        """A position needed to grade a played move that has no finished analysis yet."""
        for ply, before, move in reversed(self.moves_seen):
            if ply in self.judgements:
                continue
            need = [before]
            pre = self.results.get(position_key(before))
            if pre is None or all(line.move != move for line in pre.lines):
                after = before.copy(stack=False)
                after.push(move)
                need.append(after)
            for board in need:
                key = position_key(board)
                if key not in self.results and key not in self._backfill_tried and board.is_valid():
                    self._backfill_tried.add(key)
                    return board
        return None

    def _on_engine_failed(self, message: str) -> None:
        log.warning("Screen practice engine failed: %s", message)
        self._debug(f"Engine error: {message} (engine path: {self.engine_path or 'not set'})")
        self._engine_error = message
        self._engine_failed_at = time.monotonic()
        self._drop_engine()               # restarted on a later scan
        self.status.setText(f"Engine error: {message}")
        self._schedule_render()

    # ------------------------------------------------------------ grading your moves
    def _record_move(self, before: chess.Board, move: chess.Move) -> None:
        ply = before.ply()
        self.moves_seen.append((ply, before.copy(stack=False), move))
        self.moves_seen = self.moves_seen[-400:]
        self._judge(ply, before, move)

    def _judge(self, ply: int, before: chess.Board, move: chess.Move) -> None:
        pre = self.results.get(position_key(before))
        if pre is None:
            return
        after = before.copy(stack=False)
        after.push(move)
        verdict = judge_move(ply, before, move, pre, self.results.get(position_key(after)))
        if verdict is not None:
            self.judgements[ply] = verdict

    def _regrade(self, key: str) -> None:
        """A (deeper) result arrived: (re)grade moves played from or into this position."""
        for ply, before, move in self.moves_seen:
            after = before.copy(stack=False)
            after.push(move)
            if position_key(before) == key or position_key(after) == key:
                self._judge(ply, before, move)

    def judged(self, color: chess.Color) -> list[MoveJudgement]:
        return [j for _ply, j in sorted(self.judgements.items()) if j.color == color]

    # ------------------------------------------------------------ arrows + panels
    def _update_arrows(self) -> None:
        insight = self.insight
        if self.mate_arrows is not None:
            self._set_arrows([] if self.overlays_hidden else self.mate_arrows)
            return
        show = (self.settings.show_arrows and insight is not None and not self.overlays_hidden
                and (insight.turn == self.color or self.settings.arrows_on_opponent_turn))
        self._set_arrows(arrows_for(insight, arrow_switches(self.settings)) if show else [])

    def _set_arrows(self, arrows) -> None:
        if arrows == self.arrows:
            return
        self.arrows = list(arrows)
        self._mask_prev, self._mask = self._mask, arrow_mask(self.arrows, self.color)
        self._mask_changed = time.monotonic()
        self.arrow_overlay.set_arrows(self.arrows, self.color)

    def panel_context(self) -> PanelContext:
        mine, theirs = self.judged(self.color), self.judged(not self.color)
        state = self._engine_error and f"engine error: {self._engine_error}" or {
            "live": "searching", "deepen": "deepening", "backfill": "grading earlier moves",
            "done": "done"}.get(self._analysis_kind, "")
        return PanelContext(
            my_color=self.color, note=self.note, engine_state=state,
            accuracy=game_accuracy(mine), accuracy_moves=len(mine),
            my_moves=sum(1 for _ply, before, _m in self.moves_seen if before.turn == self.color),
            opp_accuracy=game_accuracy(theirs),
            last_mine=mine[-1] if mine else None, last_theirs=theirs[-1] if theirs else None,
            plan=self.think_plan if self._turn_mine else None, last_think=self.last_think,
            prev=self._prev, mine_why=self._why_for(mine[-1] if mine else None),
            theirs_why=self._why_for(theirs[-1] if theirs else None))

    def _why_for(self, j: MoveJudgement | None) -> str:
        """Plain-language reason for a played move's grade (cached per grading)."""
        if j is None or not self.settings.show_explanations:
            return ""
        entries = {ply: (before, move) for ply, before, move in self.moves_seen}
        if j.ply not in entries:
            return ""
        before, move = entries[j.ply]
        after = before.copy(stack=False)
        after.push(move)
        pre, post = self.results.get(position_key(before)), self.results.get(position_key(after))
        key = (j.ply, j.san, j.quality, j.best_san, pre.depth if pre else 0, post.depth if post else 0)
        cache = self.__dict__.setdefault("_why_cache", {})
        if key not in cache:
            try:
                cache[key] = judgement_text(before, j, pre.lines if pre else (),
                                            post.lines if post else None, entries.get(j.ply - 1))
            except Exception:                           # an explanation must never break the panel
                log.exception("Could not explain %s", j.san)
                cache[key] = ""
            if len(cache) > 200:
                cache.pop(next(iter(cache)))
        return cache[key]

    def _schedule_render(self) -> None:
        if not self._render_timer.isActive():
            self._render_timer.start()

    def _render(self) -> None:
        ctx = self.panel_context()
        if self._side_on:
            self.overlay.show_insight(self.insight, self.settings, ctx)
        if self.app_panel.isVisible() or self.settings.info_placement in (InfoPlacement.APP, InfoPlacement.BOTH):
            self.app_panel.show_insight(self.insight, self.settings, ctx)
        insight = self.insight
        if insight is not None and insight.best is not None:
            rec = insight.recommended
            self.status.setText(
                f"{self.note} · {insight.eval_text()} · depth {insight.depth} · best {insight.best.san}"
                + (f" · recommended {rec.san} ({rec.quality.value})" if rec else ""))

    def stop(self):
        self.timer.stop()
        self._reset_timer.stop()
        self.clock_timer.stop()
        self._render_timer.stop()
        self.overlay.hide()
        self.hud.hide()
        self.arrow_overlay.hide()
        self.status_frame.hide()
        self.detection_overlay.hide()
        if self.hotkey is not None:
            self.hotkey.stop()
            self.hotkey = None
        self._mate_budget[0] = 0
        self._drop_engine()
        self._drop_maia()
        self._set_arrows([])
        self.board = None
        self.show()
