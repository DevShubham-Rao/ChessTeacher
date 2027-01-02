"""How long to think about the current move (Qt-free).

The numbers are measured, not guessed: a log-linear fit of the time real players spent on
19,234 positions from 4,900 rated Lichess games (June 2023, bullet to classical), using the
time control, move number, rating, number of legal moves and kind of position (the tactical
complexity model in analytics.complexity). On games left out of the fit the typical miss is
a factor of 1.9 in blitz, 2.1 in rapid and 2.4 in classical; human times vary that much.

Target = what players typically take, range = the middle half of players. Critical and sharp
positions get more than players usually give them, because there an extra look pays off most.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

import chess

from analytics.complexity import Complexity, Level, assess
from core.game import PIECE_VALUES
from core.settings import TimeControl
from engine.types import AnalysisResult

UNTIMED_SECONDS = 30 * 60             # no clock: as in a 30-minute game


class ThinkKind(str, Enum):
    FORCED = "Only move"
    TRADE = "Trade / recapture"
    OPENING = "Opening"
    QUIET = "Quiet position"
    NORMAL = "Normal position"
    ENDGAME = "Endgame technique"
    CLOSED = "Closed position"
    SHARP = "Sharp tactics"
    CRITICAL = "Critical - only one good move"


# Fitted: ln(seconds + 0.5) = BASE + CLOCK * ln(base + 40 * increment) + RATING * (Elo - 1500) / 1000
#         + EARLY * (10 - move) / 10 (first 10 moves) + LATE * (move - 25) / 10 (after move 25)
#         + CHOICES * ln(legal moves) + KIND
BASE, CLOCK, RATING, EARLY, LATE, CHOICES = -1.911, 0.520, -0.202, -1.046, -0.159, 0.206
KIND = {
    ThinkKind.FORCED: -0.039, ThinkKind.TRADE: -0.512, ThinkKind.OPENING: -0.263, ThinkKind.QUIET: -0.072,
    ThinkKind.NORMAL: 0.0, ThinkKind.ENDGAME: -0.348, ThinkKind.CLOSED: -0.120, ThinkKind.SHARP: -0.104,
    ThinkKind.CRITICAL: -0.115,
}
MIDDLE_HALF = (0.58, 1.80)            # 25% of players are faster / slower than this times the target
WORTH_MORE = 1.8                      # critical and sharp: as long as the slower quarter of players
ADVICE = {
    ThinkKind.FORCED: "Only one legal move - play it now",
    ThinkKind.TRADE: "Trade / recapture - play it quickly",
    ThinkKind.OPENING: "Opening - play your preparation, don't burn time",
    ThinkKind.QUIET: "Quiet position - pick a sensible plan and move on",
    ThinkKind.NORMAL: "Normal position - standard pace",
    ThinkKind.ENDGAME: "Endgame - take time to get the technique right",
    ThinkKind.CLOSED: "Closed position - find a plan before you move",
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
def typical_ms(tc: TimeControl, remaining_ms: int | None, move_number: int, legal_moves: int,
               elo: int, kind: ThinkKind) -> float:
    """What players of this rating typically spend on such a move, within what the clock allows."""
    clock = UNTIMED_SECONDS if tc.untimed else (tc.base_ms + 40 * tc.increment_ms) / 1000
    log = (BASE + CLOCK * math.log(max(clock, 15)) + RATING * (min(2200, max(800, elo)) - 1500) / 1000
           + EARLY * max(0, 10 - move_number) / 10 + LATE * min(35, max(0, move_number - 25)) / 10
           + CHOICES * math.log(max(1, legal_moves)) + KIND[kind])
    target = max(0.5, math.exp(log) - 0.5) * 1000
    if kind in (ThinkKind.SHARP, ThinkKind.CRITICAL):
        target *= WORTH_MORE
    if remaining_ms is None or tc.untimed:
        return target
    return min(target, remaining_ms * 0.12 + tc.increment_ms * 0.5, remaining_ms * 0.25)


def plan(board: chess.Board, result: AnalysisResult, multipv: int, tc: TimeControl,
         remaining_ms: int | None, last_move: chess.Move | None = None, elo: int = 1500) -> ThinkPlan | None:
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

    target = typical_ms(tc, remaining_ms, board.fullmove_number, board.legal_moves.count(), elo, kind)
    min_ms, max_ms = (target * f for f in MIDDLE_HALF)
    if kind in (ThinkKind.FORCED, ThinkKind.TRADE):
        min_ms = 0                                       # fine to play these at once
    if remaining_ms is not None and not tc.untimed:
        max_ms = min(max_ms, remaining_ms * 0.25)
    return ThinkPlan(kind, int(target), int(min_ms), int(max_ms), cx, closed,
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
