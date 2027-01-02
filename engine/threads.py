"""Background Stockfish workers.

Each worker is a QThread that owns one engine process and processes a
"latest job wins" queue: submitting a new job cancels whatever is running.
Results are emitted as Qt signals, which Qt delivers on the UI thread.

Two processes are used so the coach can analyse at full strength while the
sparring bot thinks at limited strength:
    BotThread       UCI_LimitStrength / weak-mode sampling -> move_ready
    AnalysisThread  full-strength MultiPV, streamed updates -> updated / finished_analysis
"""
from __future__ import annotations

import atexit
import logging
import random
import threading
import time
from dataclasses import dataclass, replace

import chess
import chess.engine
from PySide6.QtCore import QThread, Signal

from core.settings import TimeControl
from engine.probe import popen_kwargs
from engine.strength import BotStrength, bot_strength
from engine.types import AnalysisResult, Line, lines_from_infos

log = logging.getLogger(__name__)

EngineCommand = str | list[str]

# Threads that outlived shutdown(), e.g. an engine slow to start. Qt aborts the whole app if a
# running QThread is deleted, so keep them and let them end before quitting.
_unfinished: list[QThread] = []
atexit.register(lambda: [thread.wait(20_000) for thread in _unfinished])


@dataclass(frozen=True)
class BotJob:
    request_id: int
    board: chess.Board
    clock: tuple[int, int, int] | None = None    # (white_ms, black_ms, increment_ms)


@dataclass(frozen=True)
class AnalysisJob:
    request_id: int
    board: chess.Board
    multipv: int
    depth: int
    seconds: float
    wide: bool = False        # also score up to `wide_limit` moves outside the top lines
    wide_limit: int = 64      # effectively "all": weak moves are what the lower tiers need
    deepen: bool = False      # keep searching; emit a final result after every deeper iteration
    base_lines: tuple = ()    # deepen: earlier lines whose extra (wide) moves are kept


class EngineThread(QThread):
    ready = Signal(str)        # engine name + configuration summary
    failed = Signal(str)

    START_TIMEOUT = 15.0

    def __init__(self, command: EngineCommand, parent=None) -> None:
        super().__init__(parent)
        self._command = command
        self._cv = threading.Condition()
        self._job = None
        self._stopping = False
        self._cancel = threading.Event()
        self.engine: chess.engine.SimpleEngine | None = None

    # ---- called from the UI thread --------------------------------------
    def submit(self, job) -> None:
        with self._cv:
            self._job = job
            self._cancel.set()          # abort the job currently running (if any)
            self._cv.notify()

    def cancel(self) -> None:
        with self._cv:
            self._job = None
            self._cancel.set()

    def shutdown(self, timeout_ms: int = 5000) -> None:
        with self._cv:
            self._stopping = True
            self._job = None
            self._cancel.set()
            self._cv.notify()
        if self.isRunning() and not self.wait(timeout_ms):
            log.warning("%s did not stop in time", type(self).__name__)
            _unfinished.append(self)

    # ---- worker thread ---------------------------------------------------
    def configure(self, engine: chess.engine.SimpleEngine) -> str:
        """Set options; return a short description for the UI."""
        return ""

    def handle(self, job) -> None:
        raise NotImplementedError

    def _set_options(self, engine: chess.engine.SimpleEngine, options: dict) -> None:
        supported = {k: v for k, v in options.items() if k in engine.options}
        if supported:
            engine.configure(supported)

    def run(self) -> None:
        try:
            self.engine = chess.engine.SimpleEngine.popen_uci(
                self._command, timeout=self.START_TIMEOUT, **popen_kwargs())
        except Exception as exc:  # noqa: BLE001
            log.exception("Engine start failed")
            self.failed.emit(f"Could not start engine: {exc}")
            return
        try:
            detail = self.configure(self.engine)
            name = self.engine.id.get("name", "engine")
            self.ready.emit(f"{name} · {detail}" if detail else name)
            while True:
                with self._cv:
                    while self._job is None and not self._stopping:
                        self._cv.wait()
                    if self._stopping:
                        break
                    job, self._job = self._job, None
                    self._cancel.clear()
                try:
                    self.handle(job)
                except chess.engine.EngineTerminatedError as exc:
                    self.failed.emit(f"Engine stopped unexpectedly: {exc}")
                    break
                except Exception as exc:  # noqa: BLE001
                    log.exception("Engine job failed")
                    self.failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            try:
                self.engine.quit()
            except Exception:  # noqa: BLE001 - process may already be gone
                pass


