"""Glues a GameScreen to the two Stockfish workers for one session.

* After every position change it queues a full-strength MultiPV analysis of
  the live position ("wide": moves outside the top lines get scored too).
* When the analyser is idle, it back-fills positions from earlier in the game
  that were skipped (e.g. the bot replied before analysis finished), so every
  move can be graded.
* Then it keeps *deepening* the live position (DEEPEN_MAX_DEPTH / _SECONDS), so
  candidates, eval and grades improve the longer a position stays on the board.
* After the game ends it runs a full review: every position is re-analysed to
  REVIEW_DEPTH and every move re-graded, like putting the game into analysis.
* Each move is graded (`MoveJudgement`) as soon as its pre-move analysis (and,
  if needed, post-move analysis) is cached. Stage 7 aggregates these.
* When it's the bot's turn it asks the BotThread for a move and plays it no
  sooner than MIN_BOT_DELAY after the position appeared.
* Stale results are discarded by matching request ids and positions.
"""
from __future__ import annotations

import dataclasses
import itertools
import logging
import time
from pathlib import Path

import chess
from PySide6.QtCore import QObject, QTimer, Signal

from analytics.classify import MoveJudgement, judge_move
from analytics.complexity import Complexity, Level, assess
from analytics.pacing import PacingVerdict, judge_pacing, move_budget_ms
from analytics.report import GameReport, build_report
from core.history import HistoryStore
from core.session import SessionLaunch
from engine.strength import think_time
from engine.threads import AnalysisJob, AnalysisThread, BotJob, BotThread, EngineCommand
from engine.types import AnalysisResult, position_key
from ui.game_screen import GameScreen

log = logging.getLogger(__name__)


