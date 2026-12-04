"""Chess clock with increments, takeback snapshots and flag detection (Qt-free).

Untimed games still measure thinking time per move (for the pacing coach);
they just never flag. Time comes from an injectable `now()` so tests can
drive it deterministically.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

import chess

from core.settings import TimeControl


@dataclass(frozen=True)
class MoveTiming:
    think_ms: int
    remaining_before_ms: int | None     # None in untimed games
    remaining_after_ms: int | None


@dataclass(frozen=True)
class _Snapshot:
    white_ms: int
    black_ms: int
    turn: chess.Color


def format_clock(ms: int) -> str:
    ms = max(0, int(ms))
    if ms < 20_000:
        return f"{ms // 1000}.{(ms % 1000) // 100}"
    seconds = ms // 1000
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class ChessClock:
    def __init__(self, tc: TimeControl, turn: chess.Color,
                 now: Callable[[], float] = time.monotonic) -> None:
        self.tc = tc
        self._now = now
        base = 0 if tc.untimed else tc.base_ms
        self._remaining = {chess.WHITE: base, chess.BLACK: base}
        self._turn = turn
        self._started: float | None = None
        self._history: list[_Snapshot] = []
        self.flagged: chess.Color | None = None

    # ------------------------------------------------------------ state
    @property
    def timed(self) -> bool:
        return not self.tc.untimed

    @property
    def running(self) -> bool:
        return self._started is not None

    @property
    def turn(self) -> chess.Color:
        return self._turn

    def elapsed_ms(self) -> int:
        """Thinking time of the side to move on the current move."""
        if self._started is None:
            return 0
        return int((self._now() - self._started) * 1000)

    def remaining_ms(self, color: chess.Color) -> int:
        remaining = self._remaining[color]
        if color == self._turn and self.running and self.timed:
            remaining -= self.elapsed_ms()
        return max(0, remaining)

    def remaining_at_turn_start(self) -> int:
        """Time the side to move had when its current turn began."""
        return max(0, self._remaining[self._turn])

    # ---------------------------------------------------------- control
    def start(self) -> None:
        if self._started is None and self.flagged is None:
            self._started = self._now()

    def stop(self) -> None:
        if self._started is not None:
            if self.timed:
                self._remaining[self._turn] -= self.elapsed_ms()
            self._started = None

    def press(self) -> int:
        """The side to move completed a move. Returns its thinking time (ms)."""
        think = self.elapsed_ms()
        self._history.append(_Snapshot(self._remaining[chess.WHITE],
                                       self._remaining[chess.BLACK], self._turn))
        if self.timed:
            self._remaining[self._turn] += self.tc.increment_ms - think
        self._turn = not self._turn
        self._started = self._now() if self.flagged is None else None
        return think

    def check_flag(self) -> chess.Color | None:
        if self.timed and self.running and self.remaining_ms(self._turn) <= 0:
            self.flagged = self._turn
            self._remaining[self._turn] = 0
            self._started = None
            return self.flagged
        return None

    def undo(self, plies: int) -> None:
        for _ in range(plies):
            if not self._history:
                break
            snap = self._history.pop()
            self._remaining = {chess.WHITE: snap.white_ms, chess.BLACK: snap.black_ms}
            self._turn = snap.turn
        self.flagged = None
        self._started = self._now()