class BotThread(EngineThread):
    move_ready = Signal(int, object)     # request_id, chess.Move

    def __init__(self, command: EngineCommand, elo: int, time_control: TimeControl,
                 seed: int | None = None, parent=None) -> None:
        super().__init__(command, parent)
        self._elo = elo
        self._tc = time_control
        self._rng = random.Random(seed)
        self.strength: BotStrength | None = None

    def configure(self, engine: chess.engine.SimpleEngine) -> str:
        elo_option = engine.options.get("UCI_Elo")
        if elo_option is not None and "UCI_LimitStrength" in engine.options:
            self.strength = bot_strength(self._elo, self._tc, elo_option.min, elo_option.max)
        else:   # engine can't limit itself -> always emulate
            self.strength = bot_strength(self._elo, self._tc, elo_floor=10_000)
        self._set_options(engine, {**self.strength.options, "Threads": 1, "Hash": 32})
        return self.strength.describe()

    CLOCK_SCALE = 0.6      # bot plans with 60% of its real clock: brisk, never flags

    @classmethod
    def native_limit(cls, job: BotJob, strength: BotStrength) -> chess.engine.Limit:
        """Timed games: hand Stockfish the clocks so its time manager plays obvious
        moves fast and thinks longer in hard positions. Untimed: fixed time."""
        if job.clock is None:
            return chess.engine.Limit(time=strength.move_time)
        white_ms, black_ms, inc_ms = job.clock
        return chess.engine.Limit(
            white_clock=max(0.05, white_ms * cls.CLOCK_SCALE / 1000),
            black_clock=max(0.05, black_ms * cls.CLOCK_SCALE / 1000),
            white_inc=inc_ms / 1000, black_inc=inc_ms / 1000,
        )

    @staticmethod
    def think_cap(job: BotJob) -> float | None:
        """Hard ceiling on native thinking in timed games (~1/40 of the bot's clock,
        1.5 s in the opening). Stockfish's time manager alone spent ~19 s on move 1
        of a 5+0 game, which no human sparring partner would."""
        if job.clock is None:
            return None
        white_ms, black_ms, _inc = job.clock
        own = white_ms if job.board.turn == chess.WHITE else black_ms
        cap = own / 1000 / 40
        if job.board.fullmove_number <= 6:
            cap = min(cap, 1.5)
        return max(0.2, cap)

    def _play_native(self, job: BotJob, strength: BotStrength) -> chess.Move | None:
        assert self.engine is not None
        limit = self.native_limit(job, strength)
        cap = self.think_cap(job)
        if cap is None:
            return self.engine.play(job.board, limit).move
        started = time.monotonic()
        with self.engine.analysis(job.board, limit) as analysis:
            for _info in analysis:
                if self._cancel.is_set() or time.monotonic() - started > cap:
                    analysis.stop()       # bestmove still honours UCI_LimitStrength
                    break
            best = analysis.wait()
        return best.move if best is not None else None

    def handle(self, job: BotJob) -> None:
        board, strength = job.board, self.strength
        assert strength is not None and self.engine is not None
        if strength.native:
            move = self._play_native(job, strength)
        else:
            legal = list(board.legal_moves)
            infos = self.engine.analyse(
                board, chess.engine.Limit(depth=strength.depth),
                multipv=max(1, min(strength.multipv, len(legal))),
            )
            infos = infos if isinstance(infos, list) else [infos]
            lines = [
                (info["pv"][0], info["score"].pov(board.turn).score(mate_score=10_000))
                for info in infos if info.get("pv") and "score" in info
            ]
            move = strength.choose(lines, legal, self._rng)
        if move is not None and not self._cancel.is_set():
            self.move_ready.emit(job.request_id, move)