class SessionController(QObject):
    analysis_ready = Signal(object)        # final AnalysisResult
    judgement_ready = Signal(object)       # MoveJudgement
    pacing_ready = Signal(object)          # PacingVerdict
    report_changed = Signal(object)        # GameReport (live)
    game_finished = Signal(object)         # GameReport, once per finished game

    MIN_BOT_DELAY = 0.45                   # seconds
    DEEPEN = True                          # keep searching the live position
    DEEPEN_MAX_DEPTH = 34
    DEEPEN_MAX_SECONDS = 90.0
    REVIEW = True                          # deep re-analysis of every move after the game
    REVIEW_DEPTH = 20
    REVIEW_SECONDS = 2.5                   # per position
    MIN_MOVES_TO_SAVE_UNFINISHED = 5       # abandoned games shorter than this aren't kept
    HUMANIZE_WEAK_BOT = True               # weak-mode bot "thinks" longer in complex spots
    WEAK_FACTOR = {Level.LOW: 0.6, Level.MEDIUM: 1.0, Level.HIGH: 1.7}

    def __init__(self, launch: SessionLaunch, screen: GameScreen,
                 command: EngineCommand | None = None, bot_seed: int | None = None,
                 history: HistoryStore | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.launch = launch
        self.screen = screen
        self.history = history
        self._game_state = screen.state     # identity of the current game (Load… replaces it)
        self._game_no = 1
        self._finished_id: str | None = None
        self._last_saved: dict | None = None
        self.cache: dict[str, AnalysisResult] = {}
        self.judgements: dict[int, MoveJudgement] = {}
        self.pacing: dict[int, PacingVerdict] = {}
        self._ids = itertools.count(1)
        self._bot_request: tuple[int, int] | None = None   # (request id, ply count)
        self._bot_asked_at = 0.0
        self._pending_bot_move: tuple[int, chess.Move] | None = None
        self._inflight: int | None = None                  # analysis request id
        self._inflight_kind = ""                           # live | backfill | deepen | review
        self._inflight_key = ""
        self._deepened: set[str] = set()                   # positions whose deepening finished
        self._reviewed: set[str] = set()                   # positions done in the game review
        self._judged_with: dict[int, tuple] = {}           # ply -> analyses used for its grade
        self._bot_ready = False
        self._closed = False
        self._retired: list = []

        cfg = launch.config
        command = command if command is not None else cfg.engine.stockfish_path
        available = isinstance(command, list) or (bool(command) and Path(command).is_file())

        screen.analysis_lookup = self.lookup
        screen.judgement_lookup = self.judgements.get
        screen.pacing_lookup = self.pacing.get
        screen.move_played.connect(self._on_position_changed)
        screen.position_reset.connect(self._on_position_reset)

        self.bot: BotThread | None = None
        self.analyzer: AnalysisThread | None = None
        if not available:
            screen.set_bot(None)
            screen.set_engine_status("warn", "Stockfish not found — free play, no bot or coach.")
            return

        self.bot = BotThread(command, cfg.bot_elo, cfg.time_control, seed=bot_seed)
        self.bot.ready.connect(self._on_bot_ready)
        self.bot.failed.connect(self._on_bot_failed)
        self.bot.move_ready.connect(self._on_bot_move)

        self.analyzer = AnalysisThread(command, cfg.engine.threads, cfg.engine.hash_mb)
        self.analyzer.updated.connect(self._on_analysis)
        self.analyzer.finished_analysis.connect(self._on_analysis)
        self.analyzer.job_done.connect(self._on_job_done)
        self.analyzer.failed.connect(self._on_analyzer_failed)

        screen.set_bot(launch.bot_color)
        screen.set_engine_status("hint", "Starting Stockfish…")
        self.bot.start()
        self.analyzer.start()
        self._on_position_changed()

    # ---------------------------------------------------------------- queries
    def lookup(self, board: chess.Board) -> AnalysisResult | None:
        return self.cache.get(position_key(board))

    @property
    def bot_thinking(self) -> bool:
        return self._bot_request is not None

    # --------------------------------------------------------------- lifecycle
    def shutdown(self) -> None:
        if self._closed:
            return
        try:
            self._save_history(final=True)
        except Exception:  # never block closing on history I/O
            log.exception("Could not save session history")
        self._closed = True
        for signal, slot in ((self.screen.move_played, self._on_position_changed),
                             (self.screen.position_reset, self._on_position_reset)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.screen.analysis_lookup = None
        self.screen.judgement_lookup = None
        self.screen.pacing_lookup = None
        for worker in (self.bot, self.analyzer, *self._retired):
            if worker is not None:
                worker.shutdown()

    # ------------------------------------------------------------ positions
    def _on_position_reset(self) -> None:
        # Takeback / new position: grades for undone plies are no longer valid.
        state = self.screen.state
        self._sync_game()
        if state is not None:
            for table in (self.judgements, self.pacing, self._judged_with):
                for ply in [p for p in table if p > state.ply_count]:
                    del table[ply]
        self._on_position_changed()

    def _sync_game(self) -> None:
        """A loaded position replaces the GameState: start a fresh game record."""
        if self.screen.state is self._game_state:
            return
        try:
            self._save_history(final=True)     # keep the abandoned game if it was substantial
        except Exception:
            log.exception("Could not save session history")
        self._game_state = self.screen.state
        self._game_no += 1
        self._finished_id = None
        self._last_saved = None
        self.judgements.clear()
        self.pacing.clear()
        self._judged_with.clear()
        self._reviewed.clear()

    # ---------------------------------------------------------------- report
    @property
    def game_id(self) -> str:
        return f"{self.launch.started_at:%Y%m%dT%H%M%S}-{self._game_no}"

    def report(self) -> GameReport | None:
        state = self.screen.state
        if state is None:
            return None
        cfg = self.launch.config
        report = build_report(state.records, state.prefix_plies, self.launch.player_color,
                              self.judgements, self.pacing, self.screen.timings,
                              cfg.target_accuracy, cfg.target_elo, cfg.bot_elo, state.outcome())
        return dataclasses.replace(report, review_progress=self.review_progress())

    def history_entry(self, report: GameReport | None = None) -> dict | None:
        state = self.screen.state
        report = report or self.report()
        if state is None or report is None:
            return None
        cfg = self.launch.config
        entry = {
            "id": self.game_id,
            "date": self.launch.started_at.isoformat(timespec="seconds"),
            "time_control": cfg.time_control.label(),
            "start_fen": state.root.fen(),
            "pgn": state.to_pgn(self.screen.pgn_headers()),
            **report.to_dict(),
        }
        if report.result is None:
            entry["outcome"] = "Unfinished"
        return entry

    def _save_history(self, final: bool = False) -> None:
        """Finished games are saved (and re-saved as late grades arrive); unfinished
        ones only when the session ends and enough moves were played."""
        if self.history is None or self._closed:
            return
        report = self.report()
        if report is None or report.moves == 0:
            return
        if report.result is None and (not final or report.moves < self.MIN_MOVES_TO_SAVE_UNFINISHED):
            return
        entry = self.history_entry(report)
        if entry is not None and entry != self._last_saved:
            self.history.save(entry)
            self._last_saved = entry

    def _publish_report(self) -> None:
        report = self.report()
        if report is None:
            return
        self.screen.set_report(report)
        self.report_changed.emit(report)
        if report.result is not None:
            if self._finished_id != self.game_id:
                self._finished_id = self.game_id
                self.game_finished.emit(report)
            try:
                self._save_history()
            except OSError:
                log.exception("Could not save session history")
        else:
            self._finished_id = None          # takeback past the end re-opens the game

    def _on_position_changed(self, *_args) -> None:
        if self._closed or self.screen.state is None:
            return
        self._sync_game()
        self._publish_report()
        state = self.screen.state
        board = state.board
        self._bot_request = None                  # anything in flight is now stale
        self._pending_bot_move = None

        if self.analyzer is not None:
            cached = self.lookup(board)
            if cached is not None:
                self.screen.show_analysis(cached)
                self._judge_pending()
            self._schedule()

        if self.bot is None or state.is_over or board.turn != self.launch.bot_color:
            if self.bot is not None:
                self.bot.cancel()
            self._update_status()
            return
        request_id = next(self._ids)
        self._bot_request = (request_id, state.ply_count)
        self._bot_asked_at = time.monotonic()
        clock = self.screen.clock
        clocks = None
        if clock is not None and clock.timed:
            clocks = (clock.remaining_ms(chess.WHITE), clock.remaining_ms(chess.BLACK),
                      clock.tc.increment_ms)
        self.bot.submit(BotJob(request_id, board, clocks))
        self._update_status()

    def complexity_of(self, board: chess.Board, last_capture_square: int | None = None
                      ) -> Complexity | None:
        result = self.lookup(board)
        if result is None or not result.lines:
            return None
        return assess(board, result, self.launch.config.engine.multipv, last_capture_square)

    def _target_bot_delay(self, board: chess.Board) -> float:
        """Native bots spend real engine time (clock-managed); weak-mode bots answer
        almost instantly, so give them a human-like pause scaled by complexity."""
        strength = self.bot.strength if self.bot is not None else None
        if not self.HUMANIZE_WEAK_BOT or strength is None or strength.native:
            return self.MIN_BOT_DELAY
        cx = self.complexity_of(board)
        factor = self.WEAK_FACTOR[cx.level] if cx is not None else 1.0
        delay = think_time(self.launch.config.time_control) * factor
        clock = self.screen.clock
        if clock is not None and clock.timed:   # never burn more than 1/20 of its clock
            delay = min(delay, clock.remaining_ms(self.launch.bot_color) / 20_000)
        return max(self.MIN_BOT_DELAY, min(4.0, delay))

    # ------------------------------------------------------------ scheduling
    def _session_positions(self) -> list[chess.Board]:
        state = self.screen.state
        if state is None:
            return []
        return [state.board_at(p) for p in range(state.prefix_plies, state.ply_count)]

    def _next_job(self) -> tuple[str, chess.Board] | None:
        """Priority: live position > skipped positions > post-game review > deepening."""
        state = self.screen.state
        if state is None:
            return None
        live = state.board
        if not state.is_over and self.lookup(live) is None:
            return "live", live
        missing = self._missing_positions()
        if missing:
            return "backfill", missing[0]
        if state.is_over:
            if self.REVIEW:
                for board in self._session_positions():
                    key = position_key(board)
                    cached = self.cache.get(key)
                    if key not in self._reviewed and (cached is None
                                                      or cached.depth < self.REVIEW_DEPTH):
                        return "review", board
            return None
        if self.DEEPEN and position_key(live) not in self._deepened:
            return "deepen", live
        return None

    def _schedule(self) -> None:
        if self.analyzer is None or self._closed or self.screen.state is None:
            return
        job = self._next_job()
        if job is None:
            if self._inflight_kind != "deepen":
                self.screen.set_deepening(None)
            return
        kind, board = job
        key = position_key(board)
        if self._inflight is not None:
            if (kind, key) == (self._inflight_kind, self._inflight_key):
                return                                   # already working on exactly this
            if self._inflight_kind in ("live", "backfill") and kind != "live":
                return                                   # short jobs finish first
        self._submit(kind, board)

    def _submit(self, kind: str, board: chess.Board) -> None:
        assert self.analyzer is not None
        cfg = self.launch.config.engine
        key = position_key(board)
        self._inflight = next(self._ids)
        self._inflight_kind, self._inflight_key = kind, key
        if kind == "deepen":
            base = self.cache.get(key)
            job = AnalysisJob(self._inflight, board, cfg.multipv, depth=self.DEEPEN_MAX_DEPTH,
                              seconds=self.DEEPEN_MAX_SECONDS, deepen=True,
                              base_lines=base.lines if base else ())
        elif kind == "review":
            job = AnalysisJob(self._inflight, board, cfg.multipv,
                              depth=max(self.REVIEW_DEPTH, cfg.analysis_depth),
                              seconds=self.REVIEW_SECONDS, wide=True)
        else:
            job = AnalysisJob(self._inflight, board, cfg.multipv, depth=cfg.analysis_depth,
                              seconds=cfg.analysis_time_ms / 1000, wide=True)
        self.analyzer.submit(job)
        self.screen.set_deepening(key if kind == "deepen" else None)

    def _on_job_done(self, request_id: int) -> None:
        if self._closed or request_id != self._inflight:
            return
        if self._inflight_kind == "deepen":
            self._deepened.add(self._inflight_key)
        elif self._inflight_kind == "review":
            self._reviewed.add(self._inflight_key)
        self._inflight, self._inflight_kind, self._inflight_key = None, "", ""
        self._schedule()
        self._publish_report()                           # review progress moved on

    def review_progress(self) -> tuple[int, int] | None:
        """(positions reviewed, total) once the game is over, else None."""
        state = self.screen.state
        if not self.REVIEW or self.analyzer is None or state is None or not state.is_over:
            return None
        positions = self._session_positions()
        done = 0
        for board in positions:
            key = position_key(board)
            cached = self.cache.get(key)
            if key in self._reviewed or (cached is not None and cached.depth >= self.REVIEW_DEPTH):
                done += 1
        return done, len(positions)

    def _missing_positions(self) -> list[chess.Board]:
        """Earlier session positions (most recent first) still lacking analysis."""
        state = self.screen.state
        if state is None:
            return []
        missing, seen = [], set()
        for ply in range(state.ply_count - 1, state.prefix_plies - 1, -1):
            board = state.board_at(ply)
            key = position_key(board)
            if key in self.cache or key in seen or board.is_game_over(claim_draw=False):
                continue
            seen.add(key)
            missing.append(board)
        return missing

    def _update_status(self) -> None:
        if not self._bot_ready:
            return
        state = self.screen.state
        if state is not None and state.is_over:
            self.screen.set_engine_status("hint", "Game over.")
        elif self.bot_thinking:
            self.screen.set_engine_status("hint", "Bot is thinking…")
        else:
            self.screen.set_engine_status("ok", "Your move.")

    # ------------------------------------------------------------------ bot
    def _on_bot_ready(self, description: str) -> None:
        self._bot_ready = True
        log.info("Bot ready: %s", description)
        self.screen.setToolTip(f"Bot: {description}")
        self._update_status()

    def _on_bot_move(self, request_id: int, move: chess.Move) -> None:
        if self._bot_request is None or self._bot_request[0] != request_id:
            return
        self._pending_bot_move = (request_id, move)
        self._poll_bot_delay()

    def _poll_bot_delay(self) -> None:
        """Hold the bot's move until its human-like delay has elapsed. The target is
        re-evaluated on each poll so the complexity factor applies as soon as the
        position's analysis arrives (it usually lands after the bot has decided)."""
        if self._closed or self._pending_bot_move is None or self.screen.state is None:
            return
        request_id, move = self._pending_bot_move
        if self._bot_request is None or self._bot_request[0] != request_id:
            self._pending_bot_move = None
            return
        target = self._target_bot_delay(self.screen.state.board)
        remaining = target - (time.monotonic() - self._bot_asked_at)
        if remaining <= 0:
            self._pending_bot_move = None
            self._play_bot_move(request_id, move)
        else:
            QTimer.singleShot(max(10, min(100, int(remaining * 1000))), self._poll_bot_delay)

    def _play_bot_move(self, request_id: int, move: chess.Move) -> None:
        state = self.screen.state
        if (self._closed or state is None or self._bot_request is None
                or self._bot_request[0] != request_id
                or self._bot_request[1] != state.ply_count):
            return
        self._bot_request = None
        if self.screen.apply_move(move, animate=True, force=True) is None:
            log.warning("Bot move %s was rejected", move)

    def _on_bot_failed(self, message: str) -> None:
        log.error("Bot engine failure: %s", message)
        self._bot_request = None
        self._retired.append(self.bot)   # keep the QThread alive until it finishes
        self.bot = None
        self.screen.set_bot(None)
        self.screen.set_engine_status("error", f"Bot unavailable — free play. ({message})")

    # ------------------------------------------------------------- analysis
    def _on_analysis(self, result: AnalysisResult) -> None:
        if self._closed:
            return
        cached = self.cache.get(result.key)
        if result.final:
            if cached is not None and result.depth < cached.depth:
                return                      # never replace a deeper analysis
            self.cache[result.key] = result
            self.analysis_ready.emit(result)
            self._judge_pending()
        elif cached is not None and result.depth <= cached.depth:
            return                          # partial re-analysis update: keep the deeper one
        self.screen.show_analysis(result)   # screen ignores it unless it's on the board

    def _judge_pending(self) -> None:
        state = self.screen.state
        if state is None:
            return
        changed = False
        for record in state.records[state.prefix_plies:]:
            before = self.cache.get(position_key(record.fen_before))
            if before is None:
                continue
            after = self.cache.get(position_key(record.fen_after))
            used = (before.request_id, before.depth,
                    after.request_id if after else None, after.depth if after else None)
            if self._judged_with.get(record.ply) == used:
                continue                    # already graded with exactly this analysis
            self._judged_with[record.ply] = used
            verdict = judge_move(record.ply, chess.Board(record.fen_before), record.move,
                                 before, after)
            if verdict is not None and verdict != self.judgements.get(record.ply):
                if record.ply in self.judgements:      # re-grade from a deeper search
                    self.pacing.pop(record.ply, None)  # "did it cost you" may change too
                self.judgements[record.ply] = verdict
                self.judgement_ready.emit(verdict)
                changed = True
        changed |= self._judge_pacing()
        if changed:
            self.screen.refresh_coach()
            self._publish_report()

    def _judge_pacing(self) -> bool:
        """Pacing verdicts for the player's moves (needs timing + pre-move analysis)."""
        state, timings = self.screen.state, self.screen.timings
        if state is None:
            return False
        tc = self.launch.config.time_control
        changed = False
        moves_played = 0
        records = state.records
        for i, record in enumerate(records):
            if i < state.prefix_plies or record.color != self.launch.player_color:
                continue
            moves_played += 1
            if record.ply in self.pacing or record.ply not in timings:
                continue
            board_before = chess.Board(record.fen_before)
            prev = records[i - 1] if i > 0 else None
            last_capture = prev.move.to_square if prev is not None and prev.is_capture else None
            cx = self.complexity_of(board_before, last_capture)
            if cx is None:
                continue
            timing = timings[record.ply]
            budget = move_budget_ms(tc, timing.remaining_before_ms, moves_played - 1, cx.level,
                                    self.launch.config.target_elo)
            judgement = self.judgements.get(record.ply)
            verdict = judge_pacing(record.ply, timing.think_ms, budget, cx,
                                   judgement.win_loss if judgement else None, tc,
                                   timing.remaining_after_ms)
            self.pacing[record.ply] = verdict
            self.pacing_ready.emit(verdict)
            changed = True
        return changed

    def _on_analyzer_failed(self, message: str) -> None:
        log.error("Analysis engine failure: %s", message)
        self._retired.append(self.analyzer)
        self.analyzer = None
        self._inflight, self._inflight_kind, self._inflight_key = None, "", ""
        self.screen.set_deepening(None)
        self.screen.set_engine_status("error", f"Coach analysis unavailable. ({message})")
