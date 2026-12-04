"""How long to think about the current move (Qt-free).

Builds on the tactical complexity model (analytics.complexity) and adds what a
human player budgets time for:

* forced moves and trades / recaptures   -> play (almost) instantly
* opening moves in quiet positions        -> quick
* closed, locked pawn structures          -> slow grind: the most planning time
* sharp tactical positions                -> long calculation
* endgames                                -> careful technique

The result is a target time plus a min..max range, scaled to the clock.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import chess

from analytics.complexity import Complexity, Level, assess
from core.game import PIECE_VALUES
from core.settings import TimeControl
from engine.types import AnalysisResult

UNTIMED_AVERAGE_MS = 20_000          # "average move" when no clock is set


class ThinkKind(str, Enum):
    FORCED = "Only move"
    TRADE = "Trade / recapture"
    OPENING = "Opening"
    QUIET = "Quiet position"
    NORMAL = "Normal position"
    ENDGAME = "Endgame technique"
    CLOSED = "Closed position - slow grind"
    SHARP = "Sharp tactics"
    CRITICAL = "Critical - only one good move"


# Multiplier on the average time per move, and how wide the range is (lo, hi).
FACTORS = {
    ThinkKind.FORCED: (0.04, (0.0, 2.0)),
    ThinkKind.TRADE: (0.10, (0.0, 2.2)),
    ThinkKind.OPENING: (0.35, (0.5, 1.8)),
    ThinkKind.QUIET: (0.65, (0.55, 1.7)),
    ThinkKind.NORMAL: (1.0, (0.55, 1.7)),
    ThinkKind.ENDGAME: (1.1, (0.55, 1.7)),
    ThinkKind.CLOSED: (1.6, (0.6, 1.6)),      # + up to 0.8 more for very locked positions
    ThinkKind.SHARP: (2.0, (0.6, 1.6)),
    ThinkKind.CRITICAL: (2.4, (0.6, 1.5)),
}
ADVICE = {
    ThinkKind.FORCED: "Only one legal move - play it now",
    ThinkKind.TRADE: "Trade / recapture - play it instantly",
    ThinkKind.OPENING: "Opening - play your preparation, don't burn time",
    ThinkKind.QUIET: "Quiet position - pick a sensible plan and move on",
    ThinkKind.NORMAL: "Normal position - standard pace",
    ThinkKind.ENDGAME: "Endgame - take time to get the technique right",
    ThinkKind.CLOSED: "Closed position - slow grind, plan carefully",
    ThinkKind.SHARP: "Sharp position - calculate the forcing lines",
    ThinkKind.CRITICAL: "Critical - only one move holds, check it twice",
}


@dataclass(frozen=True)
class ThinkPlan:
    kind: ThinkKind
    target_ms: int
    min_ms: int
    max_ms: int
    complexity: Complexity
    closedness: float          # 0..1
    reasons: tuple[str, ...]

    @property
    def advice(self) -> str:
        return ADVICE[self.kind]

    def status(self, elapsed_ms: int) -> tuple[str, str]:
        """(state, text) while thinking: early | in_range | late."""
        if elapsed_ms < self.min_ms:
            return "early", f"Take at least {fmt_seconds(self.min_ms)}"
        if elapsed_ms <= self.max_ms:
            return "in_range", "In range - move when ready"
        return "late", "Over the range - move now"


def fmt_seconds(ms: int) -> str:
    s = ms / 1000
    if s < 10:
        return f"{s:.1f}s"
    if s < 60:
        return f"{s:.0f}s"
    return f"{int(s // 60)}:{int(s % 60):02d}"


# -------------------------------------------------------------- position features
def closedness(board: chess.Board) -> float:
    """0 = wide open, 1 = completely locked pawn structure."""
    blocked = 0
    for sq in board.pieces(chess.PAWN, chess.WHITE):
        ahead = sq + 8
        if ahead < 64 and board.piece_at(ahead) == chess.Piece(chess.PAWN, chess.BLACK):
            blocked += 1
    pawns = len(board.pieces(chess.PAWN, chess.WHITE)) + len(board.pieces(chess.PAWN, chess.BLACK))
    open_files = sum(1 for f in range(8)
                     if not any(chess.square_file(sq) == f for sq in board.pieces(chess.PAWN, chess.WHITE)
                                | board.pieces(chess.PAWN, chess.BLACK)))
    center_locked = sum(1 for f in (2, 3, 4, 5) for sq in board.pieces(chess.PAWN, chess.WHITE)
                        if chess.square_file(sq) == f and sq + 8 < 64
                        and board.piece_at(sq + 8) == chess.Piece(chess.PAWN, chess.BLACK))
    score = 0.16 * blocked + 0.08 * center_locked + 0.02 * max(0, pawns - 10) - 0.1 * open_files
    return round(max(0.0, min(1.0, score)), 2)


def _non_pawn_material(board: chess.Board) -> int:
    return sum(PIECE_VALUES.get(p.piece_type, 0) for p in board.piece_map().values()
               if p.piece_type not in (chess.PAWN, chess.KING))


def is_trade(board: chess.Board, best: chess.Move, last_move: chess.Move | None) -> bool:
    """Best move recaptures on the square just captured on, or swaps equal material."""
    if not board.is_capture(best):
        return False
    if last_move is not None and best.to_square == last_move.to_square:
        return True
    mover = board.piece_at(best.from_square)
    victim = board.piece_at(best.to_square)
    if mover is None or victim is None:
        return False
    return PIECE_VALUES.get(victim.piece_type, 0) >= PIECE_VALUES.get(mover.piece_type, 0) >= 3


# -------------------------------------------------------------- budget
def average_move_ms(tc: TimeControl, remaining_ms: int | None, moves_played: int) -> float:
    if tc.untimed or remaining_ms is None:
        return UNTIMED_AVERAGE_MS
    moves_left = max(18, 40 - moves_played)
    return remaining_ms / moves_left + tc.increment_ms * 0.8


def plan(board: chess.Board, result: AnalysisResult, multipv: int, tc: TimeControl,
         remaining_ms: int | None, moves_played: int,
         last_move: chess.Move | None = None) -> ThinkPlan | None:
    if not result.lines:
        return None
    last_capture = last_move.to_square if last_move is not None else None
    cx = assess(board, result, multipv, last_capture)
    closed = closedness(board)
    best = result.lines[0].move
    reasons = list(cx.reasons)

    if cx.forced:
        kind = ThinkKind.FORCED
    elif (is_trade(board, best, last_move) and cx.level is not Level.HIGH) or cx.recapture:
        kind = ThinkKind.TRADE
    elif cx.level is Level.HIGH and cx.viable == 1:
        kind = ThinkKind.CRITICAL
    elif cx.level is Level.HIGH:
        kind = ThinkKind.SHARP
    elif closed >= 0.45:
        kind = ThinkKind.CLOSED
        reasons.insert(0, f"Locked pawn structure ({closed:.0%} closed)")
    elif board.fullmove_number <= 8 and cx.level is Level.LOW:
        kind = ThinkKind.OPENING
    elif _non_pawn_material(board) <= 16:
        kind = ThinkKind.ENDGAME
    elif cx.level is Level.LOW:
        kind = ThinkKind.QUIET
    else:
        kind = ThinkKind.NORMAL

    factor, (lo, hi) = FACTORS[kind]
    if kind is ThinkKind.CLOSED:
        factor += 0.8 * (closed - 0.45) / 0.55
    avg = average_move_ms(tc, remaining_ms, moves_played)
    target = avg * factor
    if kind in (ThinkKind.FORCED, ThinkKind.TRADE):
        target = min(target, 1_500)                      # instant, whatever the clock
    cap = remaining_ms * 0.25 if remaining_ms is not None and not tc.untimed else None
    if cap is not None:
        target = min(target, cap)
    min_ms, max_ms = target * lo, target * hi
    if kind in (ThinkKind.FORCED, ThinkKind.TRADE):
        max_ms = max(max_ms, 2_000)
    if cap is not None:
        max_ms = min(max_ms, cap)
    return ThinkPlan(kind, int(target), int(min_ms), int(max(max_ms, target)), cx, closed,
                     tuple(reasons))


# -------------------------------------------------------------- estimated clock
@dataclass
class ClockEstimate:
    """The player's clock, estimated from the time control and detected moves."""
    tc: TimeControl
    remaining_ms: int | None = None

    def __post_init__(self):
        if self.remaining_ms is None and not self.tc.untimed:
            self.remaining_ms = self.tc.base_ms

    def spend(self, think_ms: int) -> None:
        if self.remaining_ms is not None:
            self.remaining_ms = max(0, self.remaining_ms - think_ms) + self.tc.increment_ms

    def reset(self) -> None:
        self.remaining_ms = None if self.tc.untimed else self.tc.base_ms