class AnalysisThread(EngineThread):
    updated = Signal(object)              # AnalysisResult (final=False), throttled
    finished_analysis = Signal(object)    # AnalysisResult (final=True)
    job_done = Signal(int)                # request id, once a job ran to completion

    UPDATE_INTERVAL = 0.15

    def __init__(self, command: EngineCommand, threads: int = 2, hash_mb: int = 128,
                 parent=None) -> None:
        super().__init__(command, parent)
        self._threads = threads
        self._hash = hash_mb

    def configure(self, engine: chess.engine.SimpleEngine) -> str:
        self._set_options(engine, {"Threads": self._threads, "Hash": self._hash,
                                   "UCI_LimitStrength": False})
        return f"{self._threads} thread(s), {self._hash} MB"

    def handle(self, job: AnalysisJob) -> None:
        if job.deepen:
            self._deepen(job)
        else:
            self._analyse(job)
        if not self._cancel.is_set():
            self.job_done.emit(job.request_id)

    def _deepen(self, job: AnalysisJob) -> None:
        """Search on (up to job.depth / job.seconds), emitting a final result each
        time a full MultiPV iteration completes at a new depth."""
        board = job.board
        n_legal = board.legal_moves.count()
        if n_legal == 0:
            return
        assert self.engine is not None
        mpv = min(job.multipv, n_legal)
        emitted = max((line.depth for line in job.base_lines if line.rank <= job.multipv),
                      default=0)
        started = time.monotonic()
        limit = chess.engine.Limit(depth=job.depth, time=job.seconds)
        with self.engine.analysis(board, limit, multipv=mpv) as analysis:
            for info in analysis:
                if self._cancel.is_set():
                    return
                if "pv" not in info:
                    continue
                infos = list(analysis.multipv)
                if len(infos) < mpv or any("pv" not in i or i.get("lowerbound") or i.get("upperbound")
                                           for i in infos):
                    continue
                depth = min(int(i.get("depth", 0)) for i in infos)
                if depth > emitted:
                    emitted = depth
                    lines = self._merge_base(lines_from_infos(board, infos), job.base_lines)
                    self.finished_analysis.emit(self._result(
                        job, lines, infos, final=True, seconds=time.monotonic() - started))

    @staticmethod
    def _merge_base(main: tuple[Line, ...], base: tuple[Line, ...]) -> tuple[Line, ...]:
        """Keep moves the deep search didn't cover (from the earlier wide pass),
        capped just below the weakest deep line so the ranking stays consistent."""
        if not main:
            return main
        covered = {line.move for line in main}
        floor = min(line.cp for line in main)
        extra = []
        for line in sorted(base, key=lambda l: -l.cp):
            if line.move in covered:
                continue
            capped = line.cp >= floor
            extra.append(replace(line, rank=len(main) + len(extra) + 1,
                                 cp=min(line.cp, floor - 1),
                                 mate=None if capped else line.mate))
            covered.add(line.move)
        return main + tuple(extra)

    def _analyse(self, job: AnalysisJob) -> None:
        board = job.board
        n_legal = board.legal_moves.count()
        if n_legal == 0:
            return
        assert self.engine is not None
        started = time.monotonic()
        last_emit = 0.0
        limit = chess.engine.Limit(depth=job.depth, time=job.seconds)
        with self.engine.analysis(board, limit, multipv=min(job.multipv, n_legal)) as analysis:
            for info in analysis:
                if self._cancel.is_set():
                    return                      # superseded; context exit stops the search
                now = time.monotonic()
                if "pv" in info and now - last_emit >= self.UPDATE_INTERVAL:
                    last_emit = now
                    infos = list(analysis.multipv)
                    self.updated.emit(self._result(job, lines_from_infos(board, infos), infos,
                                                   final=False, seconds=now - started))
            infos = list(analysis.multipv)
        if self._cancel.is_set():
            return
        lines = lines_from_infos(board, infos)
        if job.wide and n_legal > len(lines) and lines:
            lines = lines + self._wide_lines(job, lines)
            if self._cancel.is_set():
                return
        self.finished_analysis.emit(
            self._result(job, lines, infos, final=True, seconds=time.monotonic() - started))

    def _wide_lines(self, job: AnalysisJob, main: tuple[Line, ...]) -> tuple[Line, ...]:
        """Shallower search restricted to moves the main MultiPV didn't cover.
        Scores are capped just below the weakest main line so the ranking stays
        consistent (shallow searches tend to be optimistic)."""
        board = job.board
        covered = {line.move for line in main}
        rest = [m for m in board.legal_moves if m not in covered]
        assert self.engine is not None
        infos = self.engine.analyse(
            board,
            chess.engine.Limit(depth=max(6, job.depth - 6), time=max(0.1, job.seconds * 0.5)),
            multipv=min(job.wide_limit, len(rest)),
            root_moves=rest,
        )
        infos = infos if isinstance(infos, list) else [infos]
        floor = min(line.cp for line in main)
        extra = []
        for i, line in enumerate(lines_from_infos(board, infos)):
            if line.move in covered:
                continue
            capped = line.cp >= floor
            extra.append(replace(line, rank=len(main) + i + 1,
                                 cp=min(line.cp, floor - 1),
                                 mate=None if capped else line.mate))
            covered.add(line.move)
        return tuple(extra)

    @staticmethod
    def _result(job: AnalysisJob, lines, infos, final: bool, seconds: float) -> AnalysisResult:
        lines = tuple(sorted(lines, key=lambda line: (-line.cp, line.rank)))
        main_depths = [line.depth for line in lines if line.rank <= job.multipv]
        return AnalysisResult(
            request_id=job.request_id,
            fen=job.board.fen(),
            turn=job.board.turn,
            lines=lines,
            depth=max(main_depths, default=0),
            final=final,
            nodes=int(infos[0].get("nodes", 0)) if infos else 0,
            seconds=seconds,
        )
