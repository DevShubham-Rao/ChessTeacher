"""In-game screen: board, eval bar, player bars, move list, navigation and actions.

The screen is engine-agnostic. `SessionController` drives the bot and analysis:
it calls `set_bot()`, `apply_move(force=True)`, `show_analysis()` and
`set_engine_status()`, and listens to `move_played` / `position_reset`.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import chess
from PySide6.QtCore import QSize, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from analytics.classify import Candidate, MoveJudgement, build_candidates
from analytics.complexity import Complexity, assess
from analytics.pacing import PacingVerdict, base_cue, live_cue, move_budget_ms
from core.clock import ChessClock, MoveTiming, format_clock
from core.game import GameOverError, GameState, IllegalMoveError, MoveRecord, material_balance
from core.session import SessionLaunch
from engine.types import AnalysisResult, position_key
from ui.board import Arrow, BoardWidget
from ui.coach_panel import BADGE_COLORS, CoachPanel
from ui.dashboard_panel import DashboardPanel
from ui.widgets.stats import delta_color
from ui.pacing_panel import PacingPanel
from ui.dialogs import LoadPositionDialog
from ui.eval_bar import EvalBar
from ui.move_list import MoveListWidget
from ui.widgets import set_status


class PlayerBar(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 4, 2, 4)
        self.name = QLabel()
        self.name.setObjectName("playerName")
        self.detail = QLabel()
        self.detail.setObjectName("hint")
        self.accuracy = QLabel()
        self.accuracy.setObjectName("accuracyBadge")
        self.accuracy.hide()
        self.material = QLabel()
        self.material.setObjectName("material")
        self.clock = QLabel()
        self.clock.setObjectName("clock")
        self.clock.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.clock.setMinimumWidth(74)
        self.clock.hide()
        row.addWidget(self.name)
        row.addWidget(self.detail)
        row.addSpacing(6)
        row.addWidget(self.accuracy)
        row.addStretch(1)
        row.addWidget(self.material)
        row.addWidget(self.clock)
        self._clock_state = ""

    def set_player(self, glyph: str, name: str, detail: str, material: int) -> None:
        self.name.setText(f"{glyph}  {name}")
        self.detail.setText(detail)
        self.material.setText(f"+{material}" if material > 0 else "")

    def set_accuracy(self, text: str | None, background: str = "", foreground: str = "",
                     tooltip: str = "") -> None:
        if text is None:
            self.accuracy.hide()
            return
        self.accuracy.setText(text)
        self.accuracy.setStyleSheet(
            f"background:{background}; color:{foreground}; border-radius:9px;"
            "padding:2px 9px; font-weight:700; font-size:10.5pt;")
        self.accuracy.setToolTip(tooltip)
        self.accuracy.show()

    def set_clock(self, text: str | None, running: bool = False, low: bool = False) -> None:
        if text is None:
            self.clock.hide()
            return
        self.clock.show()
        self.clock.setText(text)
        state = "clockLow" if low else "clockRunning" if running else "clock"
        if state != self._clock_state:       # re-polish only when the style changes
            self._clock_state = state
            self.clock.setObjectName(state)
            self.clock.style().unpolish(self.clock)
            self.clock.style().polish(self.clock)


class BoardArea(QWidget):
    """Square board with player bars glued above/below and an optional eval bar left."""

    GAP = 8

    def __init__(self, top: PlayerBar, board: BoardWidget, bottom: PlayerBar,
                 eval_bar: EvalBar, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._top, self._board, self._bottom, self._eval = top, board, bottom, eval_bar
        for w in (top, board, bottom, eval_bar):
            w.setParent(self)

    def _bar_height(self) -> int:
        return self._top.sizeHint().height()

    def _eval_space(self) -> int:
        return self._eval.WIDTH + self.GAP if self._eval.isVisibleTo(self) else 0

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(280 + self._eval_space(), 280 + 2 * self._bar_height())

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(640 + self._eval_space(), 640 + 2 * self._bar_height())

    def relayout(self) -> None:
        bar, ev = self._bar_height(), self._eval_space()
        side = max(8, (min(self.width() - ev, self.height() - 2 * bar) // 8) * 8)
        x = (self.width() - side - ev) // 2 + ev
        y = max(0, (self.height() - side - 2 * bar) // 2)
        self._top.setGeometry(x, y, side, bar)
        self._board.setGeometry(x, y + bar, side, side)
        self._bottom.setGeometry(x, y + bar + side, side, bar)
        self._eval.setGeometry(x - ev, y + bar, self._eval.WIDTH, side)

    def resizeEvent(self, _event) -> None:  # noqa: N802
        self.relayout()


class GameScreen(QWidget):
    back_requested = Signal()
    move_played = Signal(object)        # MoveRecord
    position_reset = Signal()           # takeback / new position loaded
    report_requested = Signal()
    history_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.launch: SessionLaunch | None = None
        self.state: GameState | None = None
        self.bot_color: chess.Color | None = None      # None = free play (both sides)
        self.analysis_lookup: Callable[[chess.Board], AnalysisResult | None] | None = None
        self.judgement_lookup: Callable[[int], MoveJudgement | None] | None = None
        self.pacing_lookup: Callable[[int], PacingVerdict | None] | None = None
        self.clock: ChessClock | None = None
        self.timings: dict[int, MoveTiming] = {}
        self._view_ply: int | None = None              # None = live position
        self._coaching_visible = True
        self._pacing_visible = True
        self._coach_key: str | None = None             # position the candidates belong to
        self._complexity: dict[str, Complexity] = {}
        self._report = None                            # latest GameReport (live accuracy)
        self._deepening_key: str | None = None         # position the engine is still searching

        root = QHBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(20)

        # ---- left: board ---------------------------------------------------
        self.top_bar = PlayerBar()
        self.board = BoardWidget()
        self.bottom_bar = PlayerBar()
        self.eval_bar = EvalBar()
        self.board_area = BoardArea(self.top_bar, self.board, self.bottom_bar, self.eval_bar)
        root.addWidget(self.board_area, 1)

        # ---- right: side panel ---------------------------------------------
        panel = QFrame()
        panel.setObjectName("card")
        panel.setFixedWidth(340)
        side = QVBoxLayout(panel)
        side.setContentsMargins(16, 16, 16, 16)
        side.setSpacing(10)

        self.status = QLabel()
        self.status.setObjectName("statusTitle")
        self.status.setWordWrap(True)
        self.engine_status = QLabel()
        self.engine_status.setWordWrap(True)
        self.review_banner = QLabel()
        self.review_banner.setObjectName("statusWarn")
        self.review_banner.setWordWrap(True)
        self.analysis_label = QLabel()
        self.analysis_label.setObjectName("analysis")
        self.analysis_label.setWordWrap(True)
        self.mode_hint = QLabel()
        self.mode_hint.setObjectName("hint")
        self.mode_hint.setWordWrap(True)
        self.coach = CoachPanel()
        self.pacing = PacingPanel()
        self.dashboard = DashboardPanel()
        self.tabs = QTabWidget()
        self.tabs.setObjectName("sideTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.coach, "Coach")
        stats_scroll = QScrollArea()
        stats_scroll.setWidgetResizable(True)
        stats_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        stats_scroll.setFrameShape(QFrame.NoFrame)
        stats_scroll.setWidget(self.dashboard)
        self.tabs.addTab(stats_scroll, "Stats")
        for w in (self.status, self.engine_status, self.review_banner,
                  self.analysis_label, self.pacing, self.mode_hint, self.tabs):
            side.addWidget(w)

        self.move_list = MoveListWidget()
        self.move_list.setMinimumHeight(90)
        side.addWidget(self.move_list, 1)

        nav = QHBoxLayout()
        nav.setSpacing(6)
        self.first_btn = self._nav_button("«", "Start (Home)", lambda: self.go_to(0))
        self.prev_btn = self._nav_button("‹", "Previous (←)", self.step_back)
        self.next_btn = self._nav_button("›", "Next (→)", self.step_forward)
        self.last_btn = self._nav_button("»", "Live position (End)", self.go_live)
        for b in (self.first_btn, self.prev_btn, self.next_btn, self.last_btn):
            nav.addWidget(b)
        side.addLayout(nav)

        actions = QGridLayout()
        actions.setSpacing(6)
        self.flip_btn = QPushButton("Flip")
        self.takeback_btn = QPushButton("Undo")
        self.load_btn = QPushButton("Load…")
        self.resign_btn = QPushButton("Resign")
        self.copy_fen_btn = QPushButton("FEN")
        self.copy_pgn_btn = QPushButton("PGN")
        self.save_pgn_btn = QPushButton("Save…")
        self.back_btn = QPushButton("Setup")
        tips = ["Flip board (F)", "Take back your last move and the bot's reply (Ctrl+Z)",
                "Load a FEN or PGN position", "Resign this game", "Copy FEN to clipboard",
                "Copy PGN to clipboard", "Save the game as a PGN file", "Back to session setup"]
        buttons = [self.flip_btn, self.takeback_btn, self.load_btn, self.resign_btn,
                   self.copy_fen_btn, self.copy_pgn_btn, self.save_pgn_btn, self.back_btn]
        for i, (b, tip) in enumerate(zip(buttons, tips)):
            b.setObjectName("compact")
            b.setToolTip(tip)
            actions.addWidget(b, i // 4, i % 4)
        side.addLayout(actions)
        root.addWidget(panel)

        # ---- wiring --------------------------------------------------------
        self.board.move_requested.connect(self._on_board_move)
        self.move_list.ply_selected.connect(self.go_to)
        self.flip_btn.clicked.connect(self.flip)
        self.takeback_btn.clicked.connect(self.takeback)
        self.load_btn.clicked.connect(self._load_position)
        self.resign_btn.clicked.connect(self._resign)
        self.copy_fen_btn.clicked.connect(self._copy_fen)
        self.copy_pgn_btn.clicked.connect(self._copy_pgn)
        self.save_pgn_btn.clicked.connect(self._save_pgn)
        self.back_btn.clicked.connect(self.back_requested.emit)
        self.coach.candidate_hovered.connect(self._on_candidate_hover)
        self.dashboard.report_requested.connect(self.report_requested.emit)
        self.dashboard.history_requested.connect(self.history_requested.emit)
        self._ticker = QTimer(self)
        self._ticker.setInterval(100)
        self._ticker.timeout.connect(self._on_tick)

        for key, slot in [("Left", self.step_back), ("Right", self.step_forward),
                          ("Home", lambda: self.go_to(0)), ("End", self.go_live),
                          ("F", self.flip)]:
            QShortcut(QKeySequence(key), self, activated=slot)
        QShortcut(QKeySequence.Undo, self, activated=self.takeback)

    def _nav_button(self, text: str, tip: str, slot) -> QPushButton:
        b = QPushButton(text)
        b.setObjectName("nav")
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    # ============================================================ session
    def begin(self, launch: SessionLaunch) -> None:
        self.launch = launch
        self.bot_color = None
        self.analysis_lookup = None
        self.judgement_lookup = None
        self.pacing_lookup = None
        self._coach_key = None
        self._complexity = {}
        self._report = None
        self._deepening_key = None
        self.dashboard.set_report(None)
        self.tabs.setTabText(1, "Stats")
        flipped = launch.player_color == chess.BLACK
        self.board.set_flipped(flipped)
        self.eval_bar.set_flipped(flipped)
        self.set_coaching_visible(launch.config.coaching_enabled)
        self._pacing_visible = launch.config.pacing_cues_enabled
        self.pacing.setVisible(self._pacing_visible)
        self.set_engine_status("hint", "")
        self.show_analysis(None)
        self._start_game(GameState(launch.start_board), notify=False)
        self._ticker.start()

    def _start_game(self, state: GameState, notify: bool = True) -> None:
        self.state = state
        self._view_ply = None
        tc = self.launch.config.time_control if self.launch else None
        self.timings = {}
        self.clock = ChessClock(tc, state.turn) if tc is not None else None
        if self.clock is not None and not state.is_over:
            self.clock.start()
        self.refresh()
        if notify:
            self.position_reset.emit()

    def set_bot(self, color: chess.Color | None) -> None:
        self.bot_color = color
        self.refresh()

    def interactive_colors(self) -> set[chess.Color]:
        if self.launch is not None and self.bot_color is not None:
            return {self.launch.player_color}
        return {chess.WHITE, chess.BLACK}

    @property
    def is_live(self) -> bool:
        return self._view_ply is None

    # ============================================================== moves
    def _on_board_move(self, move: chess.Move) -> None:
        self.apply_move(move, animate=True)

    def apply_move(self, move: chess.Move, animate: bool = True,
                   force: bool = False) -> MoveRecord | None:
        """User moves need the live view; `force` (engine moves) applies while reviewing."""
        if self.state is None or (not force and not self.is_live):
            return None
        clock = self.clock
        before = clock.remaining_at_turn_start() if clock and clock.timed else None
        try:
            record = self.state.push(move)
        except (IllegalMoveError, GameOverError):
            self.refresh()
            return None
        if clock is not None:
            think = clock.press()
            after = clock.remaining_ms(record.color) if clock.timed else None
            self.timings[record.ply] = MoveTiming(think, before, after)
            if self.state.is_over:
                clock.stop()
        self.refresh(animate=animate and self.is_live)
        self.move_played.emit(record)
        return record

    def takeback(self) -> None:
        """Vs the bot, undo back to your previous turn (your move + its reply)."""
        state = self.state
        if state is None or state.session_plies == 0:
            return
        plies = 1
        if self.bot_color is not None and self.launch is not None:
            plies = 2 if state.turn == self.launch.player_color else 1
        undone = state.undo(plies)
        if undone:
            if self.clock is not None:
                self.clock.undo(undone)
            for ply in [p for p in self.timings if p > state.ply_count]:
                del self.timings[ply]
            self._view_ply = None
            self.refresh()
            self.position_reset.emit()

    def flip(self) -> None:
        self.board.set_flipped(not self.board.is_flipped())
        self.eval_bar.set_flipped(self.board.is_flipped())
        if self.state:
            self._refresh_player_bars(self._displayed_board())

    # ========================================================= navigation
    def go_to(self, ply: int) -> None:
        if self.state is None:
            return
        ply = max(0, min(ply, self.state.ply_count))
        previous = self._displayed_ply()
        self._view_ply = None if ply == self.state.ply_count else ply
        self.refresh(animate=ply == previous + 1)

    def step_back(self) -> None:
        if self.state:
            self.go_to(self._displayed_ply() - 1)

    def step_forward(self) -> None:
        if self.state and self._view_ply is not None:
            self.go_to(self._view_ply + 1)

    def go_live(self) -> None:
        if self.state:
            self.go_to(self.state.ply_count)

    # ============================================================ display
    def _displayed_ply(self) -> int:
        assert self.state is not None
        return self.state.ply_count if self._view_ply is None else self._view_ply

    def _displayed_board(self) -> chess.Board:
        assert self.state is not None
        return self.state.board if self._view_ply is None else self.state.board_at(self._view_ply)

    def displayed_board(self) -> chess.Board | None:
        return self._displayed_board() if self.state else None

    def refresh(self, animate: bool = False) -> None:
        state = self.state
        if state is None:
            return
        ply = self._displayed_ply()
        board = self._displayed_board()
        last = state.records[ply - 1].move if ply > 0 else None
        self.board.set_board(board, last, animate)
        live_and_playing = self.is_live and not state.is_over
        self.board.set_interactive(self.interactive_colors() if live_and_playing else set())
        if state.is_over and self.clock is not None:
            self.clock.stop()
        self._update_clocks()

        self.move_list.set_moves(state.records, state.root, state.prefix_plies)
        self.move_list.set_current(ply)

        self.status.setText(state.status_text())
        self.review_banner.setVisible(not self.is_live)
        if not self.is_live:
            self.review_banner.setText(
                f"Reviewing position after ply {ply} of {state.ply_count} — "
                "press End (») to return to the game."
            )
        free_play = self.bot_color is None
        self.mode_hint.setVisible(free_play)
        self.mode_hint.setText("Free play: you move both sides (no engine connected). "
                               "Right-click squares or right-drag to annotate.")

        self.first_btn.setEnabled(ply > 0)
        self.prev_btn.setEnabled(ply > 0)
        self.next_btn.setEnabled(not self.is_live)
        self.last_btn.setEnabled(not self.is_live)
        self.takeback_btn.setEnabled(state.session_plies > 0)
        self.resign_btn.setEnabled(not state.is_over)
        self._refresh_player_bars(board)
        self.show_analysis(self.analysis_lookup(board) if self.analysis_lookup else None)
        self.refresh_coach()

    def _refresh_player_bars(self, board: chess.Board) -> None:
        if self.launch is None:
            return
        cfg = self.launch.config
        balance = material_balance(board)
        info = {
            self.launch.player_color: ("You", f"target {cfg.target_elo}"),
            self.launch.bot_color: ("Stockfish bot", f"{cfg.bot_elo} Elo"),
        }
        bottom = chess.BLACK if self.board.is_flipped() else chess.WHITE
        for bar, color in ((self.bottom_bar, bottom), (self.top_bar, not bottom)):
            name, detail = info[color]
            glyph = "♔" if color == chess.WHITE else "♚"
            ahead = balance if color == chess.WHITE else -balance
            bar.set_player(glyph, name, detail, ahead)
            self._refresh_accuracy(bar, color)

    def _refresh_accuracy(self, bar: PlayerBar, color: chess.Color) -> None:
        """Game-review accuracy so far, next to each player's name."""
        report, launch = self._report, self.launch
        if launch is None or self.analysis_lookup is None:
            bar.set_accuracy(None)
            return
        explain = ("Stockfish grades every move with the Lichess accuracy formula and keeps "
                   "re-grading as it searches deeper.\nAfter the game, a full review re-checks "
                   "every move at a higher depth.")
        if color == launch.player_color:
            acc = report.accuracy if report is not None else None
            target = launch.config.target_accuracy
            if acc is None:
                bar.set_accuracy("Accuracy —", "#22262e", "#8f98a8",
                                 "Your accuracy appears after your first graded move.\n" + explain)
                return
            graded = report.graded
            bar.set_accuracy(f"Accuracy {acc:.1f}%", delta_color(acc - target), "#101410",
                             f"Your game-review accuracy: {acc:.1f}% over {graded} graded "
                             f"move{'s' if graded != 1 else ''} (target {target}%).\n" + explain)
        else:
            acc = report.opponent_accuracy if report is not None else None
            if acc is None:
                bar.set_accuracy(None)
                return
            bar.set_accuracy(f"{acc:.1f}%", "#22262e", "#c9ced8",
                             f"The bot's game-review accuracy: {acc:.1f}%.\n" + explain)

    # ---- engine-facing API ---------------------------------------------------
    def set_engine_status(self, level: str, text: str) -> None:
        set_status(self.engine_status, level, text)
        self.engine_status.setVisible(bool(text))

    def set_coaching_visible(self, visible: bool) -> None:
        self._coaching_visible = visible
        self.eval_bar.setVisible(visible)
        self.analysis_label.setVisible(visible)
        self.coach.setVisible(visible)
        self.tabs.setTabVisible(0, visible)
        self.tabs.setCurrentIndex(0 if visible else 1)
        self.board_area.relayout()

    def set_report(self, report) -> None:
        """Live dashboard + accuracy badges (a GameReport from the SessionController)."""
        self._report = report
        self.dashboard.set_report(report)
        acc = report.accuracy if report is not None else None
        self.tabs.setTabText(1, "Stats" if acc is None else f"Stats · {acc:.0f}%")
        if self.state is not None:
            self._refresh_player_bars(self._displayed_board())

    def set_deepening(self, key: str | None) -> None:
        """The engine is still searching this position (deeper results will follow)."""
        if key == self._deepening_key:
            return
        self._deepening_key = key
        if self.state is not None and self.analysis_lookup is not None:
            self._set_analysis_label(self.analysis_lookup(self._displayed_board()))

    def show_analysis(self, result: AnalysisResult | None) -> None:
        """Display analysis for the position currently on the board (ignored otherwise)."""
        if result is not None and self.state is not None:
            if result.key != position_key(self._displayed_board()):
                return
        self.eval_bar.set_result(result)
        self._set_analysis_label(result)
        self._update_candidates(result)
        self._update_complexity(result)

    def _set_analysis_label(self, result: AnalysisResult | None) -> None:
        if result is None or result.best is None:
            self.analysis_label.setText("Engine: analysing…" if self.analysis_lookup else "")
            return
        text = f"<b>{result.eval_text()}</b> · depth {result.depth}"
        if not result.final:
            text += " …"
        elif result.key == self._deepening_key:
            text += " · <span style='color:#6cbf84'>searching deeper…</span>"
        self.analysis_label.setText(text)
        self.analysis_label.setToolTip(
            "Stockfish keeps analysing the position on the board and refines the "
            "candidates and grades as it goes deeper.")

    # ---- complexity, clocks & pacing -----------------------------------------
    def _displayed_complexity(self) -> Complexity | None:
        if self.state is None:
            return None
        return self._complexity.get(position_key(self._displayed_board()))

    def _update_complexity(self, result: AnalysisResult | None) -> None:
        if not self._pacing_visible or self.state is None or self.launch is None:
            return
        board = self._displayed_board()
        key = position_key(board)
        if result is not None and result.final and result.lines and key not in self._complexity:
            ply = self._displayed_ply()
            prev = self.state.records[ply - 1] if ply > 0 else None
            last_capture = prev.move.to_square if prev is not None and prev.is_capture else None
            self._complexity[key] = assess(board, result, self.launch.config.engine.multipv,
                                           last_capture)
        cx = self._complexity.get(key)
        if board.is_game_over(claim_draw=False) or self.state.is_over and self.is_live:
            self.pacing.set_complexity(None)
            self.pacing.set_cue(None)
            self.pacing.set_waiting("Game over")
            return
        self.pacing.set_complexity(cx)
        self._update_live_pacing()

    def _player_moves_played(self) -> int:
        if self.state is None or self.launch is None:
            return 0
        return sum(1 for r in self.state.records[self.state.prefix_plies:]
                   if r.color == self.launch.player_color)

    def _update_live_pacing(self) -> None:
        state, clock, launch = self.state, self.clock, self.launch
        if not self._pacing_visible or state is None or clock is None or launch is None:
            return
        if state.is_over:
            return
        if not self.is_live:
            cx = self._displayed_complexity()
            self.pacing.set_cue(base_cue(cx) if cx else None)
            self.pacing.set_waiting("" if cx else "Reviewing")
            return
        my_turn = self.bot_color is None or state.turn != self.bot_color
        if not my_turn:
            self.pacing.set_waiting("Bot is thinking…")
            return
        cx = self._displayed_complexity()
        if cx is None:
            self.pacing.set_waiting("Assessing position…" if self.analysis_lookup else "")
            return
        tc = launch.config.time_control
        remaining = clock.remaining_ms(state.turn) if clock.timed else None
        at_start = clock.remaining_at_turn_start() if clock.timed else None
        # Budget from the clock at turn start, so it doesn't shrink while you think.
        budget = move_budget_ms(tc, at_start, self._player_moves_played(), cx.level,
                                launch.config.target_elo)
        elapsed = clock.elapsed_ms()
        self.pacing.set_cue(live_cue(cx, elapsed, budget, tc, remaining))
        self.pacing.set_thinking(elapsed, budget)

    def _update_clocks(self) -> None:
        clock = self.clock
        bottom = chess.BLACK if self.board.is_flipped() else chess.WHITE
        for bar, color in ((self.bottom_bar, bottom), (self.top_bar, not bottom)):
            if clock is None or not clock.timed:
                bar.set_clock(None)
                continue
            remaining = clock.remaining_ms(color)
            low = remaining < max(20_000, clock.tc.base_ms * 0.1)
            bar.set_clock(format_clock(remaining), clock.running and clock.turn == color, low)

    def _on_tick(self) -> None:
        state, clock = self.state, self.clock
        if state is None or clock is None:
            return
        if not state.is_over and clock.timed:
            flagged = clock.check_flag()
            if flagged is not None:
                state.flag(flagged)
                self._view_ply = None
                self.refresh()
                self.position_reset.emit()
                return
        self._update_clocks()
        self._update_live_pacing()

    # ---- coaching -------------------------------------------------------------
    def _update_candidates(self, result: AnalysisResult | None) -> None:
        if not self._coaching_visible or self.state is None or self.launch is None:
            return
        board = self._displayed_board()
        key = position_key(board)
        if self.analysis_lookup is None:
            self._coach_key = None
            self.coach.set_message("Coaching needs Stockfish.")
            return
        if self.is_live and self.state.is_over:
            self._coach_key = None
            self.coach.set_message("Game over — step back through the moves to review them.")
            return
        if self.is_live and self.bot_color is not None and board.turn == self.bot_color:
            self._coach_key = None
            self.coach.set_message("Candidates appear on your turn.")
            return
        if result is None or not result.final:
            if self._coach_key != key:          # don't wipe finished candidates on updates
                depth = f" (depth {result.depth})" if result is not None else ""
                self.coach.set_message(f"Analysing candidates…{depth}")
            return
        target = self.launch.config.target_accuracy
        candidates = build_candidates(board, result, target)
        signature = (key, tuple((c.tier, c.line.move, c.line.cp, c.line.mate, c.explanation,
                                 c.is_target) for c in candidates))
        if signature == getattr(self, "_coach_signature", None) and self._coach_key == key:
            return              # deeper search confirmed the same picks: don't rebuild (no flicker)
        self._coach_signature = signature
        self.coach.set_candidates(candidates, board.turn, target)
        self._coach_key = key

    def refresh_coach(self) -> None:
        """Re-show the verdict on the player's most recent move up to the displayed ply."""
        if self.state is None or self.launch is None:
            return
        verdict, pacing = None, None
        for record in reversed(self.state.records[:self._displayed_ply()]):
            if record.color == self.launch.player_color or self.bot_color is None:
                if self.judgement_lookup is not None:
                    verdict = self.judgement_lookup(record.ply)
                if self.pacing_lookup is not None:
                    pacing = self.pacing_lookup(record.ply)
                break
        self.coach.set_judgement(verdict)
        if self._pacing_visible:
            self.pacing.set_verdict(pacing)

    def _on_candidate_hover(self, candidate: Candidate | None) -> None:
        if candidate is None:
            self.board.set_arrows([])
            return
        move = candidate.line.move
        color = BADGE_COLORS.get(candidate.badge, "#f0a020")
        self.board.set_arrows([Arrow(move.from_square, move.to_square, color, 0.85)])

    # ============================================================ actions
    def confirm_leave(self) -> bool:
        state = self.state
        if state is None or state.is_over or state.session_plies == 0:
            return True
        answer = QMessageBox.question(
            self, "Leave game?", "The current game is still in progress. Leave it?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        return answer == QMessageBox.Yes

    def _load_position(self) -> None:
        dialog = LoadPositionDialog(self)
        if dialog.exec() and dialog.board() is not None:
            if self.state and self.state.session_plies and not self.state.is_over:
                if QMessageBox.question(self, "Load position",
                                        "Discard the current game and load this position?") \
                        != QMessageBox.Yes:
                    return
            self._start_game(GameState(dialog.board()))

    def _resign(self) -> None:
        if self.state is None or self.launch is None or self.state.is_over:
            return
        if QMessageBox.question(self, "Resign", "Resign this game?") == QMessageBox.Yes:
            self.state.resign(self.launch.player_color)
            if self.clock is not None:
                self.clock.stop()
            self._view_ply = None
            self.refresh()
            self.position_reset.emit()

    def pgn_headers(self) -> dict[str, str]:
        if self.launch is None:
            return {}
        cfg = self.launch.config
        you, bot = "You", f"Stockfish bot ({cfg.bot_elo})"
        white, black = (you, bot) if self.launch.player_color == chess.WHITE else (bot, you)
        elo_key = "BlackElo" if self.launch.player_color == chess.WHITE else "WhiteElo"
        return {"White": white, "Black": black, elo_key: str(cfg.bot_elo),
                "TimeControl": cfg.time_control.label()}

    def _copy_fen(self) -> None:
        if self.state:
            QGuiApplication.clipboard().setText(self._displayed_board().fen())

    def _copy_pgn(self) -> None:
        if self.state:
            QGuiApplication.clipboard().setText(self.state.to_pgn(self.pgn_headers()))

    def _save_pgn(self) -> None:
        if self.state is None:
            return
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        default = Path(docs) / f"training_{datetime.now():%Y%m%d_%H%M}.pgn"
        path, _ = QFileDialog.getSaveFileName(self, "Save PGN", str(default), "PGN (*.pgn)")
        if path:
            Path(path).write_text(self.state.to_pgn(self.pgn_headers()) + "\n", encoding="utf-8")
